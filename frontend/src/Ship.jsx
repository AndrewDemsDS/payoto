import React, { useEffect, useRef, useState } from "react";
import { api, eur, newKey, scaledDecimal } from "./api.js";
import { MAX_TOTAL_CENTS } from "./InvoiceLines.jsx";
import { isReal } from "./mode.js";

// Shipping an order: the same fields on the laptop ("Ship an order") and on the phone that taps a
// free sticker ("Register sticker"). Demo mode prefills the pitch's demo order; the real app starts
// with an empty form and a fresh order number.
export const BUYERS = [["biz_market", "Magics Fresh Market"], ["biz_city", "Magics City Services"], ["biz_hotel", "Seaview Bay Hotel"]];
export const DEMO_REF = "PO-2026-118";
const DEFAULTS = { buyer_id: "biz_market", description: "Bread crates", quantity: "52", price: "160",
  from_city: "Limassol", to_city: "Nicosia", due_days: "60" };
const EMPTY = { buyer_id: "", description: "", quantity: "", price: "", from_city: "", to_city: "", due_days: "60" };
const START = isReal ? EMPTY : DEFAULTS;

// Same minimum drive times as the backend's transit rule (receipt/service.py).
export function minTransit(from, to) {
  const pair = [from, to].map((c) => (c || "").trim().toLowerCase()).sort().join("-");
  return pair === "limassol-nicosia" ? 45 : 10;
}

// Demo: the demo order number while it is unused, else the next free PO-2026-<n>.
// Real: the next free PO-<this year>-<n> after the highest one already used.
export function nextOrderRef(deliveries = []) {
  const used = new Set(deliveries.map((d) => d.order_ref));
  if (isReal) {
    const year = new Date().getFullYear();
    const re = new RegExp(`^PO-${year}-(\\d+)$`);
    const nums = [...used].map((r) => re.exec(r || "")).filter(Boolean).map((m) => Number(m[1]));
    let n = Math.max(0, ...nums) + 1;
    while (used.has(`PO-${year}-${n}`)) n += 1;
    return `PO-${year}-${n}`;
  }
  if (!used.has(DEMO_REF)) return DEMO_REF;
  const nums = [...used].map((r) => /^PO-2026-(\d+)$/.exec(r || "")).filter(Boolean).map((m) => Number(m[1]));
  let n = Math.max(118, ...nums) + 1;
  while (used.has(`PO-2026-${n}`)) n += 1;
  return `PO-2026-${n}`;
}

// The POST /deliveries body, or a message saying what to fix.
function toDelivery(f, orderRef) {
  const qty = Number(f.quantity);
  const cents = scaledDecimal(f.price, 2);
  const due = Number(f.due_days);
  if (!orderRef.trim()) return { problem: "Enter an order number." };
  if (!f.buyer_id) return { problem: "Choose a customer." };
  if (!f.description.trim()) return { problem: "Describe what is on the truck." };
  if (!Number.isInteger(qty) || qty <= 0 || qty > 100000) return { problem: "Quantity: a whole number from 1 to 100,000." };
  if (!Number.isFinite(cents) || cents <= 0 || cents > 100000000) return { problem: "Unit price: more than €0, at most €1,000,000, with up to 2 decimals." };
  if (qty * cents > MAX_TOTAL_CENTS) return { problem: "The order total can be at most €1,000,000." };
  if (!f.from_city.trim() || !f.to_city.trim()) return { problem: "Enter both cities." };
  if (!Number.isInteger(due) || due < 1 || due > 365) return { problem: "Due in: 1 to 365 days." };
  return { body: { order_ref: orderRef.trim(), buyer_id: f.buyer_id, due_days: due, from_city: f.from_city.trim(),
    to_city: f.to_city.trim(), lines: [{ description: f.description.trim(), quantity_ordered: qty, unit_price_cents: cents }] } };
}

// Bind a sticker to a delivery. One Idempotency-Key per delivery, so a double tap binds once.
export function bindSticker(user, deliveryId, sticker, key) {
  return api(user, "POST", `/deliveries/${deliveryId}/activate`, sticker ? { sticker_id: sticker } : undefined, key);
}

// The order form. onShip(body, keys) does the work; keys stay the same until the form changes or
// a ship succeeds, so a retry or double tap is one action and never a second delivery.
// extra: more controls (the laptop's sticker select) shown next to the button.
export function ShipForm({ orderRef, setOrderRef, busy, label, onShip, extra, footnote, phone }) {
  const [f, setF] = useState(START);
  const [problem, setProblem] = useState(null);
  const keys = useRef(null);
  const fresh = () => ({ create: newKey(), activate: newKey() });
  if (!keys.current) keys.current = fresh();
  useEffect(() => { keys.current = fresh(); }, [f, orderRef]);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const { body, problem: invalid } = toDelivery(f, orderRef ?? "");
  const total = body ? body.lines[0].quantity_ordered * body.lines[0].unit_price_cents : 0;

  const submit = async () => {
    if (!body) { setProblem(invalid); return; }
    setProblem(null);
    const ok = await onShip(body, keys.current);
    if (ok) { keys.current = fresh(); setF(START); }
  };

  const order = <>
    {/* The customer gets a whole row, so a long name ("Magics Fresh Market") is never cut. */}
    <label className="ship-full">Customer
      <select className="field" value={f.buyer_id} onChange={set("buyer_id")}>
        {!f.buyer_id && <option value="" disabled>Choose a customer</option>}
        {BUYERS.map(([id, n]) => <option key={id} value={id}>{n}</option>)}
      </select>
    </label>
    {setOrderRef && <label>Order number<input className="mono" value={orderRef} maxLength={40} onChange={(e) => setOrderRef(e.target.value)} /></label>}
    <label>What is on the truck<input value={f.description} maxLength={120} placeholder={isReal ? "e.g. Bread crates" : undefined} onChange={set("description")} /></label>
    <label>Quantity<input value={f.quantity} inputMode="numeric" placeholder={isReal ? "e.g. 40" : undefined} onChange={set("quantity")} /></label>
    <label>Unit price (€)<input value={f.price} inputMode="decimal" placeholder={isReal ? "e.g. 12.50" : undefined} onChange={set("price")} /></label>
  </>;
  const route = <>
    <label>From<input value={f.from_city} maxLength={60} placeholder={isReal ? "City" : undefined} onChange={set("from_city")} /></label>
    <label>To<input value={f.to_city} maxLength={60} placeholder={isReal ? "City" : undefined} onChange={set("to_city")} /></label>
    <label>Due in (days)<input value={f.due_days} inputMode="numeric" onChange={set("due_days")} /></label>
  </>;

  if (phone) return (
    <>
      <div className="ship-grid phone">{order}{route}</div>
      <div className="muted small" style={{ margin: "8px 0" }}>
        {body ? <>Total <b className="money">{eur(total)}</b> · {body.from_city} → {body.to_city} takes at least {minTransit(body.from_city, body.to_city)} min</> : invalid}
      </div>
      {problem && <div className="warn-box">{problem}</div>}
      <div className="row">
        {extra}
        <button disabled={busy} onClick={submit} style={{ width: "100%", justifyContent: "center" }}>{label}</button>
      </div>
      {footnote && <div className="ship-alt">{footnote}</div>}
    </>
  );

  // Laptop: the order, then the route, then the proof and the total next to the button.
  return (
    <>
      <div className="ship-groups">
        <fieldset className="ship-group"><legend>Order</legend><div className="ship-grid">{order}</div></fieldset>
        <fieldset className="ship-group route"><legend>Route</legend><div className="ship-grid">{route}</div></fieldset>
      </div>
      {problem && <div className="warn-box" style={{ marginTop: 10 }}>{problem}</div>}
      <div className="ship-foot">
        {extra}
        <div className="ship-total muted small">
          {body ? <>Total<b>{eur(total)}</b>{body.from_city} → {body.to_city}, at least {minTransit(body.from_city, body.to_city)} min</> : invalid}
        </div>
        <button disabled={busy} onClick={submit}>{label}</button>
      </div>
      {footnote && <div className="ship-alt">{footnote}</div>}
    </>
  );
}
