import React, { useEffect } from "react";
import { createPortal } from "react-dom";
import { eur } from "./api.js";
import payotoLogo from "./assets/logo-dark.png";
import jiniusLogo from "./assets/jinius-logo.svg";

// Accounts you can sign in as. Like switching between your own business accounts.
export const ACCOUNTS = [
  { user: "u_bakery_owner", org: "biz_bakery", label: "Eleni's Bakery", role: "Small business", group: "Businesses", av: "bakery" },
  { user: "u_mill_owner", org: "biz_mill", label: "Stonegrind Flour", role: "Small business", group: "Businesses", av: "mill" },
  { user: "u_farmer", org: "biz_farmer", label: "Hillside Farm", role: "Small business", group: "Businesses", av: "farmer" },
  { user: "u_market_approver", org: "biz_market", label: "Magics Fresh Market", role: "Buyer", group: "Buyers", av: "market" },
  { user: "u_city_approver", org: "biz_city", label: "Magics City Services", role: "Buyer", group: "Buyers", av: "city" },
  { user: "u_hotel_approver", org: "biz_hotel", label: "Seaview Bay Hotel", role: "Buyer", group: "Buyers", av: "hotel" },
  { user: "u_bank_operator", org: "bank", label: "Bank of Cyprus", role: "Bank", group: "Bank", av: "bank" },
];

const AV_BY_ORG = { biz_bakery: "bakery", biz_mill: "mill", biz_market: "market", biz_city: "city", biz_hotel: "hotel", bank: "bank", biz_farmer: "farmer" };

export const initials = (name = "") =>
  name.replace(/['’]s\b/g, "").replace(/[^A-Za-z ]/g, " ").split(/\s+/).filter(Boolean).filter((w) => !["of", "the"].includes(w.toLowerCase())).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";

export function Avatar({ org, name, lg }) {
  return <span className={`avatar ${lg ? "lg" : ""} av-${AV_BY_ORG[org] || ""}`} aria-hidden="true">{initials(name)}</span>;
}

// Two card colours, alternating by position, never by status: the status lives in the pill.
const HUES = ["teal", "plum"];
export const hue = (i = 0) => HUES[Math.abs(Number(i) || 0) % HUES.length];

export function Chip({ tone = "", children }) {
  const icon = { ok: "✓", paid: "✓", wait: "◷", bad: "!" }[tone] || "•";
  return <span className={`chip ${tone}`}><i>{icon}</i>{children}</span>;
}

// "12 Dec" for list rows; full dates stay in api.day().
export const shortDay = (iso) => {
  if (!iso) return "";
  const [y, m, d] = String(iso).slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-GB", { day: "numeric", month: "short" }).toUpperCase();
};

export const daysBetween = (from, to) => (from && to ? Math.round((Date.parse(to) - Date.parse(from)) / 864e5) : null);

export function Sheet({ title, onClose, children, wide }) {
  useEffect(() => {
    const k = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  // Rendered at the page root, so no card's stacking context can put the tab bar over a sheet.
  return createPortal(
    <div className={`sheet-back ${wide ? "wide" : ""}`} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="sheet" role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : undefined}>
        <div className="sheet-head"><h2>{title}</h2><button className="x" aria-label="Close" onClick={onClose}>✕</button></div>
        {children}
      </div>
    </div>,
    document.body,
  );
}

// One label, one big number, one line. Nothing else on the teal.
export function Hero({ label, cents, sub }) {
  const titleOnly = cents === undefined || cents === null;
  return (
    <section className={`hero ${titleOnly ? "title-only" : ""}`}>
      <div className="hero-label">{label}</div>
      {!titleOnly && <div className="hero-amount">{eur(cents)}</div>}
      {sub && <div className="hero-sub">{sub}</div>}
    </section>
  );
}

// A section heading. With an icon it becomes a feature heading: tinted icon tile, title, one-line hint,
// and a summary pill on the right (e.g. how much is available or owed).
export function SectionTitle({ title, count, right, icon, tone = "teal", sub, pill }) {
  if (!icon) return (
    <div className="section-title">
      <h2>{title}{count ? <span className="count">{count}</span> : null}</h2>
      {right}
    </div>
  );
  return (
    <div className={`section-title feature ${tone}`}>
      <span className="st-icon" aria-hidden="true">{icon}</span>
      <span className="st-text"><h2>{title}</h2>{sub && <span className="st-sub">{sub}</span>}</span>
      {pill && <span className="st-pill">{pill}</span>}
      {right}
    </div>
  );
}

// The PAYOTO logo with "powered by Jinius" underneath, used wherever a header shows the logo.
export function Lockup({ size = "md" }) {
  return (
    <span className={`lockup ${size}`}>
      <img className="lockup-payoto" src={payotoLogo} alt="payoto" />
      <span className="lockup-by">powered by <img src={jiniusLogo} alt="Jinius" /></span>
    </span>
  );
}

// The pieces the bank bought on one e-cheque, from the funding.confirmed events: whose piece, its face
// value and what the bank paid for it. The ledger merges them into one bank position, so this is how the
// screens say "Eleni's piece €5,000 + Stonegrind's piece €3,000". Uses the server's list when it has one.
// The events carry no receivable id, so the pieces are only used when they add up to exactly what the
// bank holds on this e-cheque.
export function bankPieces(events = [], receivableId, bankCents, serverPieces) {
  if (Array.isArray(serverPieces) && serverPieces.length) return serverPieces;
  // receivableId may also be the invoice id (the map knows only that).
  const approved = events.find((e) => e.type === "invoice.approved" && (e.payload?.receivable_id === receivableId || e.payload?.invoice_id === receivableId));
  const after = approved ? approved.seq : 0;
  const settle = events.find((e) => e.type === "settlement.done" && e.payload?.receivable_id === receivableId);
  const funded = events.filter((e) => e.type === "funding.confirmed" && e.seq > after && (!settle || e.seq < settle.seq))
    .map((e) => ({ holder_id: e.payload.holder_id, face_cents: e.payload.face_cents, proceeds_cents: e.payload.proceeds_cents }));
  const sum = funded.reduce((s, p) => s + (p.face_cents || 0), 0);
  return bankCents && sum === bankCents ? funded : [];
}

// The bank holds one position per piece it bought (the ledger keeps them apart). Who sold each one to
// the bank: the funding.confirmed event with the same face value, taken in order. positions: the bank's
// positions on one e-cheque, oldest first ([{amount_cents, pieces?}]). Returns one list of pieces per
// position ([] when it cannot be told).
export function bankSources(events = [], receivableId, positions = []) {
  if (positions.length === 1) return [bankPieces(events, receivableId, positions[0].amount_cents, positions[0].pieces)];
  const approved = events.find((e) => e.type === "invoice.approved" && (e.payload?.receivable_id === receivableId || e.payload?.invoice_id === receivableId));
  const after = approved ? approved.seq : 0;
  const settle = events.find((e) => e.type === "settlement.done" && e.payload?.receivable_id === receivableId);
  const funded = events.filter((e) => e.type === "funding.confirmed" && e.seq > after && (!settle || e.seq < settle.seq))
    .map((e) => ({ holder_id: e.payload.holder_id, face_cents: e.payload.face_cents, proceeds_cents: e.payload.proceeds_cents }));
  const used = new Set();
  return positions.map((p) => {
    if (Array.isArray(p.pieces) && p.pieces.length) return p.pieces;
    const i = funded.findIndex((f, k) => !used.has(k) && f.face_cents === p.amount_cents);
    if (i < 0) return [];
    used.add(i);
    return [funded[i]];
  });
}

// Whole percentages that add up to exactly 100 (largest remainder), for shares of one total.
export function shares(amounts = []) {
  const total = amounts.reduce((s, a) => s + a, 0);
  if (!total) return amounts.map(() => 0);
  const raw = amounts.map((a) => (a * 100) / total);
  const out = raw.map(Math.floor);
  let left = 100 - out.reduce((s, a) => s + a, 0);
  raw.map((r, i) => [r - Math.floor(r), i]).sort((a, b) => b[0] - a[0]).forEach(([, i]) => { if (left > 0) { out[i] += 1; left -= 1; } });
  return out;
}

// The bank's own org is called "Bank" in the data: on screen it is always Bank of Cyprus.
export const fullName = (id, name) => (id === "bank" ? "Bank of Cyprus" : name(id));

// Screens with their own polling also reload at once when a presenter control changed the data.
export function useRefreshEvent(fn) {
  const ref = React.useRef(fn);
  ref.current = fn;
  useEffect(() => {
    const h = () => ref.current?.();
    window.addEventListener("payoto:refresh", h);
    return () => window.removeEventListener("payoto:refresh", h);
  }, []);
}

// "Eleni's Bakery" -> "Eleni" (so "Eleni's piece", "Eleni passed on"); other names as they are.
export const owner = (n = "") => (/['’]s\b/.test(n) ? n.split(/['’]s\b/)[0] : n);
