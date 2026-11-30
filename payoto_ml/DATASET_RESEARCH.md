# PAYOTO dataset research: new candidates (2026-11-28)

Question: will any balance remain on the invoice at the end of its contractual due date?

## Headline

1. Checkbook L.A. is the best new lead. Real invoices with a contractual due date, dated payments, partial payments, credit notes and cancellations, CC BY 4.0, updated daily. The buyer is a city department and the payer ID is stable.
2. The HighRadius open rows are a test split, not unpaid invoices. All 10,000 `isOpen=1` rows were posted on or after 2020-02-27. Only 3 cleared rows were posted that late, yet clearing continues to 2020-05-22. Excluding them was right, but the reason in the README should change. Checked on our mirror (sha256 `3409441a...`).
3. HighRadius permission is worse than "unverified". The data comes from HighRadius intern projects. HighRadius never published a release or license. The Kaggle CC0 and CC BY-NC labels were added by uploaders who don't hold the rights. Customer names look like real retailers with noise added ("WAL-MAR corp"). A second 50,000-row intern extract exists (19nixon19/Highradius_internship) with only 2,288 overlapping IDs. The union has 96,551 invoices and 1,290 customers, under the same permission problem.
4. The Sage route is blocked. Smart Data Foundry entered administration on 28 Aug 2026 (FRP Advisory) and stopped trading. Access to its SMB Invoices dataset is suspended.
5. No source links invoices and bank accounts for the same firms, real or synthetic, that we could obtain. The second priority is still open.

The data only has to be convertible to our label. Several public buyers give real on-time and late mixes once a due date is derived from statutory terms. Home Credit instalments are the cleanest non-invoice analog for pretraining. Final evaluation should stay on real invoices.

## Invoice-level candidates, ranked

### 1. Checkbook L.A. (City of Los Angeles Controller)

```text
Dataset and source link: https://controllerdata.lacity.org/d/pggv-e4fn (FY2018 to date); archive FY2012 to 2017 https://controllerdata.lacity.org/d/4bdv-srep
Access and permission: downloadable (Socrata API, CSV/JSON). Current set CC BY 4.0 (checked in dataset metadata). Archive license field empty.
Size and coverage: 6.65M distribution lines plus 4.34M in the archive. FY2025 groups to 280,100 invoices. FY2025 FMS (city departments): 50 departments, 1,504 vendors. Latest payment 2026-11-24. Paid and cancelled items only, so invoices still unpaid at the cutoff are absent.
Fields available: inv_num, inv_date, invoice_due_date, invoice_discount_due_date, transaction_date (payment), dollar_amount, payment_status (incl. CANCELLED), payment_method, vendor_id, department_name/number, po_num, description. No bank fields.
Can we determine the balance at due date? Yes, for the FMS source. Per invoice, compare max(transaction_date) with invoice_due_date; sum signed line amounts paid by the due date. FY2025 FMS: 67,860 on time, 4,687 late; 1,074 invoices have more than one payment date, 381 net negative (credit notes), 91 with differing due dates across lines. Drop LADWP (due = invoice date + 1, a placeholder). Missing: open invoices at the cutoff (right-censored), due-date change history, a data dictionary confirming that transaction_date is the payment date.
```

Caveat: here the city is the buyer, paying many vendors. "Repeat buyer" means department. It works for modelling how a buyer pays, though a city's credit profile is nothing like an SME's.

### 2. Zaragoza City Council invoice register (Spain)

```text
Dataset and source link: https://zaragoza.es/web/espacio-de-datos/servicio/catalogo/1440 ; API https://www.zaragoza.es/web/hacienda-economia/servicio/factura.json ; DOI 10.5281/zenodo.6759591
Access and permission: downloadable (open API, 500 rows per page). City open-data legal notice; exact license text not read.
Size and coverage: 392,696 invoices since 2012, about 26,000 per year, live (records to 2026-11-27). About 141 buyer units per year (stable entidad.id), about 4,000 suppliers per year. Open items included (627 from 2024 still in process).
Fields available: invoice id and number, issue date, registration (receipt) date, payment date, amount, status (paid / in process / formalised), buyer unit, supplier id. 292 negative amounts (likely credit notes). No due date, no partial-payment detail.
Can we determine the balance at due date? By derivation: due = registration + 30 days (Spanish payment-period rule) or + 60 (legal outer bound). 2024: 14,977 paid in 30 days or fewer, 4,897 in 31 to 60, 3,584 after 60. Unpaid rows past the due date count as late as of the snapshot. Missing: contractual terms, the approval date that legally starts the clock, partials, credit-note links. Pull with a sort parameter: unsorted paging dropped about 9% of rows.
```

### 3. Montgomery County, Maryland, County Spending

```text
Dataset and source link: https://data.montgomerycountymd.gov/d/vpf9-6irq
Access and permission: downloadable (Socrata). License field empty (US county public records, unverified).
Size and coverage: about 3.36M lines, FY2014 to date. FY2025: 218,000 invoices, 52 departments, 9,180 vendor IDs. Paid items only.
Fields available: invoice_id, invoice_line, inv_date, payment_date, payment_id, payment_status, amount, vendor_id, department, po_num, contract_num. No due date or terms.
Can we determine the balance at due date? By derivation (net 30 assumed; county prompt-payment rule not checked). FY2025: 170,324 paid in 30 days or fewer, 47,520 after. Missing: real terms, open invoices, credit notes beyond negative lines.
```

### 4. ACT Government Notifiable Invoices Register (Australia)

```text
Dataset and source link: https://www.data.act.gov.au/d/kzmf-7uhp
Access and permission: downloadable, CC BY 4.0.
Size and coverage: 128,465 rows, 109,539 with both received and paid dates, mostly 2017 to Oct 2026. 67 paying entities, 4,627 supplier ABNs. Invoices of AUD 25,000 or more only, paid only.
Fields available: supplier name and ABN, paying entity, received date, payment date, amount, contract number. No invoice number, no due date.
Can we determine the balance at due date? By derivation. Received + 14 days (ACT's stated commitment): 81,208 on time, 28,198 late. Received + 30: 6,025 late. Missing: invoice ID, partials, credit notes, small invoices, open items.
```

### 5. Baton Rouge Open Checkbook (USA)

```text
Dataset and source link: https://data.brla.gov/d/7qhq-wwsg
Access and permission: downloadable, public domain.
Size and coverage: 815,422 lines, 2000 to Nov 2026. 2025: 75,443 invoices, 52 departments, 3,188 vendors (by name).
Fields available: invoice number, invoice date, check date and number, statuses, line amount, vendor name, department. No vendor ID, no due date.
Can we determine the balance at due date? By derivation (net 30). 2025: 61,228 paid in 30 days or fewer, 14,032 after. Missing: terms, stable supplier ID, open invoices.
```

### 6. HighRadius intern extracts (known source, new facts)

```text
Dataset and source link: our mirror = Kaggle pradumn203/payment-date-prediction-for-invoices-dataset (byte-identical); second extract github.com/19nixon19/Highradius_internship
Access and permission: downloadable, permission unknown. No HighRadius release or terms found; uploader licences are not valid grants.
Size and coverage: mirror 48,839 unique invoices; second extract 50,000 (4,175 hidden). Union 96,551 invoices, 1,290 customers, Dec 2018 to May 2020.
Fields available: invoice and customer IDs, seller business_code, posting/create/baseline dates, due date, terms code, amount, USD/CAD, clear date. No partials, credit notes or reversals.
Can we determine the balance at due date? For cleared rows only, assuming one full clearing. isOpen=1 rows are a hidden test split: drop them.
```

### 7. Comune di Vicopisano payment timeliness (Italy), schema template only

```text
Dataset and source link: https://dati.toscana.it/dataset/0922871f-28b9-4784-816f-7be48dfc510e
Access and permission: downloadable, CC BY 4.0.
Size and coverage: one buyer, about 1,000 invoices per year, 2018 to 2020, paid only.
Fields available: supplier, invoice number, arrival date, payment mandate date, statutory due date, days late, amount.
Can we determine the balance at due date? Yes, directly, but almost all on time (2020: 1,030 on time, 5 late). Useful as a schema reference only.
```

## Analog datasets for training (not invoices)

| Dataset | Access | Mapping to "balance at due date" | What is lost |
| --- | --- | --- | --- |
| [Home Credit installments_payments](https://www.kaggle.com/competitions/home-credit-default-risk/data) | Kaggle login plus competition rules (likely non-commercial, not read) | Instalment amount minus payments dated on or before the due day. 12.9M instalments, 340k clients, 641k with partial payments, 8.5% with a balance left | Consumer, no seller, relative dates only, no dated bank transactions |
| [UCI Taiwan credit card default](https://archive.ics.uci.edu/dataset/350) | CC BY 4.0 | Monthly bill vs next payment and status code | No dates, revolving credit, one 6-month window |
| Berka / PKDD'99 Czech bank | research release, no formal license | Monthly loan instalment paid or missed, with account balances and transactions | 682 loans, no late-but-paid signal (already in README) |
| [BPI Challenge 2019](https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1) | CC BY 4.0 | Invoice to clearing time (median 64 days) | No due date, no terms, one payer company |

## Second priority: bank data for the same buyers

Nothing usable found. Checked: Codat sandbox and Plaid custom users (synthetic, written by us, no signal), Bank of Cyprus sandbox (static mock), JPMorgan synthetic sets (no invoices or balances), Xero (aggregates only), MarketFinance (aggregates only), BPLIM e-Fatura (internal researchers only, no dates), ESMA ABCP template (aggregate). Worth watching: arXiv 2510.16066, a Malaysian MSME study with 6 months of bank statements and default labels, "intended" for release.

The realistic path is still a partner: an invoice-finance platform or bank sharing pseudonymised invoices plus account data under a research agreement.

## Other leads to follow up

- Mendeley "Atomic Common-Day Invoice Clearing" (https://data.mendeley.com/datasets/28rbmvwsm9, CC BY 4.0): 749,952 real B2B invoices with pseudonymous debtor and creditor, issue and due dates, no payment dates. Ask the authors whether clearing dates exist.
- Lieberman et al. 2025 JFE "Show me the receipts" uses a commercial B2B payment-experience exchange. Replication package: https://data.mendeley.com/datasets/b9y47f5skn/1. Check what it includes.
- Gipuzkoa provincial "invoices received" files for dozens of municipalities: API refused connections, retry.
- Italian ministry per-invoice timeliness PDFs carry due and payment dates, but need scraping, about 40 rows per quarter per body.
- Smart Data Foundry administrators (FRP Advisory) and Sage Data for Good: ask whether SMB Invoices access transfers.

## Dead ends

- Italy PCC/RGS open data and regional sets: aggregates only.
- UK prompt-payment (Reg 113) files and spend-over-£500 files: aggregates, or payment date only.
- France DGFiP payment-delay sets: aggregates.
- Connecticut OpenLedger: invoice date equals payment date.
- Dallas: invoice fields empty.
- IBM Watson AR sample: synthetic, 2,466 rows, licence unknown.
- WideWorldImporters: the simulator pays everything at once.
- Kaggle sonalisingh1411: origin unknown, label mismatch.

## Not verified

- Home Credit rules text.
- Zaragoza license text.
- Montgomery and Baton Rouge net-30 rule.
- LA `transaction_date` definition.
- Canada and New Zealand portals.
- Credit bureaus (D&B, Experian, Creditsafe, Cerved).
- Brazil duplicatas.
- India TReDS.
