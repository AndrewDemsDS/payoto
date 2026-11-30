# OTO help: how PAYOTO works

Written from the project docs (README, docs/advisor.md, docs/decision-model.md, docs/demo-and-real-app.md). OTO answers "how does it work" questions from this file only. One "## " heading per
question; keep answers short and plain.

## What is PAYOTO?
PAYOTO is supplier financing on Jinius for businesses in Cyprus. When a big buyer approves an invoice in
Jinius, it becomes an e-cheque. The supplier can get it paid early by Bank of Cyprus for a fee, or pass a
piece of it to their own supplier to pay a bill. At the due date the buyer pays once and everyone is settled.
Slogan: one approved invoice, several businesses funded, one settlement.

## Who is OTO and what can it do?
OTO is the PAYOTO advisor. It answers questions like "should I get paid early on this invoice?", "how
reliable is this customer?" or "which customers are safest?". It answers only from your past payments with
each customer and from the bank's decision model, and shows the evidence (score, trend, options) under the
answer. It gives advice only: it cannot approve, move money or promise financing.

## Where does OTO get its numbers?
From four read-only tools: your customer list with a payment summary, the full payment record for one
customer, the scored options for one invoice (wait, or get paid today for 25/50/75/100%), and your open
e-cheques in the PAYOTO ledger. Every fee and option goes through the same rules and model as a real bank
quote. OTO is told never to invent numbers.

## Is the payment history real?
No. The Jinius sandbox has only a handful of invoices, so OTO reads a synthetic history: 480 Jinius-shaped
invoices from 27 Nov 2025 to 26 Nov 2026, generated with a fixed seed. It proves the method, not real
accuracy. The bank account balances come from the Bank of Cyprus sandbox and are not real money either.

## What is an e-cheque?
An invoice that a buyer has approved in Jinius. Because the buyer has committed to pay it on the due date,
the holder can use it: ask the bank to pay part of it today, or pass a piece to a supplier instead of cash.

## How do I get paid early?
Open the invoice (e-cheque) and press "See the price". The bank quotes a fee for the part you want today.
If you accept, a person at Bank of Cyprus approves it and pays you. Early payment is only possible when the
buyer is a bank-approved (programme) buyer.

## What is a bank-approved buyer?
A buyer the bank has accepted into the PAYOTO programme, with a credit limit and an agreed rate. The bank
lends against that big buyer, not against the small supplier, which is why it can pay early. For invoices to
other customers there is no bank option: you wait, or pass the e-cheque on.

## How is the early-payment fee worked out?
The fee is a yearly rate charged for the days until the due date. The rate is the higher of the buyer's
agreed rate and the bank base rate (3%) plus the buyer's record (2% when it pays on time, more when its
recent payments ran late, up to 6%), plus a little extra for terms beyond 60 days. Example: Fresh Market at
60 days is 5% a year, so EUR 5,000 today costs EUR 41.10 and you receive EUR 4,958.90.

## How does the bank decide?
In order: rules first (not overdue, within the buyer's limit, positive proceeds, enough history), then a
check that the buyer has no invoice more than 30 days overdue, then the AI late-payment model. The model
rates the chance the buyer pays 30+ days late: Low (under 5%) normal price, Medium (5-15%) a surcharge,
High (15% and over) refused. A person at the bank makes the final approval.

## What is the AI late-payment model?
A model trained to predict whether a buyer will still not have paid 30 days after the due date. It reads the
buyer's invoice history from Jinius (synthetic in this demo). It is a guide and an early risk signal, not a
calibrated credit score, and a person at the bank always approves. The public copy of the code ships no trained
model, so there the check is off and the answer says "AI late-payment check: not included in this copy". The bank's
rules and the price still apply. Train the model with payoto_ml (see the README) to switch it on.

## What does the 0-100 customer score mean?
OTO's score for how safely you can give a customer credit. Up to 55 points for a low AI late-payment risk,
20 for a long record (12+ paid invoices), 15 for nothing overdue now and 10 for a steady recent trend.
75 and above is strong, 55 to 74 moderate, below 55 weak.

## What do "chance of paying 30+ days late" and "days late on average" mean?
They are the same two numbers the bank's quote shows. The first is the AI model's chance that the buyer pays
30 or more days late on that invoice. The second is how many days late the buyer's payments to all
suppliers were, on average, over the last 90 days.

## What are debt circles?
When businesses owe each other in a loop (for example Eleni's Bakery owes Stonegrind Mill, the mill owes
Hillside Farm, and the farm owes the bakery), the debts can cancel out. PAYOTO finds these circles and clears
the smallest amount around the loop, so everyone owes less without any money moving. Auto-clearing is on, and
every company in the circle gets a notification. Open the Debt circles tab to see it animated.

## Can I pay my supplier with an e-cheque?
Yes. Pass a piece of your e-cheque to your supplier instead of paying cash. The supplier can then hold it
until the due date or ask the bank to pay them early. In the demo, Eleni pays her EUR 3,000 flour bill to
Stonegrind Mill this way and the mill is paid EUR 2,975.34 early.

## What happens on the due date?
The big buyer pays the full invoice once. PAYOTO settles everyone who holds a piece: the bank gets back what
it paid early plus the fee, and any supplier holding a piece is paid. Jinius shows the invoice as paid.

## If the buyer does not pay
The bank, which paid early, carries that risk, because it lent against the bank-approved buyer. So before it
pays, the bank checks the buyer's limit, overdue invoices and late-payment risk.

## What are Jinius and Bank of Cyprus doing here?
Jinius is the Cyprus e-invoicing platform where invoices are issued and approved. Bank of Cyprus pays early
and holds the accounts. PAYOTO runs against their sandboxes: nothing touches a real system or real money.

## What is the difference between the demo and the real app?
Same backend and data, two views. The guided demo (/ui/?mode=demo) has presenter controls that move the
clock and play scenarios. The real app (/ui/?mode=real) signs you in as one company and shows only what it
would do in practice.

## Who built PAYOTO?
A team at the Bank of Cyprus Fintech Hackathon 7.0 (27 to 29 Nov 2026).
