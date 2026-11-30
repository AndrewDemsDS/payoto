"""Saved invoice formats (templates), per company. Kept in store.invoice_templates, so persist.py
snapshots them with the rest of the state. A company sees and changes only its own."""
from app.core.invoice_lines import template_line
from app.core.store import serialized, store
from app.shared.errors import forbidden, invalid, not_found


def _view(t: dict) -> dict:
    return {"id": t["id"], "name": t["name"], "buyer_id": t.get("buyer_id"), "terms_days": t.get("terms_days"),
            "lines": [dict(ln) for ln in t["lines"]]}


def list_for(actor: str) -> list[dict]:
    return [_view(t) for t in store.invoice_templates.values() if t["owner_id"] == actor]


@serialized
def create(actor: str, name: str, buyer_id: str | None, terms_days: int | None, lines: list[dict]) -> dict:
    if store.orgs[actor]["kind"] not in ("sme", "buyer"):
        raise forbidden("Only a company that issues invoices saves invoice formats")
    if buyer_id is not None and (buyer_id not in store.orgs or buyer_id == actor
                                 or store.orgs[buyer_id]["kind"] == "bank"):
        raise invalid("INVALID_BUYER", "Unknown buyer")
    t = {"id": store.new_id("tpl"), "owner_id": actor, "name": name, "buyer_id": buyer_id,
         "terms_days": terms_days, "lines": [template_line(ln) for ln in lines]}
    store.invoice_templates[t["id"]] = t
    return _view(t)


@serialized
def delete(actor: str, template_id: str) -> dict:
    t = store.invoice_templates.get(template_id)
    if t is None or t["owner_id"] != actor:  # another company's template looks the same as none
        raise not_found("Template")
    del store.invoice_templates[template_id]
    return {"ok": True, "id": template_id}
