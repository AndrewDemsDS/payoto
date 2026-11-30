# PAYOTO: what we decided and how it is built

Product decisions from 28 Nov 2026, in plain words, with where each one lives in the code.
This page is the product rules.

## 1. What PAYOTO is

PAYOTO is a feature **inside Jinius**. A company approves an invoice in Jinius, and that invoice
becomes an **e-cheque**: a promise to pay on the due date that its holder can split and pass on.
Bank of Cyprus is the bank behind it. It uses only the official Jinius ERP API (v3) and the
Bank of Cyprus sandbox APIs.

Open question: who operates it? Working answer: "A feature inside Jinius; a bank is the financing
bank behind it; we built the engine."

## 2. The rules

| Rule | What it means | Where in the code |
|---|---|---|
| Anyone can make an e-cheque | Every approved invoice becomes one, from a small business or a big company | `core/service.py` `approve_invoice` |
| The bank is in the middle only behind a trusted big company | Only an e-cheque from a programme member can be paid early by the bank (it takes a fee) | `core/service.py` `create_quote` refuses others with `BUYER_NOT_IN_PROGRAMME` |
| Trusted big company | A big buyer the bank approved into the programme. Shown as "Trusted · Grade A/B/C" (from the agreed rate: up to 5% A, up to 6.5% B, above C). Display only | `programme/service.py` `trust`, `frontend/src/Trust.jsx` |
| Price | Amount x the big buyer's agreed yearly rate x days left / 365, rounded to the cent. Priced on the big buyer's risk, not the small business's | `decisioning/service.py` |
| On the due date, with the bank | The big buyer pays once; Bank of Cyprus splits it to every holder; Jinius marks the invoice Paid | `core/service.py` `settle` |
| On the due date, without the bank | The buyer pays each holder directly. No bank, no fee. Jinius records it as paid with a `PAYOTO-DIRECT-…` reference | `core/service.py` `_settle_direct` |
| Passing a piece | Only to pay a real, approved bill to that company, up to what is still owed; at most 2 levels; to any company except the bank | `core/service.py` `propose_assignment`, `_debt_for` |
| Paying a bill with a piece | Shrinks the e-cheque that bill became, so nobody is owed twice. Only the part the bill's seller still holds counts | `core/service.py` `reduce_claim` |
| Paid after the due date | An overdue e-cheque behind a trusted buyer can still be paid today, up to 60 days late. Priced for 30 more days at the normal rate plus a 3% a year late surcharge; the overdue rule and the model still apply. The bank then collects from the buyer (allow late payment, or not paid) | `core/service.py` `create_quote` (`after_due`); `PAYOTO_AFTER_DUE_CARRY_DAYS`, `_EXTRA_BPS`, `_MAX_DAYS` |
| The buyer needs longer | From 7 days before the due date to 60 days after, a trusted buyer asks Bank of Cyprus for more time (14 or 30 days, fee at its rate + 2%) or a loan (3, 6 or 12 monthly payments at its rate + 4%). The bank sees OTO's read of the buyer's record and decides. On approval the bank pays every other holder in full at once, so no small business waits; more time moves the due date, a loan pays the invoice off today (Jinius: Paid, `PAYOTO-LOAN-…`) | `core/buyer_credit.py`, `core/credit_api.py`, `frontend/src/BuyerCredit.jsx` |
| Debt circles | Debts that go round (A owes B, B owes C, C owes A) are cancelled with no cash. See section 3 | `core/clearing.py` |
| The buyer does not pay | Section 4 | `core/default.py` |

## 3. Debt circles: the method

Multilateral netting, done by greedy cycle cancelling:

1. Every approved, unpaid bill is an arrow from the company that owes to the company that is owed,
   weighted by what is still owed (only the part the bill's seller still holds).
2. Find a circle with a depth-first search, oldest bills first, so the result is always the same.
3. Cancel the smallest amount on the circle from every bill in it.
4. Repeat until no circle is left.

Every company's net position (owed minus owes) stays the same; only the total debt goes down.
Each cancelled amount is recorded in Jinius as a payment (method Other, reference
`PAYOTO-CLR-…`). Demo: EUR 6,895 of debt becomes EUR 1,275, no cash. Bank screen: picture of the
bills before and after, button "Clear the circles".

**Automatic (default on):** the approval that closes a circle clears it at once (`clearing.auto`,
called from `service.approve_invoice`). The bank has a switch on its home screen
(`POST /bank/clearing/auto`); turning it on clears any circle already waiting. `PAYOTO_AUTO_CLEARING=off`
starts with it off. Demo: "Debt circles, automatic" sets up the bills and leaves City Services'
approval of Eleni's bread bill to do live; approving it clears both circles.

## 4. When the buyer does not pay

Rule (option A), the "bounced cheque" case:

- After the due date, the bank sees the promise as Overdue and can mark it as not paid.
- The bank keeps the loss on the pieces it bought. Small businesses keep the cash they were paid;
  nothing is taken back.
- A piece a small business kept (not sold to the bank) stays owed by the buyer.
- The buyer is suspended from the programme: none of its invoices can be paid early any more.
  The late payment goes into its payment history.

Demo: sidebar "Buyer does not pay". The bank carries EUR 8,000 (it paid out EUR 7,934.24); Eleni
and Stonegrind keep EUR 4,958.90 and EUR 2,975.34.

## 5. Where things live

- **Decision model and prediction model:** the rules are in `decisioning/`. The prediction
  (logistic regression on 7 payment-history facts, `decisioning/lateness.py`) is switched off until a
  trained model file exists. No trained model is included in this public copy: see `decision-model.md`.
- **Delivery and NFC tag:** still in the code, not in the 7-step story.

## 6. Bank of Cyprus factoring

- **No integration.** There is no factoring API in the sandbox, so PAYOTO does not connect to it
  and we never claim it does.
- **How we describe the difference:** PAYOTO is the next step after factoring, inside Jinius. Factoring
  finances the small business on its own risk (about 85% up front, and with recourse it still carries
  the risk). PAYOTO pays on the trusted big buyer's risk, the supplier chooses the amount and keeps the
  cash if the buyer defaults, and a piece can pay the supplier's own supplier.
- Do not say "cheaper": the bank does not publish factoring rates.
- Figures from the lower part of the bank's factoring page (85% advance, 95% insurance cover,
  charges) are unconfirmed.
- How a bank could build on it later (not built): reuse its factoring contracts, collections and
  debtor insurance; pick trusted buyers from its payment data; move post-dated cheque customers
  to e-cheques.

## 7. Proven live (28 Nov 2026, Jinius + Bank of Cyprus sandboxes)

- Hero story end to end: decision model read 19 real paid invoices from Jinius; three BoC payments
  completed; flour bill and the EUR 8,000 settlement recorded in Jinius; no failures.
- Debt circles: part payments recorded in Jinius with the circle reference, including an amount
  with cents (EUR 789.10) after the fix.
- Not yet run live: the direct payment without the bank and not-paid.
