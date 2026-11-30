from app.shared.money import discount_cents


def test_hero_discounts():
    assert discount_cents(500_000, 500, 60) == 4_110   # EUR 41.10
    assert discount_cents(300_000, 500, 60) == 2_466   # EUR 24.66
    assert discount_cents(800_000, 500, 60) == 6_575   # EUR 65.75, one cent less than the split
