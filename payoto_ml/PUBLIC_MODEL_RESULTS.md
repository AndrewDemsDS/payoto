# Jinius models on public invoice data (2026-11-28)

The model files named below (`*.joblib`) and their cards are **not published**: the datasets' licences do not all allow it
(status per dataset in [EXTERNAL_SOURCES.md](EXTERNAL_SOURCES.md)). The scores are the measured results; to reproduce them,
fetch the datasets and train, see [models/public/README.md](models/public/README.md).

Each dataset is converted to Jinius snapshots with `public_to_snapshots.py` (sources and hashes in [EXTERNAL_SOURCES.md](EXTERNAL_SOURCES.md)), then ranked with `rank_models.py` on the chronological split from `model_common.train`: the last quarter of assessment dates is the test period, and training drops outcomes not yet known when it starts. Features are `features_v2.py`: the 10 production Jinius features plus signed payment delay, recency, same-supplier history, due-weekday history and issue-date lag. Hyperparameters are fixed and were not tuned on the test period.

Baseline is the buyer's historical late share. AP depends on the late share, so use ROC-AUC to compare datasets.

| Dataset | Due date | Test rows | Late | Baseline AP | Best AP (model) | ROC-AUC |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| HighRadius second extract, up to 40 assessments per buyer per month | contractual | 4,825 | 47% | 0.713 | 0.884 (top-3 average) | 0.883 |
| HighRadius mirror, same sampling | contractual | 4,215 | 47% | 0.669 | 0.874 (CatBoost) | 0.877 |
| HighRadius second extract, every invoice | contractual | 7,262 | 39% | 0.395 | 0.840 (XGBoost) | 0.861 |
| HighRadius mirror, every invoice | contractual | 6,227 | 39% | 0.384 | 0.828 (top-3 average) | 0.853 |
| Montgomery County | invoice + 30 days | 7,896 | 30% | 0.283 | 0.724 (top-3 average) | 0.819 |
| Zaragoza | registration + 30 days | 10,727 | 24% | 0.441 | 0.634 (top-3 average) | 0.780 |
| Baton Rouge | invoice + 30 days | 6,942 | 22% | 0.232 | 0.480 (top-3 average) | 0.772 |
| ACT | received + 30 days | 5,078 | 6.5% | 0.089 | 0.178 (extra trees) | 0.714 |
| LA city departments | contractual | 6,382 | 5% | 0.082 | 0.150 (top-3 average) | 0.761 |
| IBM sample (synthetic) | contractual | 532 | 28% | 0.637 | 0.682 (logistic) | 0.841 |

Findings:

- The v2 features carry the gain. On HighRadius the production feature set with gradient boosting scores 0.75 to 0.80 AP; v2 scores 0.87 to 0.88. The strongest features are the buyer's late share on invoices due the same weekday, days to due, issue-to-payment lag against the term, and the same-supplier late share.
- Gradient boosting (LightGBM, CatBoost, XGBoost, HistGB) leads on most datasets, within about 0.01 AP of each other. Forests are close. Logistic regression and the MLP trail. On small or low-late-rate sets (IBM, ACT) simpler models do as well or better.
- How the assessments are sampled changes AP. Capping assessments per buyer per month gives small buyers equal weight and a 47% late share. Scoring every invoice lets large buyers dominate and drops AP to 0.83 to 0.84.
- Public buyers are departments of one government, so the unseen-buyer columns are mostly empty or small. Results for unseen buyers are in the `rank_models.py` output.

Limits: due dates are derived for Montgomery, Zaragoza, Baton Rouge and ACT, so their labels mean "paid within 30 days", not contractual lateness. Paid-only sources drop invoices still unpaid at the cutoff; targets stop 90 days before it to limit that bias. No bank (BoC) features: these sources have none. Receivables are empty. HighRadius reuse permission is unknown, so models trained on it are not published.

`issue_date` on snapshot entries is new. The Jinius API returns `issueDate`, but `jinius_model.normalize_invoice` does not yet keep it, so production snapshots would need that field before the issue-lag features work there.

## Tuning on a validation period (tune_v2.py)

Random search per model family (LightGBM 40 configs, XGBoost 25, CatBoost 12, HistGB 20), scored on a validation block made of the last quarter of the training dates, with labels not yet observable at its start purged. The winner is refit on the full training period and scored once on the test period. Full parameters are in [tune_v2.report.json](tune_v2.report.json).

| Dataset | Untuned best AP | Selected by validation | Validation AP | Test AP | Test ROC-AUC | Tuned ensemble test AP |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| HighRadius second extract, sampled | 0.884 | LightGBM | 0.877 | 0.881 | 0.881 | 0.885 |
| HighRadius mirror, sampled | 0.874 | XGBoost | 0.881 | 0.873 | 0.876 | 0.873 |
| HighRadius second extract, every invoice | 0.840 | XGBoost | 0.843 | 0.841 | 0.863 | 0.842 |
| Montgomery County | 0.724 | CatBoost | 0.729 | 0.722 | 0.818 | 0.726 |
| Zaragoza | 0.634 | LightGBM | 0.634 | 0.635 | 0.783 | 0.637 |

Tuning moves test AP by at most 0.003. Validation and test AP agree within 0.01, so the scores are not overfit to the test period, and these features are close to their ceiling. Reaching 0.90 needs more information per invoice (for example dispute flags, approval dates, remittance or bank data), not more tuning.
