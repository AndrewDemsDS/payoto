"""Late-payment score for the advisor.

Same seven features, same logistic formula and same JSON file format
(`payoto-history-calendar-logistic-v1`) as backend/app/decisioning/lateness.py, so a file trained here
also plugs into the decision model's shadow/veto mode (PAYOTO_ML_MODEL). The difference: the advisor
feeds it the history between ONE seller and ONE customer, and trains it to spot payments more than
7 days late (see train.py). Trained on SYNTHETIC data: it shows the method, not real-world accuracy.

OTO no longer quotes this score: every lateness number it shows is the decision model's (see scoring.py),
so it agrees with the funding quote. This module stays for training experiments and the shadow/veto check.
"""
import hashlib
import json
import math
from datetime import date
from functools import lru_cache
from pathlib import Path

MODEL_FILE = Path(__file__).resolve().parent / "late_model.json"
FORMAT = "payoto-history-calendar-logistic-v1"
FEATURES = ("previous_count", "previous_late_rate", "previous_mean_late_days", "days_to_due",
            "due_on_weekend", "due_weekday_sin", "due_weekday_cos")


def features(delays: list[int], due: date, days_to_due: int) -> dict:
    """The decision model's seven inputs. delays: days late of earlier, already-known payments."""
    late = [max(0, d) for d in delays]
    n = len(late)
    angle = 2 * math.pi * due.weekday() / 7
    return {
        "previous_count": n,
        "previous_late_rate": sum(d > 0 for d in late) / n if n else 0,
        "previous_mean_late_days": sum(late) / n if n else 0,
        "days_to_due": days_to_due, "due_on_weekend": int(due.weekday() >= 5),
        "due_weekday_sin": math.sin(angle), "due_weekday_cos": math.cos(angle),
    }


def logistic(z: float) -> float:
    t = math.exp(-abs(z))
    return 1 / (1 + t) if z >= 0 else t / (1 + t)


@lru_cache(maxsize=1)
def load() -> dict:
    raw = MODEL_FILE.read_bytes()
    model = json.loads(raw)
    if model.get("format") != FORMAT or tuple(model["weights"]) != FEATURES:
        raise ValueError("late_model.json is not a payoto-history-calendar-logistic-v1 model")
    model["_sha256"] = hashlib.sha256(raw).hexdigest()
    return model


def score(values: dict, model: dict | None = None) -> dict:
    """Probability-like score (0..1) that the payment is more than 7 days late, with each feature's
    contribution so the advice can say what pushed the score up or down."""
    m = model or load()
    w = m["weights"]
    intercept = m["intercept"] if values["previous_count"] else m["no_history_intercept"]
    parts = {k: w[k] * values[k] for k in FEATURES}
    z = intercept + sum(parts.values())
    return {"score": round(logistic(z), 4), "z": round(z, 4), "intercept": round(intercept, 4),
            "contributions": {k: round(v, 4) for k, v in parts.items()},
            "inputs": {k: round(v, 4) if isinstance(v, float) else v for k, v in values.items()},
            "model_sha256": m.get("_sha256"), "trained_on": "sample payment history (made-up companies)"}
