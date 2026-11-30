# Payment history fixture (SYNTHETIC)

`history.json` is made-up invoice and payment history for building and demoing the decision model.
The real Jinius sandbox holds only a handful of invoices, all from the same day, so this fills the gap.
None of it is real: no real companies, invoices or payments. The file says so in its header
(`"synthetic": true`).

## What is in it

480 invoices from 27 Nov 2025 to 26 Nov 2026 (`as_of`). Each one has the fields of a Jinius ERP
invoice from `GET /v3/invoices/{id}`: `id`, `documentNumber`, `status`, `issueDate`, `dueDate`, issuer
and recipient VAT and registration numbers, `lineItems`, `net`, `vatAmount`, `totalAmount` and
`payments[]` (`kind: "Manual"`, `status: "Completed"`, `invoicePaymentDate`). Amounts are euros with
2 decimals, as Jinius sends them. Two extra fields, `issuerOrgId` and `recipientOrgId`, hold the core's
company ids so code can join without a lookup. The top level also has a `companies` list.

Statuses: `Paid` (all payments in), `Approved` (open, some overdue), `WaitingApproval` (issued in the
last few days). 23 invoices were paid in two parts.

## The story per company

| Company | Role | Behaviour |
|---|---|---|
| `biz_market` Magics Fresh Market | big buyer | 60-day terms, large weekly bread, dairy and flour invoices. Pays on time or early most of the time, now and then 1 to 3 days late (average about 0.4 days late; 38 of 159 payments late at all). |
| `biz_city` Magics City Services | big buyer | 30-day terms. On time until August 2026, then drifts late with a budget squeeze: about 30 days late on average in the last 90 days, the latest payments near 40. Several invoices are overdue and unpaid at `as_of`. The demo case for a rising rate and a falling limit. |
| `biz_hotel` Seaview Bay Hotel (invented) | erratic buyer | Bread, more in the tourist season. Sometimes on time, sometimes 50 to 75 days late. One invoice in June 2026 was disputed: 70% paid, the balance paid weeks later. |
| `biz_canteen` Little Oaks School Canteen (invented) | small buyer | Bread in school term only. Pays on time. |
| `biz_bakery` Eleni's Bakery | supplier | Sells bread to all four buyers. Buys flour from the mill, milk from the dairy, bags and crates from the packaging firm, 30-day terms, mostly on time. More bread in December and before Easter (12 Apr 2026). |
| `biz_mill` Stonegrind Flour | supplier | Sells flour sacks (25 kg) to the bakery and retail flour to the market. Buys wheat from the farm. |
| `biz_farmer` Hillside Farm | supplier | Wheat to the mill, more after the June harvest. Not in Jinius. |
| `biz_dairy` Troodos Valley Dairy (invented) | supplier | Milk, halloumi and yoghurt to the market and the bakery. |
| `biz_pack` Clearline Packaging (invented) | supplier | Bread bags and crates to the bakery, refuse sacks to the city. 19% VAT. |

Invented companies use registration and VAT numbers with a 99 prefix (`HE99xxxx`, `CY99xxxxxX`), so
they never match a real company. VAT is mostly `FivePercent` (food), `None` for bulk grain.

## Use it

```python
from app.core.history import buyer_history, load_history

buyer_history("biz_city")  # [{"amount_cents": 154230, "days_late": 0}, ...], oldest payment first
load_history()["invoices"]  # the raw invoices
```

`store.reset()` seeds `store.buyer_history` for `biz_market` and `biz_city` from this file.

## Regenerate

```bash
cd backend
python fixtures/generate_history.py
```

Seed 42, standard library only. The same code gives the same bytes, and `tests/test_history.py`
checks that. Edit the generator, never the JSON by hand.
