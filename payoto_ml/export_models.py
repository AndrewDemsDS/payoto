"""Refit the validation-selected model per dataset and save it with a model card.

Reads tune_v2.report.json, refits the selected family and parameters on the
training period, checks the test AP matches the report, and writes
models/public/<dataset>.joblib plus <dataset>.json. Joblib uses pickle: load only
files you trained yourself whose SHA-256 matches models/public/MANIFEST.json.

    python payoto_ml/export_models.py
"""
import hashlib
import json
import sys
from pathlib import Path

import joblib
import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from tune_v2 import MAKERS, SEED, feats, periods  # noqa: E402
from model_common import load, target  # noqa: E402

FIXED = {'lightgbm': {'verbose': -1, 'random_state': SEED, 'n_jobs': 16},
         'xgboost': {'tree_method': 'hist', 'eval_metric': 'logloss', 'random_state': SEED, 'n_jobs': 16},
         'catboost': {'verbose': 0, 'random_seed': SEED, 'thread_count': 16, 'allow_writing_files': False},
         'hist_gb': {'random_state': SEED}}
SOURCE = {'highradius2020_dense': 'highradius2020', 'highradius_dense': 'highradius',
          'highradius2020_all': 'highradius2020', 'montgomery': 'montgomery', 'zaragoza': 'zaragoza'}


def main():
    out_dir = HERE / 'models' / 'public'
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for entry in json.loads((HERE / 'tune_v2.report.json').read_text()):
        name = entry['dataset']
        fam = entry['selected_by_validation']['model']
        params = {**entry['families'][fam]['params'], **FIXED[fam]}
        rows = load(HERE / 'data' / 'external' / name / 'snapshots.json')
        _, _, tr, te, cut, _ = periods(rows)
        Xtr, Xte = feats(tr), feats(te)
        cols = list(Xtr.columns)
        Xte = Xte.reindex(columns=cols)
        ytr = np.array([target(r) for r in tr]); yte = np.array([target(r) for r in te])
        model = MAKERS[fam](**params).fit(Xtr, ytr)
        p = model.predict_proba(Xte)[:, 1]
        ap, auc = average_precision_score(yte, p), roc_auc_score(yte, p)
        if abs(ap - entry['families'][fam]['test_ap']) > 0.002:
            raise SystemExit(f'{name}: refit AP {ap:.4f} does not match report {entry["families"][fam]["test_ap"]}')
        src = json.loads((HERE / 'data' / 'external' / SOURCE[name] / 'fetch.json').read_text())
        card = {
            'dataset': name, 'model': fam, 'params': entry['families'][fam]['params'],
            'feature_set': 'features_v2.v2', 'columns': cols,
            'trained_on': f'as_of before {cut} with outcomes observed before it ({len(tr)} rows)',
            'test': {'rows': len(te), 'late_rate': round(float(yte.mean()), 3), 'average_precision': round(ap, 4), 'roc_auc': round(auc, 4)},
            'source_sha256': src['sha256'], 'source_retrieved_utc': src['retrieved_utc'],
            'synthetic': False, 'calibrated': False, 'requires_human_approval': True,
            'usage': 'Research only. Scores rank invoices; they are not calibrated probabilities.',
        }
        if name.startswith('highradius'):
            card['license_warning'] = 'Trained on HighRadius intern data with unknown reuse permission. Keep inside the team; do not publish.'
        path = out_dir / f'{name}.joblib'
        joblib.dump({'source': 'jinius_v2', 'algorithm': fam, 'columns': cols, 'model': model, 'synthetic': False, 'card': card}, path, compress=3)
        (out_dir / f'{name}.json').write_text(json.dumps(card, indent=2))
        manifest[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        print(f'{name}: {fam} AP {ap:.4f} AUC {auc:.4f} {path.stat().st_size // 1024} KiB', flush=True)
    (out_dir / 'MANIFEST.json').write_text(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
