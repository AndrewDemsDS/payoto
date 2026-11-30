"""Score Jinius snapshots with an exported v2 model.

Checks the model file's SHA-256 against models/public/MANIFEST.json before
loading it (joblib uses pickle). The target invoice must be the last payables
entry, as public_to_snapshots.py writes it.

    python payoto_ml/score_v2.py --model payoto_ml/models/public/material_30d.joblib --input snapshots.json
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import joblib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from features_v2 import v2  # noqa: E402
from model_common import features_table, load  # noqa: E402

if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Score snapshots with an exported v2 model')
    p.add_argument('--model', required=True)
    p.add_argument('--input', required=True)
    a = p.parse_args()
    path = Path(a.model)
    manifest = json.loads((path.parent / 'MANIFEST.json').read_text())
    if manifest.get(path.name) != hashlib.sha256(path.read_bytes()).hexdigest():
        raise SystemExit('Model file does not match MANIFEST.json; refusing to load it')
    art = joblib.load(path)
    rows = load(a.input)
    X = features_table(rows, v2).reindex(columns=art['columns'])
    for r, s in zip(rows, art['model'].predict_proba(X)[:, 1]):
        print(json.dumps({'sample_id': r['sample_id'], 'buyer_id': r['buyer_id'], 'risk_score': float(s),
                          'model': path.stem, 'calibrated': False, 'requires_human_approval': True}))
