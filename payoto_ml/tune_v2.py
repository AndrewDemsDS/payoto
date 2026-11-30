"""Tune v2-feature models on a validation period that ends before the test period.

Outer split: model_common.train's chronological holdout (last quarter of
assessment dates). Inner split: the last quarter of the training dates, with
labels not yet observable at the validation start purged. Each family's random
search is scored on validation AP only; the winner is refit on the full training
period and scored once on the test period.

    python payoto_ml/tune_v2.py payoto_ml/data/external/highradius2020_dense/snapshots.json
"""
import json
import sys
import warnings
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from lightgbm import LGBMClassifier
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from xgboost import XGBClassifier

sys.path.insert(0, str(Path(__file__).resolve().parent))
from features_v2 import v2  # noqa: E402
from model_common import day, load, target  # noqa: E402

warnings.filterwarnings('ignore')
SEED = 42
BUDGET = {'lightgbm': 40, 'xgboost': 25, 'catboost': 12, 'hist_gb': 20}


def sample(family, rng):
    c = lambda xs: xs[rng.integers(len(xs))]
    if family == 'lightgbm':
        return dict(n_estimators=c([300, 600, 1000, 1500]), learning_rate=c([.01, .02, .03, .05]),
                    num_leaves=c([15, 31, 63, 127]), min_child_samples=c([10, 20, 50, 100]),
                    subsample=c([.6, .8, 1.]), subsample_freq=1, colsample_bytree=c([.5, .7, .9]),
                    reg_lambda=c([0, 1, 5, 20]), verbose=-1, random_state=SEED, n_jobs=16)
    if family == 'xgboost':
        return dict(n_estimators=c([300, 600, 1000]), learning_rate=c([.01, .02, .03, .05]),
                    max_depth=c([4, 6, 8]), min_child_weight=c([1, 5, 20]), subsample=c([.6, .8, 1.]),
                    colsample_bytree=c([.5, .7, .9]), reg_lambda=c([1, 5, 20]), tree_method='hist',
                    eval_metric='logloss', random_state=SEED, n_jobs=16)
    if family == 'catboost':
        return dict(iterations=c([600, 1000, 1500]), depth=c([4, 6, 8]), learning_rate=c([.02, .03, .05]),
                    l2_leaf_reg=c([1, 3, 10]), verbose=0, random_seed=SEED, thread_count=16,
                    allow_writing_files=False)
    return dict(max_iter=c([300, 600, 1000]), learning_rate=c([.02, .04, .08]), max_leaf_nodes=c([15, 31, 63]),
                min_samples_leaf=c([10, 20, 50]), l2_regularization=c([0, 1, 5]), random_state=SEED)


MAKERS = {'lightgbm': LGBMClassifier, 'xgboost': XGBClassifier, 'catboost': CatBoostClassifier,
          'hist_gb': HistGradientBoostingClassifier}


def feats(rows):
    with Pool(16) as pool:
        return pd.DataFrame(pool.map(v2, rows, chunksize=200))


def periods(rows):
    def cut(rs):
        dates = sorted(set(day(r['as_of']) for r in rs))
        return dates[min(len(dates) - 1, int(.75 * len(dates)))]
    lab = [r for r in rows if target(r) is not None]
    c = cut(lab)
    tr = [r for r in lab if day(r['as_of']) < c and day(r['outcome']['observed_until']) < c]
    te = [r for r in lab if day(r['as_of']) >= c]
    ic = cut(tr)
    itr = [r for r in tr if day(r['as_of']) < ic and day(r['outcome']['observed_until']) < ic]
    va = [r for r in tr if day(r['as_of']) >= ic]
    return itr, va, tr, te, c, ic


def run(path):
    rows = load(path)
    itr, va, tr, te, c, ic = periods(rows)
    X = {k: feats(v) for k, v in (('itr', itr), ('va', va), ('tr', tr), ('te', te))}
    cols = X['tr'].columns
    X = {k: v.reindex(columns=cols) for k, v in X.items()}
    y = {k: np.array([target(r) for r in v]) for k, v in (('itr', itr), ('va', va), ('tr', tr), ('te', te))}
    rng = np.random.default_rng(SEED)
    out = {'dataset': Path(path).parent.name, 'test_start': str(c), 'validation_start': str(ic),
           'rows': {k: len(v) for k, v in y.items()}, 'test_late_rate': round(float(y['te'].mean()), 3), 'families': {}}
    test_preds, val_preds = {}, {}
    for fam, n in BUDGET.items():
        best = None
        for _ in range(n):
            params = sample(fam, rng)
            m = MAKERS[fam](**params).fit(X['itr'], y['itr'])
            pv = m.predict_proba(X['va'])[:, 1]
            ap = average_precision_score(y['va'], pv)
            if best is None or ap > best[0]:
                best = (ap, params, pv)
        m = MAKERS[fam](**best[1]).fit(X['tr'], y['tr'])
        pt = m.predict_proba(X['te'])[:, 1]
        test_preds[fam], val_preds[fam] = pt, best[2]
        out['families'][fam] = {'val_ap': round(best[0], 4), 'test_ap': round(average_precision_score(y['te'], pt), 4),
                                'test_auc': round(roc_auc_score(y['te'], pt), 4),
                                'test_brier': round(brier_score_loss(y['te'], pt), 4),
                                'params': {k: v for k, v in best[1].items() if k not in ('verbose', 'n_jobs', 'thread_count', 'random_state', 'random_seed', 'allow_writing_files', 'eval_metric', 'tree_method')}}
        print(fam, out['families'][fam]['val_ap'], out['families'][fam]['test_ap'], flush=True)
    rank = lambda p: pd.Series(p).rank(pct=True).to_numpy()
    ens_v = np.mean([rank(p) for p in val_preds.values()], axis=0)
    ens_t = np.mean([rank(p) for p in test_preds.values()], axis=0)
    out['ensemble_all_tuned'] = {'val_ap_inner_models': round(average_precision_score(y['va'], ens_v), 4),
                                 'test_ap': round(average_precision_score(y['te'], ens_t), 4),
                                 'test_auc': round(roc_auc_score(y['te'], ens_t), 4)}
    pick = max(out['families'], key=lambda f: out['families'][f]['val_ap'])
    out['selected_by_validation'] = {'model': pick, **{k: out['families'][pick][k] for k in ('val_ap', 'test_ap', 'test_auc')}}
    print(json.dumps(out), flush=True)
    return out


if __name__ == '__main__':
    results = [run(p) for p in sys.argv[1:]]
    Path(__file__).with_name('tune_v2.report.json').write_text(json.dumps(results, indent=2))
