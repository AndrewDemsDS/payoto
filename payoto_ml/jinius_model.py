"""Model 1: Jinius invoice and payment features only."""
import os
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import quote

import numpy as np
import requests

from model_common import assessment_day, day, ratio, cents, run_cli

BASE = 'https://api.integration.platform.cy'
INVOICE_STATUSES = {'Approved', 'InReview', 'Paid'}
ERP_CLIENT_PREFIXES = {
    'biz_market': 'MARKET',
    'biz_bakery': 'BAKERY',
    'biz_mill': 'MILL',
    'biz_city': 'CITY',
}


def features(row):
    j=row['jinius']; t=day(row['as_of']); p=j['payables']; r=j['receivables']
    for entries in (p,r):
        ids=[i['invoice_id'] for i in entries]
        if len(set(ids))!=len(ids): raise ValueError('Duplicate invoice IDs')
        for i in entries:
            a=cents(i['amount_cents']); paid=cents(i['paid_cents']); out=cents(i['outstanding_cents'])
            if paid+out>a: raise ValueError('Paid + outstanding exceeds invoice face amount')
            if i.get('fully_paid_date') and day(i['fully_paid_date'])>t: raise ValueError('Future payment in snapshot')
    P=sum(i['outstanding_cents'] for i in p); R=sum(i['outstanding_cents'] for i in r)
    known_dates=all(i.get('due_date') for i in p+r)
    matured=[i for i in p if i.get('due_date') and day(i['due_date'])<t]
    completed=[i for i in matured if i['outstanding_cents']==0 and i['paid_cents']==i['amount_cents']]
    timestamps_known=all(i.get('fully_paid_date') for i in completed)
    delays=[max(0,(day(i['fully_paid_date'])-day(i['due_date'])).days) for i in completed if i.get('fully_paid_date')]
    overdue=sum(i['outstanding_cents'] for i in matured)
    upcoming=sum(i['outstanding_cents'] for i in p if i.get('due_date') and day(i['due_date'])<=t+timedelta(days=30))
    incoming=sum(i['outstanding_cents'] for i in r if i.get('due_date') and t<=day(i['due_date'])<=t+timedelta(days=30))
    by_customer={}
    for i in r:
        k=i.get('counterparty_id')
        if k: by_customer[k]=by_customer.get(k,0)+i['outstanding_cents']
    return {
        'j_matured_count':len(matured) if known_dates else np.nan,
        'j_on_time_ratio':ratio(sum(day(i['fully_paid_date'])<=day(i['due_date']) for i in completed if i.get('fully_paid_date')),len(matured)) if known_dates and timestamps_known else np.nan,
        'j_mean_late_days':float(np.mean(delays)) if delays and timestamps_known and known_dates else np.nan,
        'j_std_late_days':float(np.std(delays,ddof=1)) if len(delays)>1 and timestamps_known and known_dates else np.nan,
        'j_matured_completion':ratio(sum(i['paid_cents'] for i in matured),sum(i['amount_cents'] for i in matured)) if known_dates else np.nan,
        'j_overdue_debt_ratio':ratio(overdue,P) if known_dates else np.nan,
        'j_outstanding_payables_cents':P,
        'j_receivables_coverage':ratio(R,P),
        'j_short_term_invoice_coverage':ratio(incoming,upcoming) if known_dates else np.nan,
        'j_customer_hhi':sum((v/R)**2 for v in by_customer.values()) if R>0 and sum(by_customer.values())==R else np.nan,
    }


def decimal_cents(value):
    euros = Decimal(str(value))
    return cents(int((euros * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)))


def credit_note_ids(invoice):
    return {doc['id'] for doc in invoice.get('documents') or []
            if (doc.get('kind') or '').replace(' ', '').lower() == 'creditnote'}


def normalize_invoice(invoice, side, as_of, credit_notes=()):
    status = invoice['status']
    if status not in INVOICE_STATUSES:
        return None
    if invoice.get('currency') != 'EUR':
        raise ValueError('Jinius returned a non-EUR invoice or an invoice without currency')
    face = decimal_cents(invoice['totalAmount'])
    note_ids = {note['id'] for note in credit_notes}
    if note_ids != credit_note_ids(invoice) or len(note_ids) != len(credit_notes):
        raise ValueError('Jinius credit notes do not match the invoice links')
    if any(note.get('currency') != 'EUR' or note.get('status') not in {'Created', 'Voided'}
           for note in credit_notes):
        raise ValueError('Jinius returned a credit note with unsupported currency or status')
    credited = sum(decimal_cents(note['totalAmount']) for note in credit_notes
                   if note['status'] == 'Created')
    net_due = face - credited
    payments = [p for p in invoice.get('payments') or [] if p.get('status') == 'Completed']
    payment_ids = [p.get('id') for p in payments]
    if any(not pid for pid in payment_ids) or len(set(payment_ids)) != len(payment_ids):
        raise ValueError('Missing or repeated completed Jinius payment ID')
    if any(p.get('currency') != 'EUR' for p in payments):
        raise ValueError('Jinius returned a completed payment without EUR currency')

    paid = sum(decimal_cents(p['amount']) for p in payments)
    remaining = net_due - paid
    if remaining < 0 or (status == 'Paid') != (remaining == 0):
        raise ValueError('Jinius payment totals do not reconcile to the invoice status')
    dates = [day(p['invoicePaymentDate']) if p.get('invoicePaymentDate') else None for p in payments]
    if any(d and d > as_of for d in dates):
        raise ValueError('Jinius returned a future payment date')
    # With an active credit note, the final payment date alone cannot show when
    # the adjusted obligation was fully discharged.
    fully_paid = max(dates) if status == 'Paid' and not credited and dates and all(dates) else None
    counterparty = 'issuer' if side == 'payable' else 'recipient'
    return {
        'invoice_id': invoice['id'],
        'amount_cents': net_due,
        'paid_cents': paid,
        'outstanding_cents': remaining,
        'issue_date': str(day(invoice['issueDate'])) if invoice.get('issueDate') else None,
        'due_date': str(day(invoice['dueDate'])) if invoice.get('dueDate') else None,
        'fully_paid_date': str(fully_paid) if fully_paid else None,
        'counterparty_id': (
            invoice.get(counterparty + 'CompanyRegistrationNumber')
            or invoice.get(counterparty + 'VatNumber')
        ),
    }


def fetch(config, as_of=None):
    settings = config['jinius']
    as_of = as_of or assessment_day()
    prefix = ERP_CLIENT_PREFIXES.get(config['buyer_id'])
    client_id = os.environ.get(f'JINIUS_{prefix}_CLIENT_ID') if prefix else None
    secret = os.environ.get(f'JINIUS_{prefix}_CLIENT_SECRET') if prefix else None
    if not client_id and not secret:
        client_id = os.environ.get('JINIUS_CLIENT_ID')
        secret = os.environ.get('JINIUS_CLIENT_SECRET')
    if not client_id or not secret:
        names = f'JINIUS_{prefix}_CLIENT_ID and JINIUS_{prefix}_CLIENT_SECRET' if prefix else (
            'JINIUS_CLIENT_ID and JINIUS_CLIENT_SECRET')
        raise ValueError(f'Set {names} for the buyer')
    page_size = int(settings.get('page_size', 50))
    max_pages = int(settings.get('max_pages', 100))
    if page_size <= 0 or max_pages <= 0:
        raise ValueError('Jinius page_size and max_pages must be positive')

    data = {}
    with requests.Session() as session:
        response = session.post(BASE + '/oauth/token', data={
            'grant_type': 'client_credentials',
            'client_id': client_id,
            'client_secret': secret,
        }, timeout=30, allow_redirects=False)
        response.raise_for_status()
        session.headers.update({
            'Authorization': 'Bearer ' + response.json()['access_token'],
            'Accept': 'application/json',
        })
        for side in ('payable', 'receivable'):
            result = []
            seen = set()
            expected = None
            for page in range(1, max_pages + 1):
                response = session.get(BASE + '/v3/invoices/' + side,
                                       params={'page': page, 'pageSize': page_size},
                                       timeout=30, allow_redirects=False)
                response.raise_for_status()
                payload = response.json(parse_float=Decimal)
                items = payload.get('documents')
                meta = payload['pageResponse']
                totals = (meta['totalPages'], meta['totalItems'])
                if expected is None:
                    expected = totals
                if totals != expected or (meta['currentPage'] != page and totals[1] != 0):
                    raise ValueError('Jinius invoice pagination changed during fetch')
                if items is None and totals[1] == 0:
                    items = []
                if not isinstance(items, list):
                    raise ValueError('Missing Jinius invoice list')
                for item in items:
                    iid = item.get('id')
                    if not iid or iid in seen:
                        raise ValueError('Missing or repeated Jinius invoice ID')
                    seen.add(iid)
                    if item['status'] not in INVOICE_STATUSES:
                        continue
                    notes = []
                    if credit_note_ids(item):
                        note_path = f"/v3/invoices/{quote(iid, safe='')}/creditNotes"
                        note_response = session.get(BASE + note_path, timeout=30, allow_redirects=False)
                        note_response.raise_for_status()
                        notes = note_response.json(parse_float=Decimal).get('documents') or []
                    normalized = normalize_invoice(item, side, as_of, notes)
                    if normalized is not None:
                        result.append(normalized)
                if page >= totals[0]:
                    if len(seen) != totals[1]:
                        raise ValueError('Jinius returned an incomplete invoice list')
                    break
            else:
                raise ValueError('Jinius pagination limit reached')
            data[side + 's'] = result
    return {'sample_id': config['sample_id'], 'buyer_id': config['buyer_id'],
            'as_of': str(as_of), 'jinius': data}


if __name__ == '__main__':
    run_cli('jinius', features, fetch)
