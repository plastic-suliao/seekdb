"""S2.3b live controls and paired admission replay on real, version-checked hits."""
import argparse
from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from evaluation.evaluate import HERE, check_index, measure, run, sha
from evaluation.metrics import score
from evaluation.s22 import RESULTS, audit, summary
from retrieval import Relevance, literal_key, select, selection_mode


POLICIES = {'original': None, '0.40': .40, '0.42': .42, '0.44': .44, '0.45': .45,
            'disabled': float('inf')}
FROZEN = 'f7bffc78a6f357bf0be87305c27e638fe9125586309d93a478e45b4f5d1c7ade'


class Previous(Relevance):
    """Restore S2.3a concatenating keys for these frozen inputs."""
    literal_key = staticmethod(literal_key)


def trial_class(minimum):
    """Only the evidence test changes. The real features still drive ranking."""
    class Trial(Relevance):
        def rejection(self, features):
            if features.field_score > 0 and features.cosine < minimum:
                return super().rejection(replace(features, field_score=0))
            return super().rejection(features)
    return Trial


def ids(row):
    return [i['isbn'] for i in row['items']]


def observe(row, local):
    audit(row, local)
    for key in ('legacy', 'added', 'removed'):
        del row[key]
    scorer = local.get('relevance')
    row['specific_author_query'] = bool(scorer and scorer.specific_author_query)
    for c in local.get('candidates', []):
        f = c.features
        direct = (f.title_boost or f.author or f.title_contains or f.title_terms
                  or f.content_contains or f.title_exact or f.author_exact)
        details = row['scores'][c.book['isbn']]
        details['tier'] = ('verified' if row['mode'] == 'verified' else 'direct' if direct
                           else 'field' if f.field_score > 0 else 'semantic')
        details['without_field'] = scorer.rejection(replace(f, field_score=0))


def replay(rows, catalog, cls):
    """Recompute all candidates once, then change the exemption and reselect."""
    results = {name: [] for name in POLICIES}
    for row in rows:
        scores = row['scores']
        if len(scores) != row['counts']['accepted']:
            raise ValueError('need complete filtered corpus for BM25 replay')
        books = {k: dict(catalog[k], isbn=k) for k in scores}
        scorer = cls(row['q'], list(books.values()), row['intent'])
        candidates = []
        for key, detail in scores.items():
            c = scorer.assess(books[key], detail['distance'])
            if (c.score != detail['total'] or c.rejection != detail['evidence_rejection']
                    or c.features.cosine != detail['cosine']):
                raise ValueError(('replay mismatch', row['query_id'], key))
            alternate = scorer.rejection(replace(c.features, field_score=0))
            candidates.append((c, alternate))
        for name, minimum in POLICIES.items():
            pool = [replace(c, rejection=reason) if minimum is not None
                    and c.features.cosine < minimum else c for c, reason in candidates]
            selected, floor = select(pool, selection_mode(row['intent']))
            ranking = [c.book['isbn'] for c in selected[:20]]
            if name == 'original' and ranking != ids(row):
                raise ValueError('ranking differs ' + row['query_id'])
            if name == 'disabled' and 'without_field_bypass' in row and ranking != row['without_field_bypass']:
                raise ValueError('disabled replay differs ' + row['query_id'])
            old = ids(row)
            gold = row['gold']
            lost = [k for k in old if k in gold and k not in ranking]
            reasons = {c.book['isbn']: c.rejection or 'selection' for c in pool if c.book['isbn'] in lost}
            results[name].append(dict(query_id=row['query_id'], ids=ranking, base_floor=floor,
                                      metrics=score(ranking, gold), lost_gold=reasons,
                                      added=[k for k in ranking if k not in old],
                                      removed_non_gold=[k for k in old if k not in ranking and k not in gold]))
    return results


def stats(rows, trials, catalog):
    paired = [dict(r, legacy=t) for r, t in zip(rows, trials, strict=True)]
    totals = summary(paired, catalog, legacy=True)
    lost = [dict(query_id=t['query_id'], isbn=k, title=catalog[k]['title'],
                 cosine=r['scores'][k]['cosine'], reason=reason)
            for r, t in zip(rows, trials) for k, reason in t['lost_gold'].items()]
    baseline_noise = sum(len(set(ids(r)) - set(r['gold'])) for r in rows)
    noise = totals['returned'] - totals['gold_items']
    totals.update(lost_gold=lost, non_gold=noise, net_non_gold_removed=baseline_noise-noise)
    return totals


def evaluate_grid(rows, catalog, cls):
    grid = {}
    for name, trials in replay(rows, catalog, cls).items():
        part = grid[name] = dict(queries=trials)
        for label, prefixes in [('previous', 'QV'), ('development', 'Q'),
                                ('validation_s22', 'V'), ('admission', 'T')]:
            subset = [(r, t) for r, t in zip(rows, trials) if r['query_id'][0] in prefixes]
            if subset:
                source, outcomes = zip(*subset)
                part[label] = stats(source, outcomes, catalog)
    return grid


def choose(grid):
    safe = {}
    for name in ('0.40', '0.42', '0.44', '0.45'):
        for group in ('previous', 'admission'):
            old, new = grid['original'][group], grid[name][group]
            if (new['lost_gold'] or new['false_return_rate'] > old['false_return_rate']
                    or any(new['metrics'][m] < old['metrics'][m] for m in ('recall@10','hit@1','mrr@10'))):
                break
        else:
            reduction = grid[name]['admission']['net_non_gold_removed']
            if reduction > 0:
                safe[name] = reduction
    if not safe:
        return 'original'
    return min(k for k, v in safe.items() if v >= .8 * max(safe.values()))


def similar_check(app, actor):
    result = {}
    for book in app.lib.catalog(actor):
        for k in (5, 20):
            if k == 5:
                response = app.dispatch('GET', '/api/similar/' + book['id'], {}, {}, actor)
            else:
                response = app.semantic.search(actor, '相似图书', similar_id=book['id'], top_k=k)
            result[book['isbn']+'/'+str(k)] = [
                [b['isbn'], b['distance'], b['relevance_score'], b['match_reasons']]
                for b in response['items']]
    return result


def check_pair(left, right):
    n = 0
    for a, b in zip(left, right, strict=True):
        if (a['query_id'] != b['query_id'] or a['q'] != b['q'] or a['gold'] != b['gold']
                or a['filters'] != b['filters'] or a['scores'].keys() != b['scores'].keys()):
            raise ValueError('unequal inputs or candidates')
        for key, s in a['scores'].items():
            if any(s[k] != b['scores'][key][k] for k in ('distance', 'base', 'bm25', 'field_score')):
                raise ValueError('base score changed')
            n += 1
    return n


def experiment(controls=None):
    raw = (HERE / 'validation_s23b.json').read_bytes()
    history = (RESULTS / 's23a.json').read_bytes()
    previous = json.loads(history)
    frozen = json.loads(raw)
    old_validation = (HERE / 'validation_s22.json').read_bytes()
    if sha(raw) != FROZEN or sha(old_validation) != previous['validation_dataset']['sha256']:
        raise ValueError('frozen queries changed')
    extra = json.loads(old_validation)['queries'] + frozen.pop('queries')
    for row in extra:
        score([], row['gold'])
    historical = [r for group in previous['arms']['D'].values() for r in group['queries']]
    # Independent check on S2.3a distances, before measuring any new requests.
    archived = evaluate_grid(historical, previous['index']['catalog'], Previous)
    live = {}
    checks = {}
    def collect(app, actor, queries, _audit):
        if len({r['query_id'] for r in queries}) != len(queries):
            raise ValueError('duplicate query id')
        for name, cls in [('before', Previous), ('0.40', trial_class(.40)),
                          ('0.45', trial_class(.45)), ('boundary', Relevance)]:
            print('Measuring', name, flush=True)
            rows = queries if name == 'boundary' else deepcopy(queries)
            with patch('semantic.Relevance', cls):
                measure(app, actor, rows, observe)
            live[name] = rows
        similar = similar_check(app, actor)
        checks.update(similar_requests=len(similar), similar_items=sum(map(len, similar.values())),
                      similar_sha256=sha(json.dumps(similar, sort_keys=True).encode()))
        if controls:
            if similar != json.loads((controls/'similar.json').read_bytes()):
                raise ValueError('similar results differ')
            old = json.loads((controls/'original.json').read_bytes())['queries']
            check_pair(old, live['before'])
            for a, b in zip(old, live['before']):
                if ids(a) != ids(b) or any(v['total'] != b['scores'][k]['total'] for k, v in a['scores'].items()):
                    raise ValueError('original source control differs')
            checks.update(original_source_matches=len(old), similar_matches=len(similar))
        if check_index(app.lib, app.semantic, actor, queries)['catalog_sha256'] != previous['index']['catalog_sha256']:
            raise ValueError('index changed')

    directory = tempfile.mkdtemp(prefix='library-s23b-')
    print('Isolated database', directory, flush=True)
    report = run(directory, extra_queries=extra, measure_fn=collect)
    for k in ('queries', 'overall', 'by_category'):
        del report[k]
    if (report['dataset'] != previous['dataset'] or report['config']['role'] != 'reader'
            or report['index']['catalog_sha256'] != previous['index']['catalog_sha256']
            or report['environment']['model_hashes'] != previous['environment']['model_hashes']):
        raise ValueError('historical inputs differ')
    catalog = report['index']['catalog']
    checks['historical_candidates'] = check_pair(historical, live['before'][:len(historical)])
    checks['paired_candidates'] = check_pair(live['before'], live['boundary'])
    grids = {}
    for name, cls in [('before', Previous), ('boundary', Relevance)]:
        grid = grids[name] = evaluate_grid(live[name], catalog, cls)
        if name == 'before':
            for policy, data in archived.items():
                if grid[policy]['queries'][:len(historical)] != data['queries']:
                    raise ValueError('historical replay changed')
    for name in ('0.40', '0.45'):
        check_pair(live['boundary'], live[name])
        for r, trial, ref in zip(live[name], grids['boundary'][name]['queries'], live['boundary']):
            if (ids(r) != trial['ids'] or r['base_floor'] != trial['base_floor']
                    or any(v['total'] != ref['scores'][k]['total'] for k, v in r['scores'].items())):
                raise ValueError('live policy differs from replay')
            del r['scores']  # same per-candidate scores as boundary
    for name, rows in live.items():
        live[name] = dict(queries=rows, previous=summary(rows[:len(historical)], catalog),
                          admission=summary(rows[len(historical):], catalog))
    report.update(live=live, replay=grids, checks=checks, selected=choose(grids['boundary']),
                  validation_s23b=dict(frozen, sha256=sha(raw)), s23a_sha256=sha(history),
                  validation_s22_sha256=sha(old_validation))
    report['source_sha256'] = {p: sha((HERE.parent/p).read_bytes()) for p in (
        'retrieval.py', 'query_logic.py', 'literal_match.py', 'semantic.py',
        'evaluation/evaluate.py', 'evaluation/s23b.py', 'evaluation/s22.py')}
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=RESULTS/'s23b-rerun.json')
    parser.add_argument('--controls', type=Path, help='optional pre-change source run and similar snapshot')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('choose a new output path')
    for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS',
                'VECLIB_MAXIMUM_THREADS','NUMEXPR_NUM_THREADS'):
        os.environ[key] = '1'
    os.environ['TOKENIZERS_PARALLELISM'] = 'false'
    report = experiment(args.controls)
    with args.output.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(report, stream, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        stream.write('\n')
    print(report['checks'], report['selected'])
