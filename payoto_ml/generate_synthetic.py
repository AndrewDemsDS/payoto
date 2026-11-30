"""Build reproducible ML snapshots from PAYOTO's synthetic invoice fixture."""

import argparse
import hashlib
import json
import random
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import median_low


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent / "backend" / "fixtures" / "history.json"
OUTPUT = ROOT / "synthetic_snapshots.json"
SEED = 42
APPROVAL_DAYS = 4
WINDOW_DAYS = 90
OPENING_BALANCE_CENTS = 5_000_000
DAY = timedelta(days=1)
WINDOW = timedelta(days=WINDOW_DAYS)


def parse_day(value):
    return date.fromisoformat(value[:10])


def euro_cents(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def load_invoices(fixture):
    if fixture.get("synthetic") is not True:
        raise ValueError("The generator requires PAYOTO's synthetic invoice fixture")
    invoices = []
    for record in fixture["invoices"]:
        if record["currency"] != "EUR" or record["status"] not in {
            "Approved", "Paid", "WaitingApproval",
        }:
            continue
        payments = sorted(
            (parse_day(payment["invoicePaymentDate"]), euro_cents(payment["amount"]))
            for payment in record["payments"] if payment["status"] == "Completed"
        )
        invoices.append({
            "id": record["id"],
            "seller": record["issuerOrgId"],
            "buyer": record["recipientOrgId"],
            "issued": parse_day(record["issueDate"]),
            "due": parse_day(record["dueDate"]),
            "amount": euro_cents(record["totalAmount"]),
            "payments": payments,
        })
    return sorted(invoices, key=lambda invoice: (invoice["issued"], invoice["id"]))


def paid_through(invoice, cutoff):
    """Return the paid amount and, if known, the date the total was reached."""
    amount = 0
    fully_paid = None
    for posted, payment in invoice["payments"]:
        if posted > cutoff:
            break
        amount += payment
        if amount == invoice["amount"]:
            fully_paid = posted
    if amount > invoice["amount"]:
        raise ValueError(f"Payments exceed the amount of fixture invoice {invoice['id']}")
    return amount, fully_paid


def invoice_snapshot(invoices, side, as_of):
    counterparty = "seller" if side == "payables" else "buyer"
    rows = []
    for invoice in invoices:
        if invoice["issued"] + timedelta(days=APPROVAL_DAYS) > as_of:
            break
        amount_paid, paid_date = paid_through(invoice, as_of - DAY)
        rows.append({
            "invoice_id": invoice["id"],
            "amount_cents": invoice["amount"],
            "paid_cents": amount_paid,
            "outstanding_cents": invoice["amount"] - amount_paid,
            "issue_date": invoice["issued"].isoformat(),
            "due_date": invoice["due"].isoformat(),
            "fully_paid_date": paid_date.isoformat() if paid_date else None,
            "counterparty_id": invoice[counterparty],
        })
    return rows


def make_bank_ledgers(by_company, invoices, start, cutoff, rng):
    payments = defaultdict(lambda: defaultdict(list))
    for invoice in invoices:
        for posted, amount in invoice["payments"]:
            payments[invoice["buyer"]][posted].append(("DEBIT", amount))
            payments[invoice["seller"]][posted].append(("CREDIT", amount))

    ledgers = {}
    for company, sides in sorted(by_company.items()):
        warmup_amounts = [
            invoice["amount"]
            for invoices_on_side in sides.values()
            for invoice in invoices_on_side
            if invoice["issued"] < start + WINDOW
        ]
        scale = median_low(warmup_amounts) if warmup_amounts else 100_000
        balance = OPENING_BALANCE_CENTS
        ledger = {}
        current = start
        while current <= cutoff:
            activity = list(payments[company].get(current, ()))
            if current.weekday() in (0, 2, 4):
                activity.append(("CREDIT", max(1, scale * rng.randint(20, 180) // 100)))
            if current.weekday() in (1, 3):
                activity.append(("DEBIT", max(1, scale * rng.randint(25, 150) // 100)))
            transactions = [
                {"date": current.isoformat(), "direction": direction, "amount_cents": amount}
                for direction, amount in activity
            ]
            ledger[current] = (balance, transactions)
            balance += sum(amount if direction == "CREDIT" else -amount
                           for direction, amount in activity)
            current += DAY
        ledgers[company] = ledger
    return ledgers


def build_snapshots(fixture, seed):
    invoices = load_invoices(fixture)
    cutoff = parse_day(fixture["as_of"])
    start = invoices[0]["issued"]
    by_company = defaultdict(lambda: {"payables": [], "receivables": []})
    for invoice in invoices:
        by_company[invoice["buyer"]]["payables"].append(invoice)
        by_company[invoice["seller"]]["receivables"].append(invoice)

    ledgers = make_bank_ledgers(by_company, invoices, start, cutoff, random.Random(seed))
    for invoice in invoices:
        as_of = invoice["issued"] + timedelta(days=APPROVAL_DAYS)
        due = invoice["due"]
        if as_of < start + WINDOW or not as_of < due <= cutoff:
            continue
        _, paid_date = paid_through(invoice, due)
        buyer = invoice["buyer"]
        ledger = ledgers[buyer]
        transactions = [
            transaction
            for lag in range(WINDOW_DAYS, 0, -1)
            for transaction in ledger[as_of - lag * DAY][1]
        ]
        yield {
            "sample_id": "SYN-" + invoice["id"],
            "buyer_id": buyer,
            "as_of": as_of.isoformat(),
            "synthetic": True,
            "generation_seed": seed,
            "jinius": {
                side: invoice_snapshot(history, side, as_of)
                for side, history in by_company[buyer].items()
            },
            "boc": {
                "available_balance_cents": ledger[as_of][0],
                "window_days": WINDOW_DAYS,
                "complete": True,
                "transactions": transactions,
            },
            "outcome": {
                "due_date": due.isoformat(),
                "observed_until": due.isoformat(),
                "fully_paid_date": paid_date.isoformat() if paid_date else None,
            },
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    source = SOURCE.read_bytes()
    rows = list(build_snapshots(json.loads(source, parse_float=Decimal), args.seed))
    if not rows:
        parser.error("No mature snapshots could be generated from the invoice fixture")
    with args.output.open("w", encoding="utf-8", newline="\n") as output:
        output.write("[\n")
        output.write(",\n".join(json.dumps(row, separators=(",", ":")) for row in rows))
        output.write("\n]\n")
    late = sum(row["outcome"]["fully_paid_date"] is None for row in rows)
    print(f"Wrote {len(rows)} synthetic snapshots ({late} late, {len(rows) - late} on time).")
    print(f"Seed {args.seed}. Fixture SHA-256 {hashlib.sha256(source).hexdigest()}.")


if __name__ == "__main__":
    main()
