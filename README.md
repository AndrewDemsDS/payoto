# PAYOTO

Supplier finance on top of Jinius e-invoicing, built at the Bank of Cyprus Fintech Hackathon 7.0 (27 to 29 Nov 2026).

> 🏆 **4th place overall out of 50+ teams** and winner of the **Best Jinius API Use** award
> at the Bank of Cyprus Fintech Hackathon 7.0. Pitch deck: [PDF](docs/pitch/PAYOTO-Pitch-final.pdf) · [PPTX](docs/pitch/PAYOTO-Pitch-final.pptx).

PAYOTO turns an invoice that a buyer approves in Jinius into an e-cheque: a promise to pay on the due date.
Whoever holds it can ask for part of the money early at a price that is shown in full, pass a piece of it to their own
supplier, or wait. On the due date the buyer pays once and the money is split between the holders.

> **Not affiliated.** This is a student hackathon prototype. It is not affiliated with, endorsed by or sponsored by
> Bank of Cyprus or Jinius. It runs on their sandboxes only, and all data in it is synthetic. The working names
> PAYOTO, OTO and Nexus are not cleared trade marks. Jinius, Bank of Cyprus and 1bank belong to their owners.
> Nothing here is legal, financial or credit advice.

## Demo

- Video: [docs/pitch/PAYOTO-Demo-Video-nexus.mp4](docs/pitch/PAYOTO-Demo-Video-nexus.mp4) (1:37). The same story without the two Nexus scenes is [PAYOTO-Demo-Video.mp4](docs/pitch/PAYOTO-Demo-Video.mp4) (1:46).
- Final pitch deck, as presented: [PDF](docs/pitch/PAYOTO-Pitch-final.pdf) · [PPTX](docs/pitch/PAYOTO-Pitch-final.pptx) (6 slides).
- Longer earlier deck: [docs/pitch/PAYOTO-Pitch.pptx](docs/pitch/PAYOTO-Pitch.pptx) (9 slides).

The videos were recorded with a trained late-payment model in place, so they show an AI late-payment percentage. This copy ships without that model (see below), so the same screens say the check is not included.

## Features

- Invoices with lines, VAT and a PDF, synced with Jinius.
- The e-cheque, with its 3 options for the holder: wait, get paid early, or pass a piece on.
- Early payment by the bank. The rate, the days left and the reasons for the price are shown before you accept.
- Passing a piece to your own supplier, so one invoice can pay the next bill.
- The buyer pays once on the due date and the amount is split to the holders.
- Debt circles: debts that go round (A owes B, B owes C, C owes A) are cancelled with no cash.
- OTO, an advisor that answers from the payment history and the same rules the bank uses.
- NFC delivery proof: a tap on a tag records that goods arrived and attaches the proof to the invoice.
- Nexus, a dark network dashboard of who owes what and what is overdue (at `/nexus`).
- Per-company confidentiality: each company sees only its own invoices and positions.

Product rules are in [docs/decisions.md](docs/decisions.md).

## Run it locally (mock mode, no credentials)

Mock mode makes no outside calls and returns made-up references. You need Python 3.10 or newer and Node 20.

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
(cd frontend && npm ci && npm run build)
cd backend
BOC_MODE=mock JINIUS_MODE=mock ../.venv/bin/python -m uvicorn app.main:app --port 8000
```

Then open http://localhost:8000/ui/ . The API docs are at http://localhost:8000/docs . Mock is the default,
so the two mode variables are only there to make it explicit.
`/ui/?mode=demo` is the guided demo and `/ui/?mode=real` signs you in as one company. See
[docs/demo-and-real-app.md](docs/demo-and-real-app.md).

## What is real and what is synthetic

- Real: the code, the money maths and rules, the calls to the Jinius and Bank of Cyprus sandboxes when you connect them.
- Synthetic: every company, invoice, payment history and balance. The sandbox companies are made up.
  Sandbox balances are simulated by the bank and are not real money.
- The AI late-payment model is not included. No trained model file is published, so the app runs on the bank's rules and
  price alone and shows "AI late-payment check: not included in this copy". The training scripts and the open
  datasets they use are in [payoto_ml/](payoto_ml/README.md) and [docs/decision-model.md](docs/decision-model.md).

## Connecting the sandboxes

Set these environment variables (a `.env` file in the repository root is read; never commit it). You need your own
sandbox accounts from Jinius and the Bank of Cyprus developer portal.

| Variable | What |
| --- | --- |
| `BOC_MODE`, `JINIUS_MODE` | `mock` (default) or `sandbox` |
| `BOC_CLIENT_ID`, `BOC_CLIENT_SECRET`, `BOC_SUBSCRIPTION_ID`, `BOC_REDIRECT_URI` | Bank of Cyprus sandbox app and subscription |
| `JINIUS_MARKET_CLIENT_ID`, `JINIUS_MARKET_CLIENT_SECRET` | Jinius ERP API client of the big buyer company |
| `JINIUS_BAKERY_...`, `JINIUS_MILL_...`, `JINIUS_CITY_...` | the same pair for the other three companies |
| `PAYOTO_SECRET_KEY` | signs login tokens (required in sandbox mode) |
| `PAYOTO_DEMO_ACCESS_KEY` | unlocks demo login in sandbox mode |
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | optional: the OTO advisor's language model |

Sandbox only. Never point anything at a production system. More in [docs/deploy.md](docs/deploy.md) and the two API
notes under [docs/integrations/](docs/integrations/).

## Repository map

| Path | What |
| --- | --- |
| `backend/` | FastAPI app: ledger and rules (`app/core`), Jinius and bank adapters, decisioning, advisor, tests |
| `frontend/` | React and Vite app (Business, Bank, Nexus, OTO) and the Nexus design notes |
| `payoto_ml/` | Late-payment model experiments and training scripts (no models, no data) |
| `docs/` | Decisions, decision model, advisor, Nexus, deployment, API notes, pitch files |
| `tools/` | Demo video capture, QA scripts, PowerShell scripts to run the demo and deploy to Azure |
| `.github/` | Test workflow and an optional Azure deploy workflow |

## Tests

```bash
cd backend
../.venv/bin/python -m pytest -q
```

The frontend is checked by `npm run build` in `frontend/`. The test workflow in `.github/workflows/test.yml` runs both.
Tests that need a trained model skip themselves when it is missing.

## Limits

- A prototype for the sandboxes. It has no production hardening: see [SECURITY.md](SECURITY.md).
- Prices and risk bands are illustrative. The rates are not offers from any bank.
- It does not model assignment law, anti-assignment clauses or accounting treatment. See [docs/research/factoring.md](docs/research/factoring.md).
- State is held in memory, or in a local SQLite file if you set `PAYOTO_STATE_FILE`. Run one worker.

## Team

Team S-MAJIC.

Five students, listed alphabetically by GitHub handle:

- [@AndrewDemsDS](https://github.com/AndrewDemsDS)
- [@ChristinaR-25](https://github.com/ChristinaR-25)
- [@Ibrahim-almafrajy](https://github.com/Ibrahim-almafrajy)
- [@Mixitis](https://github.com/Mixitis)
- [@Mohammad-Aldebbeh](https://github.com/Mohammad-Aldebbeh)

## Contact

hello@andreasincode.com. To report a security problem, see [SECURITY.md](SECURITY.md).

## Licence

CC BY-SA 4.0, as the hackathon terms require. See [LICENSE](LICENSE). Third-party attributions and trade marks are in [NOTICE](NOTICE).

## AI assistance

The code, tests, documentation and planning were written with AI assistance and reviewed by the team.
