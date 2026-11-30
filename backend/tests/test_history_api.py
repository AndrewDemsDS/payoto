"""Earlier invoices from the sample Jinius history: a company sees only its own."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def get(who):
    return client.get("/api/v1/advisor/history?limit=500", headers={"X-Acting-As": who}).json()


def test_a_company_sees_only_its_own_history():
    h = get("biz_bakery")
    assert h["total"] > 0
    assert all("biz_bakery" in (r["seller_id"], r["buyer_id"]) for r in h["invoices"])
    dates = [r["issue_date"] for r in h["invoices"]]
    assert dates == sorted(dates, reverse=True)


def test_the_bank_sees_every_company():
    assert get("bank")["total"] >= get("biz_bakery")["total"]
