# Demo and real app

PAYOTO runs as two versions of the same web app. The URL picks one, and the choice is kept for
that browser tab.

| Version | URL | Who it is for |
| --- | --- | --- |
| Guided demo | `/ui/?mode=demo` (short link `/demo`). Also the default for `/ui/`. | A walk through the story with one person driving. |
| Real app | `/ui/?mode=real` (short link `/app`) | Anyone trying PAYOTO themselves. |

On the hosted copy, use the same paths after its address.

## What each one shows

The guided demo has the account picker to play any company, and the demo controls. They sit on
the account picker and in the Presenter menu in the top bar: Start from the delivery, Skip to the
approved invoice, Suspicious delivery, Jump ahead, Debt circles, Go to the due date, Buyer does
not pay, and Connect a phone. These buttons move the clock or play scenarios so the story fits
in a few minutes.

The real app signs you in as one company and shows only what that company does in practice. A
supplier issues invoices and asks to be paid early. A buyer approves bills and pays them. The
bank approves or declines early payments, decides on buyers joining the programme, sets limits,
clears debt circles and checks accounts. There are no buttons that fake time or act as another
company.

## One backend, one set of data

Both versions talk to the same backend and see the same data. A demo run changes what the real
app shows, and the other way round. To get back to a clean start, press Start from the delivery
in the guided demo.

## What stays honest in both

- The bank's decision lists every check it made. When the AI late-payment model reads demo
  payment history, the decision says so: the Jinius sandbox holds only test invoices, so there is
  no real history to read yet.
- The bank accounts page reads balances from the Bank of Cyprus sandbox. Those balances are
  simulated by the bank sandbox. They are not real money. Without a sandbox connection the page
  says the balances are practice values.
