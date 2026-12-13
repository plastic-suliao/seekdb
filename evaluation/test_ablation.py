"""Offline consistency checks on the real S1 and S2.0 snapshots."""
import json
import unittest

from evaluation.ablation import RAW_SCORE, aggregate
from evaluation.evaluate import HERE, dataset, sha
from evaluation.metrics import score
from retrieval import interpret
from evaluation.lexical_controls import S22Relevance


class AblationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((HERE / "results/ablation.json").read_bytes())
        cls.groups = cls.data["results"]
        cls.catalog = cls.data["index"]["catalog"]

    def test_s1_inputs_and_rankings(self):
        raw = (HERE / "results/baseline.json").read_bytes()
        baseline = json.loads(raw)
        self.assertEqual(sha(raw), self.data["baseline_sha256"])
        self.assertEqual(dataset(), (self.data["queries"], self.data["dataset"]))
        self.assertEqual(baseline["dataset"], self.data["dataset"])
        self.assertEqual(baseline["index"]["catalog_sha256"], self.data["index"]["catalog_sha256"])
        self.assertEqual(baseline["environment"]["model_hashes"], self.data["environment"]["model_hashes"])
        for old, new in zip(baseline["queries"], self.groups["A"]["queries"], strict=True):
            self.assertEqual(old["query_id"], new["query_id"])
            self.assertEqual([i["isbn"] for i in old["items"]], [i["isbn"] for i in new["items"]])

    def test_rankings_filters_and_metrics(self):
        for arm, group in self.groups.items():
            for q, row in zip(self.data["queries"], group["queries"], strict=True):
                items, counts, filters = row["items"], row["counts"], q["filters"]
                self.assertEqual(q["query_id"], row["query_id"])
                self.assertEqual(row["gold"], q["gold"])
                self.assertEqual(len(row["samples_ms"]), self.data["config"]["measured_rounds"])
                self.assertEqual(len(items), min(counts["after_floor"], self.data["config"]["k"]))
                self.assertEqual(len(items), counts["returned"])
                self.assertLessEqual(counts["valid"], counts["vector_hits"])
                self.assertLessEqual(counts["after_floor"], counts["after_score"])
                self.assertLessEqual(counts["after_score"], counts["valid"])
                if arm != "A":
                    self.assertEqual(counts["pre_vector"], counts["visible"])
                if arm in ("B", "D"):
                    self.assertEqual(counts["valid"], counts["after_floor"])
                ids = [i["isbn"] for i in items]
                self.assertEqual(row["metrics"], score(ids, q["gold"]))
                for n, item in enumerate(items, 1):
                    self.assertEqual(n, item["rank"])
                    b = self.catalog[item["isbn"]]
                    if "category" in filters:
                        self.assertEqual(b["category_name"], filters["category"])
                    if "material_type" in filters:
                        self.assertEqual(b["material_type"], filters["material_type"])
                    if filters.get("available") == "1":
                        self.assertGreater(b["available"], 0)
                key = (lambda x: x["distance"]) if arm == "B" else (
                    lambda x: (-x["relevance_score"], x["title"]))
                self.assertEqual(items, sorted(items, key=key))
            self.assertEqual(group["overall"], aggregate(group["queries"]))

    def test_raw_score_on_real_distances(self):
        # Q33 has no structured filters. Check all D results against the unchanged scorer.
        row = next(r for r in self.groups["D"]["queries"] if r["query_id"] == "Q33")
        books = {key: dict(b, isbn=key) for key, b in self.catalog.items()}
        relevance = S22Relevance("罗", list(books.values()), interpret("罗"))
        rejected = 0
        for item in row["items"]:
            book, distance = books[item["isbn"]], item["distance"]
            original = relevance.evaluate(book, distance)
            raw = RAW_SCORE(relevance, book, distance)
            self.assertEqual(raw[0], item["relevance_score"])
            if original is None:
                rejected += 1
            else:
                self.assertEqual(raw, original)
        self.assertGreater(rejected, 0)
        self.assertLess(rejected, len(row["items"]))
