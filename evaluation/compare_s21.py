"""Compare frozen reports and save a separate copy with the S2.1 source hashes."""
import argparse
import json

from evaluation.evaluate import HERE, dataset, new_output, write_report


def measure(rows, catalog):
    hits = 0
    negatives = {}
    for row in rows:
        ids = [item["isbn"] for item in row["items"]]
        hits += len(set(ids).intersection(row["gold"]))
        # Audit the two frozen exclusion requests independently of the production parser.
        # Empty responses are counted separately, not as successful exclusions.
        forbidden = {"Q29": {"人工智能", "仿生人", "机器人"}, "Q30": {"悬疑", "推理", "悬疑推理"}}
        qid = row["query_id"]
        if qid in forbidden:
            violations = []
            for key in ids:
                book = catalog[key]
                evidence = set(book["topics"].split()) | {book["category_name"]}
                if evidence & forbidden[qid]:
                    violations.append(key)
            negatives[qid] = dict(returned=len(ids), violations=violations)
    returned = sum(len(r["items"]) for r in rows)
    n = sum(r["returned"] for r in negatives.values())
    bad = sum(len(r["violations"]) for r in negatives.values())
    return dict(returned=returned, gold_items=hits, gold_fraction=hits / returned if returned else None,
                exclusions=negatives, exclusion_items=n, violations=bad,
                violation_rate=bad / n if n else None)


def main():
    folder = HERE / "results"
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=new_output, default=str(folder / "s21-rerun.json"))
    args = parser.parse_args()
    current = json.loads((folder / "s21.json").read_bytes())
    baseline = json.loads((folder / "baseline.json").read_bytes())
    ablation = json.loads((folder / "ablation.json").read_bytes())
    _, data = dataset()
    comparison = {}
    for name, report in (("S1", baseline), ("C", ablation), ("S2.1", current)):
        if (report["dataset"] != data or report["config"]["role"] != "reader"
                or report["index"]["catalog_sha256"] != baseline["index"]["catalog_sha256"]
                or report["environment"]["model_hashes"] != baseline["environment"]["model_hashes"]):
            raise ValueError("incomparable inputs " + name)
        rows = report["results"]["C"]["queries"] if name == "C" else report["queries"]
        comparison[name] = measure(rows, report["index"]["catalog"])
    current["comparison"] = comparison
    write_report(args.output, current)
    print(comparison)


if __name__ == "__main__":
    main()
