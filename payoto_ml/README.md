# PAYOTO: three source-specific credit-risk models

Read-only prototype; no loan approvals, money movement, or autonomous financing. The models estimate late-payment risk, **not regulatory probability of default**. A bank policy engine and human approval remain separate. No real API credentials are included.

## Trained models are not published

No model file (`*.joblib`) and no model card is included in this repository. The public datasets used for training
do not all allow redistribution of derived models: the HighRadius extracts have no release or licence from
HighRadius (the Kaggle and GitHub licence labels were added by uploaders and are not grants), and the Zaragoza
and Montgomery County terms were not read in full or are not stated. Training your own model from the open
datasets is allowed by their terms where a licence is stated (see [EXTERNAL_SOURCES.md](EXTERNAL_SOURCES.md)).
Without a model file the backend runs on the bank's rules and price only, and reports
`lateness_model: {"mode": "off", "reason": "MODEL_NOT_INCLUDED"}` ("AI late-payment check: not included in this
copy"). The results below are the numbers the team measured on the models before they were removed.

## Run immediately (synthetic data)

To train on PAYOTO’s invoice-history fixture and a simulated BoC ledger, use [the generated dataset and regeneration guide](SYNTHETIC_DATA.md). The commands below run the original standalone smoke demo.

Python 3.10+ recommended. From this directory:

```bash
python -m pip install -r requirements.txt
python jinius_model.py demo --algorithm tree
python boc_model.py demo --algorithm tree
python combined_model.py demo --algorithm tree
```

Use `--algorithm all` to run a shallow decision tree, random forest, and histogram gradient boosting on the same chronological split. Each script defaults to `tree`. `--output model.joblib` saves a model (with algorithm suffixes when using `all`). `--export-snapshots demo.json` writes the synthetic snapshots; every script uses the same fixed seed and rows. These runs show pipeline functionality only; synthetic test scores do not validate real-world predictive performance.

## Data access (sandbox only)

Copy `config.example.json` to `config.json` in this directory. Run the commands below from `payoto_ml`. Fetch commands load the ignored repository-root `.env`; existing environment variables take precedence. Set `PAYOTO_BUYER_ID` to the internal buyer ID or set `buyer_id` in the config. Keep credentials and extracted records private.

### Jinius

Fetch uses PAYOTO's per-company credentials, such as `JINIUS_BAKERY_CLIENT_ID` and `JINIUS_BAKERY_CLIENT_SECRET` for `biz_bakery`. The other prefixes are `MARKET`, `MILL` and `CITY`. If neither company-specific value is set, the adapter uses `JINIUS_CLIENT_ID` and `JINIUS_CLIENT_SECRET`. Those credentials must belong to the configured buyer. The client obtains an OAuth token and reads the paginated ERP v3 payable and receivable lists. Jinius's own Swagger v3 document, which is not redistributed here, describes both responses.

The adapter includes Approved, InReview and Paid EUR invoices. It converts `totalAmount` to cents, subtracts linked credit notes in Created status, and counts only Completed payments against the adjusted balance. Voided credit notes have no effect. For fully paid invoices without active credits, it uses the latest completed `invoicePaymentDate` when all payment dates are present. This date comes from Jinius and may be a manual entry. For invoices with active credits, the full-payment date remains missing because the latest payment date alone does not establish when the adjusted balance reached zero. The fetch stops if a linked credit note is missing or if the resulting balance disagrees with the invoice status.

```bash
python jinius_model.py fetch --config config.json --output jinius_snapshot.json
python jinius_model.py features --input jinius_snapshot.json --output jinius_features.csv
```

### Bank of Cyprus

Official guide: https://developer.bankofcyprus.com/docs/how-to-test-our-apis

Set `BOC_CLIENT_ID`, `BOC_CLIENT_SECRET` and `BOC_SUBSCRIPTION_ID` for the app with the active sandbox subscription. You can supply a valid `BOC_ACCESS_TOKEN` instead of the app credentials. Set `BOC_ACCOUNT_IDS` to a comma-separated list of the buyer's authorized EUR account IDs or fill in `boc.account_ids` in the config. The balance and statement APIs return euros in the documented sandbox examples. The script reads the available balance and the previous 90 days of statements in 30-day chunks. Unknown debit or credit directions and potentially truncated statements leave cash-flow features missing. Set `history_coverage_verified` only after checking account ownership and the statement history. Transfers between the buyer's accounts may inflate gross cash flows.

```bash
python boc_model.py fetch --config config.json --output boc_snapshot.json
python boc_model.py features --input boc_snapshot.json --output boc_features.csv
```

The official sample includes 2024 statement dates; the live script requests the current 90-day history. If the sandbox only has older seeded transactions, do not claim zero transactions means genuine zero activity. Use the bank's test dates in Postman to inspect that data; historical snapshots need balances from the corresponding time, not today's balance. The current balance can support a current assessment. Historical training needs the bank balance available at each assessment date.

### Combined

Verify the company-to-account association, then set `buyer_account_mapping_verified` true in config. The same buyer ID is used for both APIs. The combined model uses both feature sets plus short-term cash coverage, cash-to-invoice-debt, projected coverage, and debt-to-monthly-inflow. Expected collections are not guaranteed cash.

```bash
python combined_model.py fetch --config config.json --output combined_snapshot.json
python combined_model.py features --input combined_snapshot.json --output combined_features.csv
```

## Training on historical observations

All scripts take the same canonical JSON array (one object per invoice assessment) with only the required feature sources and the common outcome. See `snapshot.example.json`. Canonical amounts are integer EUR cents. `as_of` is the snapshot assessment date; transaction history ends the day before. All invoice amounts and statuses must be what was known at assessment, not today's values copied backwards. Use approved/paid, valid invoices only. Avoid duplicate rows, avoid counting own-account transfers as operating activity if identifiable, and exclude future events. If exact as-of chronology cannot be reconstructed, collect snapshots prospectively instead. The live `fetch` command creates a single **unlabelled** snapshot, not training data.

Training labels: `outcome.due_date`, `outcome.observed_until` (first date on which the mature outcome was reliably known), `outcome.fully_paid_date` (null only if reliably known to be unpaid at the observation cutoff). Use only invoices with observed outcomes; unknown outcomes must be omitted rather than encoded as null paid dates. `Y=1` if not fully paid by the due date; `Y=0` otherwise. **The BoC-only model uses only BoC features, but it still needs reliable invoice outcomes from Jinius or independently matched settlement records to learn the same target.** Outcomes are never features.

```bash
python jinius_model.py train --input historical_snapshots.json --algorithm all --output jinius.joblib
python boc_model.py train --input historical_snapshots.json --algorithm all --output boc.joblib
python combined_model.py train --input historical_snapshots.json --algorithm all --output combined.joblib
python combined_model.py score --input combined_snapshot.json --model-file combined_tree.joblib
```

Use exactly the same labelled sample IDs and time range for comparing the three data sources. The training code uses a chronological holdout with a purge of labels unavailable at the start of testing. It reports ROC-AUC, average precision, Brier score, precision and recall at a demonstration threshold of 0.5. It does not tune thresholds, calibrate probabilities, or separately validate unseen buyers. Do these before any real pilot; avoid selecting a winning model and reporting the same holdout as an unbiased final test. Small data checks are minimum demo guards, not statistical guarantees. Missing values are imputed on training only; inference conservatively returns REVIEW_MISSING_DATA when a trained input is missing. In some cases, such as a company with no debts, a ratio is undefined and causes review; this is intentional conservative behavior and can be improved with a separately validated missingness policy. Load only trusted joblib files.

## Integration

`features(row)` is available in each script. `score` returns a raw, uncalibrated risk estimate (or missing-data review), not an eligibility verdict. Keep invoice verification, exposure limits, duplicate financing prevention, fincrime alerts, expected-loss/economics and financing option search in the decisioning engine. Never convert late-payment risk to probability of default or use synthetic model probabilities for actual lending. The research scorer is separate from the backend's `QuoteRequest` / `Decision` contract. The backend still uses its fixed demo rate.

## Model tuning

Run from the repository root. The workflow evaluates 31 configurations per source across logistic regression, decision tree, random forest, and histogram gradient boosting. It selects by mean average precision across three chronological validation folds, with lower Brier score as the tiebreaker. Each split excludes training labels unavailable at the evaluation start. The final report compares the selected configuration with a class-prior baseline and the existing shallow tree.

```bash
python payoto_ml/tune_models.py --input payoto_ml/synthetic_snapshots.json --output payoto_ml/tuning.synthetic-report.json
```

The checked-in [synthetic tuning report](tuning.synthetic-report.json) has 67 holdout rows with repeat buyers. Logistic regression improved the Jinius holdout average precision from 0.682 to 0.811. The validation-selected BoC and combined configurations scored below their existing trees on the holdout. The benchmark uses imputation. The existing strict scorer had complete inputs on 24 of 67 holdout rows for Jinius and combined, and 67 of 67 for simulated BoC.

## External datasets and benchmark

| Source | What it can test | Limits |
| --- | --- | --- |
| [DataBrighten CC0 synthetic invoices](https://databrighten.com/datasets/invoices/) | Invoice-history feature extraction and transfer across two independently generated datasets. The 1,000-row USD CSV includes issue, due and full-payment dates. | One seller’s fictional customers with no bank data. |
| [Barnet Council invoices, UK](https://open.barnet.gov.uk/dataset/financial-invoices-late-payments-2g58n) | Recalculate days late from real invoice due and payment dates. The publisher lists Open Government Licence v3. | The inspected December 2025 to May 2026 workbook has 954 fully paid invoices and all are late. The companion CSV gives annual aggregates. |
| [Checkbook L.A.](https://controllerdata.lacity.org/d/pggv-e4fn), CC BY 4.0 | Real invoices with invoice date, contractual due date, dated payments, vendor and paying department. FY2025 city departments: 67,860 on time, 4,687 late, with partial payments and credit notes. | A public buyer paying vendors. Unpaid invoices are absent until paid. LADWP due dates are placeholders. See [dataset research](DATASET_RESEARCH.md). |
| [Sage invoice research, UK](https://cms.smartdatafoundry.com/wp-content/uploads/2022/11/221103-late-and-slow-payments-part-one-Final59.pdf) | A potential research-access route for anonymised SME invoice records with issue, due, and payment dates. | The public report provides findings. Access to row-level data has not been confirmed. Smart Data Foundry, which held the Sage data, entered administration on 28 Aug 2026. |
| [Australian Payment Times Reports Register](https://register.paymenttimes.gov.au/data.html) and [UK Payment Practices](https://www.gov.uk/check-when-businesses-pay-invoices) | Compare aggregate payment timing and stress-test plausible late-payment rates. | Company-period reports cannot serve as invoice-level labels. |
| [Czech Financial dataset at CTU](https://relational.fel.cvut.cz/dataset/Financial) | Candidate for testing balance and transaction feature reconstruction. | Bank histories have no linked B2B invoice outcomes. Loan labels represent a different target. |

Download the [1,000-row DataBrighten CSV](https://databrighten.com/files/invoices/invoices-1000.csv) and run from the repository root.

```bash
python payoto_ml/benchmark_public_invoices.py --public-csv invoices-1000.csv --training payoto_ml/synthetic_snapshots.json
```

The transfer test fits on all 308 PAYOTO fixture assessments and evaluates on the 1,000 independent external rows. It reconstructs each buyer’s seller-visible history at invoice issue and uses six features measured as counts, days, or within-currency ratios. The test excludes raw currency amounts, receivables, and bank features. The benchmark imputes missing features, with all six available in 862 test rows. The late rate and baseline average precision were 0.361. The tree, random forest, boosting, and logistic models scored between 0.345 and 0.358 average precision. This test measures transfer under a change in synthetic data and invoice coverage. The tested CSV SHA-256 is `a212f316e8037a20daa3b971a7a3b11173a2c6dbc94b24c029567458ed653d33`.

Validating the combined model requires lawful access to the same buyers’ dated invoice outcomes and contemporaneous account balances and transaction histories. Joining unrelated public invoice and bank records would create artificial outcomes for the bank features.

### HighRadius invoice benchmark

Download the [pinned public CSV mirror](https://github.com/Lavanya-2702/invoice-payment-forecasting/blob/1873cf1eeee530ae92b93d2665ab79644b60356f/dataset_project.csv) and run from the repository root.

```bash
python payoto_ml/benchmark_highradius.py --csv dataset_project.csv --output payoto_ml/benchmark.highradius-report.json
```

The mirror contains 50,000 rows. After removing 1,161 exact duplicates, 9,681 invoices had no clearance date. Of those, 9,287 were due by the latest recorded clearance date. The open rows are a hidden test split, not unpaid invoices: all 10,000 `isOpen=1` rows were posted on or after 2020-02-27, while only 3 cleared rows were posted that late and clearing continues to 2020-05-22. They stay unlabeled. The benchmark also excludes 779 cleared rows with unsupported document types or inconsistent assessment dates. The resulting 38,379 invoices form an observed-clearance cohort. The data comes from HighRadius intern projects. HighRadius has published no release or license, and the Kaggle license labels were added by uploaders, so reuse permission is unknown. See [dataset research](DATASET_RESEARCH.md). The repository contains the benchmark script and aggregate results only, no HighRadius data and no model trained on it.

The benchmark approximates assessment using the latest of document creation, posting, and baseline dates. It builds buyer history from invoices both due and cleared before assessment. The final time block is held out, and training excludes invoices whose outcomes were unavailable at the cutoff. A second test excludes selected buyers entirely from model fitting, while allowing use of their own history if it was available before assessment. Only eight rows in that test had no known prior buyer history.

| Model | Later-period AP | Later period, unseen buyers AP |
| --- | ---: | ---: |
| Smoothed buyer-history baseline | 0.700 | 0.649 |
| Logistic, buyer history | 0.698 | 0.669 |
| Logistic, buyer history plus calendar | 0.739 | 0.727 |
| Histogram boosting, buyer history plus calendar | 0.757 | 0.684 |
| Random forest, buyer history plus calendar | 0.769 | 0.644 |
| Logistic scorecard with feature bands, buyer history plus calendar | 0.729 | 0.674 |

Every model returned a score for all 5,950 and 566 labeled test invoices respectively. Buyer history was available for 5,896 and 558. The models can use a fallback when history is missing. Coverage on an operational invoice stream is still unknown.

The test has 5,950 later-period invoices and 566 later-period invoices in the unseen-buyer holdout. Calendar features use time to due date and day of week. This evaluation covers a subset of Jinius-style features on an observed-clearance dataset. It does not measure accuracy on open invoices, validate BoC features, or change PAYOTO quote decisions. See the [full report](benchmark.highradius-report.json) for ROC-AUC, Brier scores, and the file hash.
