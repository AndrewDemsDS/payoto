"""When the bank buys a piece, a 'Notice of assignment' PDF is attached to the invoice in Jinius (never blocks)."""
import pytest
from fastapi.testclient import TestClient

from app.adapters import jinius
from app.core.store import store
from app.main import app
from app.shared import outbound

client = TestClient(app)


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "shadow")
    store.reset()


def bank_buys(cents=500_000):
    rcv = call("POST", "/demo/scenario/approved", "bank").json()["receivable_id"]
    q = call("POST", f"/receivables/{rcv}/quote", "biz_bakery", {"amount_cents": cents}).json()
    call("POST", f"/quotes/{q['id']}/confirm", "biz_bakery")
    return rcv, call("POST", f"/funding/{q['id']}/approve", "bank")


def test_notice_pdf_is_attached_to_the_invoice_as_the_seller(monkeypatch):
    sent = []
    monkeypatch.setattr(jinius, "attach_file", lambda ref, seller, name, content, mime="application/pdf":
                        sent.append((ref, seller, name, content, mime)) or "file-1")
    rcv, r = bank_buys()
    assert r.json()["status"] == "FUNDED"
    inv = store.invoices[store.receivables[rcv]["invoice_id"]]
    (ref, seller, name, pdf, mime), = sent
    assert (ref, seller, mime) == (inv["external_ref"], "biz_bakery", "application/pdf")
    assert name.startswith("notice-of-assignment-") and name.endswith(".pdf")
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    text = pdf.decode("latin-1")
    assert "Notice of assignment" in text and "EUR 5,000.00" in text and "EUR 8,000.00" in text
    assert "Bank of Cyprus" in text and inv["number"] in text
    assert r.json()["notice_file_id"] == "file-1"


def test_a_jinius_failure_never_blocks_the_bank_payment(monkeypatch):
    def down(*a, **k):
        raise outbound.error("Jinius unreachable: refused", not_sent=True)
    monkeypatch.setattr(jinius, "attach_file", down)
    _, r = bank_buys()
    assert r.status_code == 200 and r.json()["status"] == "FUNDED"
    assert any(e["type"] == "jinius.mirror_failed" for e in store.events)
