"""Earlier debt circles PAYOTO cleared by itself: synthetic demo history, so the Debt circles tab has a
record to show under the latest circle. Same shape as a clearing.done event payload. No ledger effect."""
from app.core.store import store

# (date, reference, [(debtor, creditor, invoice number, owed before in cents)]). The smallest bill in
# each loop is what clears from every bill in it.
_EARLIER = [
    ("2026-11-14", "PAYOTO-CLR-7Q4M2", [("biz_bakery", "biz_mill", "FLOUR-1102-0412", 120_000),
                                        ("biz_mill", "biz_farmer", "WHEAT-1030-0177", 95_000),
                                        ("biz_farmer", "biz_bakery", "BREAD-1104-0931", 80_000)]),
    ("2026-10-28", "PAYOTO-CLR-5H8XA", [("biz_hotel", "biz_bakery", "BREAD-1009-0288", 210_000),
                                        ("biz_bakery", "biz_mill", "FLOUR-1012-0390", 175_000),
                                        ("biz_mill", "biz_hotel", "HOTEL-1015-0061", 64_000)]),
    ("2026-10-09", "PAYOTO-CLR-3KD9P", [("biz_market", "biz_bakery", "BREAD-0915-0144", 520_000),
                                        ("biz_bakery", "biz_farmer", "EGGS-0918-0202", 140_000),
                                        ("biz_farmer", "biz_mill", "WHEAT-0920-0075", 98_000),
                                        ("biz_mill", "biz_market", "SHOP-0922-0019", 110_000)]),
    ("2026-09-17", "PAYOTO-CLR-9TRW1", [("biz_bakery", "biz_mill", "FLOUR-0901-0350", 300_000),
                                        ("biz_mill", "biz_bakery", "BREAD-0903-0812", 45_000)]),
    ("2026-08-26", "PAYOTO-CLR-2BN6E", [("biz_city", "biz_bakery", "BREAD-0805-0477", 260_000),
                                        ("biz_bakery", "biz_farmer", "EGGS-0807-0160", 120_000),
                                        ("biz_farmer", "biz_city", "CITY-0810-0033", 72_000)]),
    ("2026-07-30", "PAYOTO-CLR-6YC0F", [("biz_farmer", "biz_mill", "WHEAT-0702-0058", 150_000),
                                        ("biz_mill", "biz_hotel", "HOTEL-0705-0040", 88_000),
                                        ("biz_hotel", "biz_farmer", "VEG-0709-0121", 133_000)]),
    ("2026-06-12", "PAYOTO-CLR-8LS3V", [("biz_bakery", "biz_mill", "FLOUR-0520-0266", 220_000),
                                        ("biz_mill", "biz_farmer", "WHEAT-0522-0049", 180_000),
                                        ("biz_farmer", "biz_bakery", "BREAD-0525-0603", 155_000)]),
]


def _circle(date: str, ref: str, bills: list[tuple]) -> dict:
    cleared = min(b[3] for b in bills)
    name = lambda o: store.orgs.get(o, {}).get("name", o)  # noqa: E731
    return {"reference": ref, "date": date, "by": "payoto-auto", "synthetic": True, "amount_cents": cleared,
            "netted_cents": cleared, "debt_removed_cents": cleared * len(bills),
            "names": [name(b[0]) for b in bills] + [name(bills[0][0])],
            "bills": [{"invoice_id": f"{ref}-{i}", "number": n, "debtor_id": d, "creditor_id": c,
                       "owed_before_cents": before, "cleared_cents": cleared, "owed_after_cents": before - cleared}
                      for i, (d, c, n, before) in enumerate(bills)]}


def earlier(org: str) -> list[dict]:
    """Synthetic earlier circles this company was in (the bank sees all), newest first."""
    bank = store.orgs.get(org, {}).get("kind") == "bank"
    out = [_circle(*c) for c in _EARLIER]
    if bank:
        return out
    # A company sees only its own bills in each loop and the names of its direct counterparties.
    mine = []
    for c in out:
        bills = [b for b in c["bills"] if org in (b["debtor_id"], b["creditor_id"])]
        if not bills:
            continue
        near = {store.orgs.get(x, {}).get("name", x) for b in bills for x in (b["debtor_id"], b["creditor_id"])}
        mine.append({**c, "bills": bills, "names": [n for n in c["names"] if n in near]})
    return mine
