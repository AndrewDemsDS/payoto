import React, { useState } from "react";
import { apiBlob, eur, scaledDecimal } from "./api.js";

// Invoice lines, the way Jinius takes them: quantity, unit, unit price and a VAT code per line.
export const UNITS = ["Boxes", "Kilos", "Pieces", "Litres", "Activity", "Months", "Days", "Hours"];
export const VATS = [["None", "No VAT"], ["Exempted", "Exempt"], ["3", "3%"], ["5", "5%"], ["9", "9%"], ["19", "19%"]];
const vatRate = (v) => (/^\d+$/.test(String(v)) ? Number(v) : 0);
const vatLabel = (v) => VATS.find(([k]) => k === String(v))?.[1] || String(v ?? "");

// The server uses these same limits. Parse decimal fields into integers before doing money math.
const MAX_QTY = 1_000_000;
const MAX_PRICE_CENTS = 100_000_000;
export const MAX_TOTAL_CENTS = 100_000_000;
const MAX_LINES = 50;
const TOTAL_PROBLEM = "The invoice total can be at most €1,000,000 including VAT.";

const qtyText = (q) => Number(q || 0).toLocaleString("en-IE", { maximumFractionDigits: 3 });
// The unit as people say it: "1 Piece", "2 Pieces". The API keeps the plural values.
const ONE = { Boxes: "Box", Kilos: "Kilo", Pieces: "Piece", Litres: "Litre", Hours: "Hour", Days: "Day", Months: "Month" };
export const unitText = (qty, unit) => (Number(qty) === 1 && ONE[unit] ? ONE[unit] : unit || "");
export const qtyUnit = (qty, unit) => `${qtyText(qty)} ${unitText(qty, unit)}`.trim();
// "ITEM" is the code Jinius fills in when there is none: not worth showing.
const showCode = (c) => c && String(c).trim().toUpperCase() !== "ITEM";

function readLine(row) {
  const description = row.description.trim();
  const priceText = row.price.trim();
  if (!description && !priceText && row.qty === "1") return null;

  const qtyMillis = scaledDecimal(row.qty, 3);
  const price = priceText ? scaledDecimal(priceText, 2) : 0;
  const errors = {};
  if (!description) errors.description = "Enter a product or service.";
  if (Number.isNaN(qtyMillis)) errors.qty = "Enter a quantity with up to 3 decimal places.";
  else if (qtyMillis <= 0) errors.qty = "Quantity must be above zero.";
  else if (qtyMillis > MAX_QTY * 1000) errors.qty = "Quantity can be at most 1,000,000.";

  if (Number.isNaN(price)) errors.price = "Enter a unit price with up to 2 decimal places.";
  else if (price < 0) errors.price = "Unit price cannot be negative.";
  else if (price > MAX_PRICE_CENTS) errors.price = "Unit price can be at most €1,000,000.";
  if (Object.keys(errors).length) return { errors };

  const net = Math.round((qtyMillis * price) / 1000);
  const vat = Math.round((net * vatRate(row.vat)) / 100);
  if (net + vat > MAX_TOTAL_CENTS) return { errors: { total: "Line total exceeds €1,000,000 including VAT." } };
  return { net, vat, line: { description, ...(row.code && { code: row.code }), quantity: qtyMillis / 1000,
    unit: row.unit, unit_price_cents: price, vat: row.vat } };
}

let seq = 0;
export const blankLine = (over = {}) => ({ k: `l${++seq}`, description: "", code: "", qty: "1", unit: "Pieces", price: "", vat: "None", ...over });

// A saved or returned line (cents) into an editable row (text in euro).
export const fromLine = (l) => blankLine({
  description: l.description || "", code: l.code || "", qty: String(l.quantity ?? 1),
  unit: UNITS.includes(l.unit) ? l.unit : "Pieces", price: ((l.unit_price_cents || 0) / 100).toFixed(2), vat: String(l.vat ?? "None"),
});

export function readInvoiceLines(rows) {
  const entries = rows.map(readLine);
  const used = entries.filter(Boolean);
  if (used.some((entry) => entry.errors)) return { entries };
  if (used.length > MAX_LINES) return { entries, problem: `Use at most ${MAX_LINES} invoice lines.` };
  const net = used.reduce((sum, entry) => sum + entry.net, 0);
  const vat = used.reduce((sum, entry) => sum + entry.vat, 0);
  const total = net + vat;
  if (total > MAX_TOTAL_CENTS) return { entries, problem: TOTAL_PROBLEM };
  return { entries, lines: used.map((entry) => entry.line), net, vat, total,
    problem: used.length && !total ? "Enter a price above zero on at least one line." : null };
}

export function LinesEditor({ rows, setRows, amounts }) {
  const set = (k, field, value) => setRows(rows.map((l) => (l.k === k ? { ...l, [field]: value } : l)));
  const money = (cents) => cents === undefined ? "—" : eur(cents);
  return (
    <div className="lines">
      <div className="lines-head" aria-hidden="true">
        <span>Product or service</span><span>Qty</span><span>Unit</span><span>Unit price (€)</span><span>VAT</span><span className="r">Total</span><span />
      </div>
      {rows.map((l, idx) => {
        const entry = amounts.entries[idx];
        const errors = entry?.errors || {};
        const invalid = (field) => errors[field] ? { "aria-invalid": true, "aria-describedby": `${l.k}-${field}-error` } : {};
        const rowTotal = entry?.line ? entry.net + entry.vat : undefined;
        const n = idx + 1;
        return (
          <div className="line" key={l.k}>
            <label className="ln-desc"><span>Product or service</span>
              <input value={l.description} maxLength={200} placeholder="e.g. Bread crates" onChange={(e) => set(l.k, "description", e.target.value)} aria-label={`Line ${n} description`} {...invalid("description")} />
            </label>
            <label className="ln-qty"><span>Quantity</span>
              <input value={l.qty} inputMode="decimal" onChange={(e) => set(l.k, "qty", e.target.value)} aria-label={`Line ${n} quantity`} {...invalid("qty")} />
            </label>
            <label className="ln-unit"><span>Unit</span>
              <select value={l.unit} onChange={(e) => set(l.k, "unit", e.target.value)} aria-label={`Line ${n} unit`}>
                {UNITS.map((u) => <option key={u} value={u}>{unitText(scaledDecimal(l.qty, 3) / 1000, u)}</option>)}
              </select>
            </label>
            <label className="ln-price"><span>Unit price (€)</span>
              <input value={l.price} placeholder="0.00" inputMode="decimal" onChange={(e) => set(l.k, "price", e.target.value)} aria-label={`Line ${n} unit price in euro`} {...invalid("price")} />
            </label>
            <label className="ln-vat"><span>VAT</span>
              <select value={l.vat} onChange={(e) => set(l.k, "vat", e.target.value)} aria-label={`Line ${n} VAT`}>
                {VATS.map(([k, lab]) => <option key={k} value={k}>{lab}</option>)}
              </select>
            </label>
            <div className="ln-total"><span>Line total</span><b>{money(rowTotal)}</b></div>
            <button type="button" className="ln-x" disabled={rows.length === 1} onClick={() => setRows(rows.filter((x) => x.k !== l.k))} aria-label={`Remove line ${n}`}>✕</button>
            {entry?.errors && <div className="line-errors invoice-error" role="status">
              {Object.entries(errors).map(([field, message]) => <div key={field} id={`${l.k}-${field}-error`}>{message}</div>)}
            </div>}
          </div>
        );
      })}
      <button type="button" className="link lines-add" disabled={rows.length >= MAX_LINES} onClick={() => setRows([...rows, blankLine()])}>+ Add a line</button>
      <div className="invoice-summary">
        {amounts.problem && <div className="invoice-error" role="status">{amounts.problem}</div>}
        <dl className="kv lines-sum">
          <dt>Net</dt><dd>{money(amounts.net)}</dd>
          <dt>VAT</dt><dd>{money(amounts.vat)}</dd>
          <dt className="tot">Total</dt><dd className="tot">{money(amounts.total)}</dd>
        </dl>
      </div>
    </div>
  );
}

// Read-only lines of a saved invoice.
export function LinesTable({ lines }) {
  return (
    <div className="lines-table" role="table" aria-label="Invoice lines">
      <div className="lt-row lt-head" role="row">
        <span role="columnheader">Item</span><span role="columnheader" className="r">Qty</span><span role="columnheader" className="r">Price</span>
        <span role="columnheader" className="r">VAT</span><span role="columnheader" className="r lt-tot">Total</span>
      </div>
      {lines.map((l, i) => {
        const net = l.line_net_cents ?? Math.round((l.quantity || 0) * (l.unit_price_cents || 0));
        const vat = l.line_vat_cents ?? Math.round((net * vatRate(l.vat)) / 100);
        return (
          <div className="lt-row" role="row" key={i}>
            <span role="cell" className="lt-item">{l.description}{showCode(l.code) ? <small> · {l.code}</small> : null}</span>
            <span role="cell" className="r lt-c">{qtyUnit(l.quantity, l.unit)}</span>
            <span role="cell" className="r lt-c">{eur(l.unit_price_cents)}</span>
            <span role="cell" className="r lt-c">{vatLabel(l.vat)}</span>
            <span role="cell" className="r b lt-tot">{eur(net + vat)}</span>
            <span className="lt-meta" aria-hidden="true">{qtyUnit(l.quantity, l.unit)} ×{eur(l.unit_price_cents)} · {vatLabel(l.vat)}</span>
          </div>
        );
      })}
    </div>
  );
}

// One short line for a card: "50 Boxes Bread crates, +1 more".
export function lineSummary(lines) {
  if (!lines?.length) return "";
  const one = (l) => `${qtyUnit(l.quantity, l.unit)} ${l.description}`;
  return lines.length <= 2 ? lines.map(one).join(", ") : `${one(lines[0])}, ${one(lines[1])} and ${lines.length - 2} more`;
}

// The PDF needs the Bearer token, so fetch it and open the blob. The window opens first, inside the
// tap, so phone browsers do not block it as a pop-up.
export function PdfButton({ user, url, number }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const open = async () => {
    setErr(""); setBusy(true);
    const w = window.open("", "_blank");
    try {
      const blob = await apiBlob(user, url);
      const href = URL.createObjectURL(blob);
      if (w) w.location.href = href;
      else {
        const a = document.createElement("a");
        a.href = href; a.download = `${number || "invoice"}.pdf`; a.click();
      }
      setTimeout(() => URL.revokeObjectURL(href), 60000);
    } catch (e) {
      if (w) w.close();
      setErr(e?.message || "Could not open the PDF.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="pdf-btn">
      <button type="button" className="brand sm" disabled={busy} onClick={open}>{busy ? "Opening…" : "View PDF"}</button>
      {err && <span className="small" style={{ color: "var(--bad)", fontWeight: 700 }}>{err}</span>}
    </div>
  );
}
