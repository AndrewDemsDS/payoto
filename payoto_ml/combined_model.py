"""Model 3: combined Jinius and BoC features, joined for the same authorised buyer."""
from datetime import timedelta
import numpy as np
import jinius_model as jinius
import boc_model as boc
from model_common import assessment_day, day, ratio, run_cli


def features(row):
    jf=jinius.features(row); bf=boc.features(row)
    t=day(row['as_of']); p=row['jinius']['payables']; r=row['jinius']['receivables']
    bal=bf['b_available_balance_cents']; inflows=bf['b_mean_monthly_inflows_cents']
    dates_known=all(i.get('due_date') for i in p+r)
    due30=sum(i['outstanding_cents'] for i in p if i.get('due_date') and day(i['due_date'])<=t+timedelta(days=30))
    incoming30=sum(i['outstanding_cents'] for i in r if i.get('due_date') and t<=day(i['due_date'])<=t+timedelta(days=30))
    return {**jf,**bf,
        'c_cash_to_invoice_debt':ratio(bal,jf['j_outstanding_payables_cents']),
        'c_short_term_cash_coverage':ratio(bal,due30) if dates_known else np.nan,
        'c_projected_invoice_coverage':ratio(bal+incoming30,due30) if dates_known else np.nan,
        'c_debt_to_monthly_inflow':ratio(jf['j_outstanding_payables_cents'],inflows)}


def fetch(config):
    if config.get('buyer_account_mapping_verified') is not True: raise ValueError('Confirm that the Jinius entity and BoC accounts belong to the same buyer')
    as_of = assessment_day()
    j = jinius.fetch(config, as_of)
    b = boc.fetch(config, as_of)
    return {**j,'boc':b['boc']}


if __name__=='__main__': run_cli('combined',features,fetch)
