# Jinius ERP API: what PAYOTO uses

Notes from calls made against the Jinius integration sandbox on 27 and 28 Nov 2026. Each "Works" line
was run and worked at that time. This is a working note, not an official Jinius document. Vendor
documents are not redistributed here: for the real API guide and terms see the Jinius public pages
(https://www.jinius.com.cy) and the help centre, and ask Jinius for sandbox access.

## ERP API (the one the core uses)

The core talks to Jinius through the ERP API. Tested end to end on 27 Nov: the core issued an
invoice as the bakery and the supermarket approved it. Jinius shows it approved, created through
the ERP API.

Base: `https://api.integration.platform.cy`

| Call | As | Does | State |
|---|---|---|---|
| `POST /oauth/token` (form: `grant_type=client_credentials`, `client_id`, `client_secret`) | each company | Token, lasts 300 s | Works |
| `POST /v3/invoices` | supplier | Create. Returns the invoice id (keep it as `external_ref`). Status `WaitingApproval`. | Works |
| `GET /v3/invoices/{id}` | either side | One invoice: status, `payments`, `supportingFilesIds` | Works |
| `GET /v3/invoices/receivable?page=&status=` | supplier | Invoices I issued. Paged. Filter by status, e.g. `Paid`. | Works |
| `GET /v3/invoices/payable?page=&status=` | buyer | Invoices I owe | Works |
| `GET /v3/legalentities?vatNumber=&companyRegistrationNumber=` | anyone | Company lookup (two identifiers) | Works |
| `POST /v3/invoices/{id}/supportingfiles` (multipart, field `file`) | supplier | Attach a file. Returns `fileId`. PDF, CSV, JPEG, PNG or XLSX only. | Works |
| `POST /v3/invoices/{id}/approve`, no body | buyer | Approve. Status `Approved`. | Works |
| `POST /v3/invoices/{id}/markaspaid` with `{"paymentAmount": 8000.00, "paymentMethod": "Other", "referenceNumber": "<bank ref>", "comments": "..."}` | buyer | Manual payment. Payment `PendingApproval`, invoice `InReview`. PAYOTO settlement puts the Bank of Cyprus payment reference in `referenceNumber` (max 50 chars), so the Jinius record points to the bank payment. | Works |
| `POST /v3/invoices/{id}/payments/{paymentId}/accept` | supplier | Confirm the payment. Invoice `Paid` when the full amount is in. | Works |
| `POST /v3/invoices/{id}/reject` with `{"rejectionReason"}` | buyer | Reject a waiting invoice | Works |
| `POST /v3/invoices/{id}/void` | supplier | Void a waiting invoice | Works |
| `POST /v3/invoices/{id}/payments` with `{"paymentAmount"}` | buyer | Pay through 1bank. Returns `PendingApproval`; about 10 s later the payment is `Completed` and the invoice `Paid`. Needs the setup below. | Works |
| `POST /v3/creditnotes` | supplier | Credit note. Needs two identifiers per party. | Route exists |
| `POST /v3/remittances` | | Remittance file upload (returns 415 to JSON) | Route exists |
| `POST /v3/invoices/{id}/setAsPaid` with `{"paymentAmount", "paymentMethod": "Other", "invoicePaymentDate"}` | supplier | Mark paid in one step, no buyer action | Works |
| `POST /v3/invoices/{id}/acceptPayment` with `{"paymentAmount"}` | supplier | Accept the latest pending payment by amount (no payment id needed) | Works |
| `POST /v3/invoices/{id}/declinePayment` | supplier | Decline the latest pending payment. Invoice back to `Approved`. | Works |
| `POST /v3/payments/setAsPaid` with `{"invoiceAmounts": [{"id", "amount"}], "totalPaymentAmount", "paymentMethod"}` | supplier | One payment settling several invoices to the same buyer. Credit notes can count towards it. | Works |
| `GET /v3/payments/{id}` | supplier | One payment with all its invoice ids | Works |
| `POST /v3/invoices/{id}/creditNotes` (invoice-shaped body) | supplier | Credit note on an invoice. Lowers the outstanding amount at once. | Works |
| `GET /v3/invoices/{id}/creditNotes`, `GET /v3/creditNotes/issued` | supplier | List credit notes | Works |
| `POST /v3/invoices/{id}/creditNotes/{cnId}/void` | supplier | Void a credit note | Works |
| `GET /v3/invoices/receivable?modifiedAfterDate=YYYY-MM-DD HH:mm` | either | Only what changed since (UTC). Use instead of webhooks. Also `documentNumber`, `pageSize` (default 50), `orderBy`, `sortOrder`, and the other party's `vatNumber` plus `companyRegistrationNumber` together. | Works |
| `GET /v3/legalEntities/exists?VatNumber=&CompanyRegistrationNumber=` | anyone | 200 `true`, or 404 if unknown | Works |
| `POST /v3/invoices/{id}/attachPdf` (multipart `file`) | supplier | Attach the invoice PDF itself | Works |
| `GET /v3/invoices/{id}/files/{fileId}` | either | Signed download link. Can return 500 for a few seconds right after upload. | Works |
| `GET /v3/invoices` | supplier | 403. Use `/receivable` or `/payable`. | Refused |

A payment as returned: `{"kind": "Manual", "id", "amount", "currency", "status": "PendingApproval" or "Completed", "invoicePaymentDate", "comments"}`. This is the history the trust score reads.

1bank payment needs, on each company's Payments settings page: an IBAN under "Get Paid" (the payee) and a "Pay Others with 1bank" connection (the payer). All four companies are connected through the sandbox mock login. Eleni's Bakery has an IBAN. The IBAN must pass the check-digit test (PS129) and must not be used by any other company on the platform: a repeat fails with PS404 (gRPC ALREADY_EXISTS), and the IBANs the bank sandbox reports for its test accounts are already taken. Use a fresh random valid IBAN. The guide's special IBANs force pending or rejected outcomes.

Send `Authorization: Bearer <token>` and `Accept: application/json` on every call.

Create body (fields that matter):

```json
{
  "documentNumber": "PAYOTO-0001",
  "issueDate": "2026-11-27",
  "dueDate": "2027-01-26",
  "description": "Bread delivery",
  "issuerVatNumber": "CY90000002A", "issuerCompanyRegistrationNumber": "HE900002",
  "recipientVatNumber": "CY90000001A", "recipientCompanyRegistrationNumber": "HE900001",
  "lineItems": [{"code": "BREAD", "description": "Bread trays", "quantity": 20, "unit": "Boxes",
                 "price": 400.00, "discountPercentage": 0, "discount": 0,
                 "taxPercentage": "None", "taxAmount": 0, "lineTotal": 8000.00}],
  "net": 8000.00, "vatAmount": 0, "totalAmount": 8000.00, "discount": 0, "initial": 8000.00
}
```

Rules:

- Payment dates must be on or after the issue date and not in the future. Past issue and due dates are accepted, so real late-payment history can be created.
- `paymentMethod`: Other, ManualCash or ManualCheque. `bankCode`: ANC, AST, BOC, CDB, HBP, HFC.
- Each party needs two identifiers: registration number and VAT number. One alone gives 400.
- Do not send TIN fields: the lookup fails with 404 "Could not find a legal entity".
- Amounts are euros with decimals, not cents.
- `documentNumber` must be new every time.
- No PDF is needed to create an invoice.
- `unit`: Boxes, Kilos, Pieces, Litres, Activity, Months, Days, Hours.
- `taxPercentage`: None, Exempted, ThreePercent, FivePercent, NinePercent, NineteenPercent.

Sandbox companies:

| Company | Registration | VAT | ERP client |
|---|---|---|---|
| Magics Fresh Market | HE900001 | CY90000001A | Yes |
| Eleni's Bakery | HE900002 | CY90000002A | Yes |
| Stonegrind Flour | HE731903 | 47731903M | Not yet |
| Magics City Services | HE731904 | 47731904M | Not yet |

A company's client id is its company id. Get the secret from Settings, Developer for that company.
Keep secrets in `.env`, never in the repo.

Not tested on the ERP API: standalone credit notes, remittance upload. For field-level detail, use the Jinius API documentation that Jinius gives its integrators.

## Not checked

- Webhook event types and signature format (no receiver was set up). `modifiedAfterDate` polling is used instead.
- Real 1bank and JCC payments (no subscription in the sandbox).
- In the sandbox, payments between these companies are manual payments only.
