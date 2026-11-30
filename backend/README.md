# PAYOTO backend

One FastAPI process. State lives in memory. To keep it across restarts, set
`PAYOTO_STATE_FILE=payoto-state.sqlite`: every successful POST/PUT/PATCH/DELETE then saves a
snapshot (last 20 kept) and the app loads the newest one on start. `GET /api/v1/demo/state`
shows it and `POST /api/v1/demo/snapshot` saves now. Snapshot restore is available with BoC in mock
mode. Use a durable state-file location for sandbox payments and run a single backend worker.
Snapshotting is off by default in mock mode and in tests.

## Run it

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
python -m uvicorn app.main:app --reload --port 8000
```

Python 3.10 or newer. Mock mode is the default: with no `.env` and no environment variables, Jinius and the
bank are simulated, nothing leaves your machine, and the demo login works for every demo user, bank staff
included (local development only, see below). Check it with `curl http://localhost:8000/health`. The tests
always use the mock.

The public copy ships no trained late-payment model. The decision runs on the bank's rules and the price
(for example EUR 4,958.90 proceeds on EUR 5,000 at 5%), and the quote's `decision_data.lateness_model` reads
`{"mode": "off", "reason": "MODEL_NOT_INCLUDED"}`. To switch the AI check on, train one with `payoto_ml/`
(see `payoto_ml/models/public/README.md`), put it at `payoto_ml/models/public/material_30d.joblib` and
`pip install joblib lightgbm scikit-learn pandas numpy`. Tests that need the model are skipped without it.

## Settings

Set these in the shell or in a `.env` file in the repo root (never commit it).

| Variable | What it does |
|---|---|
| `JINIUS_MODE` | `mock` (default) or `sandbox`. Sandbox calls the Jinius ERP sandbox. |
| `JINIUS_MARKET_CLIENT_ID`, `JINIUS_MARKET_CLIENT_SECRET` | One client per company, same for `BAKERY`, `MILL`, `CITY`. Sandbox only. |
| `BOC_MODE` | `mock` (default) or `sandbox`. Sandbox calls the Bank of Cyprus sandbox. |
| `BOC_CLIENT_ID`, `BOC_CLIENT_SECRET`, `BOC_SUBSCRIPTION_ID` | The bank sandbox app. |
| `PAYOTO_SECRET_KEY` | Signs demo login tokens. Required when a sandbox is on. |
| `PAYOTO_DEMO_ACCESS_KEY` | Access key a remote visitor must send to the demo login when a sandbox is on. |
| `PAYOTO_DEMO_BANK` | Demo login as bank staff (`u_bank_operator`, `u_bank_analyst`). Unset: allowed only when `JINIUS_MODE` and `BOC_MODE` are both mock and `ENV` is not `prod`; off otherwise. Set `1` or `0` to force it. |
| `PAYOTO_DEMO_LOGIN` | `off` turns the demo login off. It is also off when `ENV=prod`. |
| `PAYOTO_OPEN_DEMO` | `1` allows the `X-Acting-As` header and key-less demo login. Only for throwaway demos. |
| `PAYOTO_ML_V2` | `decide` (default), `shadow` or `off`. Only matters when a model file exists. |
| `PAYOTO_ML_V2_MODEL` | Path to another model file (its folder needs a `MANIFEST.json` with the file's SHA-256). |
| `PAYOTO_ML_V2_MEDIUM`, `PAYOTO_ML_V2_HIGH`, `PAYOTO_ML_V2_EXTRA_BPS`, `PAYOTO_ML_V2_MEDIUM_ACTION` | Risk bands and the medium-risk surcharge. |
| `PAYOTO_ANNUAL_RATE_BPS` | Fixed annual rate in basis points for new quotes (default 500). |
| `PAYOTO_STATE_FILE` | SQLite file for state snapshots. |
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | Lets the OTO advisor answer with a language model. Without a key it answers from rules. |

To use the sandboxes, set `JINIUS_MODE=sandbox` with the `JINIUS_*` client variables, and `BOC_MODE=sandbox` with
the `BOC_*` variables. You need your own sandbox accounts from the vendors. With either sandbox on, bank-staff
demo login is off unless you set `PAYOTO_DEMO_BANK=1` yourself.

Interactive API docs (Swagger): http://localhost:8000/docs. Exported spec and a standalone
Swagger page: `docs/api/`. After changing a route, run `python -m app.export_openapi`.

## Demo and real app

The built UI at `/ui/` has two versions on this one backend. `/ui/?mode=demo` (the default) is
the guided pitch demo, with the story guide and demo buttons. `/ui/?mode=real` is the app a
business or the bank would use: signed in as one company, real actions only. Both share the same
data. See [docs/demo-and-real-app.md](../docs/demo-and-real-app.md).

## Layout

| Path | What |
|---|---|
| `app/contracts.py` | The interface between the core and the decision model. Change both sides together.|
| `app/shared/` | Money maths and the error shape |
| `app/core/` | Ledger, rules and the REST API. The only code that moves money. |
| `app/adapters/jinius.py` | Jinius adapter: mock, or the real ERP API |
| `app/decisioning/service.py` | Eligibility rules and disclosed demo pricing |
| `tests/` | The hero story with the plan's exact numbers |

## Decision model

`quote()` takes a `QuoteRequest` and returns a `Decision`, both defined in `app/contracts.py`.
The core verifies current terms and unpaid status in Jinius at quote, reservation, and funding
submission. In sandbox mode a quote uses the buyer's paid Jinius invoices and verifies that the
mapped BoC EUR balance is readable. Multiple Jinius payment events form one history record only
after their completed amounts cover the full invoice. Paid invoices with linked documents are
excluded from this summary until their adjusted timing can be reconciled. Sandbox decisions do
not fall back to the synthetic history fixture.

The policy rejects quotes past the deadline, above the buyer limit, or with no positive proceeds.
Unavailable history or an unreadable configured bank balance produces review without a
reservation. Request a fresh quote after the evidence is available. Eligible quotes use the
disclosed 500 basis-point demo rate. The BoC read does not use the current balance as a credit-risk
estimate. Mock runs use the existing synthetic fixture.

BoC funding and settlement save an attempt reference before submission. A retry looks up that
reference and moves positions only after `CPLT`. If a timeout or missing record leaves the result
unclear, the request stays blocked until it can be reconciled. Settlement mirrors the completed
bank reference in Jinius. Externally paid, partial, and late invoices require reconciliation outside
the automatic settlement path.

## Core

Rules live in `app/core/service.py`, routes in `app/core/api.py`, state in `app/core/store.py`.

Login: `POST /api/v1/auth/demo-login {"user_id": "u_bakery_owner"}` returns a signed token. Send it as
`Authorization: Bearer <token>` (Swagger: Authorize button). `GET /api/v1/auth/demo-users` lists the
seven demo users; `u_bank_analyst` is read-only and gets 403 on funding approve. Tokens are HMAC-SHA256
signed with `PAYOTO_SECRET_KEY` and last 8 hours. With a sandbox API enabled, configure
`PAYOTO_SECRET_KEY` and a separate `PAYOTO_DEMO_ACCESS_KEY`, then pass the demo access key as
`access_key` in the login request. Demo login is off when `ENV=prod`.

In a fully mocked, non-production demo, the old header `X-Acting-As: <company id>` still works.
Companies:
`biz_bakery`, `biz_mill`, `biz_farmer` (suppliers), `biz_market`, `biz_city` (buyers), `bank`
(acts as bank operator).

| Call | Who | Does |
|---|---|---|
| `POST /api/v1/invoices` | supplier | Issue an invoice from lines (with VAT) or one amount. Attaches the invoice PDF in Jinius. |
| `POST /api/v1/invoices/{id}/approve` | buyer | Approve it. Creates the receivable. |
| `GET /api/v1/invoices`, `GET /api/v1/positions` | anyone | My invoices (with lines, net, VAT), my pieces |
| `GET /api/v1/invoices/{id}/pdf` | seller, buyer, bank | The invoice as a PDF |
| `GET`, `POST /api/v1/invoice-templates`, `DELETE /api/v1/invoice-templates/{id}` | company | Saved invoice formats, own company only |
| `GET /api/v1/receivables/{id}/positions` | anyone | Who holds what |
| `POST /api/v1/receivables/{id}/quote` | holder | Price a piece (calls the decision model) |
| `POST /api/v1/quotes/{id}/confirm` | holder | Reserve the amount, check the buyer's limit |
| `POST /api/v1/funding/{quote_id}/approve` | bank | Fund it. The piece moves to the bank. |
| `POST /api/v1/receivables/{id}/assignments` | holder | Offer a piece to another business |
| `POST /api/v1/assignments/{id}/accept` or `/decline` | receiver | Answer the offer |
| `POST /api/v1/settlements` | buyer | One exact full payment, split to current holders |
| `GET /api/v1/buyers/{id}/exposure` | anyone | The bank's exposure to a buyer |
| `GET /api/v1/events?after=` | anyone | Everything that happened |
| `POST /api/v1/demo/reset`, `POST /api/v1/demo/clock` | demo | Reseed, move the demo date |
| `POST /api/v1/deliveries`, `GET /api/v1/deliveries` | supplier | Record a delivery for an order |
| `POST /api/v1/deliveries/{id}/activate` | supplier | Bind the NFC tag, returns `tag_url`. Body `{"sticker_id"}` binds a bank-issued sticker |
| `GET /api/v1/stickers` | supplier | My stickers, FREE or BOUND, with `tag_link` (bank sees all) |
| `GET /api/v1/stickers/{id}` | supplier | One of my stickers and `shippable`, my deliveries it can go on now |
| `GET /api/v1/tap/{tag_ref}` | buyer | Open a tapped tag (read only) |
| `POST /api/v1/deliveries/{id}/receipt` | buyer | Accepted quantities. Clean: issues the invoice and attaches the CSV record |
| `POST /api/v1/demo/deliveries/{id}/age` | demo | Move the activation time back for the transit rule |

Send an `Idempotency-Key` header on every POST. The same key and body returns the first answer.

## Jinius

Create a `.env` in the repo root and set each company's client id and secret (from your Jinius sandbox
account, Settings, Developer). With `JINIUS_MODE=sandbox`, issuing and approving an invoice go
to the real Jinius ERP API. The tests always use the mock. Run the live check with
`JINIUS_LIVE=1 python -m pytest -q tests/test_jinius_live.py`. It creates one real sandbox
invoice.

Wired: create and approve. Not wired yet: payment, attachments, and the mill and City Services (no
client yet).

## Receipt

`app/receipt/` owns deliveries and tags (UNASSIGNED, ACTIVATED, CONSUMED). Its state clears with
`store.reset()`. Only the supplier sees the tag ref. A receipt is flagged (REVIEW_REQUIRED, no
invoice) when over 10% of the ordered quantity is rejected (QTY_MISMATCH), when it arrives sooner
than the city pair allows (IMPLAUSIBLE_TRANSIT: same city 10 min, Limassol to Nicosia 45 min), or
when the accepted total is over 3x the supplier's median of at least 3 earlier receipts
(AMOUNT_OUTLIER). A clean receipt issues invoice `PAYOTO-<delivery id>` for the accepted total
through `app.core.service` and attaches `delivery-<id>.csv` in Jinius.

Deliveries, tag refs and receipt totals are part of the saved snapshot (`PAYOTO_STATE_FILE`), so a
restart keeps every bound tag working.

### Stickers

The bank issues NFC stickers, listed with their owner in `fixtures/stickers.json` (8-character
Crockford base32 ids). Each sticker is written once with `<base>/t/<sticker_id>` and reused for every
delivery, like the returnable crates it sits on. `GET /t/{id}` redirects to `/ui/?tap=<ID>` (ids are
case-insensitive).

At dispatch the supplier binds a free sticker: `POST /api/v1/deliveries/{id}/activate` with
`{"sticker_id": "A2PXWER6"}`. The sticker id becomes the delivery's tag ref and `tag_url` is
`/t/<ID>`. Refused with 404 UNKNOWN_STICKER, 403 WRONG_PARTY (another company's sticker) or 409
STICKER_IN_USE (still on a delivery that has not been received). Without a body, activation makes a
one-off random ref as before.

A tap on a sticker opens the delivery bound to it. When none is bound, the tap gets 404
TAG_NOT_ACTIVE, and a second receipt on the used delivery gets TAG_REPLAY. After a receipt (clean or
flagged) the sticker is free again. Since a sticker id is reused, it is less secret than a one-off ref:
the buyer still needs its own login, and the buyer view never returns the id.

### Registering a sticker

A supplier can register a free sticker from its phone. Tapping it opens `/ui/?tap=<ID>`; when the tap
finds nothing, the page opens `GET /api/v1/stickers/{id}` as each demo supplier in turn. The owner
gets the sticker (FREE or BOUND, `tag_link`) and `shippable`: its deliveries that are CREATED and not
activated. The page then offers to put the sticker on one of them, or to create a delivery and bind
the sticker in one step. Anyone else gets the same 404 UNKNOWN_STICKER as an unknown id, so the route
reveals nothing; the bank reads the status with an empty `shippable` list. Ownership comes only from
`fixtures/stickers.json`: no route creates or changes it.

The page checks the sticker before creating a delivery and sends an `Idempotency-Key` for both the
create and the bind, so a double tap makes one delivery, bound once. A sticker on a delivery not yet
received is refused with 409 STICKER_IN_USE, from the phone or the laptop. The dashboard's "Ship an
order" card uses the same fields, prefilled with the demo order PO-2026-118.

## Bank of Cyprus

With `BOC_MODE=sandbox` and the `BOC_*` values in `.env`, funding pays the supplier and settlement
pays every holder through the bank's group payment API, from each company's sandbox account
(`app/adapters/boc.py`). `GET /api/v1/bank/accounts` shows live balances. A refused bank payment
leaves the ledger unchanged. Tests use the mock; `BOC_LIVE=1` runs a live read (never a payment).

Settlement then records the payment in Jinius (`markaspaid` plus the seller's accept) with the
bank's payment reference as `referenceNumber`, so the Jinius invoice points to the bank payment.

`jinius.pay_with_1bank()` is a second route, not used by settlement: the buyer pays inside Jinius
through 1bank (verified live, Completed in about 10 s). It pays the seller only, with no split
between holders. It needs the buyer's 1bank connection and the seller's IBAN in Jinius.

## Not built yet

- Postgres. State is in memory.
- Receipt review (clearing a flagged delivery), the trust score, the twin, Oto, netting.
- Settlement through Jinius 1bank with a split between holders (Jinius pays the seller only).

## Quote pricing and invoice lateness

`PAYOTO_ANNUAL_RATE_BPS` sets the annual simple discount rate for newly issued quotes. The default is 500. For example, 850 means 8.5%. The quote records its rate and proceeds when issued.

`PAYOTO_ML_MODE` accepts `off` (default), `shadow` (record the score), or `veto` (reject when the score reaches the threshold). For shadow or veto, set `PAYOTO_ML_MODEL` to the local logistic model JSON and `PAYOTO_ML_VETO_THRESHOLD` to a number strictly between zero and one. The cutoff is an operator decision. Either a financing-rule rejection or an enabled model veto rejects the quote. A passing score preserves any review requirement. An unavailable score in veto mode requires review. Quote decision data records the score, model file hash and cutoff for each successful evaluation.

For a reproducible demo artifact, run the HighRadius benchmark with `--export-logistic PATH` in addition to its CSV and report arguments. The export fits the chronological training cohort and checks its coefficients against the fitted estimator on the holdout. This research dataset has unverified provenance and license. Production validation requires an authorized invoice cohort and a cutoff evaluated against the cost of rejecting financeable invoices.
