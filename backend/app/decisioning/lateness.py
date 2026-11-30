"""Apply a server-configured invoice lateness score to a quote."""
import hashlib
import json
import math
import os
from pathlib import Path

from app.contracts import Decision


def apply_lateness_policy(decision, records, due, days, evidence):
    mode = os.getenv("PAYOTO_ML_MODE", "off")
    if mode == "off" or decision.verdict == "REJECT":
        return decision
    audit = evidence["lateness_model"] = {"mode": mode}
    try:
        if mode not in {"shadow", "veto"} or evidence.get("history_error"):
            raise ValueError
        cutoff = float(os.environ["PAYOTO_ML_VETO_THRESHOLD"])
        if not 0 < cutoff < 1:
            raise ValueError
        raw = Path(os.environ["PAYOTO_ML_MODEL"]).read_bytes()
        model = json.loads(raw)
        if model["format"] != "payoto-history-calendar-logistic-v1":
            raise ValueError
        delays = [r.days_late for r in records if r.known_before_assessment]
        n = len(delays)
        angle = 2 * math.pi * due.weekday() / 7
        values = {
            "previous_count": n,
            "previous_late_rate": sum(d > 0 for d in delays) / n if n else 0,
            "previous_mean_late_days": sum(delays) / n if n else 0,
            "days_to_due": days, "due_on_weekend": int(due.weekday() >= 5),
            "due_weekday_sin": math.sin(angle), "due_weekday_cos": math.cos(angle),
        }
        weights = model["weights"]
        if weights.keys() != values.keys():
            raise ValueError
        intercept = model["intercept" if n else "no_history_intercept"]
        z = intercept + sum(weights[k] * v for k, v in values.items())
        if not math.isfinite(z):
            raise ValueError
        tail = math.exp(-abs(z))
        score = 1 / (1 + tail) if z >= 0 else tail / (1 + tail)
        veto = score >= cutoff
        audit.update(score=score, threshold=cutoff, veto=veto, history_count=n,
                     model_sha256=hashlib.sha256(raw).hexdigest())
        if mode == "shadow" or not veto:
            return decision
        return Decision(verdict="REJECT", rate_bps=0, discount_cents=0,
                        reason_codes=["ML_LATE_RISK_VETO"],
                        reasons=["The invoice lateness score reached the configured rejection threshold."])
    except (OSError, ValueError, KeyError, TypeError, OverflowError, AttributeError):
        audit["error"] = "ML_SCORE_UNAVAILABLE"
        if mode == "shadow":
            return decision
        return Decision(verdict="REVIEW_REQUIRED", rate_bps=0, discount_cents=0,
                        reason_codes=["ML_SCORE_UNAVAILABLE"],
                        reasons=["The invoice lateness score could not be verified."])
