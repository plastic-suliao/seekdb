"""Real S2.2 evaluation. Run from the repository root with python -m evaluation.s22."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
from unittest.mock import patch

from evaluation.lexical_controls import S22Relevance
import tempfile

from evaluation.evaluate import HERE, new_output, run, sha, write_report
from evaluation.metrics import score, summarize
from retrieval import protected, selection_mode

RESULTS = HERE / 'results'


def audit(row, local):
    """Replay S2.1 selection on the very same valid HNSW hits outside timed calls."""
    candidates = local.get('candidates', [])
    mode = selection_mode(local['intent'])
    eligible = sorted((c for c in candidates if not c.rejection),
                      key=lambda c: (-c.score, c.book['title']))
    old_floor = eligible[0].score - .20 if eligible else None
    old = [c for c in eligible if c.score >= old_floor][:local['top_k']]
    old_ids = [c.book['isbn'] for c in old]
    kept = [c.book['isbn'] for c in local.get('selected', [])]
    actual = [b['isbn'] for b in row['items']]
    if actual != kept[:local['top_k']]:
        raise ValueError('replay changed ' + row['query_id'])
    base_order = sorted(eligible, key=lambda c: (-c.base, c.book['title']))
    base_ranks = {c.book['isbn']: n for n, c in enumerate(base_order, 1)}
    scores = {}
    for c in candidates:
        key = c.book['isbn']
        if key in scores:
            raise ValueError('duplicate candidate ' + key)
        decision = ('returned' if key in actual else 'top_k' if key in kept
                    else c.rejection or 'below_base_floor')
        scores[key] = dict(title=c.book['title'], distance=c.distance, **asdict(c.features),
                           base=c.base, bonus=c.bonus, total=c.score, reasons=c.reasons,
                           evidence_rejection=c.rejection, protected=protected(c, mode),
                           base_rank_before_cutoff=base_ranks.get(key), decision=decision)
    row.update(mode=mode, scores=scores, base_floor=local.get('base_floor'),
               counts=dict(visible=len(local['visible']), accepted=len(local['books']),
                           vector_hits=len(local['results']['ids'][0]) if 'results' in local else 0,
                           valid=len(scores), selected=len(kept), returned=len(actual)),
               legacy=dict(floor=old_floor, ids=old_ids, metrics=score(old_ids, row['gold'])),
               added=[k for k in actual if k not in old_ids], removed=[k for k in old_ids if k not in actual])


def summary(rows, catalog, legacy=False):
    # Exclusions are independently annotated, never inferred from the production parser.
    forbidden = {'Q29': ['人工智能', '机器人', '仿生人'], 'Q30': ['悬疑推理', '悬疑', '推理']}
    hits = returned = 0
    checks = {}
    evaluated = []
    for r in rows:
        ids = r['legacy']['ids'] if legacy else [item['isbn'] for item in r['items']]
        hits += len(set(ids) & set(r['gold']))
        returned += len(ids)
        evaluated.append(dict(gold=r['gold'], returned=len(ids), metrics=score(ids, r['gold']),
                              samples_ms=r['samples_ms']))
        tags = set(r.get('forbidden_tags', forbidden.get(r['query_id'], [])))
        if tags:
            bad = [k for k in ids if tags.intersection(catalog[k]['topics'].split() + [catalog[k]['category_name']])]
            checks[r['query_id']] = dict(returned=len(ids), violations=bad, forbidden=sorted(tags))
    stats = summarize(evaluated)
    if legacy:
        del stats['latency_ms']  # counterfactual selection, no independent request timing
    n = sum(t['returned'] for t in checks.values())
    bad = sum(len(t['violations']) for t in checks.values())
    stats.update(gold_items=hits, returned=returned, gold_fraction=hits/returned if returned else None,
                 exclusions=checks, violation_rate=bad/n if n else None,
                 exclusion_items=n, violations=bad)
    return stats


def verify_control(rows, historical, controls):
    def ranking(row):
        return [(item['isbn'], item['relevance_score']) for item in row['items']]

    observations = {}
    passed = 0
    for row, ref in zip(rows, historical['queries'], strict=True):
        key = row['query_id']
        replay = [(k, row['scores'][k]['total']) for k in row['legacy']['ids']]
        if key != ref['query_id'] or replay != ranking(ref):
            raise RuntimeError('legacy replay differs from S2.1 ' + key)
        observations[key] = {k: [v['distance'], None if v['evidence_rejection'] else v['total']]
                             for k, v in row['scores'].items()}
        passed += sum(v[1] is not None for v in observations[key].values())
    result = dict(s21_rank_and_score_matches=len(rows), candidates=sum(map(len, observations.values())),
                  passed=passed, observation_sha256=sha(json.dumps(observations, sort_keys=True).encode()))
    if controls:
        for name in ('control', 'refactor'):
            control = json.loads((controls / (name + '.json')).read_bytes())
            if ({r['query_id']: r['observations'] for r in control['queries']} != observations
                    or list(map(ranking, control['queries'])) != list(map(ranking, historical['queries']))):
                raise RuntimeError('control mismatch ' + name)
            result[name] = control['overall']
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--controls', type=Path, help='optional archived before/after runs with per-hit observations')
    parser.add_argument('--output', type=new_output, default=str(RESULTS / 's22-rerun.json'))
    args = parser.parse_args()
    for key in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS',
                'VECLIB_MAXIMUM_THREADS', 'NUMEXPR_NUM_THREADS'):
        os.environ[key] = '1'
    os.environ['TOKENIZERS_PARALLELISM'] = 'false'
    raw = (HERE / 'validation_s22.json').read_bytes()
    validation = json.loads(raw)
    extra = validation.pop('queries')
    for r in extra:
        score([], r['gold'])
    history = (RESULTS / 's21.json').read_bytes()
    previous = json.loads(history)
    directory = tempfile.mkdtemp(prefix='library-s22-')
    print('Isolated database', directory, flush=True)
    with patch('semantic.Relevance', S22Relevance):
        report = run(directory, extra_queries=extra, audit=audit)
    if (report['dataset'] != previous['dataset'] or report['config'] != previous['config']
            or report['index']['catalog_sha256'] != previous['index']['catalog_sha256']
            or report['environment']['model_hashes'] != previous['environment']['model_hashes']):
        raise ValueError('inputs differ from S2.1')
    rows = report['queries']
    if not extra or len({r['query_id'] for r in rows}) != len(rows):
        raise ValueError('invalid validation set')
    dev = rows[:-len(extra)]
    report['s21_sha256'] = sha(history)
    report['equivalence'] = verify_control(dev, previous, args.controls)
    report['source_sha256'] = {p: sha((HERE.parent / p).read_bytes()) for p in (
        'semantic.py', 'query_logic.py', 'retrieval.py', 'evaluation/s22.py', 'evaluation/evaluate.py')}
    catalog = report['index']['catalog']
    report['validation'] = dict(dataset=dict(**validation, sha256=sha(raw)))
    for part, subset in ((report, dev), (report['validation'], extra)):
        part.update(queries=subset, overall=summary(subset, catalog), legacy=summary(subset, catalog, True),
                    by_category={name: summary([r for r in subset if r['category'] == name], catalog)
                                 for name in dict.fromkeys(r['category'] for r in subset)})
        print(part['overall'])
    write_report(args.output, report)


if __name__ == '__main__':
    main()
