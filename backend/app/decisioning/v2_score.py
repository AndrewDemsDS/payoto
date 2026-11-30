"""The team's late-payment model, part of the bank's decision (payoto_ml).

Model: payoto_ml/models/public/material_30d.joblib, trained by train_material.py on public invoice data to
predict "not fully paid 30 days after the due date". It has never seen a Jinius buyer; see
payoto_ml/MATERIAL_MODEL_RESULTS.md for what it can and cannot tell.

The score becomes a risk level, and one policy rule sits beside it:
  Overdue rule: the buyer has an unpaid invoice more than 30 days overdue: waits for review.
  Low    (score < PAYOTO_ML_V2_MEDIUM, default 0.05): the normal price.
  Medium (score < PAYOTO_ML_V2_HIGH, default 0.15):   the price goes up by PAYOTO_ML_V2_EXTRA_BPS (default 200 =
         2%/year), or waits for review when PAYOTO_ML_V2_MEDIUM_ACTION=review.
  High:                                                refused.
If the score cannot be worked out, the request waits for review.
If the model file is simply absent (the public copy ships none), the AI check is treated as off:
decision_data.lateness_model = {"mode": "off", "reason": "MODEL_NOT_INCLUDED"}, rules and price apply.

Input: a Jinius-style snapshot of the buyer. By default it is built from the synthetic demo history
(PAYOTO_ML_V2_HISTORY=demo); PAYOTO_ML_V2_HISTORY=jinius reads the buyer's invoices from the Jinius API.
The invoice being financed is the last payables entry, as the model was trained.

Switch: PAYOTO_ML_V2 = "decide" (default), "shadow" (watch only) or "off". PAYOTO_ML_V2_MODEL: another model
file. The file's SHA-256 must match MANIFEST.json before it is loaded (joblib uses pickle).
"""
import hashlib
import json
import os
import sys
import warnings
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path

from app.adapters import jinius
from app.contracts import Decision
from app.core.history import load_history
from app.shared.money import discount_cents

ML_DIR = Path(__file__).resolve().parents[3] / "payoto_ml"
DEFAULT_MODEL = ML_DIR / "models" / "public" / "material_30d.joblib"
MAX_PAGES = 20


def _cents(amount) -> int:
    return int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _day(value: str | None) -> date | None:
    return date.fromisoformat(value[:10]) if value else None


@lru_cache(maxsize=4)
def _model(path_str: str):
    path = Path(path_str)
    manifest = json.loads((path.parent / "MANIFEST.json").read_text(encoding="utf-8"))
    if manifest.get(path.name) != hashlib.sha256(path.read_bytes()).hexdigest():
        raise ValueError("Model file does not match MANIFEST.json")
    import joblib  # only needed when the model is used
    if str(ML_DIR) not in sys.path:
        sys.path.insert(0, str(ML_DIR))
    from features_v2 import v2  # the team's own feature code, unchanged
    from model_common import features_table
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # saved with scikit-learn 1.8; harmless on newer versions
        art = joblib.load(path)
    return art, v2, features_table


def _entry(doc: dict, as_of: date) -> dict | None:
    """One Jinius invoice as a snapshot entry, as known on as_of. None if it did not exist yet."""
    issued = _day(doc.get("issueDate"))
    if issued and issued > as_of:
        return None
    if doc.get("currency", "EUR") != "EUR" or doc.get("status") in ("Rejected", "Draft", "WaitingApproval"):
        return None
    amount = _cents(doc.get("totalAmount") or 0)
    done = [p for p in doc.get("payments") or [] if p.get("status") == "Completed"
            and p.get("invoicePaymentDate") and _day(p["invoicePaymentDate"]) <= as_of]
    paid = min(amount, sum(_cents(p.get("amount") or 0) for p in done))
    full = max((_day(p["invoicePaymentDate"]) for p in done), default=None) if done and paid >= amount else None
    return {"invoice_id": str(doc.get("id") or doc.get("documentNumber")), "amount_cents": amount,
            "paid_cents": paid, "outstanding_cents": amount - paid,
            "issue_date": issued.isoformat() if issued else None,
            "due_date": (doc.get("dueDate") or "")[:10] or None,
            "fully_paid_date": full.isoformat() if full else None,
            "counterparty_id": _vat_key(doc.get("issuerVatNumber")) or doc.get("issuerOrgId")}


def _docs(org: str, side: str) -> list[dict]:
    """The org's Jinius invoices on one side: 'payable' (it buys) or 'receivable' (it sells)."""
    if jinius.mode() == "mock" or _history_mode() == "demo":
        key = "recipientOrgId" if side == "payable" else "issuerOrgId"
        return [i for i in load_history()["invoices"] if i.get(key) == org]
    docs = []
    for status in ("Paid", "Approved"):
        for page in range(1, MAX_PAGES + 1):
            res = jinius.list_invoices(org, side, status=status, page=page)
            docs += res.get("documents") or []
            if page >= (res.get("pageResponse") or {}).get("totalPages", 1):
                break
    return docs


def _vat_key(vat: str | None) -> str | None:
    """A VAT number without its country prefix: Jinius returns 90000002A for CY90000002A."""
    if not vat:
        return vat
    vat = vat.strip().upper()
    return vat[2:] if len(vat) > 2 and vat[:2].isalpha() and vat[2].isdigit() else vat


def _supplier_key(seller: str) -> str:
    """The seller as history entries name it (its VAT number), so same-supplier features can match."""
    company = jinius.COMPANIES.get(seller)
    return _vat_key(company[2]) if company else seller


def snapshot(buyer: str, seller: str, invoice_number: str, amount_cents: int, due: date, as_of: date) -> dict:
    payables = [e for e in (_entry(d, as_of) for d in _docs(buyer, "payable")) if e]
    payables = [e for e in payables if e["invoice_id"] != invoice_number]
    payables.sort(key=lambda e: (e["issue_date"] or e["due_date"] or ""))
    payables.append({"invoice_id": f"target-{invoice_number}", "amount_cents": amount_cents, "paid_cents": 0,
                     "outstanding_cents": amount_cents, "issue_date": as_of.isoformat(),
                     "due_date": due.isoformat(), "fully_paid_date": None, "counterparty_id": _supplier_key(seller)})
    receivables = [e for e in (_entry(d, as_of) for d in _docs(buyer, "receivable")) if e]
    return {"sample_id": f"quote-{invoice_number}", "buyer_id": buyer, "as_of": as_of.isoformat(),
            "jinius": {"payables": payables, "receivables": receivables}}


REVIEW_AT, REFUSE_AT = 0.05, 0.15  # default risk bands, from the model's test calibration (MATERIAL_MODEL_RESULTS.md)
OVERDUE_DAYS = 30  # policy rule beside the model: a buyer this far behind on an open invoice needs a person


def _mode() -> str:
    mode = os.environ.get("PAYOTO_ML_V2", "decide").strip().lower()
    return mode if mode in ("decide", "shadow", "off") else "decide"


def _limits() -> tuple[float, float]:
    """Score where Medium and High risk start: PAYOTO_ML_V2_MEDIUM and PAYOTO_ML_V2_HIGH."""
    try:
        medium = float(os.environ.get("PAYOTO_ML_V2_MEDIUM", str(REVIEW_AT)))
        high = float(os.environ.get("PAYOTO_ML_V2_HIGH", str(REFUSE_AT)))
    except ValueError:
        medium, high = REVIEW_AT, REFUSE_AT
    return medium, max(medium, high)


def _extra_bps() -> int:
    raw = os.environ.get("PAYOTO_ML_V2_EXTRA_BPS", "200")
    return int(raw) if raw.isascii() and raw.isdecimal() else 200


def _medium_action() -> str:
    """PAYOTO_ML_V2_MEDIUM_ACTION: "price" (default: Medium costs more) or "review" (Medium waits for a person)."""
    return "review" if os.environ.get("PAYOTO_ML_V2_MEDIUM_ACTION", "price").strip().lower() == "review" else "price"


def _history_mode() -> str:
    """PAYOTO_ML_V2_HISTORY: "demo" (default) or "jinius".

    "demo" always uses the synthetic demo history. The hackathon Jinius sandbox holds only our own test
    invoices from the last few days, which say nothing about how a buyer pays. "jinius" reads the buyer's
    real Jinius invoices, for a deployment where that history is real.
    """
    return os.environ.get("PAYOTO_ML_V2_HISTORY", "demo")


def history_as_of(as_of: date) -> date:
    """The day the buyer's history is read as of.

    The synthetic sample history stops on its own as_of date (26 Nov 2026). An invoice it shows as unpaid
    is unpaid ON THAT DAY: the sample says nothing after it. So when the demo clock runs past the end of
    the sample, the history is read as of the sample's last day, never as debts that went on growing.
    Real Jinius history is read as of today."""
    if not _sample_history():
        return as_of
    from app.core.history import load_history
    end = date.fromisoformat(load_history()["as_of"])
    return min(as_of, end)


def _sample_history() -> bool:
    return jinius.mode() == "mock" or _history_mode() == "demo"


def overdue_now(history: list[dict], as_of: date) -> dict:
    """THE overdue definition, shared by the quote's overdue rule and OTO: entries not fully paid whose due
    date is before the history's as-of day (history_as_of), how many are more than OVERDUE_DAYS behind."""
    ref = history_as_of(as_of)
    behind = [(ref - _day(e["due_date"])).days for e in history
              if e["outstanding_cents"] > 0 and e["due_date"] and _day(e["due_date"]) < ref]
    far = [d for d in behind if d > OVERDUE_DAYS]
    return {"days": OVERDUE_DAYS, "open_overdue": len(behind), "over_limit": len(far),
            "oldest_days": max(behind, default=0), "triggered": bool(far), "as_of": ref.isoformat(),
            "overdue_cents": sum(e["outstanding_cents"] for e in history if e["outstanding_cents"] > 0
                                 and e["due_date"] and _day(e["due_date"]) < ref),
            "scope": "the buyer's invoices from all suppliers"}


def annotate(evidence: dict, buyer: str, seller: str, invoice_number: str, amount_cents: int,
             due: date, as_of: date) -> None:
    """Add the model's score and risk level, and the overdue rule, to the quote's evidence. Never raises.

    With the sample history, the model sees the buyer as on the sample's last day, and the invoice being
    financed with the same number of days to its due date (history_as_of)."""
    mode = _mode()
    if mode == "off" or "lateness_model" in evidence:  # the older configured check, when on, wins
        return
    ref = history_as_of(as_of)
    if ref != as_of:
        due, as_of = ref + (due - as_of), ref
    path = os.environ.get("PAYOTO_ML_V2_MODEL") or str(DEFAULT_MODEL)
    medium, high = _limits()
    audit = {"mode": mode, "model": Path(path).stem, "source": "v2", "medium_at": medium, "high_at": high}
    if not Path(path).is_file():
        # Public copy: no trained model is published. Rules and price still apply; the AI check is off.
        evidence["lateness_model"] = {"mode": "off", "reason": "MODEL_NOT_INCLUDED", "source": "v2",
                                      "model": Path(path).stem,
                                      "note": "AI late-payment check: not included in this copy. "
                                              "Train it with payoto_ml (see README)."}
        return
    try:
        art, v2, features_table = _model(path)
        row = snapshot(buyer, seller, invoice_number, amount_cents, due, as_of)
        X = features_table([row], v2).reindex(columns=art["columns"])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            audit["score"] = float(art["model"].predict_proba(X)[0, 1])
        audit["risk"] = "low" if audit["score"] < medium else "medium" if audit["score"] < high else "high"
        history = row["jinius"]["payables"][:-1]
        audit["history_count"] = len(history)
        audit["history_source"] = "demo" if jinius.mode() == "mock" or _history_mode() == "demo" else "jinius"
        audit["label"] = (art.get("card") or {}).get("label", "paid after the due date")
        evidence["overdue_rule"] = overdue_now(history, as_of)
    except Exception:  # missing library, tampered file, Jinius unavailable: show "not available"
        audit["error"] = "ML_SCORE_UNAVAILABLE"
    evidence["lateness_model"] = audit


LABEL = "chance of paying 30+ days late"


def late_risk(buyer: str, seller: str, invoice_number: str, amount_cents: int, due: date, as_of: date) -> dict:
    """The model's score on its own, exactly as a quote with these inputs would see it (OTO uses this).

    score is "chance of paying 30+ days late" for this amount and due date; it moves a little with both,
    so a caller showing it must say which invoice or amount it is for. score is None when the model is
    off or could not run (error says why).
    """
    ev: dict = {}
    annotate(ev, buyer, seller, invoice_number, amount_cents, due, as_of)
    ml = ev.get("lateness_model") or {}
    return {"score": ml.get("score"), "risk": ml.get("risk"), "label": LABEL, "model": ml.get("model"),
            "mode": ml.get("mode", "off"), "medium_at": ml.get("medium_at"), "high_at": ml.get("high_at"),
            "error": ml.get("error") or ml.get("reason") or (None if ml else "ML_SCORE_OFF"),
            "amount_cents": amount_cents, "due_date": due.isoformat(), "as_of": as_of.isoformat(),
            "invoice_number": invoice_number, "overdue_rule": ev.get("overdue_rule")}


def decide(decision: Decision, evidence: dict, face_cents: int, days: int) -> Decision:
    """Let the overdue rule and the risk level change an approved decision.

    Order: no score means review; an invoice more than OVERDUE_DAYS overdue means review; High is refused;
    Medium costs PAYOTO_ML_V2_EXTRA_BPS more (or waits for review, see _medium_action); Low keeps the price.
    """
    ml = evidence.get("lateness_model") or {}
    if ml.get("source") != "v2" or ml.get("mode") != "decide" or decision.verdict != "ELIGIBLE":
        return decision

    def stop(verdict, code, reason):
        ml["decided"] = code
        return Decision(verdict=verdict, rate_bps=0, discount_cents=0, reason_codes=[code], reasons=[reason])

    if ml.get("error"):
        return stop("REVIEW_REQUIRED", "RISK_CHECK_UNAVAILABLE",
                    "The late-payment risk check could not run, so a person at the bank must look at it.")
    rule = evidence.get("overdue_rule") or {}
    if rule.get("triggered"):
        # The counts are in decision_data.overdue_rule for the bank; the reason the holder reads stays
        # general, because the buyer's invoices with other suppliers are not the holder's to see.
        return stop("REVIEW_REQUIRED", "BUYER_OVERDUE_NOW",
                    f"The buyer has invoices more than {OVERDUE_DAYS} days overdue, so a person at the bank "
                    "must look at it.")
    if ml["risk"] == "high":
        return stop("REJECT", "HIGH_LATE_PAYMENT_RISK",
                    "The buyer is likely to pay late (high risk), so the bank will not pay early.")
    if ml["risk"] == "medium":
        if _medium_action() == "review":
            return stop("REVIEW_REQUIRED", "MEDIUM_LATE_PAYMENT_RISK",
                        "Medium late-payment risk, so a person at the bank must look at it.")
        extra = _extra_bps()
        rate = decision.rate_bps + extra
        discount = discount_cents(face_cents, rate, days)
        if discount >= face_cents:
            return stop("REJECT", "NO_POSITIVE_PROCEEDS", "The quoted proceeds must be positive.")
        ml["extra_bps"] = extra
        ml["decided"] = "MEDIUM_LATE_PAYMENT_RISK"
        return Decision(verdict="ELIGIBLE", rate_bps=rate, discount_cents=discount,
                        reason_codes=decision.reason_codes + ["MEDIUM_LATE_PAYMENT_RISK"],
                        reasons=decision.reasons + [f"Medium late-payment risk: the price includes an extra {Decimal(extra) / 100}% a year."])
    ml["decided"] = "LOW_LATE_PAYMENT_RISK"
    return Decision(verdict="ELIGIBLE", rate_bps=decision.rate_bps, discount_cents=decision.discount_cents,
                    reason_codes=decision.reason_codes + ["LOW_LATE_PAYMENT_RISK"],
                    reasons=decision.reasons + ["Low late-payment risk: normal price."])
