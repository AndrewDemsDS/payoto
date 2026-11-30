"""Material-lateness model: will this invoice still be unpaid N days after its due date?

Why: the v2 models predict "paid at least one day late". On HighRadius that is mostly a one or two day
slip driven by the due weekday, so the score swings with the calendar and does not rank bad payers
(see MATERIAL_MODEL_RESULTS.md). This script changes three things and nothing else:

1. Label: late = not fully paid N days after the due date (default 30). The real payment date comes
   from the raw download through the converter's own adapters, because snapshots only record
   "paid by the due date".
2. Targets already fully paid at the assessment date are dropped (nobody finances a paid invoice).
3. Calendar features are removed, so the score depends on the buyer's history, the amount and the
   term, not on which weekday the invoice falls due.

Fixed LightGBM parameters, no tuning. Chronological split as in tune_v2.periods, purged with the
longer label horizon. Usage: python train_material.py [--days 30] [--export]
"""
import argparse, hashlib, json, sys, pickle
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from model_common import load, day, features_table  # noqa: E402
from features_v2 import v2  # noqa: E402
import public_to_snapshots as conv  # noqa: E402

# snapshot file -> converter adapter that reads the raw download
DATASETS = {'highradius2020_dense': 'highradius2020', 'montgomery': 'montgomery', 'zaragoza': 'zaragoza'}
CALENDAR = {'x_due_wd', 'x_due_dom', 'x_asof_wd', 'x_wd_n', 'x_wd_late', 'x_wd_delay_med', 'x_wdcp_late',
            'x_dom_late', 'x_due_minus_run', 'x_run_share', 'x_runslack_med', 'x_runslack_p75'}
PARAMS = dict(n_estimators=400, learning_rate=0.03, num_leaves=31, min_child_samples=50, subsample=0.8,
              subsample_freq=1, colsample_bytree=0.7, reg_lambda=5, random_state=42, n_jobs=4, verbose=-1)
CACHE = HERE / 'data' / 'material_cache'


def columns(frame):
    return [c for c in frame.columns if c not in CALENDAR]


def prepared(name):
    """Rows with open targets, their v2 features, the real full-payment date and the source cutoff."""
    cache = CACHE / f'{name}.pkl'
    if cache.exists():
        return pickle.loads(cache.read_bytes())
    invs, info = conv.ADAPTERS[DATASETS[name]](30)
    paid = {(i['payer'], str(i['id'])): conv.full_date(i) for i in invs}
    rows = [r for r in load(HERE / 'data' / 'external' / name / 'snapshots.json')
            if not r['jinius']['payables'][-1].get('fully_paid_date')]  # still open at the assessment date
    key = lambda r: (r['buyer_id'].split(':', 1)[1], str(r['jinius']['payables'][-1]['invoice_id']))
    found = [r for r in rows if key(r) in paid]  # a stored snapshot can predate the committed converter
    if len(rows) - len(found) > 0.01 * len(rows):
        raise SystemExit(f'{name}: {len(rows) - len(found)} targets are not in the raw download')
    meta = [(r['buyer_id'], day(r['as_of']), day(r['jinius']['payables'][-1]['due_date']), paid[key(r)]) for r in found]
    out = {'X': features_table(found, v2), 'meta': meta, 'cutoff': info['cutoff'],
           'dropped_not_in_raw': len(rows) - len(found)}
    CACHE.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(pickle.dumps(out))
    return out


def labelled(prep, days):
    """Label and chronological split. A row counts only when due + days is inside the observed window."""
    X, meta, cutoff = prep['X'], prep['meta'], prep['cutoff']
    horizon = [due + timedelta(days=days) for _, _, due, _ in meta]
    known = np.array([h <= cutoff for h in horizon])
    y = np.array([int(full is None or full > h) for (_, _, _, full), h in zip(meta, horizon)])
    as_of = np.array([m[1] for m in meta])
    dates = sorted(set(as_of[known]))
    cut = dates[min(len(dates) - 1, int(.75 * len(dates)))]
    train = known & (as_of < cut) & np.array([h < cut for h in horizon])  # outcome observed before the test period
    test = known & (as_of >= cut)
    buyers = np.array([m[0] for m in meta])
    return X, y, train, test, buyers, cut


def baseline(X):
    """One-line rule: the buyer's mean days late on past invoices (higher = riskier)."""
    s = X['j_mean_late_days']
    return s.fillna(s.median() if s.notna().any() else 0)


def run(days, export):
    from lightgbm import LGBMClassifier
    from sklearn.metrics import average_precision_score, roc_auc_score
    report, parts = {'label': f'not fully paid {days} days after the due date', 'params': PARAMS, 'datasets': {}}, {}
    for name in DATASETS:
        X, y, tr, te, buyers, cut = labelled(prepared(name), days)
        parts[name] = (X, y, tr, te, buyers, cut)
    cols = columns(next(iter(parts.values()))[0])
    pooled_X = pd.concat([p[0][p[2]].reindex(columns=cols) for p in parts.values()])
    pooled_y = np.concatenate([p[1][p[2]] for p in parts.values()])
    pooled = LGBMClassifier(**PARAMS).fit(pooled_X, pooled_y)
    for name, (X, y, tr, te, buyers, cut) in parts.items():
        Xtr, Xte = X[tr].reindex(columns=cols), X[te].reindex(columns=cols)
        own = LGBMClassifier(**PARAMS).fit(Xtr, y[tr])
        unseen = ~np.isin(buyers[te], buyers[tr])
        entry = {'test_start': str(cut), 'train_rows': int(tr.sum()), 'test_rows': int(te.sum()),
                 'dropped_not_in_raw': prepared(name)['dropped_not_in_raw'],
                 'test_late_rate': round(float(y[te].mean()), 4)}
        for label, model in (('own', own), ('pooled', pooled)):
            p = model.predict_proba(Xte)[:, 1]
            entry[label] = {'ap': round(average_precision_score(y[te], p), 4), 'auc': round(roc_auc_score(y[te], p), 4)}
            if unseen.sum() >= 30 and 0 < y[te][unseen].sum() < unseen.sum():
                entry[label]['auc_unseen_buyers'] = round(roc_auc_score(y[te][unseen], p[unseen]), 4)
                entry[label]['unseen_rows'] = int(unseen.sum())
        b = baseline(Xte)
        entry['baseline_mean_late_days'] = {'ap': round(average_precision_score(y[te], b), 4),
                                            'auc': round(roc_auc_score(y[te], b), 4)}
        report['datasets'][name] = entry
        print(name, json.dumps(entry), flush=True)
    (HERE / f'material_{days}d.report.json').write_text(json.dumps(report, indent=2))
    if export:
        import joblib
        out = HERE / 'models' / 'public'
        card = {'dataset': 'pooled: ' + ', '.join(DATASETS), 'model': 'lightgbm', 'params': PARAMS,
                'label': report['label'], 'feature_set': 'features_v2.v2 without calendar features', 'columns': cols,
                'trained_on': f'{len(pooled_y)} open-target rows before each source test period',
                'test': {k: {'late_rate': v['test_late_rate'], **v['pooled']} for k, v in report['datasets'].items()},
                'synthetic': False, 'calibrated': False, 'requires_human_approval': True,
                'usage': 'Research only. Public US and Spanish payers, not Jinius buyers. Scores rank invoices.',
                'license_warning': 'Part of the training data is HighRadius intern data with unknown reuse permission. '
                                   'Keep inside the team; do not publish.'}
        path = out / f'material_{days}d.joblib'
        joblib.dump({'source': 'jinius_v2', 'algorithm': 'lightgbm', 'columns': cols, 'model': pooled,
                     'synthetic': False, 'card': card}, path, compress=3)
        (out / f'material_{days}d.json').write_text(json.dumps(card, indent=2))
        manifest = json.loads((out / 'MANIFEST.json').read_text())
        manifest[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        (out / 'MANIFEST.json').write_text(json.dumps(manifest, indent=2))
        print('exported', path.name, flush=True)


if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--days', type=int, default=30)
    a.add_argument('--export', action='store_true', help='save the pooled model and its card')
    args = a.parse_args()
    run(args.days, args.export)
