# Decision model: how it is wired

Written on 28 Nov 2026 for the people working on `backend/app/decisioning/` and `payoto_ml/`.

**What this public copy includes.** The rules, the dynamic price and the wiring for an AI late-payment
check are all here. **No trained model file is included**: the models we tried were trained on public
datasets with unclear reuse terms, so they are not published. Without a model file the check is
off: the quote shows "AI late-payment check: not included in this copy" (`MODEL_NOT_INCLUDED`), and the
price and the verdict come from the rules alone. To get a model, run the scripts in `payoto_ml/` on
data you are allowed to use (see `payoto_ml/README.md`), put the `.joblib` file and a `MANIFEST.json`
with its SHA-256 in `payoto_ml/models/public/`, and point `PAYOTO_ML_V2_MODEL` at it. The notes
below describe the system as it ran with a model; read them with that in mind.

> **Update 28 Nov, night: the rate is dynamic (`backend/app/decisioning/pricing.py`).** Worked out again on every
> quote: `max(agreed rate, bank base + buyer's record) + term`. Bank base `PAYOTO_BASE_RATE_BPS` (default 300,
> illustrative). Buyer's record: 200 bps when it pays on time, plus 15 bps per day its payments of the last 90
> days ran late beyond 5 days, capped at 600 (no history: 400). Term: 25 bps per started 30 days beyond 60.
> The parts are in `decision_data.pricing` and shown under "Why this price". Fresh Market at 60 days is still
> 5.00%; City Services 8.65%; Seaview Bay Hotel 8.85%. `PAYOTO_RATE_MODE=agreed` switches it off;
> `PAYOTO_ANNUAL_RATE_BPS` still fixes one rate for everyone. The model's Medium surcharge is added on top.
>
> **Update 28 Nov, later: the deciding model is now `material_30d`, with an overdue rule.** The
> first model's score followed the weekday (the hero invoice scored 0.25 on a Monday and 0.63 on a
> Sunday, which is Medium at 0.55), so it was retrained for "not fully paid 30 days after the due date" without
> calendar features (`payoto_ml/train_material.py`, results and limits in `payoto_ml/MATERIAL_MODEL_RESULTS.md`).
> Defaults are now Medium from 0.05 and High from 0.15, from the model's calibration. New rule before the risk
> level: a buyer with an unpaid invoice more than 30 days overdue waits for review (`BUYER_OVERDUE_NOW`).
> `PAYOTO_ML_V2_MEDIUM_ACTION=review` makes Medium wait for review instead of costing more. The model reads the
> synthetic demo history by default (`PAYOTO_ML_V2_HISTORY=demo`; `jinius` reads the live invoices). A wiring bug
> is fixed: the financed invoice now names its supplier by VAT number, as history does. Demo buyers: Fresh Market
> at 60 days 0.9% Low; City Services and the new Seaview Bay Hotel wait for review on the overdue rule. The
> numbers in the note below (0.55, 0.75, Market 0.42, City 0.48) describe the earlier model.
>
> **Update 28 Nov evening: the v2 model now decides .** `PAYOTO_ML_V2` = `decide` (default) |
> `shadow` (watch only) | `off`. After the rules say ELIGIBLE, `v2_score.decide(...)` turns the score into a risk level:
> **Low** (< `PAYOTO_ML_V2_MEDIUM`, default 0.55) normal price · **Medium** (< `PAYOTO_ML_V2_HIGH`, default 0.75) price
> + `PAYOTO_ML_V2_EXTRA_BPS` (default 200 = 2%/year) · **High** refused (`HIGH_LATE_PAYMENT_RISK`). Score not available →
> REVIEW_REQUIRED (`RISK_CHECK_UNAVAILABLE`). Demo buyers score Low (Market 0.42, City 0.48), so hero numbers are
> unchanged. The UI shows "Late-payment risk (AI model): Low · normal price". The Docker image has no model files, so it shows the check as off. If a model misbehaves, set `PAYOTO_ML_V2=shadow` (watch only) or `off` and restart.

## 1. When it runs

Only on **`POST /api/v1/receivables/{id}/quote`**: a holder asks the bank to pay part of an e-cheque early
("See the price" in the UI). It does not run for passing pieces, debt circles, settlement, the network map, or
e-cheques without a trusted big buyer (those are refused earlier with `BUYER_NOT_IN_PROGRAMME`).

The result is stored on the quote (`store.quotes[id]`) and shown in two places:
- business price card: verdict badge + "Bank decision" box under Details (`frontend/src/Business.jsx` → `Decision.jsx`)
- bank request list: same badge and box (`GET /api/v1/bank/funding-queue` returns `decision_data`)

## 2. Pipeline (`backend/app/core/service.py` → `create_quote`)

| Step | Code | What it does | Can change the verdict? |
|---|---|---|---|
| 1 Evidence | `core/quote_data.py` `evidence(buyer, as_of, demo_history)` | Buyer's paid-invoice history (`PaymentRecord` list; live: Jinius `list_invoices(..., "payable", status="Paid")`; mock: `store.buyer_history`), BoC balance check. Returns `(records, evidence)` | no |
| 2 Rules | `decisioning/service.py` `quote(QuoteRequest) -> Decision` | Ordered rules: due/overdue → REJECT; over limit left → REJECT; rate = `PAYOTO_ANNUAL_RATE_BPS` else `buyer_rate_bps` (programme) else 500; discount = `discount_cents(face, rate, days)`; no positive proceeds → REJECT; no history → REVIEW_REQUIRED; else ELIGIBLE | **yes, this is the decision** |
| 2b Bank check | `create_quote` | `evidence.bank_error` and ELIGIBLE → REVIEW_REQUIRED | yes |
| 3 Older ML check | `decisioning/lateness.py` `apply_lateness_policy(...)` | Logistic JSON model (`payoto-history-calendar-logistic-v1`). `PAYOTO_ML_MODE` off (default) / shadow / veto. Writes `evidence.lateness_model` when on | only in `veto` |
| 4 v2 model | `decisioning/v2_score.py` `annotate(evidence, buyer, seller, invoice_number, amount_cents, due, as_of)` | v2 model, **watch only**. Writes `evidence.lateness_model` | **never** |
| 5 Store | `create_quote` | Quote dict incl. `verdict, rate_bps, discount_cents, proceeds_cents, reasons, decision_data=evidence` | none |

Contract between core and rules: `backend/app/contracts.py` (`QuoteRequest`, `PaymentRecord`, `Decision`). Change
it with care: both the core and the rules depend on it.

## 3. The v2 integration (`backend/app/decisioning/v2_score.py`)

1. **Switch:** `PAYOTO_ML_V2` = `shadow` (default) | `off`. Skips if `off` or if step 3 already wrote
   `evidence["lateness_model"]` (the older configured check wins).
2. **Model file:** `PAYOTO_ML_V2_MODEL`, default `payoto_ml/models/public/material_30d.joblib` (not included in
   this copy: you train it). If the file is absent the check is off and nothing else changes. SHA-256 must match
   `payoto_ml/models/public/MANIFEST.json` before `joblib.load` (pickle). Loaded once (`lru_cache`).
3. **Snapshot** (`snapshot(...)`), the format `payoto_ml/snapshot.example.json` / `features_v2.v2` expect:
   - `jinius.payables`: the buyer's invoices as buyer, from Jinius-shaped documents (live: Jinius API, statuses Paid +
     Approved, up to 20 pages each; mock: `app.core.history.load_history()` invoices with `recipientOrgId == buyer`).
     Each: `invoice_id, amount_cents, paid_cents, outstanding_cents, issue_date, due_date, fully_paid_date,
     counterparty_id` as known on `as_of` (payments after `as_of` ignored). Sorted by issue date.
   - **the financed invoice is appended last** (unpaid, issue = as_of, due = receivable due), as the model was trained.
   - `jinius.receivables`: the buyer's invoices as seller (same shape).
4. **Score:** the project's own `features_v2.v2` + `model_common.features_table`, reindexed to `art["columns"]`,
   `art["model"].predict_proba(X)[0, 1]`.
5. **Output:** `evidence["lateness_model"] = {"mode": "shadow", "source": "v2", "model": "<file stem>", "score": float,
   "history_count": int}`; on any exception `{"mode", "source", "model", "error": "ML_SCORE_UNAVAILABLE"}`. Never raises.
6. **UI:** `frontend/src/Decision.jsx` prints "Late-payment score (a guide): NN% · watch only"; no
   threshold shown when absent; "not available" on error.

Dependencies (in `backend/requirements.txt`): `lightgbm`, `joblib`, `scikit-learn`, `numpy`, `pandas`, `requests`
(`jinius_model.py` imports it). The model was saved with scikit-learn 1.8; newer versions warn
(suppressed) but work.

## 4. Known limits

- Scores are **not sharp or calibrated**: on demo data Fresh Market 0.42 vs City Services 0.48. Trained on public
  non-Jinius data; a person must approve. Present it as a guide / early risk signal.
- **Not run live.** The first live quote makes extra Jinius list calls (Paid + Approved pages, both sides).
- The Docker image (`backend/` only) does not contain `payoto_ml/`, so the check is off there. The same holds for this public copy, which has no model file.
- Step 0's suggested limit/rate (`programme/service.py` `suggest()`) is still a placeholder rule, not a model.

## 5. Tests that pin this (keep them green)

- `backend/tests/test_v2_score.py`: hero unchanged (ELIGIBLE, 495_890) with the model absent, `PAYOTO_ML_V2=off`, older check wins,
  financed invoice last in the snapshot. Tests that need a model file skip when it is missing.
- `backend/tests/test_hero.py::test_configured_rate_and_model_veto`: the older logistic check (shadow/veto) at 850 bps.
- `backend/tests/test_review_fixes.py`: per-buyer rate; env rate wins.
- Hero numbers depend on Fresh Market at 500 bps: EUR 4,958.90 (5,000) and EUR 2,975.34 (3,000).
- Run: `cd backend; python -m pytest -q`. One known Windows-only failure: `test_history.py::test_file_is_deterministic`.

## 6. How to extend

- **Let v2 refuse risky invoices:** add a `veto` value to `PAYOTO_ML_V2` and a threshold env; in `annotate`, return a
  flag; in `create_quote`, turn ELIGIBLE into REJECT/REVIEW_REQUIRED when the score ≥ threshold, with a plain-words
  reason. Only after the model is calibrated. Keep the hero story passing (or set the threshold above Market's score).
- **Use another model:** set `PAYOTO_ML_V2_MODEL` to another file in `models/public/` (it must be in `MANIFEST.json`;
  XGBoost/CatBoost models need those libraries).
- **Use it for step 0 limits:** call the scorer from `programme/service.py` `suggest()` instead of the placeholder rule.
