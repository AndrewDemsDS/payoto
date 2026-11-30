"""Money rules. Whole cents in EUR, rates in basis points, no floats."""
from decimal import ROUND_HALF_UP, Decimal


def discount_cents(face_cents: int, rate_bps: int, days: int) -> int:
    """The only discount formula: face x rate x days / 365, rounded half up."""
    raw = Decimal(face_cents) * Decimal(rate_bps) * Decimal(days) / (Decimal(10_000) * Decimal(365))
    return int(raw.quantize(Decimal(1), rounding=ROUND_HALF_UP))
