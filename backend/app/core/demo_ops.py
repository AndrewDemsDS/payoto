"""Demo operations: a pitch-morning preflight and jump-to-step scenarios.

- GET  /api/v1/demo/preflight         Is everything the live demo needs reachable? Green or red per part.
- POST /api/v1/demo/scenario/{name}   Reset, then play the hero story up to a named point:
    fresh     nothing (same as /demo/reset)
    start     before the story: Eleni owes Stonegrind EUR 3,000 for flour (approved bill), nothing else
    approved  the EUR 3,000 flour bill (Stonegrind to Eleni) and the EUR 8,000 invoice are approved
    held      the flour bill, then a delivery whose sticker was tapped too soon: held for the bank
              to release or reject (no invoice yet)
    funded    bakery financed EUR 5,000, EUR 3,000 passed to the mill and financed (settlement next)
    circle    two debt circles: Eleni owes Stonegrind 2,840, Stonegrind owes Hillside Farm 1,460,
              Hillside Farm owes Eleni 1,975, Stonegrind owes Eleni 620 (POST /api/v1/bank/clearing)
    due       move the demo clock to the due date of the open e-cheque from a programme buyer
              (the supermarket can pay). Keeps the current state; with none open, plays "funded" first.
    late      the same, 5 days after the due date and still unpaid (the bank's overdue card).

Scenarios run through the real service rules, so in sandbox mode they create real Jinius invoices
and real BoC sandbox payments. Invoice numbers get a time suffix because Jinius refuses repeats.
Never returns secrets.
"""
import time
from datetime import date, timedelta

from fastapi import APIRouter, Depends

from app.adapters import boc, jinius
from app.core import service
from app.core.api import require_demo_operator
from app.core.store import serialized, store
from app.receipt import service as receipt
from app.shared.errors import AppError

router = APIRouter(prefix="/api/v1/demo", tags=["Demo"])

HERO = {"seller": "biz_bakery", "buyer": "biz_market", "mill": "biz_mill",
        "face": 800_000, "bakery_finance": 500_000, "to_mill": 300_000, "days": 60}
SCENARIOS = ("fresh", "start", "approved", "held", "funded", "circle", "circle-auto", "due", "late")
LATE_DAYS = 5  # "late": this many days after the due date, still unpaid
# Two overlapping debt circles, so each bill gets a different amount cancelled:
#   Eleni -> Stonegrind -> Hillside Farm -> Eleni clears EUR 1,460, then Eleni <-> Stonegrind clears EUR 620.
#   Debt goes from EUR 6,895 to EUR 1,275 with no cash. Whole euros only (see review item #6).
CIRCLE = [("biz_mill", "biz_bakery", 284_000, "FLOUR"),      # seller, buyer: Eleni owes Stonegrind for flour
          ("biz_farmer", "biz_mill", 146_000, "WHEAT"),      # Stonegrind owes Hillside Farm for wheat
          ("biz_bakery", "biz_farmer", 197_500, "BREAD"),    # Hillside Farm owes Eleni for its farm-shop bread
          ("biz_bakery", "biz_mill", 62_000, "CANTEEN")]     # Stonegrind owes Eleni for its staff canteen bread
FARM, FARM_STAND_IN = "biz_farmer", "biz_city"  # City Services takes the farm's place where Jinius has no farm
STAND_IN_TAGS = {"WHEAT": "REFUSE"}              # Stonegrind owes City Services for refuse collection


def circle_bills() -> list[tuple[str, str, int, str]]:
    """The circle's bills with companies Jinius can serve: Hillside Farm in mock mode or when it has a
    Jinius company, else Magics City Services with the same amounts (the live sandbox has no farm)."""
    if jinius.mode() == "mock" or jinius.configured(FARM):
        return list(CIRCLE)
    swap = lambda o: FARM_STAND_IN if o == FARM else o  # noqa: E731
    return [(swap(s), swap(b), cents, STAND_IN_TAGS.get(tag, tag) if FARM in (s, b) else tag)
            for s, b, cents, tag in CIRCLE]


def _check(fn) -> dict:
    try:
        detail = fn()
        return {"ok": True, **(detail or {})}
    except AppError as e:
        return {"ok": False, "error": e.message[:200]}
    except Exception as e:  # network surprises: report, never crash the check
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}


def _boc_check() -> dict:
    if boc.mode() == "mock":
        return {"mode": "mock", "note": "no bank calls; references are made up"}
    accounts = boc.accounts()
    return {"mode": "sandbox", "accounts": len(accounts),
            "bank_balance_cents": boc.balance_cents("bank")}


def _jinius_check() -> dict:
    if jinius.mode() == "mock":
        return {"mode": "mock", "note": "no Jinius calls; invoice ids are made up"}
    companies = {}
    for org in ("biz_bakery", "biz_market", "biz_mill", "biz_city"):
        if not jinius.configured(org):
            companies[org] = "no client in .env"
            continue
        try:
            jinius._token(org)
            companies[org] = "ok"
        except AppError as e:
            companies[org] = f"login failed: {e.message[:80]}"
    hero_ok = companies.get("biz_bakery") == "ok" and companies.get("biz_market") == "ok"
    if not hero_ok:
        raise AppError(502, "JINIUS_NOT_READY", f"Bakery and market must log in: {companies}")
    return {"mode": "sandbox", "companies": companies}


@router.get("/preflight", summary="Pitch-morning check: is every live part reachable?")
def preflight(_: None = Depends(require_demo_operator)):
    parts = {"bank": _check(_boc_check), "jinius": _check(_jinius_check)}
    return {"ok": all(p["ok"] for p in parts.values()), "today": store.today().isoformat(),
            "scenario_clock": store.clock is not None, **parts}


def _play(name: str) -> dict:
    out: dict = {"scenario": name}
    if name == "fresh":
        return out
    if name == "circle-auto":
        # The same four bills, but Hillside Farm's approval of Eleni's bread bill is left to do live:
        # that approval closes both circles and PAYOTO clears them by itself (automatic clearing on).
        out["bills"] = []
        store.auto_clear_paused = True
        try:
            bills = circle_bills()
            last = "BREAD"  # the bread bill to the farm (or its stand-in) is approved live
            for seller, buyer, cents, tag in bills:
                bill = service.issue_invoice(seller, f"{tag}-{time.strftime('%m%d-%H%M%S')}", buyer, cents,
                                             store.today() + timedelta(days=30))
                if tag != last:
                    service.approve_invoice(buyer, bill["id"])
                out["bills"].append({"invoice_id": bill["id"], "number": bill["number"],
                                     "jinius_ref": bill.get("external_ref"), "status": bill["status"]})
        finally:
            store.auto_clear_paused = False
        approver = next(b for s_, b, c_, tag in bills if tag == "BREAD")
        out["approver"] = approver
        out["next"] = (f"{store.orgs.get(approver, {}).get('name', approver)} approves Eleni's bread bill: "
                       "the circles clear by themselves")
        return out
    if name == "circle":
        out["bills"] = []
        for seller, buyer, cents, tag in circle_bills():
            bill = service.issue_invoice(seller, f"{tag}-{time.strftime('%m%d-%H%M%S')}", buyer, cents,
                                         store.today() + timedelta(days=30))
            service.approve_invoice(buyer, bill["id"])
            out["bills"].append({"invoice_id": bill["id"], "number": bill["number"], "jinius_ref": bill.get("external_ref")})
        out["cleared"] = any(store.invoices[b["invoice_id"]].get("cleared_cents") for b in out["bills"])
        out["next"] = ("Nothing to do: the circle cleared itself as soon as the last bill was approved. "
                       "GET /api/v1/bank/clearing shows what is left." if out["cleared"] else
                       "POST /api/v1/bank/clearing as the bank operator")
        return out
    due = store.today() + timedelta(days=HERO["days"])
    number = f"PAYOTO-DEMO-{time.strftime('%m%d-%H%M%S')}"
    # Before the story: Eleni owes Stonegrind EUR 3,000 for flour (a real, approved bill).
    bill = service.issue_invoice(HERO["mill"], f"FLOUR-{time.strftime('%m%d-%H%M%S')}", HERO["seller"],
                                 HERO["to_mill"], store.today() + timedelta(days=30))
    service.approve_invoice(HERO["seller"], bill["id"])
    out["flour_bill"] = {"invoice_id": bill["id"], "number": bill["number"], "jinius_ref": bill.get("external_ref")}
    if name == "start":
        return out
    if name == "held":
        # 52 crates leave Limassol and the sticker is tapped in Nicosia straight away: the truck cannot
        # have arrived, so the receipt is held for the bank and no invoice is issued.
        d = receipt.create_delivery(HERO["seller"], receipt.next_order_ref(HERO["seller"]), HERO["buyer"],
                                    [{"description": "Bread crates", "quantity_ordered": 52,
                                      "unit_price_cents": 16_000}], HERO["days"], "Limassol", "Nicosia")
        receipt.activate(HERO["seller"], d["id"])
        ref = receipt.state().deliveries[d["id"]]["tag_ref"]
        d = receipt.submit_receipt(HERO["buyer"], d["id"], ref, [50])
        out.update(delivery_id=d["id"], status=d["status"], flags=[f["code"] for f in d["flags"]],
                   next=f"POST /api/v1/bank/deliveries/{d['id']}/release (or /reject) as the bank operator")
        return out
    inv = service.issue_invoice(HERO["seller"], number, HERO["buyer"], HERO["face"], due)
    inv = service.approve_invoice(HERO["buyer"], inv["id"])
    rcv = inv["receivable_id"]
    out.update(invoice_id=inv["id"], invoice_number=number, jinius_ref=inv.get("external_ref"),
               receivable_id=rcv)
    if name == "approved":
        return out
    q = service.create_quote(HERO["seller"], rcv, HERO["bakery_finance"])
    service.confirm_quote(HERO["seller"], q["id"])
    q = service.approve_funding("bank", q["id"])
    a = service.propose_assignment(HERO["seller"], rcv, HERO["mill"], HERO["to_mill"], "flour bill", bill["id"])
    service.answer_assignment(HERO["mill"], a["id"], accept=True)
    q2 = service.create_quote(HERO["mill"], rcv, HERO["to_mill"])
    service.confirm_quote(HERO["mill"], q2["id"])
    q2 = service.approve_funding("bank", q2["id"])
    out.update(bakery_proceeds_cents=q["proceeds_cents"], mill_proceeds_cents=q2["proceeds_cents"],
               bank_refs=[(q.get("payout") or {}).get("ref"), (q2.get("payout") or {}).get("ref")],
               next="POST /api/v1/settlements as the market, amount_cents 800000")
    return out


@router.post("/scenario/{name}", summary="Reset, then play the hero story up to a named point",
             description="fresh | start | approved | held (a delivery tapped too soon, held for review) | funded | circle (four bills in two overlapping debt circles) | due (clock to the due date of the open programme e-cheque, state kept) | late (5 days after it, unpaid). In sandbox mode this makes real Jinius invoices "
                         "and real BoC sandbox payments.")
@serialized
def scenario(name: str, _: None = Depends(require_demo_operator)):
    if name not in SCENARIOS:
        raise AppError(404, "NOT_FOUND", f"Unknown scenario. Use one of: {', '.join(SCENARIOS)}")
    if name in ("due", "late"):
        return _to_due(name)
    service.require_no_pending_payments()
    store.reset()
    return _play(name)


def _open_programme_echeque() -> dict | None:
    """The e-cheque the due-date controls are about: the open one from a programme buyer due soonest
    (the hero EUR 8,000 one), whatever scenario ran before (e.g. after the debt circles)."""
    rows = [r for r in store.receivables.values() if r["status"] == "OPEN" and r.get("bank_backed")]
    return min(rows, key=lambda r: (r["due_date"], r["id"])) if rows else None


def _to_due(name: str) -> dict:
    rcv = _open_programme_echeque()
    played = None
    if rcv is None:  # nothing to pay yet (e.g. right after the debt circles): play the hero story first
        service.require_no_pending_payments()
        store.reset()
        played = _play("funded")
        rcv = _open_programme_echeque()
    due = date.fromisoformat(rcv["due_date"])
    store.clock = due + timedelta(days=LATE_DAYS if name == "late" else 0)
    inv = store.invoices[rcv["invoice_id"]]
    return {"scenario": name, "today": store.today().isoformat(), "receivable_id": rcv["id"],
            "invoice_id": inv["id"], "invoice_number": inv["number"], "due_date": rcv["due_date"],
            "face_cents": rcv["face_cents"], "played_first": "funded" if played else None,
            "next": ("POST /api/v1/settlements as the buyer" if name == "due" else
                     f"GET /api/v1/bank/overdue, then allow-late or not-paid on {rcv['id']} as the bank operator")}


