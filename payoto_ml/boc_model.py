"""Model 2: authorised Bank of Cyprus sandbox account data only."""
import os
import time
import uuid
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import quote
import numpy as np
import requests
from model_common import assessment_day, day, ratio, cents, run_cli

BASE='https://sandbox-apis.bankofcyprus.com/df-boc-org-sb/sb/psd2'


def features(row):
    b=row['boc']; t=day(row['as_of']); tx=b['transactions']; window=b['window_days']
    if window!=90: raise ValueError('Expected 90-day transaction window ending before assessment date')
    bal=b.get('available_balance_cents'); bal=float(bal) if bal is not None else np.nan
    valid=b.get('complete',False) and all(i.get('direction') in ('CREDIT','DEBIT') for i in tx)
    result={'b_available_balance_cents':bal,'b_cash_flow_ratio':np.nan,'b_mean_net_cash_flow_cents':np.nan,'b_cash_flow_variability_cents':np.nan,'b_negative_cash_flow_frequency':np.nan,'b_cash_reserve_coverage':np.nan,'b_mean_monthly_inflows_cents':np.nan}
    if not valid: return result
    inflows=np.zeros(3); outflows=np.zeros(3)
    for i in tx:
        lag=(t-day(i['date'])).days
        if not 1<=lag<=90: raise ValueError('Transaction falls outside as-of window')
        (inflows if i['direction']=='CREDIT' else outflows)[(lag-1)//30]+=cents(i['amount_cents'])
    net=inflows-outflows
    result.update(b_cash_flow_ratio=ratio(inflows.sum(),outflows.sum()),b_mean_net_cash_flow_cents=float(net.mean()),b_cash_flow_variability_cents=float(net.std(ddof=1)),b_negative_cash_flow_frequency=float((net<0).mean()),b_cash_reserve_coverage=ratio(bal,outflows.mean()),b_mean_monthly_inflows_cents=float(inflows.mean()))
    return result


def amount_cents(v,unit):
    factor=100 if unit=='euro' else 1
    return int((Decimal(str(v))*factor).quantize(Decimal('1'),rounding=ROUND_HALF_UP))


def access_token():
    token = os.environ.get('BOC_ACCESS_TOKEN')
    if token:
        return token
    client_id, secret = os.environ.get('BOC_CLIENT_ID'), os.environ.get('BOC_CLIENT_SECRET')
    if not client_id or not secret:
        raise ValueError('Set BOC_CLIENT_ID and BOC_CLIENT_SECRET for the app that owns the subscription')
    response = requests.post(BASE + '/oauth2/token', data={
        'grant_type': 'client_credentials',
        'scope': 'TPPOAuth2Security',
        'client_id': client_id,
        'client_secret': secret,
    }, timeout=30, allow_redirects=False)
    response.raise_for_status()
    return response.json()['access_token']


def fetch(config, as_of=None):
    c=config['boc']; sub=os.environ.get('BOC_SUBSCRIPTION_ID')
    if not sub: raise ValueError('Set BOC_SUBSCRIPTION_ID to the active sandbox subscription')
    unit=c['amount_unit'];
    if unit not in ('euro','cent'): raise ValueError('Verify amount units and choose euro or cent')
    def get(path,params=None):
        headers={'Authorization':f'Bearer {token}','subscriptionId':sub,'journeyId':str(uuid.uuid4()),'timeStamp':str(int(time.time() * 1000)),'Accept':'application/json','Content-Type':'application/json'}
        headers['originUserId'] = os.environ.get('BOC_ORIGIN_USER_ID') or '999999'
        res=requests.get(BASE+path,headers=headers,params=params,timeout=30,allow_redirects=False); res.raise_for_status(); return res.json(parse_float=Decimal)
    account_ids = os.environ.get('BOC_ACCOUNT_IDS')
    accounts = [part.strip() for part in account_ids.split(',') if part.strip()] if account_ids else c['account_ids']
    if not accounts or len(set(accounts))!=len(accounts): raise ValueError('Provide unique authorised account IDs for this buyer')
    token = access_token()
    today = as_of or assessment_day()
    start = today - timedelta(days=90)
    transactions=[]; balances=[]; complete=True; limit=int(c.get('max_count',1000));
    if limit<=0: raise ValueError('max_count must be positive')
    for acct in accounts:
        prefix='/v1/accounts/'+quote(str(acct),safe='')
        b=get(prefix+'/balance');
        if isinstance(b, dict): b = [b]
        if not isinstance(b,list): raise ValueError('Unexpected balance response')
        matches=[a for a in b if str(a.get('accountId'))==str(acct) and a.get('currency')=='EUR']
        if len(matches)!=1: raise ValueError('Expected one authorised EUR account balance')
        avail=[a['amount'] for a in matches[0]['balances'] if a['balanceType']=='AVAILABLE']
        if len(avail)!=1: raise ValueError('Available balance missing')
        balances.append(amount_cents(avail[0],unit))
        # Request 30-day chunks to reduce truncation risk. A saturated response is not complete.
        seen=set()
        for offset in (0,30,60):
            s=start+timedelta(days=offset); e=s+timedelta(days=29)
            raw=get(prefix+'/statement',{'startDate':s.strftime('%d/%m/%Y'),'endDate':e.strftime('%d/%m/%Y'),'maxCount':limit})
            if str(raw['account']['accountId'])!=str(acct) or raw['account'].get('currency')!='EUR': raise ValueError('Unexpected account or currency')
            items=raw['transaction']; complete=complete and len(items)<limit
            for tr in items:
                tid=tr.get('id');
                if not tid or tid in seen: raise ValueError('Missing or repeated transaction ID')
                seen.add(tid)
                v=tr['transactionAmount'];
                if v.get('currency')!='EUR': raise ValueError('Non-EUR transaction')
                when=datetime.strptime(tr['postingDate'],'%d/%m/%Y').date()
                if not s<=when<=e: raise ValueError('Transaction date outside requested interval')
                direction=tr.get('dcInd'); amount=amount_cents(v['amount'],unit)
                if amount<0: raise ValueError('Signed transaction amounts need verified direction convention')
                transactions.append({'date':str(when),'direction':direction,'amount_cents':amount})
    # True only after caller has checked that the sandbox contains the requested history
    # and account-to-company matching, and there is no other server-side truncation.
    complete=complete and c.get('history_coverage_verified',False)
    return {'sample_id':config['sample_id'],'buyer_id':config['buyer_id'],'as_of':str(today),'boc':{'available_balance_cents':sum(balances),'window_days':90,'complete':complete,'transactions':transactions}}


if __name__=='__main__': run_cli('boc',features,fetch)
