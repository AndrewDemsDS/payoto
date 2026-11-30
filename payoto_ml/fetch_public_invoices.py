"""Download the public invoice datasets used by public_to_snapshots.py.

Files land in payoto_ml/data/external/<name>/ (gitignored). Each download
records its source URL, retrieval time and SHA-256 in fetch.json so a later
run can tell whether the publisher changed the data. Standard library only.

    python payoto_ml/fetch_public_invoices.py la zaragoza montgomery act batonrouge highradius ibm
"""
import argparse
import hashlib
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'data' / 'external'
UA = {'User-Agent': 'payoto-research-fetch/1.0'}


def get(url, tries=4):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
                return r.read()
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(5 * (attempt + 1))
    raise RuntimeError('unreachable')


def socrata(base, select, where, group, order, page=50000):
    """Page through a grouped SoQL query. Stable ordering makes paging complete."""
    rows, offset = [], 0
    while True:
        q = {'$select': select, '$where': where, '$order': order, '$limit': page, '$offset': offset}
        if group:
            q['$group'] = group
        chunk = json.loads(get(base + '?' + urllib.parse.urlencode(q)))
        rows += chunk
        print(f'  {len(rows):,} rows', flush=True)
        if len(chunk) < page:
            return rows
        offset += page


def write(name, filename, data, source):
    d = ROOT / name
    d.mkdir(parents=True, exist_ok=True)
    blob = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
    (d / filename).write_bytes(blob)
    meta = {'source': source, 'retrieved_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'file': filename, 'sha256': hashlib.sha256(blob).hexdigest(), 'bytes': len(blob)}
    (d / 'fetch.json').write_text(json.dumps(meta, indent=2))
    print(f'{name}: {len(blob):,} bytes, sha256 {meta["sha256"][:16]}')


def la():
    # City departments (FMS) only: LADWP due dates are placeholders. One row per
    # invoice, payment date and status, with distribution lines summed.
    base = 'https://controllerdata.lacity.org/resource/pggv-e4fn.json'
    keys = 'department_number,vendor_id,inv_num,inv_date,invoice_due_date,transaction_date,payment_status'
    rows = socrata(base, keys + ',sum(dollar_amount) as amt',
                   "data_source='FMS' AND fiscal_year>='2022' AND invoice_due_date IS NOT NULL", keys, keys)
    write('la', 'invoice_payments.json', rows, base + ' (FMS, fiscal_year>=2022, grouped)')


def montgomery():
    base = 'https://data.montgomerycountymd.gov/resource/vpf9-6irq.json'
    keys = 'department,vendor_id,invoice_id,inv_date,payment_date,payment_status'
    rows = socrata(base, keys + ',sum(amount) as amt', 'fiscal_year>=2022 AND inv_date IS NOT NULL', keys, keys)
    write('montgomery', 'invoice_payments.json', rows, base + ' (fiscal_year>=2022, grouped)')


def batonrouge():
    base = 'https://data.brla.gov/resource/7qhq-wwsg.json'
    keys = 'department,vendor_name,invoice_number,invoice_date,check_date,payment_status'
    rows = socrata(base, keys + ',sum(line_item_amount) as amt', "invoice_date>='2021-07-01'", keys, keys)
    write('batonrouge', 'invoice_payments.json', rows, base + ' (invoice_date>=2021-07-01, grouped)')


def act():
    url = 'https://www.data.act.gov.au/api/views/kzmf-7uhp/rows.csv?accessType=DOWNLOAD'
    write('act', 'register.csv', get(url), url)


def zaragoza():
    base = 'https://www.zaragoza.es/web/hacienda-economia/servicio/factura.json'
    rows = []
    for year in range(2021, datetime.now().year + 1):
        start = 0
        while True:
            q = {'rows': 500, 'start': start, 'sort': 'id asc', 'q': f'ejercicio=={year}'}
            page = json.loads(get(base + '?' + urllib.parse.urlencode(q)))
            rows += page['result']
            start += 500
            if start >= page['totalCount']:
                break
        print(f'  {year}: {len(rows):,} rows so far', flush=True)
    write('zaragoza', 'facturas.json', rows, base + ' (ejercicio>=2021, sorted by id)')


def highradius():
    urls = {
        'mirror.csv': 'https://raw.githubusercontent.com/Lavanya-2702/invoice-payment-forecasting/1873cf1eeee530ae92b93d2665ab79644b60356f/dataset_project.csv',
        'extract2020.csv': 'https://raw.githubusercontent.com/19nixon19/Highradius_internship/main/Project/Dataset.csv',
    }
    for f, u in urls.items():
        write('highradius' if f == 'mirror.csv' else 'highradius2020', f, get(u), u)


def ibm():
    url = 'https://raw.githubusercontent.com/pthiagu2/DataMining/master/WA_Fn-UseC_-Accounts-Receivable.csv'
    write('ibm', 'ar.csv', get(url), url)


SOURCES = {'la': la, 'montgomery': montgomery, 'batonrouge': batonrouge, 'act': act,
           'zaragoza': zaragoza, 'highradius': highradius, 'ibm': ibm}

if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Download public invoice datasets')
    p.add_argument('sources', nargs='+', choices=sorted(SOURCES))
    for name in p.parse_args().sources:
        print(f'fetching {name}', flush=True)
        SOURCES[name]()
