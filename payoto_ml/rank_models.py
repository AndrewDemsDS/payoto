"""Rank candidate models on Jinius snapshots with the v2 features.

Same chronological split as model_common.train. Hyperparameters are fixed, not
tuned on the test period. Needs requirements-research.txt.

    python payoto_ml/rank_models.py payoto_ml/data/external/la/snapshots.json
"""
import sys, json, warnings, numpy as np, pandas as pd
warnings.filterwarnings('ignore')
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from features_v2 import v2, split, load, target
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier, ExtraTreesClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import average_precision_score, roc_auc_score, brier_score_loss
from lightgbm import LGBMClassifier
from xgboost import XGBClassifier
from catboost import CatBoostClassifier
from multiprocessing import Pool


def feats(rows):
    with Pool(16) as pool:
        return pd.DataFrame(pool.map(v2, rows, chunksize=200))

imp = lambda: SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True)
MODELS = {
    'catboost': lambda: CatBoostClassifier(iterations=800, depth=6, learning_rate=.05, verbose=0, random_seed=0, thread_count=16),
    'lightgbm': lambda: LGBMClassifier(n_estimators=600, learning_rate=.03, num_leaves=31, min_child_samples=20, subsample=.8, subsample_freq=1, colsample_bytree=.8, verbose=-1, random_state=0, n_jobs=16),
    'xgboost': lambda: XGBClassifier(n_estimators=600, learning_rate=.03, max_depth=6, subsample=.8, colsample_bytree=.8, eval_metric='logloss', random_state=0, n_jobs=16, tree_method='hist'),
    'hist_gb': lambda: HistGradientBoostingClassifier(max_iter=400, learning_rate=.04, max_leaf_nodes=31, min_samples_leaf=20, l2_regularization=1.0, random_state=0),
    'random_forest': lambda: make_pipeline(imp(), RandomForestClassifier(500, min_samples_leaf=5, max_features=.3, n_jobs=-1, random_state=0)),
    'extra_trees': lambda: make_pipeline(imp(), ExtraTreesClassifier(500, min_samples_leaf=5, max_features=.5, n_jobs=-1, random_state=0)),
    'mlp': lambda: make_pipeline(imp(), StandardScaler(), MLPClassifier((64, 32), alpha=1e-3, max_iter=400, early_stopping=True, random_state=0)),
    'logistic': lambda: make_pipeline(imp(), StandardScaler(), LogisticRegression(C=.5, max_iter=3000)),
}


def run(path):
    rows = load(path); tr, te = split(rows)
    Xtr = feats(tr); Xte = feats(te).reindex(columns=Xtr.columns)
    ytr = np.array([target(r) for r in tr]); yte = np.array([target(r) for r in te])
    unseen = np.array([r['buyer_id'] not in {x['buyer_id'] for x in tr} for r in te])
    res, preds = {}, {}
    s = (1 - Xte['j_on_time_ratio']); s = s.fillna(s.median())
    res['baseline (buyer late rate)'] = (average_precision_score(yte, s), roc_auc_score(yte, s), np.nan, np.nan)
    for name, mk in MODELS.items():
        m = mk(); m.fit(Xtr, ytr); p = m.predict_proba(Xte)[:, 1]; preds[name] = p
        u = average_precision_score(yte[unseen], p[unseen]) if unseen.sum() > 20 and len(set(yte[unseen])) == 2 else np.nan
        res[name] = (average_precision_score(yte, p), roc_auc_score(yte, p), brier_score_loss(yte, p), u)
    top = sorted(MODELS, key=lambda n: -res[n][0])[:3]
    p = np.mean([pd.Series(preds[n]).rank(pct=True) for n in top], axis=0)
    res['ensemble(top3 rank avg)'] = (average_precision_score(yte, p), roc_auc_score(yte, p), np.nan, np.nan)
    print(f'\n## {path.split("/")[-2]}  train {len(tr)}  test {len(te)}  late {yte.mean():.3f}  unseen-buyer test rows {unseen.sum()}')
    print(f'{"model":28s} {"AP":>6s} {"AUC":>6s} {"Brier":>6s} {"AP unseen":>9s}')
    for n, (a, b, c, u) in sorted(res.items(), key=lambda kv: -kv[1][0]):
        print(f'{n:28s} {a:6.3f} {b:6.3f} {c:6.3f} {u:9.3f}')


if __name__ == '__main__':
    for p in sys.argv[1:]:
        run(p)
        sys.stdout.flush()
