"""S2.0. Run from repository root with python -m evaluation.ablation."""
import argparse
import json
import os
import platform
import sys
import tempfile
from datetime import datetime
from importlib.metadata import version
from time import perf_counter

from evaluation.evaluate import HERE, ROUNDS, check_index, dataset, git, new_output, sha, write_report
from evaluation.metrics import latency, score, summarize
from retrieval import Relevance, interpret
from runtime import create_runtime
from semantic import Semantic
from server import Application

K = 20
ARMS = {
    "A": "Production search",
    "B": "L2 only, no language rules, reranking or cutoff",
    "C": "No accepts or inferred vector filters, original intent features, scorer and floor",
    "D": "C without relevance rejections or floor, original score",
}


# The raw score is now accessible without rewriting the scorer's syntax tree.
REMOVED = ['single_without_literal', 'other_title_or_isbn', 'other_author',
           'weak_cosine', 'weak_core_cosine']


def RAW_SCORE(relevance, book, distance):
    candidate = relevance.assess(book, distance)
    return candidate.score, candidate.reasons


class Adapter:
    """Only used behind Application.dispatch for the reader's /api/search requests."""

    def __init__(self, engine, arm):
        if arm not in ("B", "C", "D"):
            raise ValueError(arm)
        self.engine, self.arm = engine, arm

    def search(self, actor, query, category="", available=False, top_k=5, material_type=""):
        engine = self.engine
        with engine.lock, engine.lib.db.lock:
            status = engine.status()
            if not status["ready"] or status["pending"] or status["error"]:
                raise RuntimeError(status)
            visible = engine.lib.catalog(actor, category=category, available=available,
                                         material_type=material_type)
            books = {b["id"]: b for b in visible}
            if not books:
                return {"items": [], "pending": 0}

            encoded = "为这个句子生成表示以用于检索相关文章：" + query
            vec = engine.model.encode([encoded], normalize_embeddings=True,
                                      convert_to_numpy=True).astype("float32")[0].tolist()
            conditions = []
            if actor["role"] != "admin":
                conditions.append({"public": {"$eq": 1}})
            if category:
                conditions.append({"category": {"$in": [category]}})
            if material_type:
                conditions.append({"material_type": {"$eq": material_type}})
            kwargs = {}
            if conditions:
                kwargs["where"] = {"$and": conditions} if len(conditions) > 1 else conditions[0]
            results = engine.collection.query(
                query_embeddings=vec, n_results=min(engine.collection.count(), max(80, top_k * 8)),
                include=["metadatas", "distances"], **kwargs)

            if self.arm != "B":
                relevance = Relevance(query, visible, interpret(query))
                judge = Relevance.evaluate if self.arm == "C" else RAW_SCORE
            items = []
            for i, key in enumerate(results["ids"][0]):
                b = books.get(key)
                meta = results["metadatas"][0][i]
                if (not b or b["indexed_revision"] != b["revision"]
                        or int(meta.get("revision", -1)) != b["revision"]):
                    continue
                distance = float(results["distances"][0][i])
                if self.arm == "B":
                    items.append(dict(b, distance=distance, relevance_score=None))
                    continue
                judged = judge(relevance, b, distance)
                if judged is not None:
                    items.append(dict(b, distance=distance, relevance_score=judged[0]))

            if self.arm == "B":
                items.sort(key=lambda b: b["distance"])
            else:
                items.sort(key=lambda b: (-b["relevance_score"], b["title"]))
                if self.arm == "C" and items:
                    floor = items[0]["relevance_score"] - .20
                    items = [b for b in items if b["relevance_score"] >= floor]
            return {"items": items[:top_k], "pending": 0}


def observe(request):
    """Read real candidate counts and per-book scores only during the untimed pass."""
    trace = {}
    scores = {}

    def hook(frame, event, result):
        if event != "return":
            return
        code = frame.f_code
        if code in (Relevance.evaluate.__code__, RAW_SCORE.__code__):
            local = frame.f_locals
            scores[local["book"]["isbn"]] = (local["distance"], result[0] if result else None)
        elif code in (Semantic.search.__code__, Adapter.search.__code__):
            local = frame.f_locals
            raw = local["results"]["ids"][0] if "results" in local else []
            if isinstance(local["self"], Semantic):
                scores.update({c.book["isbn"]: (c.distance, None if c.rejection else c.score)
                               for c in local.get("candidates", [])})
            if isinstance(local["self"], Adapter) and local["self"].arm == "B":
                scores.update({b["isbn"]: (b["distance"], None) for b in local.get("items", [])})
                passed = len(scores)
            else:
                passed = sum(s is not None for _, s in scores.values())
            floor = local.get("floor")
            kept = passed if floor is None else sum(
                s is not None and s >= floor for _, s in scores.values())
            if "selected" in local:
                kept = len(local["selected"])
            trace.update(visible=len(local["visible"]), pre_vector=len(local["books"]),
                         vector_hits=len(raw), valid=len(scores), after_score=passed,
                         after_floor=kept, returned=len(result["items"]))

    previous = sys.getprofile()
    try:
        sys.setprofile(hook)
        response = request()
    finally:
        sys.setprofile(previous)
    if not trace or min(trace["after_floor"], K) != trace["returned"]:
        raise RuntimeError("candidate trace inconsistent")
    return response, trace, scores


def describe(q, response, trace, scores):
    items = [dict(rank=i, **{k: b[k] for k in ("isbn", "title", "distance", "relevance_score")})
             for i, b in enumerate(response["items"], 1)]
    ids = [b["isbn"] for b in items]
    return dict(query_id=q["query_id"], category=q["category"], gold=q["gold"],
                items=items, counts=trace, returned=len(ids), metrics=score(ids, q["gold"]),
                gold_ranks={k: ids.index(k) + 1 if k in ids else None for k in q["gold"]},
                gold_candidates={k: dict(distance=scores[k][0], score=scores[k][1])
                                 for k in q["gold"] if k in scores}, samples_ms=[])


def aggregate(rows):
    stats = summarize(rows)
    stats["counts"] = {k: sum(r["counts"][k] for r in rows) for k in rows[0]["counts"]}
    for depth in (10, K):
        hits = sum(rank is not None and rank <= depth for r in rows for rank in r["gold_ranks"].values())
        total = sum(min(depth, r["returned"]) for r in rows)
        stats[f"top_{depth}"] = dict(gold=hits, non_gold=total-hits, total=total)
    return stats


def experiment(lib, engine, actor, queries, baseline):
    apps = {a: Application(lib, engine if a == "A" else Adapter(engine, a)) for a in ARMS}
    rows = {a: [] for a in ARMS}
    order = list(ARMS)
    shared_scores = 0
    for turn in range(ROUNDS + 1):
        for i, q in enumerate(queries):
            offset = (turn + i) % len(order)
            candidates = {}
            params = {"q": q["q"], "k": str(K), **q["filters"]}
            for a in order[offset:] + order[:offset]:
                app = apps[a]

                def request():
                    return app.dispatch("GET", "/api/search", params, {}, actor)

                if turn == 0:
                    response, trace, candidates[a] = observe(request)
                    row = describe(q, response, trace, candidates[a])
                    rows[a].append(row)
                else:
                    start = perf_counter()
                    response = request()
                    ms = (perf_counter() - start) * 1000
                    row = rows[a][i]
                    row["samples_ms"].append(ms)
                    if [b["isbn"] for b in response["items"]] != [b["isbn"] for b in row["items"]]:
                        raise RuntimeError(("ranking changed", q["query_id"], a))
                if response["pending"]:
                    raise RuntimeError("index changed")
            if turn == 0:
                original = baseline["queries"][i]
                if (original["query_id"] != q["query_id"] or
                        [b["isbn"] for b in original["items"]] !=
                        [b["isbn"] for b in rows["A"][i]["items"]]):
                    raise RuntimeError(("A differs from S1", q["query_id"]))
                distances = {a: {k: v[0] for k, v in candidates[a].items()} for a in "BCD"}
                if not distances["B"] == distances["C"] == distances["D"]:
                    raise RuntimeError(("unequal candidates or distances", q["query_id"]))
                for key, (_, value) in candidates["C"].items():
                    raw = candidates["D"][key][1]
                    if raw is None or (value is not None and raw != value):
                        raise RuntimeError(("score differs", q["query_id"], key))
                    shared_scores += int(value is not None)
        print("Pass", turn, "complete", flush=True)

    results = {}
    for a, records in rows.items():
        for r in records:
            r["latency_ms"] = latency(r["samples_ms"])
        groups = {c: aggregate([r for r in records if r["category"] == c])
                  for c in dict.fromkeys(r["category"] for r in records)}
        results[a] = dict(overall=aggregate(records), by_category=groups, queries=records)
    recovery = []
    for i, old in enumerate(baseline["queries"]):
        for key, trace in old["gold_trace"].items():
            if trace.get("accepted") is False:
                recovery.append(dict(query_id=old["query_id"], isbn=key,
                                     title=baseline["index"]["catalog"][key]["title"],
                                     ranks={a: rows[a][i]["gold_ranks"][key] for a in ARMS}))
    return results, recovery, shared_scores


def run():
    base = (HERE / "results/baseline.json").read_bytes()
    baseline = json.loads(base)
    queries, data = dataset()
    if data != baseline["dataset"]:
        raise RuntimeError("S1 queries or labels changed")
    env = dict(time=datetime.now().astimezone().isoformat(), platform=platform.platform(),
               python=platform.python_version(), commit=git("rev-parse", "HEAD"),
               branch=git("branch", "--show-current"), status=git("status", "--short"),
               versions={p: version(p) for p in baseline["environment"]["versions"]})
    directory = tempfile.mkdtemp(prefix="library-s20-")
    print("Isolated database:", directory, flush=True)
    start = perf_counter()
    lib, engine = create_runtime(directory, backend="seekdb", vectors=True)
    try:
        seeded = perf_counter()
        engine.initialize()
        loaded = perf_counter()
        engine.sync()
        synced = perf_counter()
        actor = lib.login("reader", "123456")
        index = check_index(lib, engine, actor, queries)
        env["model"] = engine.model_path.name
        env["model_hashes"] = {k: sha((engine.model_path / k).read_bytes())
                               for k in baseline["environment"]["model_hashes"]}
        if (index["catalog_sha256"] != baseline["index"]["catalog_sha256"]
                or actor["role"] != baseline["config"]["role"]
                or env["model_hashes"] != baseline["environment"]["model_hashes"]):
            raise RuntimeError("S1 catalog, actor role or model changed")
        results, recovery, shared = experiment(lib, engine, actor, queries, baseline)
        if check_index(lib, engine, actor, queries) != index:
            raise RuntimeError("index changed during measurement")
    finally:
        lib.db.close()
    return dict(environment=env, index=index, dataset=data, baseline_sha256=sha(base),
                initialization_s=dict(runtime=seeded-start, model_and_collection=loaded-seeded,
                                      sync=synced-loaded),
                config=dict(arms=ARMS, removed_in_D=REMOVED, role=actor["role"], k=K,
                            backend="seekdb", device="cpu", threads=1, endpoint="GET /api/search",
                            n_results=min(index["vectors"], max(80, K*8)),
                            profiled_warmups=1, measured_rounds=ROUNDS,
                            order="rotate ABCD by (zero-based query index + round) mod 4"),
                checks=dict(A_matches_S1=True, BCD_same_candidates_and_L2=True,
                            identical_CD_scores=shared, stable_index=True),
                queries=queries, prefilter_recovery=recovery, results=results)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=new_output, default=str(HERE / "results/ablation-rerun.json"))
    path = parser.parse_args().output
    for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[key] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    report = run()
    write_report(path, report)
    print(report["checks"])


if __name__ == "__main__":
    main()
