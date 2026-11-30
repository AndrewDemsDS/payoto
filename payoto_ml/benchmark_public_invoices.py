"""Test PAYOTO invoice features on DataBrighten's CC0 synthetic invoice CSV."""

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import numpy as np
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from jinius_model import features
from model_common import day, features_table, load, make_model, target
from tune_models import estimator


PUBLIC_CUTOFF = date(2025, 1, 31)
SHARED_COLUMNS = [
    "j_matured_count",
    "j_on_time_ratio",
    "j_mean_late_days",
    "j_std_late_days",
    "j_matured_completion",
    "j_overdue_debt_ratio",
]


def public_snapshots(path):
    by_buyer = defaultdict(list)
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            invoice_id = row["invoice_id"]
            if invoice_id in seen:
                raise ValueError("Duplicate public invoice ID")
            seen.add(invoice_id)
            issued = day(row["issue_date"])
            due = day(row["due_date"])
            paid = day(row["paid_date"]) if row["paid_date"] else None
            if due <= issued or (paid and not issued <= paid <= PUBLIC_CUTOFF):
                raise ValueError(f"Inconsistent invoice dates for {invoice_id}")
            if not paid and row["status"] not in {"Open", "Overdue"}:
                raise ValueError(f"Unconfirmed payment outcome for {invoice_id}")
            by_buyer[row["client"]].append({
                "invoice_id": invoice_id,
                "issued": issued,
                "due": due,
                "paid": paid,
                "amount": int(Decimal(row["total"]) * 100),
            })

    for invoices in by_buyer.values():
        for invoice in invoices:
            as_of = invoice["issued"]
            due = invoice["due"]
            if due > PUBLIC_CUTOFF:
                continue
            history = []
            for item in invoices:
                if item is not invoice and item["issued"] >= as_of:
                    continue
                paid = item["paid"] if item["paid"] and item["paid"] < as_of else None
                history.append({
                    "invoice_id": item["invoice_id"],
                    "due_date": str(item["due"]),
                    "amount_cents": item["amount"],
                    "paid_cents": item["amount"] if paid else 0,
                    "outstanding_cents": 0 if paid else item["amount"],
                    "fully_paid_date": str(paid) if paid else None,
                })
            paid = invoice["paid"]
            yield {
                "as_of": str(as_of),
                "jinius": {"payables": history, "receivables": []},
                "outcome": {
                    "due_date": str(due),
                    "observed_until": str(due),
                    "fully_paid_date": str(paid) if paid and paid <= due else None,
                },
            }


def metrics(labels, scores):
    return {
        "average_precision": float(average_precision_score(labels, scores)),
        "roc_auc": float(roc_auc_score(labels, scores)),
        "brier": float(brier_score_loss(labels, scores)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-csv", type=Path, required=True)
    parser.add_argument("--training", type=Path, required=True)
    args = parser.parse_args()

    train = [row for row in load(args.training) if target(row) is not None]
    test = list(public_snapshots(args.public_csv))
    # Only counts, days and within-currency ratios are compared across the two datasets.
    X_train = features_table(train, features)[SHARED_COLUMNS]
    X_test = features_table(test, features)[SHARED_COLUMNS]
    y_train = np.array([target(row) for row in train])
    y_test = np.array([target(row) for row in test])
    prior = np.full(len(y_test), y_train.mean())
    report = {
        "public_csv_sha256": hashlib.sha256(args.public_csv.read_bytes()).hexdigest(),
        "train_rows": len(train),
        "external_rows": len(test),
        "external_late_rate": float(y_test.mean()),
        "external_complete_inputs": int(X_test.notna().all(axis=1).sum()),
        "prior": metrics(y_test, prior),
    }
    models = {name: make_model(name) for name in ("tree", "forest", "boosting")}
    models["logistic"] = estimator("logistic", {"C": 0.03})
    for name, model in models.items():
        model.fit(X_train, y_train)
        report[name] = metrics(y_test, model.predict_proba(X_test)[:, 1])
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
