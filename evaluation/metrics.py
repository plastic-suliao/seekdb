"""Binary relevance metrics. A missing denominator is represented by None."""
from math import ceil, floor
from statistics import fmean

KS = (1, 3, 5, 10)


def score(ranked, gold):
    if len(set(ranked)) != len(ranked) or len(set(gold)) != len(gold):
        raise ValueError("duplicate id in ranking or gold")
    positions = [i for i, key in enumerate(ranked, 1) if key in gold]
    values = {}
    for k in KS:
        hits = sum(rank <= k for rank in positions)
        values[f"recall@{k}"] = hits / len(gold) if gold else None
        values[f"precision@{k}"] = hits / k if gold else None
        values[f"hit@{k}"] = int(hits > 0) if gold else None
    rr = 1 / positions[0] if positions and positions[0] <= 10 else 0
    values["mrr@10"] = rr if gold else None
    return values


def latency(samples):
    ordered = sorted(samples)

    def percentile(p):
        i = p * (len(ordered) - 1)
        lo, hi = floor(i), ceil(i)
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (i - lo)

    return dict(n=len(samples), mean=fmean(samples), p50=percentile(.50), p95=percentile(.95))


def summarize(rows):
    positives = [r for r in rows if r["gold"]]
    negatives = [r for r in rows if not r["gold"]]
    return {
        "queries": len(rows),
        "with_gold": len(positives),
        "without_gold": len(negatives),
        "metrics": {key: fmean(r["metrics"][key] for r in positives) if positives else None
                    for key in rows[0]["metrics"]},
        "empty_rate": fmean(r["returned"] == 0 for r in rows),
        "false_return_rate": fmean(r["returned"] > 0 for r in negatives) if negatives else None,
        "latency_ms": latency([ms for r in rows for ms in r["samples_ms"]]),
    }
