# Models: none published

`MANIFEST.json` is empty on purpose. This repository ships no trained model files (`*.joblib`) and no model cards.

Why: the public datasets the models were trained on do not all allow redistribution of derived models. The
HighRadius extracts have no release or licence from HighRadius, the Montgomery County licence field is empty,
and the Zaragoza licence text was not read. Licence status per dataset is in
[../../EXTERNAL_SOURCES.md](../../EXTERNAL_SOURCES.md). The measured results are kept in
[../../MATERIAL_MODEL_RESULTS.md](../../MATERIAL_MODEL_RESULTS.md) and
[../../PUBLIC_MODEL_RESULTS.md](../../PUBLIC_MODEL_RESULTS.md).

What happens without a model: the backend treats the AI late-payment check as off. The bank's rules and the
price still apply, quotes are ELIGIBLE as before, and `decision_data.lateness_model` reads
`{"mode": "off", "reason": "MODEL_NOT_INCLUDED"}`. If a model file is present and its hash differs from the one in
`MANIFEST.json`, the backend refuses it and the quote waits for review.

## Train it yourself

Run from the repository root with Python 3.10+. The open datasets are fetched from their publishers; the data
goes to `payoto_ml/data/` (gitignored) and must not be committed. Check each dataset's licence before reuse.

```bash
python -m pip install -r payoto_ml/requirements-research.txt
python payoto_ml/fetch_public_invoices.py highradius2020 montgomery zaragoza
python payoto_ml/public_to_snapshots.py montgomery zaragoza
python payoto_ml/public_to_snapshots.py highradius2020 --per-month 40
cp -r payoto_ml/data/external/highradius2020 payoto_ml/data/external/highradius2020_dense
python payoto_ml/train_material.py --days 30 --export
```

`train_material.py --export` writes `payoto_ml/models/public/material_30d.joblib` and its card, and adds the
file's SHA-256 to `MANIFEST.json`. The backend loads that file by default; set `PAYOTO_ML_V2_MODEL` to use
another path (its folder needs its own `MANIFEST.json`). The HighRadius data has no reuse permission: leave
`highradius2020` out of `DATASETS` in `train_material.py` if you will share the model. Use only a file you
trained yourself: joblib files are pickles.

Other scripts: `rank_models.py <snapshots.json>` ranks model families, `tune_v2.py <snapshots.json>` tunes them,
`score_v2.py --model <file> --input <snapshots.json>` scores snapshots. The dense-sampling step and the choice
of datasets were not re-run end to end for this public copy.
