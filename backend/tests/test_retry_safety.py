"""Review items #4, #5, #7: a failure before a request goes out can be retried; network trouble is a clean 502."""
import io
import socket
import urllib.error
import urllib.request
from datetime import timedelta

import pytest

from payhelp import open_pay
from app.adapters import boc, jinius
from app.core import payment, service
from app.core.store import store
from app.shared import outbound
from app.shared.errors import AppError


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setenv("PAYOTO_ML_V2", "shadow")  # the model has its own tests
    store.reset()
    yield
    store.reset()


def approved_invoice():
    inv = service.issue_invoice("biz_bakery", "RETRY-1", "biz_market", 80_000, store.today() + timedelta(days=30))
    return service.approve_invoice("biz_market", inv["id"])


def sandbox(monkeypatch, tmp_path, invoice):
    monkeypatch.setenv("PAYOTO_STATE_FILE", str(tmp_path / "state.sqlite"))
    monkeypatch.setenv("BOC_MODE", "sandbox")
    monkeypatch.setenv("JINIUS_MODE", "sandbox")
    monkeypatch.setattr(jinius, "get_invoice", lambda *a, **k: {
        "status": "Approved", "totalAmount": 800, "currency": "EUR", "dueDate": invoice["due_date"]})


# ---- #7: clean errors ------------------------------------------------------

def _raise(exc):
    def opener(*a, **k):
        raise exc
    return opener


@pytest.mark.parametrize("exc, sent_maybe", [
    (TimeoutError("read timed out"), True),
    (socket.timeout("timed out"), True),
    (ConnectionResetError("reset"), True),
    (urllib.error.URLError(TimeoutError("connect timed out")), True),
    (urllib.error.URLError(ConnectionRefusedError("refused")), False),
    (urllib.error.URLError(socket.gaierror("no such host")), False),
])
def test_network_trouble_is_a_clean_502(monkeypatch, exc, sent_maybe):
    monkeypatch.setattr(urllib.request, "urlopen", _raise(exc))
    with pytest.raises(AppError) as e:
        outbound.fetch(urllib.request.Request("https://example.invalid/x"), 1, "Jinius")
    assert (e.value.status, e.value.code) == (502, "EXTERNAL_SERVICE_ERROR")
    assert outbound.not_sent(e.value) is (not sent_maybe)


def test_clear_refusal_counts_as_not_sent_but_5xx_does_not(monkeypatch):
    for code, sent in ((400, False), (503, True)):
        err = urllib.error.HTTPError("https://x/y", code, "no", {}, io.BytesIO(b"bad"))
        monkeypatch.setattr(urllib.request, "urlopen", _raise(err))
        with pytest.raises(AppError) as e:
            outbound.fetch(urllib.request.Request("https://x/y"), 1, "Bank")
        assert outbound.not_sent(e.value) is (not sent) and str(code) in e.value.message


def test_bad_json_is_a_clean_502():
    with pytest.raises(AppError) as e:
        outbound.parse(b"<html>oops</html>", "Bank")
    assert e.value.status == 502
    assert outbound.parse(b"", "Bank") == {}


# ---- #5: a bank payment that never reached the bank can be retried ----------

def test_bank_failure_before_sending_can_be_retried(monkeypatch, tmp_path):
    invoice = approved_invoice()
    quote = service.create_quote("biz_bakery", invoice["receivable_id"], 60_000)
    service.confirm_quote("biz_bakery", quote["id"])
    sandbox(monkeypatch, tmp_path, invoice)
    sent = []

    def unreachable(payer, payouts, reference):
        raise outbound.error("Bank unreachable: refused", not_sent=True)

    monkeypatch.setattr(boc, "pay", unreachable)
    with pytest.raises(AppError):
        service.approve_funding("bank", quote["id"])
    assert "payout_attempt" not in store.quotes[quote["id"]]     # forgotten, so a retry starts fresh

    monkeypatch.setattr(boc, "pay", lambda payer, payouts, reference: sent.append(reference)
                        or {"status": "CPLT", "ref": "bank-ref", "payment_id": "p1"})
    assert service.approve_funding("bank", quote["id"])["status"] == "FUNDED"
    assert len(sent) == 1


def test_bank_timeout_after_sending_still_needs_reconciliation(monkeypatch, tmp_path):
    invoice = approved_invoice()
    quote = service.create_quote("biz_bakery", invoice["receivable_id"], 60_000)
    service.confirm_quote("biz_bakery", quote["id"])
    sandbox(monkeypatch, tmp_path, invoice)
    monkeypatch.setattr(boc, "pay", lambda *a: (_ for _ in ()).throw(outbound.error("Bank did not answer in time")))
    with pytest.raises(AppError):
        service.approve_funding("bank", quote["id"])
    assert "payout_attempt" in store.quotes[quote["id"]]          # kept: never paid twice
    resent = []
    monkeypatch.setattr(boc, "pay", lambda *a: resent.append(a))
    monkeypatch.setattr(boc, "group_payment_status", lambda ref: {"status": "CPLT", "ref": "bank-ref"})
    assert service.approve_funding("bank", quote["id"])["status"] == "FUNDED"
    assert not resent


def test_boc_pay_marks_failures_before_the_payment_request_as_not_sent(monkeypatch):
    monkeypatch.setenv("BOC_MODE", "sandbox")
    monkeypatch.setenv("BOC_SUBSCRIPTION_ID", "sub")
    monkeypatch.setattr(boc, "_app_token", lambda: "t")
    monkeypatch.setattr(boc, "_sign", _raise(outbound.error("Bank signing helper unreachable")))
    with pytest.raises(AppError) as e:
        boc.pay("biz_market", [("biz_bakery", 100)], "PREF1")
    assert outbound.not_sent(e.value)


# ---- #4: settlement is not stuck when "mark as paid" never went out ---------

def test_settlement_retries_mark_as_paid_when_it_never_went_out(monkeypatch, tmp_path):
    invoice = approved_invoice()
    sandbox(monkeypatch, tmp_path, invoice)
    paid = []
    monkeypatch.setattr(boc, "pay", lambda payer, payouts, reference: paid.append(reference)
                        or {"status": "CPLT", "ref": "bank-ref", "payment_id": "p1"})
    calls = []

    def token_down(*a, **k):
        calls.append(k.get("resume", False))
        raise outbound.error("Jinius unreachable: refused", not_sent=True)

    monkeypatch.setattr(jinius, "mark_paid", token_down)
    with pytest.raises(AppError):
        open_pay(invoice["receivable_id"])
        service.settle("biz_market", invoice["receivable_id"], 80_000)
    assert not store.receivables[invoice["receivable_id"]].get("jinius_mirror_started")

    monkeypatch.setattr(jinius, "mark_paid", lambda *a, **k: calls.append(k.get("resume", False)) or "")
    monkeypatch.setattr(jinius, "accept_payment", lambda *a: None)
    open_pay(invoice["receivable_id"])
    stl = service.settle("biz_market", invoice["receivable_id"], 80_000)
    assert stl["payment"]["status"] == "CPLT"
    assert calls == [False, False]          # the retry sends normally, not "resume only"
    assert len(paid) == 1                   # the bank is not paid twice


def test_jinius_mark_paid_flags_a_token_failure_as_not_sent(monkeypatch):
    monkeypatch.setenv("JINIUS_MODE", "sandbox")
    monkeypatch.setattr(jinius, "get_invoice", lambda *a, **k: {"payments": []})
    monkeypatch.setattr(jinius, "_token", _raise(outbound.error("Jinius unreachable: refused", not_sent=True)))
    with pytest.raises(AppError) as e:
        jinius.mark_paid("ext-1", "biz_market", 80_000, reference="bank-ref")
    assert outbound.not_sent(e.value)
