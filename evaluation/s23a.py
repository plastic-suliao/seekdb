"""S2.3a live factorial comparison and S2.3b diagnostic replay (single process)."""
import argparse
import json
import math
import os
import tempfile
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from evaluation.evaluate import HERE, check_index, measure, run, sha
from evaluation.lexical_controls import ARMS
from evaluation.s22 import RESULTS, audit, summary
from retrieval import select


def idf(corpus, term):
    return math.log(1 + (corpus.n - corpus.df[term] + .5) / (corpus.df[term] + .5))


def token_details(row, local, catalog):
    """Catalog-wide coverage is independent of the candidate-local BM25 corpus."""
    audit(row, local)
    for key in ('legacy', 'added', 'removed'):
        del row[key]  # s22.audit also computes a pre-S2.2 floor, unused here.
    scorer = local.get('relevance')
    if scorer is None:
        row['tokens'] = None
        row['without_field_bypass'] = []
        return
    core = sorted(scorer.core_terms)
    original = sorted(set(scorer.tokenize(scorer.intent['core_text'])))
    weights = {t: idf(catalog, t) for t in core}
    row['tokens'] = dict(bm25=list(scorer.terms.elements()), core=core, before_expansion=original,
                         catalog_df={t: catalog.df[t] for t in core}, catalog_idf=weights,
                         absent=[t for t in core if not catalog.df[t]], corpus_size=scorer.n)
    alternative = []
    for c in local['candidates']:
        key = c.book['id']
        detail = row['scores'][c.book['isbn']]
        document = scorer.documents[key]
        fields = {f: sorted(scorer.core_terms & counts.keys())
                  for f, counts in scorer.fields[key].items()}
        matched = sorted(scorer.core_terms & document.keys())
        # Expose each term's additive contribution before BM25 normalization.
        denom = 1.2 * (.25 + .75 * sum(document.values()) / scorer.avg)
        terms = {t: idf(scorer, t) * document[t] * 2.2 / (document[t] + denom)
                 for t in scorer.terms if document[t]}
        if not math.isclose(sum(terms.values()), c.features.bm25):
            raise ValueError('inconsistent BM25 decomposition')
        # Remove only the evidence exemption, leaving base, bonus, protection and
        # all real candidates unchanged. Never dispatch this policy to the API.
        reason = scorer.rejection(replace(c.features, field_score=0))
        alternative.append(replace(c, rejection=reason))
        detail.update(field_hits=fields, bm25_by_term=terms,
                      coverage=len(matched)/len(core) if core else None,
                      idf_coverage=sum(weights[t] for t in matched)/sum(weights.values()) if core else None,
                      field_bypass=reason if not c.rejection and reason else None)
    selected, _ = select(alternative, row['mode'])
    row['without_field_bypass'] = [c.book['isbn'] for c in selected[:local['top_k']]]


def compare(arms, historical):
    """Reject incomparable results. A must reproduce every archived candidate."""
    old = historical['queries'] + historical['validation']['queries']
    checked = 0
    for ref, a, b, c, d in zip(old, *arms.values(), strict=True):
        for row in (a, b, c, d):
            if any(row[k] != ref[k] for k in ('query_id', 'gold', 'q', 'filters', 'mode')):
                raise ValueError('query mismatch')
            if row['scores'].keys() != ref['scores'].keys():
                raise ValueError('candidate mismatch ' + ref['query_id'])
        if [i['isbn'] for i in a['items']] != [i['isbn'] for i in ref['items']]:
            raise ValueError('control ranking mismatch ' + ref['query_id'])
        for isbn, prior in ref['scores'].items():
            checked += 1
            if any(a['scores'][isbn][k] != v for k, v in prior.items()):
                raise ValueError(('S2.2 control mismatch', ref['query_id'], isbn))
            for row in (b, c, d):
                if row['scores'][isbn]['distance'] != prior['distance']:
                    raise ValueError('distance mismatch')
            for before, after in ((a, c), (b, d)):
                x, y = before['scores'][isbn], after['scores'][isbn]
                if (x['base'] != y['base'] or x['evidence_rejection'] != y['evidence_rejection']
                        or y['bonus'] != (0 if x['bonus'] == .15 else x['bonus'])):
                    raise ValueError('bonus isolation failed')
    return checked


def summarize_part(rows, catalog):
    alt = [dict(r, legacy={'ids': r['without_field_bypass']}) for r in rows]
    bypass = [(r, k) for r in rows for k, s in r['scores'].items() if s['field_bypass']]
    chosen = [(r, k) for r, k in bypass if r['scores'][k]['decision'] == 'returned']
    return dict(overall=summary(rows, catalog), queries=rows,
                by_category={name: summary([r for r in rows if r['category'] == name], catalog)
                             for name in dict.fromkeys(r['category'] for r in rows)},
                diagnostic=dict(without_field_bypass=summary(alt, catalog, True),
                                bypass_candidates=len(bypass), bypass_returned=len(chosen),
                                bypass_returned_gold=sum(k in r['gold'] for r, k in chosen)))


def experiment():
    history = (RESULTS / 's22.json').read_bytes()
    old = json.loads(history)
    raw = (HERE / 'validation_s22.json').read_bytes()
    if sha(raw) != old['validation']['dataset']['sha256']:
        raise ValueError('validation changed')
    extra = json.loads(raw)['queries']
    arms = {}

    def four_runs(app, actor, queries, _audit):
        for name, cls in ARMS.items():
            print('Running', name, flush=True)
            rows = deepcopy(queries) if name != 'D' else queries
            catalog = cls('', app.lib.catalog(actor), dict(positive='', core='', core_text='',
                                                           topic_expansions=[]))
            # Single-threaded, scoped switch of the scorer only. D is unmodified production.
            with patch('semantic.Relevance', cls):
                measure(app, actor, rows, lambda r, loc: token_details(r, loc, catalog))
            arms[name] = rows
        if check_index(app.lib, app.semantic, actor, queries)['catalog_sha256'] != old['index']['catalog_sha256']:
            raise ValueError('catalog changed during experiment')

    directory = tempfile.mkdtemp(prefix='library-s23-')
    print('Isolated database', directory, flush=True)
    report = run(directory, extra_queries=extra, measure_fn=four_runs)
    if (report['config'] != old['config'] or report['dataset'] != old['dataset']
            or report['index']['catalog_sha256'] != old['index']['catalog_sha256']
            or report['environment']['model_hashes'] != old['environment']['model_hashes']):
        raise ValueError('inputs differ from S2.2')
    for k in ('queries', 'overall', 'by_category'):
        del report[k]
    report['checks'] = dict(control_matches_s22=True, identical_candidates_and_distances=True,
                            bonus_isolated=True, checked_per_arm=compare(arms, old))
    report['config'].update(order=list(arms), tokenizer_changed=['B', 'D'], weak_bonus_removed=['C', 'D'],
                            recall_limit='min(count,max(80,8*k))', bm25=dict(k1=1.2, b=.75, scale=12),
                            field_weights=[.32,.30,.10,.16,.12], base_weights=[.50,.18,.32],
                            cosine_thresholds=[.35,.48], base_margin=.20,
                            coverage_corpus='reader catalog before query filters',
                            diagnostic='remove only field_score > 0 in rejection, then reselect')
    report['s22_sha256'] = sha(history)
    report['validation_dataset'] = old['validation']['dataset']
    report['source_sha256'] = {p: sha((HERE.parent / p).read_bytes()) for p in (
        'semantic.py', 'query_logic.py', 'retrieval.py', 'evaluation/s23a.py',
        'evaluation/lexical_controls.py', 'evaluation/s22.py', 'evaluation/evaluate.py')}
    catalog = report['index']['catalog']
    report['arms'] = {}
    for name, rows in arms.items():
        arm = report['arms'][name] = {}
        for label, subset in [('development', rows[:-len(extra)]), ('validation', rows[-len(extra):])]:
            part = arm[label] = summarize_part(subset, catalog)
            print(name, label, part['overall']['gold_items'], part['overall']['returned'],
                  part['overall']['metrics']['recall@10'], part['overall']['false_return_rate'])
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=RESULTS / 's23a-rerun.json')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('choose a new output path to preserve existing snapshots')
    for key in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS',
                'VECLIB_MAXIMUM_THREADS', 'NUMEXPR_NUM_THREADS'):
        os.environ[key] = '1'
    os.environ['TOKENIZERS_PARALLELISM'] = 'false'
    results = experiment()
    with args.output.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(results, stream, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        stream.write('\n')
