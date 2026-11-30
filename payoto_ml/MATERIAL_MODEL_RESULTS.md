# Material-lateness model (`material_30d`)

This is the model the app uses to decide on a quote when its file is present. **No model file is published**
(see [models/public/README.md](models/public/README.md)): the training data licences do not all allow it. The
results below were measured on the model before the files were removed. To get it back, train it with
`python payoto_ml/train_material.py --days 30 --export` after fetching the datasets. It predicts whether an invoice will still be
unpaid 30 days after its due date. It replaces the v2 "paid at least one day late" models for decisions,
because an audit and a demo test showed those scores follow the calendar and not the buyer.

## Why the v2 models could not decide

- On HighRadius, "late" is mostly a slip of one or two days, driven by the weekday the invoice falls due.
  The same model ranks lateness over 5 days at AUC 0.74.
- The score of one buyer moved from 0.25 to 0.63 depending on the weekday of the quote.
- 16% of Montgomery test invoices were already paid when scored, which lifted its ROC-AUC by 0.03.

## What changed (`train_material.py`)

1. Label: not fully paid 30 days after the due date. The payment date comes from the raw download.
2. Invoices already paid at the assessment date are dropped.
3. Calendar features are removed (due weekday, day of month, payment-run day).

Fixed LightGBM parameters, no tuning. Chronological split, as in `tune_v2.py`. One pooled model is
trained on the training periods of three sources and exported.

## Results on the test periods (pooled model)

| Dataset | Test rows | 30+ days late | AP | ROC-AUC | Baseline ROC-AUC | ROC-AUC, unseen buyers |
|---|---|---|---|---|---|---|
| highradius2020_dense | 4,812 | 1.1% | 0.480 | 0.898 | 0.795 | 0.759 (112 rows) |
| montgomery | 6,654 | 6.0% | 0.113 | 0.717 | 0.532 | too few rows |
| zaragoza | 10,386 | 9.7% | 0.513 | 0.842 | 0.666 | 0.670 (238 rows) |

The baseline is one rule: the buyer's mean days late on past invoices. 79 Zaragoza rows (0.2%) were
dropped because the stored snapshot predates the committed converter. Reports for 5, 15 and 30 day
labels are in `material_*d.report.json`.

Calibration on the three test periods together:

| Score | Invoices | Share 30+ days late |
|---|---|---|
| under 0.02 | 8,157 | 0.5% |
| 0.02 to 0.05 | 4,384 | 3.1% |
| 0.05 to 0.15 | 6,462 | 7.5% |
| 0.15 to 0.40 | 2,159 | 18.4% |
| 0.40 and over | 690 | 58.6% |

## How the app decides (`backend/app/decisioning/v2_score.py`)

On a quote that passed the other rules, in this order:

0. No model file at all (the public copy): the AI check is off. `decision_data.lateness_model` is
   `{"mode": "off", "reason": "MODEL_NOT_INCLUDED"}`, the rules and the price apply, and steps 1 to 5 are skipped.
1. No score (a file that fails its integrity check, or a failing library): review.
2. Overdue rule: the buyer has an unpaid invoice more than 30 days overdue. Verdict: review.
3. High risk, score at or above 0.15: refused.
4. Medium risk, score from 0.05 to 0.15: the price goes up by 2% a year. With
   `PAYOTO_ML_V2_MEDIUM_ACTION=review` it waits for review and the price is not changed.
5. Low risk, below 0.05: the normal price.

The bands follow the calibration table and can be moved with `PAYOTO_ML_V2_MEDIUM` and
`PAYOTO_ML_V2_HIGH`. `PAYOTO_ML_V2=shadow` shows the score and changes nothing.

## Limits

- Licences of the training data: HighRadius none, Montgomery County not stated, Zaragoza text not read
  (see [EXTERNAL_SOURCES.md](EXTERNAL_SOURCES.md)). This is why no model file is published.
- Trained on a US corporate ledger of unknown licence (HighRadius), a US county and a Spanish city.
  It has never seen a Jinius or Cypriot buyer. Transfer is untested.
- The demo feeds it the synthetic demo history (`PAYOTO_ML_V2_HISTORY=demo`, the default). The Jinius
  sandbox holds only our own test invoices: on those, the hero invoice scores 0.058 (review) and a buyer
  with two invoices scores 0.44 (refuse).
- The score alone does not flag a buyer whose payments turned bad recently after a long clean record:
  Magics City Services scores 0.034. The overdue rule catches that case, not the model.
- It reacts to unusual terms: Magics Fresh Market scores 0.009 on its usual 60-day terms and 0.063 on
  30-day terms, which makes the second Medium risk.
- No demo buyer reaches the refuse band.
