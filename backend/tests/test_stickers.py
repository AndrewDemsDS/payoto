"""Bank-issued NFC stickers: written once with /t/<id>, bound to a delivery at dispatch, reused. Mock Jinius only."""
import pytest
from fastapi.testclient import TestClient

from app.core import persist
from app.core.store import store
from app.main import app
from app.receipt import service as receipt

client = TestClient(app)
BAKERY, MILL, MARKET, CITY, BANK = "biz_bakery", "biz_mill", "biz_market", "biz_city", "bank"
REAL = ["A2PXWER6", "GADAZSP5", "FYWGCCVK", "8087H2XQ", "A7HCG1AC"]
S = REAL[0]


def call(method, path, who, json=None, key=None):
    headers = {"X-Acting-As": who}
    if key:
        headers["Idempotency-Key"] = key
    return client.request(method, "/api/v1" + path, headers=headers, json=json)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv("PAYOTO_STATE_FILE", raising=False)
    monkeypatch.delenv("PAYOTO_PUBLIC_URL", raising=False)
    store.reset()
    yield
    store.reset()


def new_delivery(seller=BAKERY, buyer=MARKET):
    return call("POST", "/deliveries", seller, {
        "order_ref": "PO-118", "buyer_id": buyer, "due_days": 60, "from_city": "Limassol", "to_city": "Nicosia",
        "lines": [{"description": "Bread crates", "quantity_ordered": 52, "unit_price_cents": 16_000}]}).json()["id"]


def bind(did, sticker=S, who=BAKERY, key=None):
    return call("POST", f"/deliveries/{did}/activate", who, {"sticker_id": sticker}, key=key)


def bound_delivery(sticker=S, buyer=MARKET):
    did = new_delivery(buyer=buyer)
    r = bind(did, sticker)
    assert r.status_code == 200, r.text
    client.post(f"/api/v1/demo/deliveries/{did}/age", json={"minutes": 60}, headers={"X-Acting-As": "bank"})
    return did


def receive(did, ref, accepted=(52,), who=MARKET):
    return call("POST", f"/deliveries/{did}/receipt", who, {"tag_ref": ref, "accepted": list(accepted)})


def test_the_five_real_stickers_are_issued_to_the_bakery():
    assert {k: v for k, v in receipt.STICKERS.items() if k in REAL} == {s: BAKERY for s in REAL}
    store.reset()
    assert set(REAL) <= set(receipt.STICKERS)  # a fixture, not store state


def test_bind_sets_the_sticker_link():
    did = new_delivery()
    d = bind(did, S.lower()).json()  # ids are case-insensitive
    assert d["tag_state"] == "ACTIVATED" and d["status"] == "IN_TRANSIT"
    assert d["sticker_id"] == S and d["tag_url"] == f"/t/{S}"
    assert d["tag_link"].endswith(f"/t/{S}")
    buyer_view = call("GET", f"/deliveries/{did}", MARKET).json()
    assert buyer_view["tag_url"] is None and buyer_view["sticker_id"] is None and "tag_ref" not in buyer_view


def test_bind_refused_unknown_wrong_owner_and_in_use():
    r = bind(new_delivery(), "ZZZZZZZZ")
    assert r.status_code == 404 and r.json()["error"]["code"] == "UNKNOWN_STICKER"

    mill_delivery = new_delivery(seller=MILL)
    r = bind(mill_delivery, S, who=MILL)
    assert r.status_code == 403 and r.json()["error"]["code"] == "WRONG_PARTY"

    first = bound_delivery()
    second = new_delivery()
    r = bind(second, S)
    assert r.status_code == 409 and r.json()["error"]["code"] == "STICKER_IN_USE"
    assert call("GET", f"/deliveries/{second}", BAKERY).json()["tag_state"] == "UNASSIGNED"
    assert bind(second, REAL[1]).status_code == 200  # another free sticker is fine
    assert receipt.state().by_tag[S] == first


def test_bind_is_idempotent():
    did = new_delivery()
    a = bind(did, S, key="k1").json()
    assert bind(did, S, key="k1").json() == a
    assert bind(did, REAL[1], key="k1").json()["error"]["code"] == "IDEMPOTENCY_MISMATCH"


def test_tap_and_receipt_by_sticker_id():
    did = bound_delivery()
    tapped = call("GET", f"/tap/{S.lower()}", MARKET)
    assert tapped.status_code == 200 and tapped.json()["id"] == did
    assert call("GET", f"/tap/{S}", CITY).json()["error"]["code"] == "WRONG_PARTY"
    assert receive(did, S, who=CITY).json()["error"]["code"] == "WRONG_PARTY"

    r = receive(did, S.lower()).json()
    assert r["status"] == "RECEIVED" and r["tag_state"] == "CONSUMED" and r["invoice_id"]


def test_replay_after_receipt_and_reuse():
    first = bound_delivery()
    assert receive(first, S).json()["status"] == "RECEIVED"

    # nothing bound now: the tap shows nothing to anyone, a second receipt is a replay
    for who in (MARKET, CITY):
        again = call("GET", f"/tap/{S}", who)
        assert again.status_code == 404
        assert again.json()["error"] == {"code": "TAG_NOT_ACTIVE", "message": "Nothing is on this sticker right now",
                                         "details": again.json()["error"]["details"]}
    assert receive(first, S).json()["error"]["code"] == "TAG_REPLAY"

    stickers = {s["sticker_id"]: s for s in call("GET", "/stickers", BAKERY).json()}
    assert stickers[S]["status"] == "FREE" and stickers[S]["last_delivery_id"] == first

    # the same sticker goes on the next truck
    second = bound_delivery()
    assert call("GET", f"/tap/{S}", MARKET).json()["id"] == second
    assert receive(first, S).json()["error"]["code"] == "TAG_REPLAY"
    assert receive(second, S).json()["status"] == "RECEIVED"


def test_flagged_receipt_frees_the_sticker():
    did = new_delivery()
    bind(did, S)  # not aged: the transit rule flags it
    assert receive(did, S).json()["status"] == "REVIEW_REQUIRED"
    assert call("GET", f"/tap/{S}", MARKET).json()["error"]["code"] == "TAG_NOT_ACTIVE"
    assert bind(new_delivery(), S).status_code == 200


def test_never_used_sticker_shows_nothing():
    r = call("GET", f"/tap/{REAL[3]}", MARKET)
    assert r.status_code == 404 and r.json()["error"]["code"] == "TAG_NOT_ACTIVE"


def test_used_one_off_ref_still_shows_its_delivery():
    did = new_delivery()
    ref = call("POST", f"/deliveries/{did}/activate", BAKERY).json()["tag_url"].rsplit("/", 1)[1]
    client.post(f"/api/v1/demo/deliveries/{did}/age", json={"minutes": 60}, headers={"X-Acting-As": "bank"})
    assert receive(did, ref).json()["status"] == "RECEIVED"
    again = call("GET", f"/tap/{ref}", MARKET).json()
    assert again["id"] == did and again["tag_state"] == "CONSUMED"
    assert receive(did, ref).json()["error"]["code"] == "TAG_REPLAY"


def test_sticker_list_by_owner():
    did = bound_delivery(REAL[2])
    rows = call("GET", "/stickers", BAKERY).json()
    assert [r["sticker_id"] for r in rows if r["sticker_id"] in REAL] == REAL
    row = next(r for r in rows if r["sticker_id"] == REAL[2])
    assert row["status"] == "BOUND" and row["delivery_id"] == did
    assert row["tag_link"].endswith(f"/t/{REAL[2]}") and row["tag_url"] == f"/t/{REAL[2]}"
    assert call("GET", "/stickers", MARKET).json() == []
    assert call("GET", "/stickers", MILL).json() == []
    assert len(call("GET", "/stickers", BANK).json()) == len(receipt.STICKERS)


def test_tag_link_uses_the_public_url(monkeypatch):
    monkeypatch.setenv("PAYOTO_PUBLIC_URL", "https://payoto.example/")
    assert bind(new_delivery(), S).json()["tag_link"] == f"https://payoto.example/t/{S}"
    row = next(r for r in call("GET", "/stickers", BAKERY).json() if r["sticker_id"] == S)
    assert row["tag_link"] == f"https://payoto.example/t/{S}"


def test_unbound_activation_is_unchanged():
    did = new_delivery()
    d = call("POST", f"/deliveries/{did}/activate", BAKERY).json()
    assert d["tag_url"].startswith("/business/tap/") and d["sticker_id"] is None
    ref = d["tag_url"].rsplit("/", 1)[1]
    assert len(ref) > 8 and receipt.state().by_tag[ref] == did
    assert call("GET", f"/tap/{ref}", MARKET).json()["id"] == did
    assert all(s["status"] == "FREE" for s in call("GET", "/stickers", BAKERY).json())


def test_sticker_redirect():
    r = client.get(f"/t/{S.lower()}", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == f"/ui/?tap={S}"


def test_bound_delivery_survives_a_snapshot_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("PAYOTO_STATE_FILE", str(tmp_path / "state.sqlite"))
    did = bound_delivery()  # each successful POST saves a snapshot
    before = call("GET", f"/deliveries/{did}", BAKERY).json()

    store.reset()  # a restart: memory wiped, then main.py loads the file
    assert receipt.state().deliveries == {}
    assert persist.load(store) is not None

    assert call("GET", f"/deliveries/{did}", BAKERY).json() == before
    assert call("GET", f"/tap/{S}", MARKET).json()["id"] == did
    assert bind(new_delivery(), S).json()["error"]["code"] == "STICKER_IN_USE"
    assert receive(did, S).json()["status"] == "RECEIVED"

    store.reset()
    persist.load(store)  # the receipt was saved too: the sticker is free again
    assert receipt.state().deliveries[did]["tag_state"] == "CONSUMED"
    assert bind(new_delivery(), S).status_code == 200


# ---- registering a sticker from the phone: GET /stickers/{id} ------------

def test_owner_opens_a_free_sticker_with_its_shippable_deliveries():
    did = new_delivery()
    other = new_delivery()
    bind(other, REAL[1])  # activated: no longer shippable
    r = call("GET", f"/stickers/{S}", BAKERY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sticker_id"] == S and body["owner_id"] == BAKERY
    assert body["status"] == "FREE" and body["delivery_id"] is None
    assert body["tag_link"] == f"http://testserver/t/{S}"
    assert body["shippable"] == [{"id": did, "order_ref": "PO-118", "buyer_id": MARKET, "lines": "52 x Bread crates",
                                  "total_cents": 832_000, "from_city": "Limassol", "to_city": "Nicosia"}]


def test_owner_sees_a_bound_sticker():
    did = bound_delivery()
    body = call("GET", f"/stickers/{S}", BAKERY).json()
    assert body["status"] == "BOUND" and body["delivery_id"] == did and body["shippable"] == []


def test_sticker_hidden_from_other_companies_like_an_unknown_id():
    new_delivery()  # the bakery has a shippable delivery: nobody else may see it
    unknown = call("GET", "/stickers/NOPE1234", BAKERY)
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "UNKNOWN_STICKER"
    for who in (MILL, "biz_farmer", MARKET, CITY):
        r = call("GET", f"/stickers/{S}", who)
        assert r.status_code == 404 and r.json() == unknown.json()  # no existence oracle


def test_bank_reads_a_sticker_without_the_suppliers_deliveries():
    new_delivery()
    body = call("GET", f"/stickers/{S}", BANK).json()
    assert body["status"] == "FREE" and body["owner_id"] == BAKERY and body["shippable"] == []


def test_no_route_creates_or_changes_a_sticker_owner():
    writes = [(r.path, m) for r in app.routes for m in getattr(r, "methods", ()) if "sticker" in r.path.lower()]
    assert writes and all(m in ("GET", "HEAD") for _, m in writes), writes


def test_only_the_owning_supplier_binds_its_sticker():
    did = new_delivery()
    # Another supplier's own delivery cannot take the bakery's sticker.
    mill_did = new_delivery(seller=MILL)
    r = bind(mill_did, S, who=MILL)
    assert r.status_code == 403 and r.json()["error"]["code"] == "WRONG_PARTY"
    # Nobody but the seller may activate the bakery's delivery: buyers, other suppliers, the bank.
    for who in (MILL, MARKET, BANK):
        r = bind(did, S, who=who)
        assert r.status_code == 403, (who, r.text)
    token = client.post("/api/v1/auth/demo-login", json={"user_id": "u_bank_analyst"}).json()["token"]
    r = client.post(f"/api/v1/deliveries/{did}/activate", json={"sticker_id": S},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403
    assert call("GET", f"/stickers/{S}", BAKERY).json()["status"] == "FREE"
    # Only a supplier creates deliveries.
    for who in (MARKET, BANK):
        assert call("POST", "/deliveries", who, {
            "order_ref": "X", "buyer_id": CITY, "from_city": "A", "to_city": "B",
            "lines": [{"description": "x", "quantity_ordered": 1, "unit_price_cents": 1}]}).status_code == 403


def test_double_bind_and_bind_while_bound_from_a_second_order():
    did = new_delivery()
    assert bind(did, S).status_code == 200
    again = bind(did, S)  # the same delivery twice: activated once
    assert again.status_code == 409 and again.json()["error"]["code"] == "TAG_ALREADY_ACTIVE"
    second = new_delivery()
    r = bind(second, S)
    assert r.status_code == 409 and r.json()["error"]["code"] == "STICKER_IN_USE"
    assert receipt.state().deliveries[second]["tag_state"] == "UNASSIGNED"
    assert call("GET", f"/stickers/{S}", BAKERY).json()["delivery_id"] == did


def test_parallel_binds_of_one_sticker_let_exactly_one_win():
    from concurrent.futures import ThreadPoolExecutor
    dids = [new_delivery() for _ in range(6)]
    with ThreadPoolExecutor(6) as pool:
        codes = sorted(pool.map(lambda d: bind(d, S).status_code, dids))
    assert codes == [200] + [409] * 5


def test_double_tap_on_ship_with_this_sticker_makes_one_delivery():
    body = {"order_ref": "PO-2026-200", "buyer_id": MARKET, "due_days": 60, "from_city": "Limassol",
            "to_city": "Nicosia", "lines": [{"description": "Bread crates", "quantity_ordered": 5,
                                              "unit_price_cents": 1_000}]}
    # The phone sends one Idempotency-Key per action for create and one for activate.
    first = [call("POST", "/deliveries", BAKERY, body, key="ship-1-create") for _ in range(2)]
    assert first[0].json()["id"] == first[1].json()["id"]
    did = first[0].json()["id"]
    binds = [bind(did, S, key="ship-1-activate") for _ in range(2)]
    assert [b.status_code for b in binds] == [200, 200] and binds[0].json() == binds[1].json()
    assert len(receipt.state().deliveries) == 1


def test_new_delivery_fields_are_validated():
    good = {"order_ref": " PO-1 ", "buyer_id": MARKET, "due_days": 60, "from_city": " Limassol ",
            "to_city": "Nicosia", "lines": [{"description": " Bread crates ", "quantity_ordered": 5,
                                              "unit_price_cents": 1_000}]}
    made = call("POST", "/deliveries", BAKERY, good).json()
    assert made["order_ref"] == "PO-1" and made["from_city"] == "Limassol"
    assert made["lines"][0]["description"] == "Bread crates"
    line = good["lines"][0]
    bad = [
        {"due_days": 0}, {"due_days": 366}, {"from_city": "   "}, {"to_city": "x" * 61}, {"order_ref": ""},
        {"lines": [{**line, "quantity_ordered": 0}]}, {"lines": [{**line, "quantity_ordered": 100_001}]},
        {"lines": [{**line, "unit_price_cents": -1}]}, {"lines": [{**line, "unit_price_cents": 100_000_001}]},
        {"lines": [{**line, "quantity_ordered": 1.5}]}, {"lines": [{**line, "description": "d" * 121}]},
        {"lines": []},
    ]
    for change in bad:
        assert call("POST", "/deliveries", BAKERY, {**good, **change}).status_code == 422, change
    for buyer in (BAKERY, MILL, BANK, "nobody"):  # the customer must be a buyer company, not the seller
        r = call("POST", "/deliveries", BAKERY, {**good, "buyer_id": buyer})
        assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_BUYER", buyer


def test_sticker_id_is_case_insensitive():
    body = call("GET", f"/stickers/{S.lower()}", BAKERY).json()
    assert body["sticker_id"] == S and body["tag_link"].endswith(f"/t/{S}")


def test_register_a_free_sticker_then_buyer_receives():
    # The supplier creates a delivery, taps a free sticker and opens it as the owner.
    did = new_delivery()
    assert call("GET", f"/tap/{S}", MARKET).json()["error"]["code"] == "TAG_NOT_ACTIVE"
    opened = call("GET", f"/stickers/{S.lower()}", BAKERY).json()
    assert [d["id"] for d in opened["shippable"]] == [did]
    # Puts the sticker on that delivery.
    r = bind(opened["shippable"][0]["id"], S.lower())
    assert r.status_code == 200 and r.json()["sticker_id"] == S
    assert call("GET", f"/stickers/{S}", BAKERY).json()["status"] == "BOUND"
    client.post(f"/api/v1/demo/deliveries/{did}/age", json={"minutes": 60}, headers={"X-Acting-As": "bank"})
    # The buyer taps it on arrival and confirms.
    tapped = call("GET", f"/tap/{S}", MARKET)
    assert tapped.status_code == 200 and tapped.json()["id"] == did
    done = receive(did, S)
    assert done.status_code == 200 and done.json()["status"] == "RECEIVED"
    after = call("GET", f"/stickers/{S}", BAKERY).json()
    assert after["status"] == "FREE" and after["delivery_id"] is None and after["shippable"] == []
