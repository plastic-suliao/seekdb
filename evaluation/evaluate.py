"""Run with python -m evaluation.evaluate from the repository root."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

from evaluation.metrics import latency, score, summarize
from retrieval import Relevance, accepts, interpret
from runtime import create_runtime
from server import Application
from semantic import Semantic

HERE = Path(__file__).resolve().parent
ROUNDS = 3


def sha(data):
    return hashlib.sha256(data).hexdigest()


def new_output(value):
    path = Path(value)
    if path.exists():
        raise argparse.ArgumentTypeError(f"output already exists, choose a new file: {path}")
    return path


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation also protects files created while the experiment ran.
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def git(*args):
    return subprocess.check_output(
        ["git", "-c", "core.autocrlf=true", *args], cwd=HERE.parent, text=True
    ).strip()


def dataset():
    files = {name: (HERE / name).read_bytes() for name in ("queries.json", "qrels.json")}
    queries = json.loads(files["queries.json"])
    labels = json.loads(files["qrels.json"])
    judgments = labels["judgments"]
    ids = [q["query_id"] for q in queries]
    if not ids or len(set(ids)) != len(ids) or set(ids) != judgments.keys():
        raise ValueError("query_id must be unique and match qrels")
    for q in queries:
        if q["filters"].keys() - {"material_type", "category", "available"}:
            raise ValueError(q)
        q.update(judgments[q["query_id"]])
        score([], q["gold"])
    return queries, {"status": labels["status"], "id_field": labels["id_field"],
                     "sha256": {k: sha(v) for k, v in files.items()}}


def check_index(lib, engine, actor, queries):
    status = engine.status()
    books = lib.catalog(actor)
    ids = {b["id"]: b for b in lib.catalog({"role": "admin"})}
    count = engine.collection.count()
    if not status["ready"] or status["pending"] or status["error"] or count != len(ids):
        raise RuntimeError((status, count, len(ids)))
    vectors = engine.collection.get(ids=list(ids), include=["metadatas", "documents"])
    if set(vectors["ids"]) != ids.keys():
        raise RuntimeError("vector IDs disagree with catalog")
    for key, meta, doc in zip(vectors["ids"], vectors["metadatas"], vectors["documents"], strict=True):
        b = ids[key]
        if not (int(meta["revision"]) == b["revision"] == b["indexed_revision"]
                and doc == b["search_text"] and meta["category"] == b["category_name"]
                and int(meta["public"]) == b["is_public"] and meta["material_type"] == b["material_type"]):
            raise RuntimeError("stale document " + b["isbn"])
    for q in queries:
        filters = dict(q["filters"])
        filters["available"] = filters.get("available") == "1"
        visible = {b["isbn"] for b in lib.catalog(actor, **filters)}
        if set(q["gold"]) - visible:
            raise ValueError("inaccessible gold " + q["query_id"])
    snapshot = {}
    for b in books:
        record = {k: b[k] for k in ("id", "title", "authors", "category_name",
                                    "material_type", "topics", "summary", "revision")}
        record["available"] = int(b["available"])
        snapshot[b["isbn"]] = record
    stable = {key: {k: v for k, v in record.items() if k != "id"} for key, record in snapshot.items()}
    return dict(status=status, vectors=count, visible=len(books), catalog=snapshot,
                types=dict(Counter(b["material_type"] for b in books)),
                catalog_sha256=sha(json.dumps(stable, sort_keys=True).encode()))


def diagnose(search, row, audit=None):
    """Observe real Python returns during one untimed replay, without replacing functions."""
    traces = {key: {} for key in row["gold"]}

    def observe(frame, event, value):
        if audit and event == "return" and frame.f_code is Semantic.search.__code__ and value:
            audit(row, frame.f_locals)
        if event == "return" and frame.f_code is interpret.__code__:
            row["intent"] = value
        if event != "return" or frame.f_code not in (accepts.__code__, Relevance.assess.__code__):
            return
        local = frame.f_locals
        key = local["book"]["isbn"]
        if key not in traces:
            return
        if frame.f_code is accepts.__code__:
            traces[key]["accepted"] = value
        else:
            traces[key].update(distance=local["distance"], score=value.score if value and not value.rejection else None)

    previous = sys.getprofile()
    try:
        sys.setprofile(observe)
        replay = search(row)
    finally:
        sys.setprofile(previous)
    if [b["isbn"] for b in replay["items"]] != [b["isbn"] for b in row["items"]]:
        raise RuntimeError("diagnostic replay differs " + row["query_id"])
    for item in replay["items"]:
        if item["isbn"] in traces:
            traces[item["isbn"]]["score"] = item["relevance_score"]
    row["gold_trace"] = traces


def measure(app, actor, queries, audit=None):
    def search(q):
        return app.dispatch("GET", "/api/search", {"q": q["q"], **q["filters"]}, {}, actor)

    for q in queries:
        search(q)
        q["samples_ms"] = []
    for turn in range(ROUNDS):
        for row in queries:
            start = perf_counter()
            response = search(row)
            row["samples_ms"].append((perf_counter() - start) * 1000)
            if response["pending"]:
                raise RuntimeError("outbox changed")
            items = response["items"]
            ranked = [b["isbn"] for b in items]
            if turn:
                if ranked != [b["isbn"] for b in row["items"]]:
                    raise RuntimeError("unstable ranking " + row["query_id"])
                continue
            row["items"] = [dict(rank=i, **{k: b[k] for k in (
                "id", "isbn", "title", "distance", "relevance_score", "match_reasons")})
                for i, b in enumerate(items, 1)]
            row["returned"] = len(items)
            row["metrics"] = score(ranked, row["gold"])
            row["gold_ranks"] = {k: ranked.index(k) + 1 if k in ranked else None for k in row["gold"]}
    for row in queries:
        row["latency_ms"] = latency(row["samples_ms"])
        diagnose(search, row, audit)


def run(directory, *, extra_queries=(), audit=None, measure_fn=measure):
    queries, data = dataset()
    queries.extend(extra_queries)
    env = dict(time=datetime.now().astimezone().isoformat(), platform=platform.platform(),
               python=platform.python_version(), commit=git("rev-parse", "HEAD"),
               branch=git("branch", "--show-current"), status=git("status", "--short"),
               versions={p: version(p) for p in ("pyseekdb", "pylibseekdb", "PyMySQL",
                         "sentence-transformers", "transformers", "torch", "numpy")})
    start = perf_counter()
    lib, engine = create_runtime(directory, backend="seekdb", vectors=True)
    seeded = perf_counter()
    engine.initialize()
    loaded = perf_counter()
    engine.sync()
    synced = perf_counter()
    actor = lib.login("reader", "123456")
    index = check_index(lib, engine, actor, queries)
    env["model"] = engine.model_path.name
    env["model_hashes"] = {str(f.relative_to(engine.model_path)): sha(f.read_bytes())
                           for f in engine.model_path.rglob("*") if f.is_file()
                           and f.suffix in (".safetensors", ".bin", ".json", ".txt")}
    config = dict(role=actor["role"], backend=lib.db.backend, endpoint="GET /api/search",
                  default_k=20, warmup_rounds=1, measured_rounds=ROUNDS, diagnostic_rounds=1,
                  device="cpu", threads=1, distance="l2", dimension=512)
    initialization_s = dict(runtime=seeded-start, model_and_collection=loaded-seeded, sync=synced-loaded)
    print(env, config, initialization_s, index["types"], flush=True)
    measure_fn(Application(lib, engine), actor, queries, audit)
    lib.db.close()
    groups = {c: summarize([q for q in queries if q["category"] == c])
              for c in dict.fromkeys(q["category"] for q in queries)}
    return dict(environment=env, config=config, dataset=data, index=index,
                initialization_s=initialization_s, overall=summarize(queries),
                by_category=groups, queries=queries)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=new_output, default=str(HERE / "results/rerun.json"))
    args = parser.parse_args()
    for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[key] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    # Embedded SeekDB owns native resources until process exit.
    directory = tempfile.mkdtemp(prefix="library-s1-")
    print("Isolated database:", directory, flush=True)
    report = run(directory)
    write_report(args.output, report)
    print(report["overall"])


if __name__ == "__main__":
    main()
