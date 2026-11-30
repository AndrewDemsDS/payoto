"""Benchmark late payment on the observed-clearance HighRadius cohort."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import KBinsDiscretizer
from threadpoolctl import threadpool_limits

from benchmark_public_invoices import metrics
from tune_models import estimator


HISTORY = ["previous_count", "previous_late_rate", "previous_mean_late_days"]
INVOICE = ["days_to_due", "due_on_weekend", "due_weekday_sin", "due_weekday_cos"]
BUYER_PRIOR_WEIGHT = 5


def cleared_invoices(path):
    raw = pd.read_csv(path, dtype={"cust_number": str, "doc_id": str})
    frame = raw.drop_duplicates().copy()
    if frame.duplicated(["business_code", "doc_id"]).any():
        raise ValueError("Conflicting rows for the same supplier and document")
    frame["cleared"] = pd.to_datetime(frame["clear_date"], format="%Y-%m-%d %H:%M:%S")
    if not frame["isOpen"].isin([0, 1]).all() or not frame["isOpen"].eq(0).equals(frame["cleared"].notna()):
        raise ValueError("Check inconsistent open status and clearance date")
    frame["posting_date"] = pd.to_datetime(frame["posting_date"], format="%Y-%m-%d")
    for name in ("document_create_date", "baseline_create_date", "due_in_date"):
        frame[name] = pd.to_datetime(frame[name].astype("int64").astype(str), format="%Y%m%d")
    frame["assessment"] = frame[["document_create_date", "posting_date", "baseline_create_date"]].max(axis=1)
    frame["due"] = frame["due_in_date"]
    docs = frame["document type"].eq("RV")
    dated = (frame["assessment"] < frame["due"]) & (frame["assessment"] <= frame["cleared"])
    selected = docs & dated
    if frame.loc[selected, "cust_number"].isna().any():
        raise ValueError("Missing buyer ID on an evaluation invoice")
    audit = {
        "raw_rows": len(raw),
        "exact_duplicates_removed": len(raw) - len(frame),
        "open_outcome_unknown": int(frame["cleared"].isna().sum()),
        "open_due_by_last_observed_clearance": int(
            (frame["cleared"].isna() & (frame["due"] <= frame["cleared"].max())).sum()),
        "closed_rows_excluded": int((frame["cleared"].notna() & ~selected).sum()),
        "evaluation_rows": int(selected.sum()),
        "cutoff_verification": "No confirmed export completeness cutoff. Open invoices remain unlabeled.",
    }
    cohort = frame.loc[selected, ["cust_number", "assessment", "due", "cleared"]].rename(
        columns={"cust_number": "buyer"})
    cohort["available"] = cohort[["due", "cleared"]].max(axis=1)
    cohort["late_days"] = (cohort["cleared"] - cohort["due"]).dt.days.clip(lower=0)
    cohort["late"] = (cohort["late_days"] > 0).astype(int)
    return cohort, audit


def attach_features(cohort):
    # A history event enters the features only after both maturity and known clearance.
    events = cohort.groupby(["buyer", "available"], as_index=False).agg(
        previous_count=("late", "size"), previous_late=("late", "sum"),
        previous_total_late_days=("late_days", "sum"))
    events = events.sort_values("available")
    totals = ["previous_count", "previous_late", "previous_total_late_days"]
    events[totals] = events.groupby("buyer")[totals].cumsum()
    result = pd.merge_asof(cohort.sort_values("assessment"), events, by="buyer",
                           left_on="assessment", right_on="available", direction="backward",
                           allow_exact_matches=False, suffixes=("", "_history"))
    assert (result["available_history"].isna() | (result["available_history"] < result["assessment"])).all()
    result[["previous_count", "previous_late"]] = result[["previous_count", "previous_late"]].fillna(0)
    result["previous_late_rate"] = result["previous_late"] / result["previous_count"].replace(0, np.nan)
    result["previous_mean_late_days"] = (
        result["previous_total_late_days"] / result["previous_count"].replace(0, np.nan))
    result["days_to_due"] = (result["due"] - result["assessment"]).dt.days
    weekday = result["due"].dt.day_of_week
    result["due_on_weekend"] = (weekday >= 5).astype(int)
    result["due_weekday_sin"] = np.sin(2 * np.pi * weekday / 7)
    result["due_weekday_cos"] = np.cos(2 * np.pi * weekday / 7)
    return result


def evaluate(train, test):
    if min(train["late"].nunique(), test["late"].nunique()) < 2:
        raise ValueError("Both outcomes are required in training and test")
    y_train, y_test = train["late"], test["late"]
    prior = y_train.mean()
    buyer_rate = (
        (test["previous_late"] + BUYER_PRIOR_WEIGHT * prior)
        / (test["previous_count"] + BUYER_PRIOR_WEIGHT))
    report = {
        "train_rows": len(train), "test_rows": len(test),
        "test_buyers": test["buyer"].nunique(),
        "unseen_test_buyers": len(set(test["buyer"]) - set(train["buyer"])),
        "test_without_observed_buyer_history": int(test["previous_count"].eq(0).sum()),
        "test_late_rate": float(y_test.mean()),
        "class_prior": metrics(y_test, np.full(len(test), prior)),
        "buyer_history_baseline": metrics(y_test, buyer_rate),
    }
    for name, family, params, columns in (
        ("logistic_history", "logistic", {"C": 0.03}, HISTORY),
        ("logistic_history_and_calendar", "logistic", {"C": 0.03}, HISTORY + INVOICE),
        ("boosting_history_and_calendar", "boosting", {
            "max_leaf_nodes": 7, "learning_rate": 0.03, "min_samples_leaf": 20,
        }, HISTORY + INVOICE),
        ("forest_history_and_calendar", "forest", {
            "max_depth": 7, "min_samples_leaf": 20,
        }, HISTORY + INVOICE),
    ):
        model = estimator(family, params).fit(train[columns], y_train)
        report[name] = metrics(y_test, model.predict_proba(test[columns])[:, 1])
    # Additive scorecard: one fitted coefficient per feature band. Use fixed
    # calendar indicators directly so bins cannot collapse rare categories.
    bands = make_pipeline(
        SimpleImputer(strategy="median"),
        KBinsDiscretizer(n_bins=5, encode="onehot", strategy="quantile",
                         subsample=None),
    )
    transform = ColumnTransformer([
        ("bands", bands, HISTORY + ["days_to_due"]),
        ("calendar", "passthrough", INVOICE[1:]),
    ])
    scorecard = make_pipeline(transform, LogisticRegression(C=0.03, max_iter=1000))
    columns = HISTORY + INVOICE
    scorecard.fit(train[columns], y_train)
    report["scorecard_history_and_calendar"] = metrics(y_test, scorecard.predict_proba(test[columns])[:, 1])
    report["coverage"] = {
        "denominator": "All labeled invoices in this holdout; missing history is imputed or backed off.",
        "scored_rows_per_model": len(test),
        "rows_with_observed_buyer_history": int(test["previous_count"].gt(0).sum()),
    }
    return report


def export_logistic(train, test, path):
    """Fold standardization into coefficients for the dependency-free quote scorer."""
    columns = HISTORY + INVOICE
    pipeline = estimator("logistic", {"C": 0.03}).fit(train[columns], train["late"])
    scale = pipeline.named_steps["scale"]
    model = pipeline.named_steps["model"]
    weights = model.coef_[0] / scale.scale_
    intercept = float(model.intercept_[0] - weights @ scale.mean_)
    empty = pd.DataFrame([[0.0] * len(columns)], columns=columns)
    empty[HISTORY[1:]] = np.nan
    artifact = {
        "format": "payoto-history-calendar-logistic-v1",
        "weights": dict(zip(columns, weights[:len(columns)].tolist())),
        "intercept": intercept,
        "no_history_intercept": float(pipeline.decision_function(empty)[0]),
    }
    actual = test[columns].fillna(0).to_numpy() @ weights[:len(columns)] + np.where(
        test["previous_count"].eq(0), artifact["no_history_intercept"], intercept)
    np.testing.assert_allclose(actual, pipeline.decision_function(test[columns]), atol=1e-10)
    path.write_text(json.dumps(artifact, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--export-logistic", type=Path, help="Optional sandbox quote model (JSON)")
    args = parser.parse_args()
    cohort, audit = cleared_invoices(args.csv)
    features = attach_features(cohort)
    dates = sorted(features["assessment"].unique())
    cutoff = dates[int(0.8 * len(dates))]
    train = features.loc[(features["assessment"] < cutoff) & (features["available"] < cutoff)]
    test = features.loc[features["assessment"] >= cutoff]
    held_buyers = {
        buyer for buyer in features["buyer"].unique()
        if hashlib.sha256(("payoto-42:" + buyer).encode()).digest()[0] < 51
    }
    with threadpool_limits(limits=2):
        if args.export_logistic:
            export_logistic(train, test, args.export_logistic)
        report = {
            "source_sha256": hashlib.sha256(args.csv.read_bytes()).hexdigest(),
            "scope": "Invoice-only benchmark on cleared training-data records; source license and real-world provenance unverified.",
            "audit": audit,
            "last_assessment_date": str(pd.Timestamp(dates[-1]).date()),
            "test_start": str(pd.Timestamp(cutoff).date()),
            "purged_rows": len(features) - len(train) - len(test),
            "chronological": evaluate(train, test),
            "chronological_unseen_buyers": evaluate(
                train.loc[~train["buyer"].isin(held_buyers)],
                test.loc[test["buyer"].isin(held_buyers)]),
        }
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n",
                           encoding="utf-8", newline="\n")
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
