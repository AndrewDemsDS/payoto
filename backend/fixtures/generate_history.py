"""Generate SYNTHETIC invoice and payment history in the Jinius ERP invoice shape.

Deterministic: seed 42, standard library only. Same code, same bytes.

    cd backend && python fixtures/generate_history.py          # writes fixtures/history.json
    python fixtures/generate_history.py --out /tmp/history.json

Every company here is either a Jinius sandbox company or invented (99 prefix identifiers).
No real payments.
"""
import argparse
import json
import random
import uuid
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

SEED = 42
AS_OF = date(2026, 11, 26)
START = date(2025, 11, 27)
OUT = Path(__file__).resolve().parent / "history.json"
CENT = Decimal("0.01")

# org id -> (name, registration number, VAT number, invoice number prefix)
COMPANIES = {
    "biz_market": ("Magics Fresh Market Ltd", "HE900001", "CY90000001A", None),
    "biz_city": ("Magics City Services Ltd", "HE731904", "47731904M", None),
    "biz_bakery": ("Eleni's Bakery Ltd", "HE900002", "CY90000002A", "ELB"),
    "biz_mill": ("Stonegrind Flour Ltd", "HE731903", "47731903M", "SGF"),
    "biz_farmer": ("Hillside Farm Ltd", "HE990005", "CY99000005Z", "HSF"),
    # invented counterparties, 99 prefix so they never match a real company
    "biz_dairy": ("Troodos Valley Dairy Ltd", "HE990001", "CY99000001X", "TVD"),
    "biz_pack": ("Clearline Packaging Ltd", "HE990002", "CY99000002L", "CLP"),
    "biz_hotel": ("Seaview Bay Hotel Ltd", "HE990003", "CY99000003H", None),
    "biz_canteen": ("Little Oaks School Canteen Ltd", "HE990004", "CY99000004K", None),
}

TAX = {"None": Decimal(0), "FivePercent": Decimal("0.05"), "NineteenPercent": Decimal("0.19")}

# Line item catalogue: code -> (description, unit, price in euros, tax)
ITEMS = {
    "BRD-WHT": ("White village loaf 800 g, crate of 20", "Boxes", "17.60", "FivePercent"),
    "BRD-WML": ("Wholemeal loaf 700 g, crate of 20", "Boxes", "21.00", "FivePercent"),
    "BRD-KLR": ("Sesame koulouri, crate of 40", "Boxes", "16.00", "FivePercent"),
    "BRD-PIT": ("Pitta bread, case of 100", "Boxes", "14.50", "FivePercent"),
    "BRD-CHR": ("Christopsomo Christmas bread", "Pieces", "4.80", "FivePercent"),
    "BRD-VAS": ("Vasilopita New Year cake", "Pieces", "12.00", "FivePercent"),
    "BRD-FLA": ("Flaounes, tray of 24", "Boxes", "38.40", "FivePercent"),
    "FLR-25": ("Bread flour type 70, sack 25 kg", "Pieces", "14.75", "FivePercent"),
    "FLR-WML25": ("Wholemeal flour, sack 25 kg", "Pieces", "16.90", "FivePercent"),
    "FLR-1KG": ("Village flour 1 kg, case of 10", "Boxes", "11.20", "FivePercent"),
    "WHT-DUR": ("Durum wheat, bulk (per kg)", "Kilos", "0.31", "None"),
    "WHT-BAR": ("Feed barley, bulk (per kg)", "Kilos", "0.24", "None"),
    "MLK-FRS": ("Fresh cow milk", "Litres", "0.92", "FivePercent"),
    "MLK-GOAT": ("Fresh goat milk", "Litres", "1.35", "FivePercent"),
    "HLM-KG": ("Halloumi, vacuum packed", "Kilos", "9.40", "FivePercent"),
    "YGT-1KG": ("Strained yoghurt 1 kg, case of 6", "Boxes", "19.80", "FivePercent"),
    "PCK-BAG": ("Paper bread bags, box of 1000", "Boxes", "42.00", "NineteenPercent"),
    "PCK-CRT": ("Reusable bread crates", "Pieces", "6.80", "NineteenPercent"),
    "PCK-BIN": ("Refuse sacks 120 L, box of 200", "Boxes", "36.00", "NineteenPercent"),
    "PCK-CTN": ("Food containers, case of 500", "Boxes", "54.00", "NineteenPercent"),
}

EASTER = date(2026, 4, 12)  # Orthodox Easter 2026


def money(x) -> Decimal:
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def bread_season(d: date) -> float:
    if d.month == 12:
        return 1.5
    if timedelta(days=-21) <= d - EASTER <= timedelta(days=2):
        return 1.6
    return 1.0


def school_open(d: date) -> bool:
    if d.month in (7, 8) or (d.month == 6 and d.day > 25) or (d.month == 9 and d.day < 10):
        return False
    if (d.month == 12 and d.day > 22) or (d.month == 1 and d.day < 8):
        return False
    return not (timedelta(days=-8) <= d - EASTER <= timedelta(days=8))


def tourist_season(d: date) -> float:
    return {5: 1.4, 6: 1.8, 7: 2.2, 8: 2.3, 9: 1.8, 10: 1.3}.get(d.month, 0.7)


def harvest(d: date) -> float:
    return {6: 1.8, 7: 1.6, 8: 1.3, 9: 1.1}.get(d.month, 0.8)


# Each flow: who sells to whom, how often, terms, and what goes on the invoice.
# lines(d) returns [(item code, base quantity)]; the scale(d) factor multiplies quantities.
FLOWS = [
    {"seller": "biz_bakery", "buyer": "biz_market", "weekdays": (0, 3), "every": 1, "terms": 60,
     "desc": "Bread delivery to supermarket branches", "scale": bread_season,
     "lines": lambda d: [("BRD-WHT", 160), ("BRD-WML", 60), ("BRD-KLR", 50)]
     + ([("BRD-CHR", 400), ("BRD-VAS", 150)] if d.month == 12 else [])
     + ([("BRD-FLA", 90)] if timedelta(days=-21) <= d - EASTER <= timedelta(days=0) else [])},
    {"seller": "biz_dairy", "buyer": "biz_market", "weekdays": (1,), "every": 1, "terms": 60,
     "desc": "Weekly dairy supply", "scale": lambda d: 1.15 if d.month in (6, 7, 8) else 1.0,
     "lines": lambda d: [("MLK-FRS", 3200), ("HLM-KG", 260), ("YGT-1KG", 90)]},
    {"seller": "biz_mill", "buyer": "biz_market", "weekdays": (2,), "every": 2, "terms": 60,
     "desc": "Retail flour for supermarket shelves", "scale": bread_season,
     "lines": lambda d: [("FLR-1KG", 220)]},
    {"seller": "biz_bakery", "buyer": "biz_city", "weekdays": (4,), "every": 1, "terms": 30,
     "desc": "Bread for municipal care centres", "scale": bread_season,
     "lines": lambda d: [("BRD-WHT", 45), ("BRD-WML", 25), ("BRD-PIT", 12)]},
    {"seller": "biz_pack", "buyer": "biz_city", "weekdays": (0,), "every": 4, "terms": 30,
     "desc": "Refuse sacks for municipal services", "scale": lambda d: 1.0,
     "lines": lambda d: [("PCK-BIN", 55)]},
    {"seller": "biz_bakery", "buyer": "biz_hotel", "weekdays": (2,), "every": 1, "terms": 30,
     "desc": "Bread for hotel restaurant", "scale": tourist_season,
     "lines": lambda d: [("BRD-WHT", 30), ("BRD-KLR", 12), ("BRD-PIT", 8)]},
    {"seller": "biz_bakery", "buyer": "biz_canteen", "weekdays": (0,), "every": 1, "terms": 30,
     "desc": "School canteen bread", "scale": lambda d: 1.0 if school_open(d) else 0,
     "lines": lambda d: [("BRD-WHT", 14), ("BRD-KLR", 10)]},
    {"seller": "biz_mill", "buyer": "biz_bakery", "weekdays": (3,), "every": 1, "terms": 30,
     "desc": "Flour delivery", "scale": bread_season,
     "lines": lambda d: [("FLR-25", 120), ("FLR-WML25", 30)]},
    {"seller": "biz_dairy", "buyer": "biz_bakery", "weekdays": (1,), "every": 1, "terms": 30,
     "desc": "Milk for the bakery", "scale": bread_season,
     "lines": lambda d: [("MLK-FRS", 220)]},
    {"seller": "biz_pack", "buyer": "biz_bakery", "weekdays": (0,), "every": 4, "terms": 30,
     "desc": "Bread bags and crates", "scale": bread_season,
     "lines": lambda d: [("PCK-BAG", 18), ("PCK-CRT", 40)]},
    {"seller": "biz_farmer", "buyer": "biz_mill", "weekdays": (1,), "every": 2, "terms": 30,
     "desc": "Wheat delivery to the mill", "scale": harvest,
     "lines": lambda d: [("WHT-DUR", 14000)] + ([("WHT-BAR", 4000)] if d.month in (6, 7) else [])},
]


def late_days(rng: random.Random, buyer: str, due: date) -> int:
    """Days between due date and payment. Negative means early (floored to 0 by the loader)."""
    if buyer == "biz_market":  # reliable: on time or early, now and then 1-3 days late
        return rng.choices([-2, -1, 0, 1, 2, 3, 4, 5], [3, 4, 12, 2, 1, 1, 0, 0])[0]
    if buyer == "biz_city":  # on time, then drifts late from August (budget squeeze)
        drift_start, drift_full = date(2026, 8, 1), date(2026, 10, 15)
        if due < drift_start:
            return rng.choice([-1, 0, 0, 0, 1, 1, 2, 3])
        t = min(1.0, (due - drift_start).days / (drift_full - drift_start).days)
        return round(12 + 30 * t) + rng.randint(-3, 4)
    if buyer == "biz_hotel":  # erratic
        bucket = rng.choices(["ok", "slow", "late", "very"], [40, 25, 25, 10])[0]
        return {"ok": rng.randint(-1, 3), "slow": rng.randint(5, 15),
                "late": rng.randint(20, 40), "very": rng.randint(50, 75)}[bucket]
    if buyer == "biz_canteen":
        return rng.choice([0, 0, 0, 1, 2, 3])
    # bakery and mill paying their own suppliers: mostly on time, sometimes a week
    return rng.choices([0, 1, 2, 3, 7, 10], [8, 3, 2, 2, 1, 1])[0]


def iso(d: date) -> str:
    return d.isoformat() + "T00:00:00Z"


def new_uuid(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def payment(rng, amount: Decimal, paid: date, comments: str = "") -> dict:
    return {"kind": "Manual", "id": new_uuid(rng), "amount": float(amount), "currency": "EUR",
            "status": "Completed", "invoicePaymentDate": iso(paid), "comments": comments}


def make_invoice(rng, flow, issue: date, number: str, scale: float) -> dict:
    seller, buyer = flow["seller"], flow["buyer"]
    lines, net, vat = [], Decimal(0), Decimal(0)
    for code, base_qty in flow["lines"](issue):
        desc, unit, price, tax = ITEMS[code]
        qty = max(1, round(base_qty * scale * rng.uniform(0.85, 1.15)))
        if unit == "Kilos" and qty > 1000:
            qty = round(qty, -2)
        total = money(Decimal(qty) * Decimal(price))
        tax_amount = money(total * TAX[tax])
        net, vat = net + total, vat + tax_amount
        lines.append({"code": code, "description": desc, "quantity": qty, "unit": unit,
                      "price": float(Decimal(price)), "discountPercentage": 0, "discount": 0,
                      "taxPercentage": tax, "taxAmount": float(tax_amount),
                      "lineTotal": float(total)})
    due = issue + timedelta(days=flow["terms"])
    _, s_reg, s_vat, _ = COMPANIES[seller]
    _, b_reg, b_vat, _ = COMPANIES[buyer]
    return {
        "id": new_uuid(rng), "documentNumber": number, "currency": "EUR", "status": None,
        "issueDate": iso(issue), "dueDate": iso(due), "description": flow["desc"],
        "issuerVatNumber": s_vat, "issuerCompanyRegistrationNumber": s_reg,
        "recipientVatNumber": b_vat, "recipientCompanyRegistrationNumber": b_reg,
        "issuerOrgId": seller, "recipientOrgId": buyer,
        "lineItems": lines, "net": float(net), "vatAmount": float(vat),
        "totalAmount": float(net + vat), "discount": 0, "initial": float(net + vat),
        "payments": [], "supportingFilesIds": [],
        "_total": net + vat, "_due": due,
    }


def settle(rng, inv: dict, disputed: bool) -> None:
    """Plan the payments, keep the ones made by AS_OF, then set the status."""
    total, due, buyer = inv["_total"], inv["_due"], inv["recipientOrgId"]
    issue = date.fromisoformat(inv["issueDate"][:10])
    if disputed:
        first = money(total * Decimal("0.70"))
        plan = [(first, due + timedelta(days=21), "Short payment: 12 crates returned stale, disputed"),
                (total - first, due + timedelta(days=74), "Dispute settled, balance paid")]
    else:
        paid = due + timedelta(days=late_days(rng, buyer, due))
        if rng.random() < 0.07:  # partial: two payments that add up to the total
            first = money(total * Decimal(rng.choice(["0.50", "0.60", "0.70"])))
            plan = [(first, paid, "Part payment"),
                    (total - first, paid + timedelta(days=rng.randint(1, 4)), "Balance")]
        else:
            plan = [(total, paid, "")]
    inv["payments"] = [payment(rng, amt, d, c) for amt, d, c in plan if d <= AS_OF]
    if len(inv["payments"]) == len(plan):
        inv["status"] = "Paid"
    elif (AS_OF - issue).days < 4:
        inv["status"] = "WaitingApproval"  # not approved by the buyer yet
    else:
        inv["status"] = "Approved"  # approved, open (or overdue)


def build() -> dict:
    rng = random.Random(SEED)
    seq = {org: 0 for org in COMPANIES}
    invoices, dispute_done = [], False
    d = START
    while d <= AS_OF:
        week = (d - START).days // 7
        for flow in FLOWS:
            if d.weekday() not in flow["weekdays"] or week % flow["every"]:
                continue
            scale = flow["scale"](d)
            if scale <= 0:
                continue
            seller = flow["seller"]
            seq[seller] += 1
            number = f"{COMPANIES[seller][3]}-{d.year % 100}-{seq[seller]:04d}"
            inv = make_invoice(rng, flow, d, number, scale)
            disputed = (not dispute_done and flow["buyer"] == "biz_hotel"
                        and d >= date(2026, 6, 10))
            dispute_done = dispute_done or disputed
            settle(rng, inv, disputed)
            invoices.append(inv)
        d += timedelta(days=1)
    for inv in invoices:
        del inv["_total"], inv["_due"]
    invoices.sort(key=lambda i: (i["issueDate"], i["documentNumber"]))
    return {
        "synthetic": True,
        "generated_by": "backend/fixtures/generate_history.py",
        "seed": SEED,
        "as_of": AS_OF.isoformat(),
        "note": "SYNTHETIC demo data, not real companies or payments",
        "companies": [{"orgId": org, "name": n, "companyRegistrationNumber": reg, "vatNumber": vat}
                      for org, (n, reg, vat, _) in COMPANIES.items()],
        "invoices": invoices,
    }


def render() -> str:
    return json.dumps(build(), indent=1, ensure_ascii=False) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    text = render()
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {len(json.loads(text)['invoices'])} invoices to {args.out}")


if __name__ == "__main__":
    main()
