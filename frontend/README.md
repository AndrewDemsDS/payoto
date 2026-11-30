# PAYOTO frontend

One React app with two faces, chosen by who you act as (top right):

- **Business** (bakery, mill, market, city): invoices synced with Jinius, approve, get paid today
  (price, reasons, send to the bank), pass a piece to your supplier, accept offers, pay once.
- **Nexus** (bank operator / read-only analyst): funding queue with approve-and-pay through
  Bank of Cyprus, buyer limits, who holds what, BoC account balances.
- **Activity**: the story in plain words with the real Jinius and BoC references.
- **Demo** buttons (left): reset, jump to "approved" or "both funded", move the demo date.

Look: follows the Jinius Business portal style (teal #1BA2AF, Ubuntu, pill buttons, white cards,
plum/teal summary tiles), labelled "PAYOTO · works with Jinius". No Jinius or Bank of Cyprus logos.
Each dashboard shows three tiles and one "what's next" card with the single action to take.

## Run

```bash
npm install
npm run dev        # http://localhost:5173, API proxied to the backend on :8000
npm run build      # then the backend serves it at http://localhost:8000/ui/
```
