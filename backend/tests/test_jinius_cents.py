"""Review item #6: recording a payment in Jinius must match amounts with cents, not only whole euros."""
from app.adapters import jinius


def _fake_invoice(monkeypatch, amount):
    monkeypatch.setattr(jinius, "mode", lambda: "sandbox")
    monkeypatch.setattr(jinius, "get_invoice", lambda ref, buyer: {"payments": [
        {"id": "pay-1", "referenceNumber": "P123", "currency": "EUR", "amount": amount, "status": "PendingApproval"}]})
    monkeypatch.setattr(jinius, "_send", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not post twice")))


def test_existing_payment_with_cents_is_recognised(monkeypatch):
    _fake_invoice(monkeypatch, 4958.9)   # Jinius sends euros as a JSON number
    assert jinius.mark_paid("inv-ref", "biz_market", 495_890, reference="P123") == "pay-1"


def test_whole_euros_still_match(monkeypatch):
    _fake_invoice(monkeypatch, 3000)
    assert jinius.mark_paid("inv-ref", "biz_market", 300_000, reference="P123") == "pay-1"


def test_a_different_amount_is_refused(monkeypatch):
    _fake_invoice(monkeypatch, 4958.91)
    try:
        jinius.mark_paid("inv-ref", "biz_market", 495_890, reference="P123")
    except Exception as e:
        assert "does not match" in str(getattr(e, "message", e))
    else:
        raise AssertionError("a wrong amount must be refused")
