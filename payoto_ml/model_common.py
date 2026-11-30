"""Shared, read-only PAYOTO research utilities. All canonical money is EUR cents."""
import argparse
import json
import math
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import numpy as np
import pandas as pd
import joblib
from sklearn.tree import DecisionTreeClassifier, export_text
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.metrics import roc_auc_score, average_precision_score, brier_score_loss, precision_score, recall_score


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path, data):
    Path(path).write_text(json.dumps(data, indent=2, allow_nan=False), encoding='utf-8')


def day(value):
    return date.fromisoformat(value[:10])


def assessment_day():
    return datetime.now(timezone.utc).date()


def ratio(a, b):
    return a / b if b > 0 else np.nan


def cents(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError('Canonical amounts must be nonnegative integer EUR cents')
    return value


def features_table(rows, extractor):
    if not rows:
        raise ValueError('No snapshots supplied')
    return pd.DataFrame([extractor(r) for r in rows]).replace([np.inf, -np.inf], np.nan)


def target(row):
    # The outcome fields are never passed to feature calculations.
    o = row.get('outcome')
    if not o or day(o['observed_until']) < day(o['due_date']):
        return None
    if day(row['as_of']) >= day(o['due_date']):
        raise ValueError('Assessment must precede the target invoice due date')
    paid = o.get('fully_paid_date')
    if paid and day(paid) > day(o['observed_until']):
        raise ValueError('Payment date is after observation cutoff')
    return int(not paid or day(paid) > day(o['due_date']))


def make_model(name):
    models = {
        'tree': DecisionTreeClassifier(max_depth=4, min_samples_leaf=10, random_state=42),
        'forest': RandomForestClassifier(n_estimators=200, max_depth=7, min_samples_leaf=8, max_features='sqrt', random_state=42, n_jobs=-1),
        'boosting': HistGradientBoostingClassifier(max_iter=100, max_leaf_nodes=15, learning_rate=.05, min_samples_leaf=10, random_state=42),
    }
    return Pipeline([('impute', SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True)), ('model', models[name])])


def train(rows, extractor, source, algorithm, output, synthetic=False):
    ids = [r['sample_id'] for r in rows]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate sample IDs')
    labeled = [r for r in rows if target(r) is not None]
    dates = sorted(set(day(r['as_of']) for r in labeled))
    if len(dates) < 3:
        raise ValueError('Need multiple historical assessment dates and mature outcomes')
    cutoff = dates[min(len(dates)-1, int(.75 * len(dates)))]
    # Purge labels that were not yet observable at the start of the holdout.
    tr = [r for r in labeled if day(r['as_of']) < cutoff and day(r['outcome']['observed_until']) < cutoff]
    te = [r for r in labeled if day(r['as_of']) >= cutoff]
    ytr = np.array([target(r) for r in tr]); yte = np.array([target(r) for r in te])
    if len(tr) < 40 or len(te) < 15 or len(set(ytr)) < 2 or len(set(yte)) < 2:
        raise ValueError('Insufficient time-separated data/classes (demo guard: >=40 train and >=15 test). This is not a production sample-size recommendation.')
    Xtr = features_table(tr, extractor); Xte = features_table(te, extractor)
    columns = Xtr.columns[Xtr.notna().any()].tolist()
    if not columns:
        raise ValueError('No usable training features')
    Xtr, Xte = Xtr[columns], Xte[columns]
    names = ['tree','forest','boosting'] if algorithm == 'all' else [algorithm]
    for name in names:
        model = make_model(name); model.fit(Xtr, ytr)
        p = model.predict_proba(Xte)[:, 1]; pred = p >= .5
        report = {'source':source, 'algorithm':name, 'synthetic':synthetic, 'train_rows':len(tr),'test_rows':len(te), 'cutoff':str(cutoff), 'test_late_rate':float(yte.mean()), 'roc_auc':roc_auc_score(yte,p), 'average_precision':average_precision_score(yte,p), 'brier':brier_score_loss(yte,p), 'precision_at_0.5':precision_score(yte,pred,zero_division=0), 'recall_at_0.5':recall_score(yte,pred,zero_division=0), 'unseen_test_buyers':len({r['buyer_id'] for r in te}-{r['buyer_id'] for r in tr}), 'features':columns}
        print(json.dumps(report,indent=2))
        if name == 'tree':
            print(export_text(model['model'],feature_names=list(model['impute'].get_feature_names_out(columns))))
        if output:
            path = Path(output)
            if algorithm == 'all': path = path.with_name(path.stem+'_'+name+path.suffix)
            joblib.dump({'source':source,'algorithm':name,'columns':columns,'model':model,'synthetic':synthetic},path)


def score(rows, extractor, source, path):
    # Load only model artifacts you trust: joblib uses pickle.
    artifact = joblib.load(path)
    if artifact['source'] != source:
        raise ValueError('Model source does not match script')
    X = features_table(rows,extractor).reindex(columns=artifact['columns'])
    for i,r in enumerate(rows):
        missing = X.iloc[i].isna()
        if missing.any():
            result = {'status':'REVIEW_MISSING_DATA','missing_features':missing[missing].index.tolist(),'risk_score':None}
        else:
            p = artifact['model'].predict_proba(X.iloc[[i]])[0,1]
            result = {'status':'RISK_ESTIMATE_ONLY','risk_score':float(p)}
        print(json.dumps({'sample_id':r['sample_id'],'buyer_id':r['buyer_id'],'synthetic_model':artifact['synthetic'],'calibrated':False,'requires_human_approval':True,**result}))


def demo_rows(n=800):
    """Synthetic, intentionally learnable examples, NOT real payment evidence."""
    rng=np.random.default_rng(42); rows=[]
    base=date(2023,1,1)
    for i in range(n):
        t=base+timedelta(days=i); z=rng.uniform(0,1); buyer=f'DEMO-{i%100:03d}'
        payables=[]; receivables=[]
        for j in range(12):
            due=t-timedelta(days=int(rng.integers(1,80))); amount=int(rng.integers(10000,500000)); late=rng.random()<z
            d=int(rng.integers(1,45)) if late else -int(rng.integers(0,7)); p=due+timedelta(days=d)
            paid=amount if p<=t else 0
            payables.append({'invoice_id':f'P{i}-{j}','amount_cents':amount,'paid_cents':paid,'outstanding_cents':amount-paid,'due_date':str(due),'fully_paid_date':str(p) if paid else None,'counterparty_id':f'S{j%5}'})
        for j in range(6):
            amount=int(rng.integers(20000,300000)); receivables.append({'invoice_id':f'R{i}-{j}','amount_cents':amount,'paid_cents':0,'outstanding_cents':amount,'due_date':str(t+timedelta(days=j*5+1)),'fully_paid_date':None,'counterparty_id':f'C{j%3}'})
            payables.append({'invoice_id':f'F{i}-{j}','amount_cents':amount,'paid_cents':0,'outstanding_cents':amount,'due_date':str(t+timedelta(days=j*6+1)),'fully_paid_date':None,'counterparty_id':f'S{j%4}'})
        tx=[]
        for j in range(1,91):
            for direction, factor in [('CREDIT',1.5-z),('DEBIT',.8+z*.5)]:
                tx.append({'date':str(t-timedelta(days=j)), 'direction':direction,'amount_cents':int(rng.integers(10000,100000)*factor)})
        balance=int(2000000*(1-z)+10000); due=t+timedelta(days=30)
        p_late=.08+.72*z; late=rng.random()<p_late
        rows.append({'sample_id':f'DEMO-{i:04d}','buyer_id':buyer,'as_of':str(t),'synthetic':True,'jinius':{'payables':payables,'receivables':receivables},'boc':{'available_balance_cents':balance,'transactions':tx,'window_days':90,'complete':True},'outcome':{'due_date':str(due),'observed_until':str(due),'fully_paid_date':str(due) if not late else None}})
    return rows


def run_cli(source, extractor, fetcher):
    parser=argparse.ArgumentParser(description=f'PAYOTO {source} late-payment risk research model')
    sub=parser.add_subparsers(dest='command',required=True)
    d=sub.add_parser('demo'); d.add_argument('--algorithm',choices=['tree','forest','boosting','all'],default='tree'); d.add_argument('--output'); d.add_argument('--export-snapshots')
    t=sub.add_parser('train'); t.add_argument('--input',required=True); t.add_argument('--output',required=True); t.add_argument('--algorithm',choices=['tree','forest','boosting','all'],default='tree')
    s=sub.add_parser('score'); s.add_argument('--input',required=True); s.add_argument('--model-file',required=True)
    f=sub.add_parser('fetch'); f.add_argument('--config',required=True); f.add_argument('--output',required=True)
    e=sub.add_parser('features'); e.add_argument('--input',required=True); e.add_argument('--output',required=True)
    a=parser.parse_args()
    if a.command=='demo':
        rows=demo_rows();
        if a.export_snapshots: save(a.export_snapshots,rows)
        train(rows,extractor,source,a.algorithm,a.output,synthetic=True)
    elif a.command=='train':
        rows=load(a.input); train(rows,extractor,source,a.algorithm,a.output,synthetic=any(r.get('synthetic',False) for r in rows))
    elif a.command=='score': score(load(a.input),extractor,source,a.model_file)
    elif a.command=='features':
        rows=load(a.input); df=features_table(rows,extractor); df.insert(0,'sample_id',[r['sample_id'] for r in rows]); df.to_csv(a.output,index=False)
    else:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parents[1] / '.env')
        config = load(a.config)
        config['buyer_id'] = os.environ.get('PAYOTO_BUYER_ID') or config['buyer_id']
        if not config['buyer_id'] or config['buyer_id'] == 'YOUR_INTERNAL_BUYER_ID':
            parser.error('Set PAYOTO_BUYER_ID or buyer_id in the config')
        snapshot = fetcher(config)
        save(a.output, [snapshot])
        print('Read-only snapshot saved; no historical outcome label was created.')
