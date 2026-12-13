"""Independent feature, selection, and frozen real-run regression checks."""
from dataclasses import replace
import json
import math
import unittest

from evaluation.evaluate import HERE, sha
from evaluation.metrics import score
from evaluation.lexical_controls import S22Relevance
from evaluation.s22 import summary, verify_control
from evaluation.test_query_logic import record
from retrieval import Relevance, accepts, interpret, select, selection_mode


class SelectionTests(unittest.TestCase):
    def assess(self, text, books):
        intent = interpret(text, visible=books)
        valid = [b for b in books if accepts(b, intent)]
        relevance = Relevance(text, valid, intent)
        return [relevance.assess(b, 1.0) for b in valid], selection_mode(intent)

    def test_exact_and_substring_do_not_share_evidence(self):
        book = record('随笔', isbn='123-456', title='山间小路', authors=['陈晓明'])
        for text, flag in [('123456', 'isbn_exact'), ('山间小路', 'title_exact'),
                           ('陈晓明', 'author_exact'), ('请找《山间小路》', 'title_exact')]:
            with self.subTest(text=text):
                self.assertTrue(getattr(self.assess(text, [book])[0][0].features, flag))
        for text, flag in [('小路', 'title_contains'), ('陈晓', 'author_prefix'),
                           ('晓明', 'author_contains'), ('介绍山间小路', 'title_in_query')]:
            with self.subTest(text=text):
                candidate = self.assess(text, [book])[0][0]
                f = candidate.features
                self.assertTrue(getattr(f, flag))
                self.assertFalse(f.title_exact or f.author_exact or f.isbn_exact)
                self.assertNotIn('精确', ''.join(candidate.reasons))

    def test_short_title_and_author_survive_large_score_gap(self):
        books = [record('游记', id='1', authors=['林南']), record('随笔', id='2', title='竹林')]
        candidates, mode = self.assess('林', books)
        self.assertEqual(mode, 'short')
        candidates[1] = replace(candidates[1], base=-.1)
        ranked, floor = select(candidates, mode)
        self.assertLess(candidates[1].base, floor)
        self.assertEqual([c.bonus for c in ranked], [3.4, 2.0])
        self.assertEqual(select(*self.assess('海', books))[0], [])

    def test_verified_condition_and_residual(self):
        books = [record('武侠', id='1'), record('武侠小说', id='2'), record('爱情', id='3')]
        candidates, mode = self.assess('武侠小说，不要悬疑', books)
        self.assertEqual(mode, 'verified')
        candidates[0] = replace(candidates[0], base=0, rejection='weak_core_cosine')
        ranked, floor = select(candidates, mode)
        self.assertIsNone(floor)
        self.assertEqual([c.book['id'] for c in ranked], ['2', '1'])
        for text in ('武侠小说最好有悬疑', '讲救援的武侠小说'):
            self.assertEqual(self.assess(text, books)[1], 'semantic')
        for text in ('武侠小说，不要荷兰语版', '武侠小说，排除短篇', '不要原版'):
            self.assertEqual(self.assess(text, books)[1], 'unresolved')

    def test_open_floor_is_independent_of_bonus_and_still_rejects(self):
        candidate = self.assess('一段旅程的往事', [record('随笔')])[0][0]
        a = replace(candidate, base=.50, bonus=0)
        b = replace(candidate, base=.40, bonus=5)
        c = replace(candidate, base=.29, bonus=8)
        d = replace(candidate, base=.80, rejection='other_author')
        ranked, floor = select([a, b, c, d], 'semantic')
        self.assertEqual(floor, .30)
        self.assertEqual(ranked, [b, a])
        self.assertEqual(select([], 'semantic'), ([], None))


class RealSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((HERE / 'results/s22.json').read_bytes())

    def test_old_selection_and_all_observations(self):
        old = (HERE / 'results/s21.json').read_bytes()
        self.assertEqual(sha(old), self.report['s21_sha256'])
        checks = verify_control(self.report['queries'], json.loads(old), None)
        for key, value in checks.items():
            self.assertEqual(value, self.report['equivalence'][key])
        self.assertEqual(checks['s21_rank_and_score_matches'], 40)

    def test_frozen_inputs_scores_and_decisions(self):
        validation = (HERE / 'validation_s22.json').read_bytes()
        self.assertEqual(sha(validation), self.report['validation']['dataset']['sha256'])
        catalog = self.report['index']['catalog']
        for part in (self.report, self.report['validation']):
            self.assertEqual(summary(part['queries'], catalog), part['overall'])
            self.assertEqual(summary(part['queries'], catalog, True), part['legacy'])
            for row in part['queries']:
                scores = row['scores']
                actual = [item['isbn'] for item in row['items']]
                self.assertEqual(row['metrics'], score(actual, row['gold']))
                self.assertEqual(row['counts']['valid'], len(scores))
                for k, v in scores.items():
                    self.assertEqual(k in actual, v['decision'] == 'returned')
                    self.assertAlmostEqual(v['lexical'], 1 - math.exp(-v['bm25']/12))
                    self.assertAlmostEqual(v['base'], .5*v['cosine'] + .18*v['lexical'] + .32*v['field_score'])
                    self.assertEqual(v['total'], v['base'] + v['bonus'])

    def test_production_replay_against_real_distances(self):
        catalog = self.report['index']['catalog']
        for part in (self.report, self.report['validation']):
            for row in part['queries']:
                scores = row['scores']
                books = {k: dict(catalog[k], isbn=k) for k in scores}
                intent = row['intent']
                scorer = S22Relevance(row['q'], list(books.values()), intent)
                candidates = [scorer.assess(books[k], v['distance']) for k, v in scores.items()]
                selected, floor = select(candidates, selection_mode(intent))
                self.assertEqual(floor, row['base_floor'])
                self.assertEqual([(c.book['isbn'], c.score) for c in selected[:20]],
                                 [(i['isbn'], i['relevance_score']) for i in row['items']], row['query_id'])
