"""Invoice lines: units, VAT and the money math. Whole cents, rounded half up per line.

line_net_cents = round(quantity * unit_price_cents)
line_vat_cents = round(line_net_cents * rate / 100)   (0 for None and Exempted)
amount_cents   = sum(line_net_cents) + sum(line_vat_cents)
"""
from decimal import ROUND_HALF_UP, Decimal

UNITS = ("Boxes", "Kilos", "Pieces", "Litres", "Activity", "Months", "Days", "Hours")
VAT_RATES = {"None": 0, "Exempted": 0, "3": 3, "5": 5, "9": 9, "19": 19}
# Our VAT codes -> the Jinius LineItem taxPercentage enum.
JINIUS_TAX = {"None": "None", "Exempted": "Exempted", "3": "ThreePercent", "5": "FivePercent",
              "9": "NinePercent", "19": "NineteenPercent"}
MAX_LINES = 50
MAX_TOTAL_CENTS = 100_000_000  # €1,000,000 including VAT
DEFAULT_CODE = "ITEM"


def _round(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _quantity(q) -> int | float:
    """A JSON-friendly quantity: an int when whole, else a float with at most 3 decimals."""
    d = Decimal(str(q))
    return int(d) if d == d.to_integral_value() else float(round(d, 3))


def price_line(line: dict) -> dict:
    """One line with its net and VAT in cents. Input keys: description, code?, quantity, unit,
    unit_price_cents, vat."""
    qty = _quantity(line["quantity"])
    net = _round(Decimal(str(qty)) * Decimal(int(line["unit_price_cents"])))
    vat_code = str(line.get("vat", "None"))
    vat = _round(Decimal(net) * VAT_RATES[vat_code] / 100)
    return {"description": line["description"], "code": line.get("code") or DEFAULT_CODE, "quantity": qty,
            "unit": line["unit"], "unit_price_cents": int(line["unit_price_cents"]), "vat": vat_code,
            "line_net_cents": net, "line_vat_cents": vat}


def price(lines: list[dict]) -> tuple[list[dict], int, int]:
    """(priced lines, net_cents, vat_cents)."""
    priced = [price_line(ln) for ln in lines]
    return priced, sum(ln["line_net_cents"] for ln in priced), sum(ln["line_vat_cents"] for ln in priced)


def legacy_line(amount_cents: int) -> dict:
    """The single line an invoice issued by amount only carries (what Jinius gets for it)."""
    return {"description": "Delivered goods", "code": "GOODS", "quantity": 1, "unit": "Pieces",
            "unit_price_cents": amount_cents, "vat": "None", "line_net_cents": amount_cents, "line_vat_cents": 0}


def template_line(line: dict) -> dict:
    """A saved line as entered (no totals), with defaults filled in."""
    return {"description": line["description"], "code": line.get("code") or DEFAULT_CODE,
            "quantity": _quantity(line["quantity"]), "unit": line["unit"],
            "unit_price_cents": int(line["unit_price_cents"]), "vat": str(line.get("vat", "None"))}
