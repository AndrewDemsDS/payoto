# Bank of Cyprus sandbox: API map

Mapped 2026-11-27 from the developer portal (`https://sandbox.bankofcyprus.com`, IBM API Connect). The
OpenAPI specs are on the bank's public developer portal and are not redistributed here. The specs were read first. Live calls followed once an application existed: see Live results.

## Portal state

- The portal login uses the username, not the email address.
- An app (client id and secret) and a product subscription are needed before any call.

## Products and APIs

| Product | APIs | Use for |
|---|---|---|
| B2B-APIs-Product | B2B Payments, Subscription, Accounts, Customer, JWS sign/verify | Payout and settlement without per-payment consent |
| PSD2-AISP-PISP-Product | PSD2 Payments, Subscription, Accounts | Account read plus consented single payments |
| PSD2-AISP-Product | Subscription, Accounts | Account read only |
| PSD2-PISP-Product | PSD2 Payments | Payments only |
| psd2-customer-information-product | Customer account info | Customer details |

Specs (Swagger 2.0) for b2b-payments, psd2-payments, accounts, subscription, customer, custinfo and jws are on the developer portal.

## Transport and auth

- Base: `https://sandbox-apis.bankofcyprus.com/df-boc-org-sb/sb/psd2`
- Token: `POST /oauth2/token`. Application flow (client credentials) with scope `TPPOAuth2Security`.
  User flow (authorization code) at `/oauth2/authorize` with scope `UserOAuth2Security`.
- JWS helper: base `.../sb/jwssignverifyapi`, `POST /sign` and `POST /verify`, header `X-IBM-Client-Id`.
- Required headers on B2B payment calls: `Authorization`, `journeyId`, `originUserId`, `subscriptionId`,
  `timeStamp`. Many optional ones exist (`correlationId`, `tppId`, `lang`, the `origin*` family).
- Errors: `{fatalError, error: {code, severity, description, additionalDetails[]}}`.

## Endpoints (36)

B2B Payments:

| Call | Does |
|---|---|
| `POST /v1/massPayments` | Many payments, each with its own debtor and creditor |
| `GET /v1/massPayments` | Mass payment status |
| `POST /v1/payments/groupPayments` | One debtor pays many creditors |
| `GET /v1/payments/groupPayments` | Group payment status |
| `DELETE /v1/b2bPayments/{paymentId}` | Cancel an authorised payment |
| `GET /v1/utilityBillCompanies` | Utility companies |
| `GET /v1/groupAndMassPayments/healthCheck` | Smoke test |

PSD2 Payments: `POST /v1/payments/initiate`, `POST /v1/payments/{id}/execute`, `GET /v1/payments/{id}`,
`GET /v1/payments/{id}/status`, `DELETE /v1/payments/{id}`, `GET /v1/payments/{id}/funds-confirmation`,
`POST /v1/payments/fundAvailability`, `GET /v1/payments/accounts/{accountId}`,
`POST /v1/payments/standingOrder/initiate`, `POST /v1/payments/groupPayments/initiate`,
`POST /v1/payments/massPaymentsXML`, `GET /v1/payments/massPaymentsXML/{id}`,
`GET /v1/payments/utilityBillCompanies`, `GET /v1/payment/healthCheck`.

Accounts: `GET /v1/accounts`, `/v1/accounts/{id}`, `/{id}/balance`, `/{id}/statement`,
`GET /v1/accnts/healthCheck`.

Subscription: `POST /v1/subscriptions`, `GET|PATCH|DELETE /v1/subscriptions/{id}`,
`GET /v1/subscriptions/accounts/{accountId}`, `GET /v1/subscription/healthCheck`.

Customer: `GET /v1/customers`, `GET /v1/customer-information/{userId}`, plus health checks.

## Fit to the PAYOTO story

| Story step | Call | Body essentials |
|---|---|---|
| Bank pays the bakery EUR 4,958.90 and the mill EUR 2,975.34 | `POST /v1/massPayments` | `numberOfTransactions`, `massPayments[]` each with `debtor.accountId` and `massPaymentCreditor.accountId` |
| Buyer pays EUR 8,000 once, split to current holders | `POST /v1/payments/groupPayments` | `type: GROUP_PAYMENT`, `totalAmount`, `numberOfTransactions`, `debtor.accountId`, `companyInfo.identification`, `groupPayments[]` with creditor `accountId`, `bankId`, `amount`, and `endToEndId` for our settlement id |
| Verified balance on the overview | `GET /v1/accounts/{id}/balance` | needs a subscription id |

The group payment reply carries `paymentId` and `status {code, refNumber}`. Store `refNumber` as the
external reference. This is the route that pays holders directly, which Jinius cannot do.

Spec details to watch: `totalAmount` is a string and each line `amount` is a number, so convert cents
at the adapter edge. Amount units (euros or cents) are not stated in the spec.

## Live results, 27 Nov

Full access works. A sandbox app registered for the project is subscribed to `B2B-APIs-Product` and `PSD2-AISP-PISP-Product`. The
subscription was active until Feb 2027 with the six test accounts. Credentials and the
subscription id live in the local `.env` only (`BOC_CLIENT_ID`, `BOC_CLIENT_SECRET`,
`BOC_SUBSCRIPTION_ID`, `BOC_REDIRECT_URI`).

### The fix for `error=badstate`

Put `redirect_uri` in the authorize URL **unencoded**, exactly as the bank's guide shows. Encoding it
(`encodeURIComponent`) makes the bank's own consent app fail its `rstate` check and redirect with
`error=badstate`, even though the consent is saved. Found by comparing with the bank's Postman suite
and earlier hackathon code, then confirmed live.

### Working flow

1. App token: `POST /oauth2/token`, form `grant_type=client_credentials`, `client_id`, `client_secret`, `scope=TPPOAuth2Security`.
2. `POST /v1/subscriptions` with headers `Authorization`, `Content-Type`, `timeStamp` (epoch ms), `journeyId` (uuid), `originUserId` (the sandbox test customer id), and the accounts and payments body. Returns a PENDING `subscriptionId`. One consent per subscription.
3. Browser to `/oauth2/authorize?response_type=code&redirect_uri=https://localhost/&scope=UserOAuth2Security&client_id=<id>&subscriptionid=<sub>` (redirect raw).
4. Log in as the bank's documented sandbox test customer (see the developer portal). Tick permissions and accounts, Submit, enter the sandbox one-time code, Confirm.
5. Redirect to `https://localhost/?code=...`. Exchange: `POST /oauth2/token` form `grant_type=authorization_code`, `client_id`, `client_secret`, `code`, `scope=UserOAuth2Security`, `redirect_uri=https://localhost/` (without `redirect_uri` the sandbox returns 400).
6. `GET /v1/subscriptions/{id}` with the user token (status INPROGRESS), then `PATCH /v1/subscriptions/{id}` with the selected accounts and payments body. Status becomes ACTV.
7. From then on, the APP token plus header `subscriptionId` is enough.

Registered redirect URLs on the app: `https://localhost/` (the one that works), `https://localhost`,
`http://localhost/`, `https://oauth.pstmn.io/v1/callback`, and the original
`http://localhost:8000/api/v1/integrations/boc/callback` (unencoded form not yet tested).

| Call | Result |
|---|---|
| Token, health checks, subscriptions, utility companies | 200 |
| `GET /v1/accounts` | 200, six accounts (351012345671 to 351092345676) |
| `GET /v1/accounts/{id}/balance` | 200, e.g. EUR 50,000 available on 351012345671 |
| `POST /v1/payments/groupPayments` | 200 `CPLT` with a payment id and reference. The body must be signed first: `POST https://sandbox-apis.bankofcyprus.com/df-boc-org-sb/sb/jwssignverifyapi/sign` (headers `tppId: singpaymentdata`, `env: Sandbox`) returns `{payload, signatures}`, which is what you post. Amounts in euros. Sandbox balances are simulated and barely move. |
| `GET /v1/customer-information/{id}` | 401: the app is not subscribed to that product |

## Documentation

Bank of Cyprus documents are not redistributed here. Use the bank's public pages:

- [Developer portal](https://developer.bankofcyprus.com), including the APIC portals guide and the 1bank B2B API terms.
- [Sandbox portal](https://sandbox.bankofcyprus.com), [How to test our APIs](https://developer.bankofcyprus.com/docs/how-to-test-our-apis), [PSD2 APIs](https://developer.bankofcyprus.com/psd2-apis)

Jinius: see https://www.jinius.com.cy and its help centre for the API guide, and `jinius-api-map.md`
for what PAYOTO calls. The ERP API at `https://api.integration.platform.cy/v3/` works with sandbox client credentials.

## Not checked

- Account reads and any payment, including whether a payment returns `CPLT` at once or stays pending.
- Whether subscribing to B2B-APIs-Product needs approval by the bank.
- The sandbox test accounts and their ids.
