"""Admission experiments must leave scoring and strong evidence intact."""
import json
import unittest
from dataclasses import replace

from evaluation.evaluate import HERE, sha
from evaluation.s23b import (FROZEN, Previous, RESULTS, choose, evaluate_grid, ids,
                             trial_class)
from evaluation.test_query_logic import record
from retrieval import Relevance, interpret, select


class EvidenceTests(unittest.TestCase):
    def test_only_weak_exemption_changes(self):
        b = record('群岛')
        q = '群岛生活'
        base = Relevance(q, [b], interpret(q))
        trial = trial_class(.42)(q, [b], interpret(q))
        old, new = base.assess(b, 1.2), trial.assess(b, 1.2)
        self.assertIsNone(old.rejection)
        self.assertEqual(new.rejection, 'weak_cosine')
        self.assertEqual(old, replace(new, rejection=None))
        self.assertIsNone(trial.rejection(replace(new.features, cosine=.42)))
        self.assertEqual(trial.rejection(replace(new.features, cosine=.4199)), 'weak_core_cosine')
        semantic = replace(new.features, field_score=0, cosine=.48)
        self.assertIsNone(trial.rejection(semantic))
        self.assertEqual(trial.rejection(replace(semantic, cosine=.47)), 'weak_core_cosine')

    def test_protected_and_direct_evidence(self):
        b = record('武侠')
        for q in ('远行', '陈北', 'test', '陈'):
            candidate = trial_class(.45)(q, [b], interpret(q)).assess(b, 1.5)
            self.assertIsNone(candidate.rejection)
        rejected = replace(candidate, rejection='weak_cosine')
        self.assertEqual(select([rejected], 'verified')[0], [rejected])


class SnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((RESULTS/'s23b.json').read_bytes())

    def test_fixed_inputs(self):
        raw = (HERE/'validation_s23b.json').read_bytes()
        self.assertEqual(sha(raw), FROZEN)
        self.assertFalse(json.loads(raw)['human_reviewed'])
        self.assertEqual(sha((RESULTS/'s23a.json').read_bytes()), self.data['s23a_sha256'])
        source = json.loads(raw)['queries']
        self.assertEqual(len(source), 44)
        for r, q in zip(self.data['live']['boundary']['queries'][56:], source, strict=True):
            self.assertTrue(all(r[k] == v for k, v in q.items()))

    def test_replay_and_selection(self):
        for name, cls in [('before', Previous), ('boundary', Relevance)]:
            rows = self.data['live'][name]['queries']
            grid = evaluate_grid(rows, self.data['index']['catalog'], cls)
            self.assertEqual(grid, self.data['replay'][name])
            self.assertEqual(choose(grid), 'original')
            old = grid['0.45']['previous']
            self.assertEqual((old['gold_items'], old['non_gold']), (87, 15))
        for name in ('0.40', '0.45'):
            for row, result in zip(self.data['live'][name]['queries'],
                                   self.data['replay']['boundary'][name]['queries'], strict=True):
                self.assertEqual(ids(row), result['ids'])
                self.assertEqual(row['base_floor'], result['base_floor'])

    def test_isolated_direct_change(self):
        original, current = [self.data['live'][key]['queries'] for key in ('before', 'boundary')]
        differences = [a['query_id'] for a, b in zip(original, current) if ids(a) != ids(b)]
        self.assertEqual(differences, ['T42'])
        query = next(r for r in current if r['query_id'] == 'T42')
        self.assertFalse(query['specific_author_query'])
        self.assertFalse(ids(query))
