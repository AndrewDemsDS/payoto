"""Research feature set v2 for the Jinius model, computed from the snapshot only.

Adds signed payment delay, recency, same-supplier, due-weekday and issue-date lag
features to jinius_model.features. The target is the last payables entry, as
written by public_to_snapshots.py. issue_date is optional (Jinius issueDate)."""
import sys, json, numpy as np, pandas as pd
from datetime import timedelta
from collections import Counter
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from model_common import load, target, day
from jinius_model import features as base_features
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import average_precision_score, roc_auc_score

N = np.nan


def v2(row):
    f = base_features(row)
    t = day(row['as_of']); p = row['jinius']['payables']; tgt = p[-1]; hist = p[:-1]
    due = day(tgt['due_date'])
    done = sorted((i for i in hist if i.get('fully_paid_date') and day(i['due_date']) < t),
                  key=lambda i: i['fully_paid_date'])
    delay = [(day(i['fully_paid_date']) - day(i['due_date'])).days for i in done]
    late = [x > 0 for x in delay]
    f['x_days_to_due'] = (due - t).days
    f['x_due_wd'] = due.weekday(); f['x_due_dom'] = due.day; f['x_asof_wd'] = t.weekday()
    amts = [i['amount_cents'] for i in hist]
    f['x_log_amt'] = np.log1p(tgt['amount_cents'])
    f['x_amt_rel'] = tgt['amount_cents'] / np.median(amts) if amts else N
    f['x_n_done'] = len(delay)
    for k in (1, 3, 5, 10, 20):
        f[f'x_late_last{k}'] = float(np.mean(late[-k:])) if len(late) >= min(k, 1) and late else N
        f[f'x_delay_last{k}'] = float(np.mean(delay[-k:])) if delay else N
    f['x_delay_med'] = float(np.median(delay)) if delay else N
    f['x_delay_p25'] = float(np.percentile(delay, 25)) if delay else N
    f['x_delay_p75'] = float(np.percentile(delay, 75)) if delay else N
    f['x_delay_std'] = float(np.std(delay)) if len(delay) > 1 else N
    f['x_ontime_exact'] = float(np.mean([x == 0 for x in delay])) if delay else N
    f['x_early_share'] = float(np.mean([x < -3 for x in delay])) if delay else N
    # same supplier
    same = [x for i, x in zip(done, delay) if i['counterparty_id'] == tgt['counterparty_id']]
    f['x_cp_n'] = len(same)
    f['x_cp_late'] = float(np.mean([x > 0 for x in same])) if same else N
    f['x_cp_delay_med'] = float(np.median(same)) if same else N
    f['x_cp_delay_last'] = float(same[-1]) if same else N
    # open book
    openi = [i for i in hist if i['outstanding_cents'] > 0]
    f['x_open_n'] = len(openi)
    f['x_overdue_n'] = sum(day(i['due_date']) < t for i in openi)
    f['x_cp_open_n'] = sum(i['counterparty_id'] == tgt['counterparty_id'] for i in openi)
    # payment-run weekday pattern
    pdays = [day(i['fully_paid_date']) for i in done[-30:]]
    if pdays:
        wd, cnt = Counter(x.weekday() for x in pdays).most_common(1)[0]
        f['x_run_share'] = cnt / len(pdays)
        back = (due.weekday() - wd) % 7
        f['x_due_minus_run'] = back  # days since the latest modal run day on or before due
        f['x_pred_pay_minus_due'] = (f['x_delay_med'] if delay else 0) - 0
        f['x_recent_pay_gap'] = (t - max(pdays)).days
    else:
        f['x_run_share'] = f['x_due_minus_run'] = f['x_pred_pay_minus_due'] = f['x_recent_pay_gap'] = N
        wd = None
    # recency of last late
    lastlate = [day(i['fully_paid_date']) for i, l in zip(done, late) if l]
    f['x_days_since_late'] = (t - max(lastlate)).days if lastlate else N
    # same due weekday / due-day-of-month bucket history
    sw = [x for i, x in zip(done, delay) if day(i['due_date']).weekday() == due.weekday()]
    f['x_wd_n'] = len(sw)
    f['x_wd_late'] = float(np.mean([x > 0 for x in sw])) if sw else N
    f['x_wd_delay_med'] = float(np.median(sw)) if sw else N
    swc = [x for i, x in zip(done, delay) if day(i['due_date']).weekday() == due.weekday() and i['counterparty_id'] == tgt['counterparty_id']]
    f['x_wdcp_late'] = float(np.mean([x > 0 for x in swc])) if swc else N
    mb = lambda d0: 0 if d0.day <= 10 else 1 if d0.day <= 20 else 2
    sm = [x for i, x in zip(done, delay) if mb(day(i['due_date'])) == mb(due)]
    f['x_dom_late'] = float(np.mean([x > 0 for x in sm])) if sm else N
    # paid-date minus due over recent window weighted by recency
    if delay:
        w = np.exp(-np.arange(len(delay))[::-1] / 10.0)
        f['x_late_ewm'] = float(np.average(late, weights=w)); f['x_delay_ewm'] = float(np.average(delay, weights=w))
    else:
        f['x_late_ewm'] = f['x_delay_ewm'] = N
    # issue-date based (Jinius issueDate): pay lag from issue, term length
    if tgt.get('issue_date'):
        iss = day(tgt['issue_date']); term = (due - iss).days; f['x_term'] = term
        lags = [(day(i['fully_paid_date']) - day(i['issue_date'])).days for i in done if i.get('issue_date')]
        terms = [(day(i['due_date']) - day(i['issue_date'])).days for i in done if i.get('issue_date')]
        if lags:
            f['x_lag_med'] = float(np.median(lags)); f['x_lag_p25'] = float(np.percentile(lags, 25)); f['x_lag_p75'] = float(np.percentile(lags, 75))
            f['x_lag_last3'] = float(np.mean(lags[-3:]))
            f['x_slack_med'] = term - f['x_lag_med']; f['x_slack_p75'] = term - f['x_lag_p75']; f['x_slack_last3'] = term - f['x_lag_last3']
            f['x_share_lag_gt_term'] = float(np.mean([l > term for l in lags]))
            st = [x for x, tm in zip(delay, terms) if tm == term]
            f['x_sameterm_n'] = len(st); f['x_sameterm_late'] = float(np.mean([x > 0 for x in st])) if st else N
            f['x_asof_minus_issue'] = (t - iss).days
            # predicted pay date = issue + typical lag, rolled to the buyer's modal payment weekday
            if pdays:
                for q, nm in ((50, 'med'), (75, 'p75')):
                    pred = iss + timedelta(days=int(round(np.percentile(lags, q))))
                    pred = pred + timedelta(days=(wd - pred.weekday()) % 7) if f['x_run_share'] > .4 else pred
                    f[f'x_runslack_{nm}'] = (due - pred).days
            cl = [(day(i['fully_paid_date']) - day(i['issue_date'])).days for i in done if i.get('issue_date') and i['counterparty_id'] == tgt['counterparty_id']]
            f['x_cp_slack'] = term - float(np.median(cl)) if cl else N
            # lag variability conditional on term
            sl = [l for l, tm in zip(lags, terms) if tm == term]
            f['x_sameterm_slack'] = term - float(np.median(sl)) if sl else N
    return f


def split(rows):
    lab = [r for r in rows if target(r) is not None]
    dates = sorted(set(day(r['as_of']) for r in lab)); cut = dates[min(len(dates)-1, int(.75*len(dates)))]
    tr = [r for r in lab if day(r['as_of']) < cut and day(r['outcome']['observed_until']) < cut]
    te = [r for r in lab if day(r['as_of']) >= cut]
    return tr, te


def run(path, only=None):
    rows = load(path); tr, te = split(rows)
    Xtr = pd.DataFrame([v2(r) for r in tr]); Xte = pd.DataFrame([v2(r) for r in te])
    ytr = np.array([target(r) for r in tr]); yte = np.array([target(r) for r in te])
    base_cols = list(base_features(tr[0]).keys())
    out = {'test': len(te), 'late': round(yte.mean(), 3)}
    s = (1 - Xte['j_on_time_ratio']).fillna((1 - Xte['j_on_time_ratio']).median())
    out['baseline'] = round(average_precision_score(yte, s), 3)
    models = {
        'gb_base': (base_cols, HistGradientBoostingClassifier(max_iter=300, learning_rate=.05, max_leaf_nodes=15, random_state=0)),
        'gb_v2': (None, HistGradientBoostingClassifier(max_iter=400, learning_rate=.04, max_leaf_nodes=31, min_samples_leaf=20, l2_regularization=1.0, random_state=0)),
        'rf_v2': (None, make_pipeline(SimpleImputer(strategy='median', add_indicator=True), RandomForestClassifier(500, min_samples_leaf=5, max_features=.3, n_jobs=-1, random_state=0))),
        'lr_v2': (None, make_pipeline(SimpleImputer(strategy='median', add_indicator=True), StandardScaler(), LogisticRegression(C=.5, max_iter=2000))),
    }
    for name, (cols, m) in models.items():
        a, b = (Xtr[cols], Xte[cols]) if cols else (Xtr, Xte)
        m.fit(a, ytr); pr = m.predict_proba(b)[:, 1]
        out[name] = f'AP {average_precision_score(yte, pr):.3f} AUC {roc_auc_score(yte, pr):.3f}'
        if name == 'gb_v2':
            from sklearn.inspection import permutation_importance
            imp = permutation_importance(m, b, yte, scoring='average_precision', n_repeats=3, random_state=0)
            out['top'] = [c for _, c in sorted(zip(imp.importances_mean, b.columns), reverse=True)[:8]]
    print(json.dumps({'data': path.split('/')[-2], **out}))


if __name__ == '__main__':
    for p in sys.argv[1:]:
        run(p)
