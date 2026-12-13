"""Audit the real S2.3 experiment and rerun the production scorer on its distances."""
import json
import unittest

from evaluation.evaluate import HERE, dataset, sha
from evaluation.metrics import score
from evaluation.s23a import RESULTS, compare, summarize_part
from retrieval import Relevance, select, selection_mode


class ExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((RESULTS / 's23a.json').read_bytes())
        cls.arms = {a: parts['development']['queries'] + parts['validation']['queries']
                    for a, parts in cls.report['arms'].items()}

    def test_control_and_factor_isolation(self):
        raw = (RESULTS / 's22.json').read_bytes()
        self.assertEqual(sha(raw), self.report['s22_sha256'])
        self.assertEqual(dataset()[1], self.report['dataset'])
        self.assertEqual(list(self.arms), list('ABCD'))
        self.assertEqual(compare(self.arms, json.loads(raw)), 1644)
        for a, b, c, d in zip(*self.arms.values(), strict=True):
            for x, y in ((a, c), (b, d)):
                self.assertEqual(x['tokens'], y['tokens'])
                self.assertEqual(x['base_floor'], y['base_floor'])
                for k, details in x['scores'].items():
                    self.assertEqual(details['field_hits'], y['scores'][k]['field_hits'])
                    self.assertEqual(details['bm25'], y['scores'][k]['bm25'])

    def test_totals_and_token_diagnostics(self):
        for arm in self.report['arms'].values():
            for part in arm.values():
                rows = part['queries']
                computed = summarize_part(rows, self.report['index']['catalog'])
                self.assertEqual(computed, part)
                for r in rows:
                    ids = [i['isbn'] for i in r['items']]
                    self.assertEqual(score(ids, r['gold']), r['metrics'])
                    for s in r['scores'].values():
                        hits = set().union(*s['field_hits'].values())
                        weights = r['tokens']['catalog_idf']
                        self.assertAlmostEqual(sum(s['bm25_by_term'].values()), s['bm25'])
                        if weights:
                            self.assertAlmostEqual(s['coverage'], len(hits) / len(weights))
                            self.assertAlmostEqual(s['idf_coverage'],
                                                   sum(weights[k] for k in hits)/sum(weights.values()))
                        else:
                            self.assertIsNone(s['coverage'])
                        if s['field_bypass']:
                            self.assertIsNone(s['evidence_rejection'])
                            self.assertGreater(s['field_score'], 0)
                            self.assertLess(s['cosine'], .48)

    def test_production_matches_selected_arm(self):
        catalog = self.report['index']['catalog']
        for r in self.arms['D']:
            scores = r['scores']
            books = {k: dict(catalog[k], isbn=k) for k in scores}
            scorer = Relevance(r['q'], list(books.values()), r['intent'])
            candidates = [scorer.assess(books[k], v['distance']) for k, v in scores.items()]
            kept, floor = select(candidates, selection_mode(r['intent']))
            self.assertEqual(floor, r['base_floor'])
            self.assertEqual([(c.book['isbn'], c.score) for c in kept[:20]],
                             [(i['isbn'], i['relevance_score']) for i in r['items']], r['query_id'])

    def test_review_is_not_applied(self):
        review = json.loads((HERE / 'review_s23.json').read_bytes())
        raw = (HERE / 'validation_s22.json').read_bytes()
        self.assertFalse(review['applied'])
        self.assertEqual(sha(raw), review['source_sha256'])
        self.assertEqual(sha(raw), self.report['validation_dataset']['sha256'])
        for note in review['items']:
            row = next(q for q in json.loads(raw)['queries'] if q['query_id'] == note['query_id'])
            self.assertNotIn(note['isbn'], row['gold'])
            book = self.report['index']['catalog'][note['isbn']]
            self.assertEqual(book['authors'], note['authors'])
            self.assertTrue(any(row['q'] in a for a in book['authors']))
