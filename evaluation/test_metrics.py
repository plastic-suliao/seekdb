import unittest

from evaluation.metrics import latency, score, summarize


class MetricsTest(unittest.TestCase):
    def test_full(self):
        m = score(["a", "b", "c"], ["a", "b", "c"])
        self.assertEqual(m["recall@1"], 1 / 3)
        for key in ("recall@3", "precision@3", "hit@1", "mrr@10"):
            self.assertEqual(m[key], 1)

    def test_partial_short(self):
        m = score(["x", "a"], ["a", "b"])
        self.assertEqual(m["hit@1"], 0)
        self.assertEqual(m["hit@3"], 1)
        self.assertEqual(m["recall@5"], .5)
        self.assertEqual(m["precision@10"], .1)
        self.assertEqual(m["mrr@10"], .5)

    def test_miss_and_cutoff(self):
        for ranked in ([], ["x"], list(range(11))):
            self.assertFalse(any(score(ranked, [10]).values()))
        self.assertEqual(score(list(range(10)), [9])["mrr@10"], .1)

    def test_duplicates(self):
        for args in (([1, 1], [1]), ([1], [1, 1]), ([1, 1], [])):
            with self.assertRaises(ValueError):
                score(*args)

    def test_empty_gold_and_macro(self):
        self.assertTrue(all(x is None for x in score(["x"], []).values()))

        def row(ranked, gold):
            return dict(gold=gold, metrics=score(ranked, gold), returned=len(ranked), samples_ms=[1, 2])

        negatives = [row([], []), row(["x"], [])]
        self.assertIsNone(summarize(negatives)["metrics"]["precision@1"])
        positive = row(["x"], ["x", "y"])
        self.assertIsNone(summarize([positive])["false_return_rate"])
        s = summarize(negatives + [positive, row([], ["z"])])
        self.assertEqual(s["metrics"]["recall@1"], .25)
        self.assertEqual(s["metrics"]["precision@1"], .5)
        self.assertEqual(s["empty_rate"], .5)
        self.assertEqual(s["false_return_rate"], .5)
        self.assertEqual(s["latency_ms"]["n"], 8)

    def test_latency(self):
        self.assertEqual(latency([2])["p95"], 2)
        self.assertEqual(latency([20, 0]), dict(n=2, mean=10, p50=10, p95=19))
