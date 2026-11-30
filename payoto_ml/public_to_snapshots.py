"""Convert downloaded public invoice datasets into Jinius-style training snapshots.

Each adapter turns a source into normalized invoices (payer, invoice, counterparty,
issue/visible/due dates, amount, dated payments). build() then replays each payer's
history: at an assessment date it shows only invoices visible by then and payments
dated before it, exactly like generate_synthetic.py does for the fixture.

Output rows match snapshot.example.json without the "boc" block, so only
jinius_model.py can train on them. Receivables are empty: the sources show a
payer's payables only. Amounts are integer cents of the source currency.

    python payoto_ml/public_to_snapshots.py la
    python payoto_ml/jinius_model.py train --input payoto_ml/data/external/la/snapshots.json --algorithm all --output /tmp/la.joblib
"""
import argparse
import bisect
import csv
import json
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'data' / 'external'


def d(value, fmt=None):
    if value in (None, '', 'nan'):
        return None
    value = str(value).strip()
    if fmt:
        return datetime.strptime(value, fmt).date()
    return date.fromisoformat(value[:10])


def cents(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def invoice(payer, inv_id, counterparty, issue, due, amount, payments, visible=None):
    """payments: iterable of (date, signed cents). Returns None for unusable rows."""
    if not (payer and inv_id and issue and due) or amount <= 0 or due < issue:
        return None
    if (due - issue).days > 366:
        return None  # a term over a year is a data-entry date, not a payment term
    if any(p and c and p < issue for p, c in payments):
        return None  # payment dated before the invoice: unusable ordering
    return {'payer': str(payer), 'id': str(inv_id), 'cp': str(counterparty or ''), 'issue': issue,
            'visible': visible or issue, 'due': due, 'amount': amount,
            'payments': sorted((p, c) for p, c in payments if p and c)}


def grouped_invoices(rows, key, due_of, issue_of, amount_paid_of):
    """Group Socrata rows (one per invoice x payment date) into invoices."""
    acc = defaultdict(lambda: {'payments': defaultdict(int), 'amount': 0, 'dues': set(), 'issue': None})
    for r in rows:
        k = key(r)
        a = acc[k]
        amt, pay = amount_paid_of(r)
        if amt is None:
            continue
        a['amount'] += amt
        if pay:
            a['payments'][pay] += amt
        a['issue'] = a['issue'] or issue_of(r)
        due = due_of(r)
        if due:
            a['dues'].add(due)
    out, due_changes = [], 0
    for k, a in acc.items():
        if len(a['dues']) > 1:
            due_changes += 1
        due = max(a['dues']) if a['dues'] else None
        inv = invoice(k[0], f'{k[1]}|{k[2]}', k[1], a['issue'], due, a['amount'], a['payments'].items())
        if inv:
            out.append(inv)
    return out, {'due_date_differs_across_lines': due_changes}


def fetched(name):
    meta = json.loads((ROOT / name / 'fetch.json').read_text())
    return ROOT / name / meta['file'], meta


# Adapters return (invoices, info). info: issue_end, cutoff, censor_days, terms, notes.

def la(terms_days):
    path, meta = fetched('la')
    rows = json.loads(path.read_text())

    def amount_paid(r):
        if r.get('payment_status') != 'PAID':
            return None, None
        return cents(r['amt']), d(r.get('transaction_date'))
    invs, extra = grouped_invoices(rows, lambda r: (r['department_number'], r.get('vendor_id'), r['inv_num']),
                                   lambda r: d(r.get('invoice_due_date')), lambda r: d(r.get('inv_date')), amount_paid)
    cutoff = max(p for i in invs for p, _ in i['payments'])
    return invs, {'cutoff': cutoff, 'issue_end': cutoff, 'censor_days': 90, 'terms': 'contractual invoice_due_date',
                  'notes': 'FMS city departments only; paid lines only, cancelled lines dropped', **extra}


def montgomery(terms_days):
    path, _ = fetched('montgomery')
    rows = json.loads(path.read_text())
    invs, extra = grouped_invoices(
        rows, lambda r: (r['department'], r.get('vendor_id'), r['invoice_id']),
        lambda r: d(r.get('inv_date')) + timedelta(days=terms_days) if r.get('inv_date') else None,
        lambda r: d(r.get('inv_date')),
        lambda r: (cents(r['amt']), d(r.get('payment_date'))) if r.get('amt') else (None, None))
    cutoff = max(p for i in invs for p, _ in i['payments'])
    return invs, {'cutoff': cutoff, 'issue_end': cutoff, 'censor_days': 90,
                  'terms': f'derived: inv_date + {terms_days} days', 'notes': 'paid items only', **extra}


def batonrouge(terms_days):
    path, _ = fetched('batonrouge')
    rows = json.loads(path.read_text())
    invs, extra = grouped_invoices(
        rows, lambda r: (r['department'], r.get('vendor_name'), r['invoice_number']),
        lambda r: d(r.get('invoice_date')) + timedelta(days=terms_days) if r.get('invoice_date') else None,
        lambda r: d(r.get('invoice_date')),
        lambda r: (cents(r['amt']), d(r.get('check_date'))) if r.get('amt') else (None, None))
    unpaid = [i for i in invs if not i['payments']]
    invs = [i for i in invs if i['payments']]
    cutoff = max(p for i in invs for p, _ in i['payments'])
    return invs, {'cutoff': cutoff, 'issue_end': cutoff, 'censor_days': 90,
                  'terms': f'derived: invoice_date + {terms_days} days',
                  'notes': f'vendor is a name, not an ID; {len(unpaid)} invoices without a check date dropped '
                           '(card and other non-check payments cannot be told apart from unpaid)', **extra}


def act(terms_days):
    path, _ = fetched('act')
    invs, seen, dropped = [], set(), defaultdict(int)
    with path.open(newline='', encoding='utf-8-sig') as f:
        for n, r in enumerate(csv.DictReader(f)):
            key = (r['Reporting Entity'], r['Supplier ABN'], r['Date Invoice Received'], r['Payment Date'], r['Payment Amount'])
            if key in seen:
                dropped['exact_duplicate'] += 1
                continue
            seen.add(key)
            received = d(r['Date Invoice Received'], '%d/%m/%Y')
            paid = d(r['Payment Date'], '%d/%m/%Y')
            amount = r['Payment Amount']
            if not (received and paid and amount):
                continue
            c = cents(str(amount).replace(',', '').replace('$', ''))
            inv = invoice(r['Reporting Entity'], f'row{n}', r['Supplier ABN'], received,
                          received + timedelta(days=terms_days), c, [(paid, c)])
            if inv:
                invs.append(inv)
            else:
                dropped['unusable_or_paid_before_received'] += 1
    cutoff = max(i['payments'][-1][0] for i in invs)
    return invs, {'cutoff': cutoff, 'issue_end': cutoff, 'censor_days': 90, 'skipped': dict(dropped),
                  'terms': f'derived: received + {terms_days} days',
                  'notes': 'AUD 25,000+ invoices only, paid only, no invoice number (row index used)'}


def zaragoza(terms_days):
    path, meta = fetched('zaragoza')
    rows = {r['id']: r for r in json.loads(path.read_text())}.values()
    snapshot_day = d(meta['retrieved_utc'])
    invs, skipped = [], defaultdict(int)
    for r in rows:
        status = r.get('status')
        received = d(r.get('fechaRegistro')) or d(r.get('issued'))
        pay = d(r.get('payment'))
        amount = cents(r.get('amount') or 0)
        if status == 'Pagada' and not pay:
            skipped['paid_without_date'] += 1
            continue
        if status not in ('Pagada', 'En tramitación'):
            skipped[f'status_{status}'] += 1
            continue
        inv = invoice((r.get('entidad') or {}).get('id'), r['id'], (r.get('tercero') or {}).get('id'),
                      d(r.get('issued')) or received, received + timedelta(days=terms_days) if received else None,
                      amount, [(pay, amount)] if pay else [], visible=received)
        if inv:
            invs.append(inv)
        else:
            skipped['unusable_or_credit_note'] += 1
    return invs, {'cutoff': snapshot_day, 'issue_end': snapshot_day, 'censor_days': 0,
                  'terms': f'derived: registration date + {terms_days} days',
                  'notes': 'unpaid (En tramitación) invoices included as unpaid at retrieval', 'skipped': dict(skipped)}


def _highradius(name, date_fmt):
    path, _ = fetched(name)
    rows, seen = [], set()
    with path.open(newline='') as f:
        for r in csv.DictReader(f):
            if r['doc_id'] in seen:
                continue
            seen.add(r['doc_id'])
            rows.append(r)

    def num_day(v):
        return d(str(int(float(v))), '%Y%m%d') if v else None
    open_posted = [d(r['posting_date'], date_fmt) for r in rows if r['isOpen'] == '1']
    issue_end = min(open_posted) - timedelta(days=1)
    invs = []
    for r in rows:
        if r['isOpen'] == '1':
            continue
        posted = d(r['posting_date'], date_fmt)
        visible = max(x for x in (posted, num_day(r['document_create_date.1'] if 'document_create_date.1' in r else r['document_create_date']),
                                  num_day(r['baseline_create_date'])) if x)
        clear = datetime.strptime(r['clear_date'][:16], '%Y-%m-%d %H:%M' if '-' == r['clear_date'][4:5] else '%d-%m-%Y %H:%M').date() \
            if len(r['clear_date']) > 10 else d(r['clear_date'], date_fmt)
        c = cents(r['total_open_amount'])
        inv = invoice(r['cust_number'].lstrip('0'), r['doc_id'], r['business_code'], posted,
                      num_day(r['due_in_date']), c, [(clear, c)], visible=visible)
        if inv:
            invs.append(inv)
    cutoff = max(i['payments'][-1][0] for i in invs)
    return invs, {'cutoff': cutoff, 'issue_end': issue_end, 'censor_days': 0, 'terms': 'contractual due_in_date',
                  'notes': 'isOpen rows are a hidden test split: dropped, and targets stop before the split starts; '
                           'USD and CAD mixed; reuse permission unknown'}


def highradius(terms_days):
    return _highradius('highradius', '%Y-%m-%d')


def highradius2020(terms_days):
    return _highradius('highradius2020', '%d-%m-%Y')


def ibm(terms_days):
    path, _ = fetched('ibm')
    invs = []
    with path.open(newline='') as f:
        for r in csv.DictReader(f):
            fmt = '%m/%d/%Y'
            c = cents(r['InvoiceAmount'])
            inv = invoice(r['customerID'], r['invoiceNumber'], r['countryCode'], d(r['InvoiceDate'], fmt),
                          d(r['DueDate'], fmt), c, [(d(r['SettledDate'], fmt), c)])
            if inv:
                invs.append(inv)
    cutoff = max(i['payments'][-1][0] for i in invs)
    return invs, {'cutoff': cutoff, 'issue_end': cutoff, 'censor_days': 0, 'terms': 'contractual DueDate',
                  'notes': 'SYNTHETIC (IBM sample); license unknown', 'synthetic': True}


ADAPTERS = {f.__name__: f for f in (la, montgomery, batonrouge, act, zaragoza, highradius, highradius2020, ibm)}


def paid_before(inv, t):
    return min(inv['amount'], max(0, sum(c for p, c in inv['payments'] if p < t)))


def full_date(inv):
    total = 0
    for p, c in inv['payments']:
        total += c
        if total >= inv['amount']:
            return p
    return None


def entry(inv, t):
    paid = paid_before(inv, t)
    fd = inv['full']
    return {'invoice_id': inv['id'], 'amount_cents': inv['amount'], 'paid_cents': paid,
            'outstanding_cents': inv['amount'] - paid, 'issue_date': str(inv['issue']), 'due_date': str(inv['due']),
            'fully_paid_date': str(fd) if fd and fd < t and paid == inv['amount'] else None,
            'counterparty_id': inv['cp']}


def build(name, invs, info, lag=4, per_month=3, history_days=365, lookback_days=730, max_history=150, seed=42):
    rng = random.Random(seed)
    last_due = info['cutoff'] - timedelta(days=info['censor_days'])
    by_payer = defaultdict(list)
    for inv in invs:
        inv['full'] = full_date(inv)
        by_payer[inv['payer']].append(inv)
    rows, stats = [], defaultdict(int)
    for payer, items in sorted(by_payer.items()):
        items.sort(key=lambda i: (i['visible'], i['id']))
        vis = [i['visible'] for i in items]
        start = vis[0] + timedelta(days=90)  # warm-up, as in the synthetic generator
        months = defaultdict(list)
        for inv in items:
            t = max(inv['visible'], inv['issue'] + timedelta(days=lag))
            if t >= inv['due']:
                t = inv['visible']
            if t >= inv['due'] or t < start or t > info['issue_end'] or inv['due'] > last_due:
                continue
            months[(t.year, t.month)].append((t, inv))
        for _, cands in sorted(months.items()):
            for t, target in rng.sample(cands, min(per_month, len(cands))):
                lo = bisect.bisect_left(vis, t - timedelta(days=lookback_days))
                hi = bisect.bisect_right(vis, t)
                hist = [i for i in items[lo:hi] if i is not target and
                        (i['due'] >= t - timedelta(days=history_days) or not i['full'] or i['full'] >= t)]
                open_ = sorted((i for i in hist if paid_before(i, t) < i['amount']), key=lambda i: i['due'])
                closed = sorted((i for i in hist if paid_before(i, t) >= i['amount']), key=lambda i: i['due'], reverse=True)
                keep = (open_ + closed)[:max_history - 1]
                stats['truncated'] += len(hist) > len(keep)
                fd = target['full']
                rows.append({
                    'sample_id': f'{name}-{payer}-{target["id"]}', 'buyer_id': f'{name}:{payer}', 'as_of': str(t),
                    'synthetic': bool(info.get('synthetic')), 'source': name,
                    'jinius': {'payables': [entry(i, t) for i in keep] + [entry(target, t)], 'receivables': []},
                    'outcome': {'due_date': str(target['due']), 'observed_until': str(target['due']),
                                'fully_paid_date': str(fd) if fd and fd <= target['due'] else None},
                })
    late = sum(r['outcome']['fully_paid_date'] is None for r in rows)
    summary = {'dataset': name, 'invoices': len(invs), 'payers': len(by_payer),
               'payers_in_snapshots': len({r['buyer_id'] for r in rows}), 'snapshots': len(rows), 'late': late,
               'late_rate': round(late / len(rows), 3) if rows else None,
               'as_of_range': [min(r['as_of'] for r in rows), max(r['as_of'] for r in rows)] if rows else None,
               'mean_history': round(sum(len(r['jinius']['payables']) for r in rows) / max(1, len(rows)), 1),
               'snapshots_with_truncated_history': stats['truncated'],
               **{k: str(v) if isinstance(v, date) else v for k, v in info.items()}}
    return rows, summary


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Convert public invoice datasets into Jinius snapshots')
    p.add_argument('datasets', nargs='+', choices=sorted(ADAPTERS))
    p.add_argument('--terms-days', type=int, default=30, help='payment terms for sources without a due date')
    p.add_argument('--per-month', type=int, default=3, help='assessments sampled per payer per month')
    a = p.parse_args()
    for name in a.datasets:
        invs, info = ADAPTERS[name](a.terms_days)
        rows, summary = build(name, invs, info, per_month=a.per_month)
        out = ROOT / name
        (out / 'snapshots.json').write_text(json.dumps(rows))
        (out / 'summary.json').write_text(json.dumps(summary, indent=2))
        print(json.dumps(summary))
