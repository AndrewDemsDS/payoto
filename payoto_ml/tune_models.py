"""Tune PAYOTO research models using chronological validation and a final holdout."""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import ParameterGrid
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier
from threadpoolctl import threadpool_limits

import boc_model
import combined_model
import jinius_model
from model_common import day, features_table, load, make_model, target


SOURCES = {
    "jinius": jinius_model.features,
    "boc": boc_model.features,
    "combined": combined_model.features,
}
SEED = 42
GRID = {
    "logistic": {"C": [0.03, 0.3, 3.0], "class_weight": [None, "balanced"]},
    "tree": {"max_depth": [2, 3, 4], "min_samples_leaf": [5, 10, 20]},
    "forest": {
        "max_depth": [3, 7],
        "min_samples_leaf": [5, 12],
        "max_features": ["sqrt", 0.7],
    },
    "boosting": {
        "max_leaf_nodes": [7, 15],
        "learning_rate": [0.03, 0.1],
        "min_samples_leaf": [8, 20],
    },
}


@dataclass
class Split:
    start: str
    train: list[int]
    evaluate: list[int]


def chronological_splits(rows, labels):
    as_of = [day(row["as_of"]) for row in rows]
    observed = [day(row["outcome"]["observed_until"]) for row in rows]
    dates = sorted(set(as_of))
    cutoff = dates[int(0.75 * len(dates))]
    dev = [i for i, date in enumerate(as_of) if date < cutoff and observed[i] < cutoff]
    test = [i for i, date in enumerate(as_of) if date >= cutoff]
    outer = Split(str(cutoff), dev, test)

    dev_dates = sorted({as_of[i] for i in dev})
    starts = [dev_dates[int(fraction * len(dev_dates))]
              for fraction in (0.45, 0.65, 0.82)] if dev_dates else []
    if len(set(starts)) != 3:
        raise ValueError("Need more historical assessment dates for three temporal folds")

    inner = []
    for start, end in zip(starts, starts[1:] + [cutoff]):
        train = [i for i in dev if as_of[i] < start and observed[i] < start]
        validate = [i for i in dev if start <= as_of[i] < end]
        inner.append(Split(str(start), train, validate))

    for split in inner + [outer]:
        if len(split.train) < 20 or len(split.evaluate) < 10:
            raise ValueError(f"Too few rows after temporal purging for split starting {split.start}")
        if len(set(labels[split.train])) < 2 or len(set(labels[split.evaluate])) < 2:
            raise ValueError(f"Both outcome classes are required in split starting {split.start}")
    return inner, outer


def estimator(family, params):
    if family == "default_tree":
        return make_model("tree")
    models = {
        "prior": DummyClassifier(strategy="prior"),
        "logistic": LogisticRegression(max_iter=1000, random_state=SEED),
        "tree": DecisionTreeClassifier(random_state=SEED),
        "forest": RandomForestClassifier(n_estimators=150, n_jobs=1, random_state=SEED),
        "boosting": HistGradientBoostingClassifier(
            max_iter=100, early_stopping=False, random_state=SEED,
        ),
    }
    steps = [("impute", SimpleImputer(
        strategy="median", add_indicator=True, keep_empty_features=True,
    ))]
    if family == "logistic":
        steps.append(("scale", StandardScaler()))
    steps.append(("model", models[family].set_params(**params)))
    return Pipeline(steps)


def fit(split, frame, labels, family, params):
    training = frame.iloc[split.train]
    columns = training.columns[training.notna().any()].tolist()
    if not columns:
        raise ValueError(f"No available training features at {split.start}")
    model = estimator(family, params).fit(training[columns], labels[split.train])
    evaluation = frame.iloc[split.evaluate][columns]
    probabilities = model.predict_proba(evaluation)[:, 1]
    observed = labels[split.evaluate]
    metrics = {
        "average_precision": float(average_precision_score(observed, probabilities)),
        "brier": float(brier_score_loss(observed, probabilities)),
        "roc_auc": float(roc_auc_score(observed, probabilities)),
        "late_rate": float(observed.mean()),
        "complete_feature_rows": int(evaluation.notna().all(axis=1).sum()),
    }
    return model, columns, metrics


def tune_source(source, rows, labels, inner, outer):
    frame = features_table(rows, SOURCES[source])
    candidates = []
    for family, grid in GRID.items():
        for params in ParameterGrid(grid):
            metrics = [fit(split, frame, labels, family, params)[2] for split in inner]
            candidates.append({
                "family": family,
                "params": params,
                "mean_average_precision": float(np.mean([m["average_precision"] for m in metrics])),
                "mean_brier": float(np.mean([m["brier"] for m in metrics])),
                "fold_metrics": metrics,
            })
    candidates.sort(key=lambda item: (-item["mean_average_precision"], item["mean_brier"]))
    winner = candidates[0]
    family, params = winner["family"], winner["params"]
    model, columns, heldout = fit(outer, frame, labels, family, params)
    synthetic = any(row.get("synthetic", False) for row in rows)
    artifact = {
        "source": source,
        "algorithm": family,
        "columns": columns,
        "model": model,
        "synthetic": synthetic,
    }
    report = {
        "selected": winner,
        "candidates": candidates,
        "heldout": {
            "selected": heldout,
            "class_prior": fit(outer, frame, labels, "prior", {})[2],
            "existing_default_tree": fit(outer, frame, labels, "default_tree", {})[2],
        },
    }
    return report, artifact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="JSON benchmark report")
    parser.add_argument("--source", choices=["all", *SOURCES], default="all")
    parser.add_argument("--model-dir", type=Path, help="Optional export directory for selected models")
    args = parser.parse_args()

    raw_rows = load(args.input)
    if len({row["sample_id"] for row in raw_rows}) != len(raw_rows):
        parser.error("Duplicate sample IDs")
    labeled = [(row, target(row)) for row in raw_rows]
    labeled = sorted(
        ((row, label) for row, label in labeled if label is not None),
        key=lambda pair: (day(pair[0]["as_of"]), pair[0]["sample_id"]),
    )
    if not labeled:
        parser.error("No labelled snapshots in input")
    rows, labels = zip(*labeled)
    labels = np.asarray(labels)
    inner, outer = chronological_splits(rows, labels)
    report = {
        "seed": SEED,
        "synthetic": any(row.get("synthetic", False) for row in rows),
        "row_count": len(rows),
        "selection_metric": "mean fold average precision, then lower mean Brier",
        "benchmark_missing_data_policy": (
            "Train-fold median imputation with indicators. The score CLI still requires complete features."
        ),
        "inner_folds": [
            {"validation_start": split.start, "train_rows": len(split.train),
             "validation_rows": len(split.evaluate)}
            for split in inner
        ],
        "outer_holdout": {
            "test_start": outer.start,
            "train_rows": len(outer.train),
            "test_rows": len(outer.evaluate),
            "purged_rows": len(rows) - len(outer.train) - len(outer.evaluate),
            "unseen_test_buyers": len({rows[i]["buyer_id"] for i in outer.evaluate}
                                      - {rows[i]["buyer_id"] for i in outer.train}),
        },
        "sources": {},
    }
    if args.model_dir:
        args.model_dir.mkdir(parents=True, exist_ok=True)
    sources = SOURCES if args.source == "all" else [args.source]
    with threadpool_limits(limits=2):
        for source in sources:
            report["sources"][source], artifact = tune_source(source, rows, labels, inner, outer)
            if args.model_dir:
                joblib.dump(artifact, args.model_dir / f"{source}_tuned.joblib")
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Wrote benchmark to {args.output}")


if __name__ == "__main__":
    main()
