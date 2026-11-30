"""Debt circles: cancel debts that go round in a circle, with no cash (multilateral netting).

Example: Eleni owes Stonegrind EUR 3,000, Stonegrind owes City Services EUR 1,500, City Services owes
Eleni EUR 2,000. Each of them is owed as much as it owes along the circle, so EUR 1,500 can be
cancelled on all three bills at once and nobody is worse off.

Algorithm (greedy cycle cancelling):
  1. Every approved, unpaid bill is an arrow from the company that owes to the company that is owed,
     weighted by what is still owed on it.
  2. Find a circle with a depth-first search (oldest bills first, so the result is always the same).
  3. Take the smallest amount on the circle and cancel it from every bill in the circle.
     That bill drops to zero, so the circle is gone.
  4. Repeat until there are no circles left.
Every company's net position (what it is owed minus what it owes) is unchanged, so no one gains or
loses; only the gross debt shrinks.

Every bill is an e-cheque. Only the part its seller still holds takes part: a part passed on to
another company or sold to the bank belongs to that holder, so it is never cancelled. A bill already
paid in Jinius, or whose bank settlement has started, stays out too.
Each cancelled amount is recorded in Jinius as a payment (method Other) with the circle's reference.
"""
from app.adapters import jinius
from app.core import service
from app.core.store import state_lock, serialized, store
from app.shared.errors import AppError, invalid


def _settling(inv: dict) -> bool:
    """Paid in Jinius already, or a bank settlement has started: not a debt to cancel here."""
    rcv = store.receivables.get(inv.get("receivable_id") or "") or {}
    return bool(inv.get("paid_externally") or rcv.get("settlement_attempt") or rcv.get("bank_payment"))


def _bills() -> list[dict]:
    bills = [i for i in store.invoices.values()
             if i["status"] == "APPROVED" and not i.get("demo_only") and not _settling(i) and service.owed_cents(i) > 0]
    return sorted(bills, key=lambda i: (i["due_date"], i["id"]))


def _find_circle(owed: dict[str, int], bills: list[dict]) -> list[dict] | None:
    """One circle of bills (debtor -> creditor -> ... -> first debtor), or None."""
    out: dict[str, list[dict]] = {}
    for b in bills:
        if owed[b["id"]] > 0:
            out.setdefault(b["buyer_id"], []).append(b)

    def walk(node: str, path: list[dict], on_path: dict[str, int], done: set) -> list[dict] | None:
        for bill in out.get(node, []):
            nxt = bill["seller_id"]
            if nxt in on_path:                      # back to a company already on the path: a circle
                return path[on_path[nxt]:] + [bill]
            if nxt in done:
                continue
            on_path[nxt] = len(path) + 1
            found = walk(nxt, path + [bill], on_path, done)
            if found:
                return found
            del on_path[nxt]
            done.add(nxt)
        return None

    done: set = set()
    for start in sorted(out):
        if start in done:
            continue
        found = walk(start, [], {start: 0}, done)
        if found:
            return found
        done.add(start)
    return None


def plan() -> list[dict]:
    """The circles that would be cleared, without changing anything."""
    bills = _bills()
    owed = {b["id"]: service.owed_cents(b) for b in bills}
    circles = []
    while (circle := _find_circle(owed, bills)) is not None:
        amount = min(owed[b["id"]] for b in circle)
        for b in circle:
            owed[b["id"]] -= amount
        circles.append({
            "amount_cents": amount,           # = netted_cents: what went round the loop
            "netted_cents": amount,
            "debt_removed_cents": amount * len(circle),   # the reduction summed over every bill in it
            "companies": [b["buyer_id"] for b in circle] + [circle[0]["buyer_id"]],
            "names": [store.orgs[b["buyer_id"]]["name"] for b in circle] + [store.orgs[circle[0]["buyer_id"]]["name"]],
            "bills": [{"invoice_id": b["id"], "number": b["number"], "debtor_id": b["buyer_id"],
                       "creditor_id": b["seller_id"], "owed_before_cents": owed[b["id"]] + amount,
                       "owed_after_cents": owed[b["id"]], "cleared_cents": amount} for b in circle],
        })
    return circles


def totals(circles: list[dict]) -> dict:
    """THE cleared totals, used by the preview, the run result and the clearing.done events.
    debt_removed_cents: reductions summed over every bill in the circles (what the debt falls by).
    netted_cents: the amount that went round each loop, summed over loops.
    total_cleared_cents: the old key, same value as debt_removed_cents."""
    removed = sum(c["debt_removed_cents"] for c in circles)
    return {"debt_removed_cents": removed, "netted_cents": sum(c["netted_cents"] for c in circles),
            "total_cleared_cents": removed}


def preview() -> dict:
    circles = plan()
    return {"circles": circles, "auto": auto_enabled(), **totals(circles)}


@serialized
def run(actor: str, trigger: dict | None = None) -> dict:
    circles = plan()
    if not circles:
        raise invalid("NO_CIRCLE", "There is no circle of debts to clear")
    for c in circles:
        c["reference"] = "PAYOTO-CLR-" + store.new_id("clr").split("_")[-1]
        for line in c["bills"]:
            bill = store.invoices[line["invoice_id"]]
            if bill.get("receivable_id"):
                service.reduce_claim(bill, line["cleared_cents"])   # shrinks the bill's e-cheque
            bill["cleared_cents"] = bill.get("cleared_cents", 0) + line["cleared_cents"]
            bill.setdefault("clearing_refs", []).append(c["reference"])
            if not bill.get("receivable_id") and service.owed_cents(bill) <= 0:
                bill["status"] = "PAID"
            line["owed_after_cents"] = max(0, service.owed_cents(bill))
            # Mirror into Jinius: the debtor records the cancelled amount, the creditor accepts it.
            # The ledger change already happened, so a Jinius failure is reported, never undone.
            try:
                payment_id = jinius.mark_paid(bill["external_ref"], bill["buyer_id"], line["cleared_cents"],
                                              reference=c["reference"],
                                              comments="Cleared in a debt circle, no cash moved (PAYOTO)")
                if payment_id:
                    jinius.accept_payment(bill["external_ref"], bill["seller_id"], payment_id)
            except AppError as e:
                store.emit("jinius.mirror_failed", invoice_id=bill["id"], message=e.message[:200])
        store.emit("clearing.done", reference=c["reference"], amount_cents=c["amount_cents"],
                   netted_cents=c["netted_cents"], debt_removed_cents=c["debt_removed_cents"],
                   names=c["names"], bills=c["bills"], by=actor, auto=actor == AUTO,
                   trigger_invoice=(trigger or {}).get("number"))
    return {"circles": circles, **totals(circles)}


AUTO = "payoto-auto"  # the actor recorded when PAYOTO clears a circle by itself


def auto_enabled() -> bool:
    """The bank's switch (store.auto_clear) wins; until it is used, PAYOTO_AUTO_CLEARING decides (default on)."""
    import os
    if store.auto_clear is not None:
        return store.auto_clear
    return os.environ.get("PAYOTO_AUTO_CLEARING", "on").lower() not in ("off", "0", "false", "no")


def auto(trigger: dict | None = None) -> dict | None:
    """Clear every debt circle as soon as one exists (called after each approval). No circle: nothing.
    `trigger` is the bill whose approval closed it, so screens can say which one."""
    if not auto_enabled() or store.auto_clear_paused:
        return None
    with state_lock:
        if not plan():
            return None
        return run(AUTO, trigger)


def set_auto(actor: str, enabled: bool) -> dict:
    """The bank turns automatic clearing on or off. Turning it on clears any circle already waiting."""
    with state_lock:
        store.auto_clear = bool(enabled)
        store.emit("clearing.auto_set", enabled=store.auto_clear, by=actor)
        cleared = auto() if store.auto_clear else None
        return {"auto": store.auto_clear, "cleared": cleared, **preview()}
