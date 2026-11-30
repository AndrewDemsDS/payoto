# PAYOTO and factoring (for developers)

As of 28 Nov 2026. PAYOTO is a form of factoring: buyer-approved reverse factoring whose approved
invoice can be split and passed down the supply chain. A bank reading our product will think in factoring
terms, so the code and the API should use them too. Three decisions below change the code.

## Factoring terms in our code

| Factoring term | In PAYOTO | Where |
| --- | --- | --- |
| Receivable (the debt the buyer owes) | `receivable`, created when the buyer approves | `backend/app/core/service.py` (`approve_invoice`) |
| Assignment of part of a receivable | A piece passed to another holder (`assignment`, max 2 levels) | `service.propose_assignment`, `answer_assignment` |
| Sub-assignment (assignee assigns on) | Level 2 hand-off | `MAX_LEVELS` in `backend/app/core/store.py` |
| Purchase of a receivable by the factor | Funding: the bank takes the piece and pays proceeds | `service.approve_funding`, `adapters/boc.py` (`pay`) |
| Discount charge | `discount_cents` for the days left at `rate_bps` | `backend/app/decisioning/service.py` |
| Advance rate | None today: we pay 100% of the piece minus the discount | see decision 2 |
| Credit limit per debtor | `buyer_limits`, set by the buyer programme | `backend/app/programme/service.py` |
| Notification of assignment | Buyer approval plus paying once through PAYOTO | buyer programme (step 0 onboarding) |
| Collection at maturity | Settlement: buyer pays once, split to holders | `service.settle` |
| Proof of the underlying sale | Buyer approval in Jinius. Optional, for physical goods only: the NFC receipt and the delivery CSV attached in Jinius | `service.approve_invoice`; optional `backend/app/receipt/` |

## Decisions that change the code

1. **Recourse.** If the buyer never pays, who loses: the bank or the supplier that sold the piece?
   Proposal: non-recourse on buyer-approved invoices, since the risk sits with the buyer (Nexus already
   shows exposure per buyer). If recourse is chosen, settlement needs a default path that charges the
   seller back, and funding needs a recourse flag on the quote.
2. **Advance rate.** Bank of Cyprus Factors advances up to 85% and holds the rest back. We pay 100%
   minus the discount. Options: keep 100% and argue that buyer approval removes the dispute risk the
   reserve covers (for physical goods the optional NFC receipt adds proof of what arrived), or add `advance_bps` per buyer programme. A reserve means proceeds
   at funding and a second payout (reserve minus fees) at settlement.
3. **The Jinius factoring consent flag.** Jinius payment settings carry `is_factoring_consent_granted`
   (seen in the Jinius portal, true on our sandbox bakery). It is not
   in the ERP API we use. Ask Jinius whether it is meant for this. If yes, refuse a quote when the
   supplier's flag is false, and mark financed invoices so another factor sees them.

## Smaller changes worth making

- **Double financing outside PAYOTO.** Our ledger stops the same cents being sold twice inside PAYOTO,
  but not at an outside factor. Mitigation: treat the Jinius invoice as the source of truth and record
  the financing on it (consent flag above, or a supporting file or comment).
- **Buyer disclosure (IAS 7 and IFRS 7, since 1 Jan 2024).** Buyers in a supplier finance programme
  must disclose its terms, the amounts owed under it, and the payment terms. A read-only export per buyer
  (`GET /api/v1/buyers/{id}/disclosure`: open amounts, amounts already paid to finance providers, due
  dates) would be a cheap selling point.
- **Assignment law.** Rules differ across the EU on notice to the debtor and on anti-assignment clauses.
  For Cyprus, practitioners recommend notice; we did not confirm the rule in Cap. 149. The buyer
  programme text should state that the buyer agrees to pay through PAYOTO and accepts assignment of the
  receivable. A production check for anti-assignment clauses in supply contracts is out of scope for the
  hackathon.
- **Vocabulary in the API docs.** Use factoring terms in Swagger descriptions (assignment, discount,
  advance, recourse) next to the plain words the UI uses (piece, get paid today, pass on).

## Comparison

| | Classic factoring | Reverse factoring | PAYOTO |
| --- | --- | --- | --- |
| Who starts it | Supplier | Buyer's programme | Supplier, after buyer approval in Jinius |
| Credit priced on | Supplier and its debtors | Buyer | Buyer, per invoice, within a bank limit |
| Advance | Up to 85% | Close to 100% | 100% minus discount (decision 2) |
| Proof of delivery | Paperwork, factor checks | Buyer approval | Buyer approval; NFC receipt optional, physical goods only |
| Recourse | With or without, insured | Usually without | Without, proposed (decision 1) |
| Reach | Onboarded suppliers | Buyer's direct suppliers | Any Jinius business and its suppliers, 2 hand-offs |
| Part of an invoice | No | No | Any amount; a piece can pay the next bill |
| Payment at maturity | Debtor pays the factor | Buyer pays the bank | Buyer pays once, split to holders |

## Context

- Bank of Cyprus Factors has run for about 30 years. It offers domestic and export factoring with or
  without recourse, debtor insurance up to 95% (domestic) and 100% (export), and prices at the bank's
  base rate plus a spread. We found no public reverse factoring product from the bank.
- Jinius is not a public factoring channel today. It handles invoicing and tenders.
- The EU plan to cap business payment terms at 30 days is stalled in the Council, so long payment terms
  and the need for this financing remain.

## Sources

- [Bank of Cyprus: Factoring Services](https://www.bankofcyprus.com/en-gb/wholesale/specialised/Specialized_services/Factors/)
- [ICPAC magazine 2023 (Bank of Cyprus Factors)](https://issuu.com/icpac/docs/140_selk_2023_magazine/s/24064200)
- [Bank of Cyprus: Jinius announcement](https://www.bankofcyprus.com/en-gb/group/news-archive/Jiniusannouncement/)
- [IFRS: supplier finance arrangements](https://www.ifrs.org/content/ifrs/home/news-and-events/news/2023/05/iasb-increases-transparency-of-companies-supplier-finance.html)
- [IAS Plus: IAS 7 and IFRS 7 amendments](https://www.iasplus.com/en/news/2023/05/sfa)
- [HFW: anti-assignment provisions in receivables financing](https://www.hfw.com/insights/improving-liquidity-by-selling-debts-a-look-at-anti-assignment-provisions-in-receivables-financing)
- [Global Law Experts: loan assignment in Cyprus](https://globallawexperts.com/loan-assignment-cyprus/)
- [ICISA: EU late payment regulation blocked in the Council](https://icisa.org/news/update-on-eu-late-payment-regulation-blocking-majority-forms-in-european-council/)
