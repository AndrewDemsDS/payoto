"""Fit the advisor's late-payment score on the SYNTHETIC history. Standard library only.

    cd backend && python -m app.advisor.train        # writes app/advisor/late_model.json

One sample per invoice in backend/fixtures/history.json whose outcome is known at `as_of`:
  - inputs: the seven decision-model features, computed from the SAME seller->customer pair's earlier
    invoices that were both due and paid before this invoice was issued (no peeking ahead)
  - label:  1 if paid more than 7 days after the due date, or still unpaid more than 7 days past due
Invoices still inside their 7-day grace window at `as_of` are left out (outcome unknown).

It first fits on invoices issued before HOLDOUT_FROM and reports ROC-AUC on the later ones (a
chronological check), then refits on everything for the saved model. The data is made up, so the
check shows the pipeline works, not that the score is accurate on real companies.
"""
import json
import math
from datetime import date, timedelta

from app.advisor import evidence
from app.advisor.model import FEATURES, FORMAT, MODEL_FILE, features, logistic

HOLDOUT_FROM = date(2026, 8, 1)
L2 = 0.01
STEPS = 4000
LR = 0.2


def samples() -> list[tuple[date, dict, int]]:
    cutoff = evidence.as_of()
    rows = evidence.invoice_rows()
    by_pair: dict[tuple, list[dict]] = {}
    for r in rows:
        by_pair.setdefault((r["seller_id"], r["buyer_id"]), []).append(r)
    out = []
    for pair_rows in by_pair.values():
        for r in pair_rows:
            issue, due = date.fromisoformat(r["issue_date"]), date.fromisoformat(r["due_date"])
            if r["paid_date"]:
                y = int(r["days_late"] > evidence.MATERIAL_LATE_DAYS)
            elif cutoff > due + timedelta(days=evidence.MATERIAL_LATE_DAYS):
                y = 1
            else:
                continue  # outcome not known yet
            x = features(evidence.prior_delays(pair_rows, issue), due, (due - issue).days)
            out.append((issue, x, y))
    return out


def _matrix(data):
    keys = list(FEATURES)
    X = [[x[k] for k in keys] + [1.0 if x["previous_count"] else 0.0] for _, x, _ in data]
    Y = [y for _, _, y in data]
    return X, Y


def fit(data) -> dict:
    """L2-regularised logistic regression by gradient descent on standardised inputs, then mapped
    back to raw-feature weights in the decision model's file format."""
    X, Y = _matrix(data)
    n, k = len(X), len(X[0])
    mu = [sum(r[j] for r in X) / n for j in range(k)]
    sd = [math.sqrt(sum((r[j] - mu[j]) ** 2 for r in X) / n) or 1.0 for j in range(k)]
    mu[-1], sd[-1] = 0.0, 1.0  # keep the has-history flag as 0/1
    Z = [[(r[j] - mu[j]) / sd[j] for j in range(k)] for r in X]
    w, b = [0.0] * k, 0.0
    for _ in range(STEPS):
        gw, gb = [0.0] * k, 0.0
        for z, y in zip(Z, Y):
            e = logistic(b + sum(wj * zj for wj, zj in zip(w, z))) - y
            gb += e
            for j in range(k):
                gw[j] += e * z[j]
        b -= LR * gb / n
        w = [wj - LR * (g / n + L2 * wj) for wj, g in zip(w, gw)]
    raw = [w[j] / sd[j] for j in range(k)]
    base = b - sum(w[j] * mu[j] / sd[j] for j in range(k))
    weights = {name: round(raw[j], 6) for j, name in enumerate(FEATURES)}
    # The history flag folds into the two intercepts the file format expects.
    return {"weights": weights, "intercept": round(base + raw[-1], 6), "no_history_intercept": round(base, 6)}


def predict(model: dict, x: dict) -> float:
    z = (model["intercept"] if x["previous_count"] else model["no_history_intercept"]) + sum(
        model["weights"][k] * x[k] for k in FEATURES)
    return logistic(z)


def auc(scores, labels) -> float | None:
    pos = [s for s, y in zip(scores, labels) if y]
    neg = [s for s, y in zip(scores, labels) if not y]
    if not pos or not neg:
        return None
    wins = sum((p > q) + 0.5 * (p == q) for p in pos for q in neg)
    return round(wins / (len(pos) * len(neg)), 3)


def main() -> None:
    data = samples()
    train = [d for d in data if d[0] < HOLDOUT_FROM]
    test = [d for d in data if d[0] >= HOLDOUT_FROM]
    check = fit(train)
    holdout_auc = auc([predict(check, x) for _, x, _ in test], [y for _, _, y in test])
    final = fit(data)
    out = {
        "format": FORMAT,
        **final,
        "target": f"paid more than {evidence.MATERIAL_LATE_DAYS} days after the due date (or unpaid that long)",
        "history_scope": "same seller -> customer pair, invoices due and paid before assessment",
        "trained_on": "SYNTHETIC backend/fixtures/history.json (seed 42), not real companies",
        "samples": len(data), "late_share": round(sum(y for _, _, y in data) / len(data), 3),
        "holdout": {"from": HOLDOUT_FROM.isoformat(), "train_rows": len(train), "test_rows": len(test),
                    "roc_auc": holdout_auc},
        "generated_by": "python -m app.advisor.train",
    }
    MODEL_FILE.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("samples", "late_share", "holdout")}, indent=1))


if __name__ == "__main__":
    main()
