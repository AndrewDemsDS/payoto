"""Jinius drops the VAT country prefix; a reconcile lookup must not replace the bank reference already recorded."""
from app.decisioning.v2_score import _supplier_key, _vat_key


def test_vat_keys_match_with_or_without_country_prefix():
    assert _vat_key("CY90000002A") == "90000002A"
    assert _vat_key("90000002A") == "90000002A"
    assert _vat_key("cy90000001a") == "90000001A"
    assert _vat_key(None) is None
    assert _supplier_key("biz_bakery") == _vat_key("90000002A")
