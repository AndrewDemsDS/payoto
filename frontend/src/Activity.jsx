import React, { createContext, useContext } from "react";
import { day, eur, short } from "./api.js";

// Who is looking: { org, isBank }. The app sets it once, so every Activity list knows the viewer
// even where a screen does not pass `me`.
export const Viewer = createContext({ org: null, isBank: true });

// The story as it happens, in plain words, with the real Jinius and Bank of Cyprus references.
// me: the company looking, so a debt circle says what changed on its own bills. A company sees only
// its own actions and deals: who else was paid early, for how much, and what the bank carries stay
// with the bank.
export default function Activity({ events, name, me: meProp }) {
  const viewer = useContext(Viewer);
  const me = meProp || (viewer.isBank ? undefined : viewer.org);
  const company = !!me && !viewer.isBank;
  const ctx = context(events);
  const shown = [...events].reverse()
    .filter((e) => !company || mine(e, me, ctx))
    .map((e) => { const d = describe(e, name, me, ctx, company); return d && d.text && { ...d, at: e.at, on: demoDay(e) }; }).filter(Boolean);
  return (
    <>
      {shown.length === 0 && <div className="empty">Nothing has happened yet.</div>}
      <ol className="feed">
        {shown.slice(0, 30).map((l) => (
          <li key={l.seq} className={l.tone ? `k-${l.tone}` : ""}>
            <span className="dot" />
            <div>
              <div>{l.text}</div>
              {l.at && <time className="feed-at" dateTime={l.at}>{stamp(l.at, l.on)}</time>}
              {l.ref && <div className="ref">{l.ref}</div>}
            </div>
          </li>
        ))}
      </ol>
    </>
  );
}

const clock = (iso) => { try { return new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }); } catch { return ""; } };
// The demo clock's date when the event carries it (the story can jump 60 days ahead), else the real date.
const demoDay = (e) => e.on || e.demo_date || e.today || e.payload?.demo_date || null;
// "27 Jan 2027, 23:38".
const stamp = (iso, on) => {
  const t = clock(iso);
  let d = "";
  try { d = on ? day(on) : new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }); } catch { d = ""; }
  return [d, t].filter(Boolean).join(", ");
};
// A reference line from its parts, leaving out the missing ones (never an empty "Jinius" reference or "(undefined)").
const refOf = (...parts) => parts.filter(Boolean).join(" · ") || undefined;
const jref = (r) => (r ? `Jinius ${short(r)}` : null);
const bocRef = (pay) => (pay?.ref ? `BoC ref ${short(pay.ref)}` : null);
const payStatus = (pay) => (pay?.status === "CPLT" ? "Completed" : pay?.status || null);
const money = (c) => (typeof c === "number" ? eur(c) : null);

// Who did what: events name ids, so look up the company from the earlier events in the same feed.
function context(events) {
  const inv = {}, dlv = {}, quote = {}, rcv = {}, offer = {}, piece = {};
  const offers = [];
  for (const e of events) {
    const p = e.payload || {};
    if (e.type === "invoice.issued") inv[p.invoice_id] = p;
    // An offer of a piece names its e-cheque's buyer and due date: all a holder that is not the seller knows.
    if (e.type === "assignment.proposed" && p.receivable_id && p.buyer_id) { piece[p.receivable_id] = p; offers.push({ seq: e.seq, ...p }); }
    if (e.type === "delivery.created") dlv[p.delivery_id] = p;
    if (e.type === "invoice.approved" && inv[p.invoice_id]) rcv[p.receivable_id] = inv[p.invoice_id].buyer_id;
    if (["funding.confirmed", "funding.declined", "quote.reserved", "quote.created"].includes(e.type) && p.quote_id && p.holder_id) quote[p.quote_id] = p.holder_id;
    if (e.type === "assignment.proposed") offer[p.assignment_id] = p;
  }
  return { inv, dlv, quote, rcv, offer, piece, offers };
}

// A company's own part of the feed: its own requests and payouts, offers to or from it, its own
// buyer status. Other holders' payouts, limits and rates stay with the bank.
function mine(e, me, ctx) {
  const p = e.payload || {};
  switch (e.type) {
    case "funding.confirmed": case "funding.declined":
      return (p.holder_id || ctx.quote[p.quote_id]) === me;
    case "quote.reserved": case "quote.created": // the server sends a company only its own quotes
      return !ctx.quote[p.quote_id] || ctx.quote[p.quote_id] === me;
    case "assignment.proposed": case "claim.assigned":
      return p.from_id === me || p.to_id === me;
    case "assignment.expired":
    case "assignment.declined": {
      const o = ctx.offer[p.assignment_id] || p;
      return o.from_id === me || o.to_id === me;
    }
    case "programme.applied": case "programme.offered": case "programme.declined": case "programme.joined":
      return p.buyer_id === me;
    case "settlement.done":
      return ctx.rcv[p.receivable_id] === me || (p.allocations || []).some((a) => a.holder_id === me);
    case "clearing.done":
      return (p.bills || []).some((b) => b.debtor_id === me || b.creditor_id === me);
    default:
      return true; // the server already sent only events about this company's own deals
  }
}

function describe(e, name, me, ctx = { inv: {}, dlv: {}, quote: {}, rcv: {}, offer: {}, piece: {}, offers: [] }, company = false) {
  const p = e.payload || {};
  const base = { seq: e.seq };
  if (p.demo_only) {
    if (e.type === "invoice.issued") return { ...base, text: `${name(p.seller_id)} sent ${name(p.buyer_id)} a demo invoice for ${eur(p.amount_cents)}` };
    if (e.type === "invoice.approved_outside_programme") return { ...base, tone: "ok", text: `${name(p.buyer_id)} approved a demo invoice for ${eur(p.amount_cents)}` };
    if (e.type === "settlement.done") return { ...base, tone: "ok", text: `Simulated payment of ${eur(p.amount_cents)} recorded in PAYOTO` };
  }
  // The server may word a redacted event itself: use its words as they are.
  if (typeof p.label === "string" && p.label.trim()) return { ...base, text: p.label, ref: p.label_ref || undefined };
  const late = p.days_late > 0 ? ` (${p.days_late} days late)` : "";
  const buyerOf = (rid) => ctx.piece[rid]?.buyer_id; // the buyer of the e-cheque a piece came from
  if (company) {
    // A company's own wording: no other holders, no bank exposure.
    if (e.type === "receivable.defaulted") {
      const what = money(p.face_cents) || (p.invoice_number ? `invoice ${p.invoice_number}` : "on the due date");
      return { ...base, tone: "bad", text: `${p.buyer_name || "The buyer"} did not pay ${what}${late}.` };
    }
    if (e.type === "invoice.approved" && !ctx.inv[p.invoice_id] && typeof p.face_cents !== "number") {
      // A holder that is not the seller sees only its own piece: the server names it (piece_label,
      // piece_cents, buyer_name); older servers send only the due date, so the offer to me fills in.
      const buyer = p.buyer_name || (buyerOf(p.receivable_id) ? name(buyerOf(p.receivable_id)) : null);
      const mine = money(p.piece_cents);
      return { ...base, tone: "ok", text: `${buyer || "The buyer"} approved the e-cheque${p.due_date ? `, due ${day(p.due_date)}` : ""}.${mine ? ` Your piece of it: ${mine}.` : buyer ? " Your piece is part of it." : ""}` };
    }
    if (e.type === "jinius.notice_attached" && !p.invoice_number) {
      // The notice on someone else's invoice: who pays the bank for my piece, and when.
      const of = [...ctx.offers].reverse().find((o) => o.to_id === me && o.seq < e.seq) || ctx.offers.find((o) => o.to_id === me);
      const buyer = p.buyer_name || (of?.buyer_id ? name(of.buyer_id) : "the buyer");
      const mine = money(p.piece_cents);
      return { ...base, text: `Jinius now tells ${buyer} to pay the bank${!p.piece_label && of?.due_date ? ` on ${day(of.due_date)}` : ""} for your ${mine ? `${mine} ` : ""}piece`,
        ref: refOf(p.piece_label && p.piece_label.charAt(0).toUpperCase() + p.piece_label.slice(1), p.file_name && `Notice ${p.file_name} on the invoice`) };
    }
    if (e.type === "funding.confirmed")
      return { ...base, tone: "money", text: `Bank of Cyprus paid you ${eur(p.proceeds_cents)}${money(p.face_cents) ? ` for a ${eur(p.face_cents)} piece` : ""}`,
        ref: refOf(payStatus(p.payout), bocRef(p.payout)) };
    if (e.type === "funding.declined") return { ...base, tone: "bad", text: "The bank declined your request to be paid early" };
    // Offers to or from me, said to me.
    const who = (id) => (id === me ? "you" : name(id));
    if (e.type === "assignment.proposed" && p.to_id === me)
      return { ...base, text: `${name(p.from_id)} offered you ${eur(p.amount_cents)}${p.buyer_id ? ` of a ${name(p.buyer_id)} e-cheque` : ""} to pay their bill` };
    if (e.type === "assignment.proposed" && p.from_id === me)
      return { ...base, text: `You offered ${name(p.to_id)} ${eur(p.amount_cents)} of your e-cheque to pay your bill` };
    if (e.type === "claim.assigned")
      return { ...base, tone: "ok", text: `${p.from_id === me ? "You" : name(p.from_id)} passed ${eur(p.amount_cents)} to ${who(p.to_id)} (pays the ${p.payable_ref || "bill"})` };
    if (e.type === "quote.reserved") return { ...base, text: "You asked the bank to be paid early" };
    if (e.type === "settlement.done") {
      const buyer = ctx.rcv[p.receivable_id] || buyerOf(p.receivable_id);
      const own = (p.allocations || []).filter((a) => a.holder_id === me).reduce((s, a) => s + (a.amount_cents || 0), 0);
      const who = buyer ? name(buyer) : "The buyer";
      return { ...base, tone: "money",
        text: buyer === me ? `You paid ${money(p.amount_cents) ? `${eur(p.amount_cents)} ` : ""}once, on the due date`
          : own > 0 ? `${who} paid you ${eur(own)}` : `${who} paid the e-cheque in full on the due date`,
        ref: "Recorded in Jinius as Paid" };
    }
    if (e.type === "clearing.done")
      return { ...base, tone: "ok", text: clearedMine(p, name, me), ref: refOf("Recorded in Jinius as paid", p.reference && `ref ${p.reference}`) };
  }
  switch (e.type) {
    case "receivable.defaulted": {
      const who = p.buyer_name || "The buyer";
      return { ...base, tone: "bad", text: `${who} did not pay ${money(p.face_cents) || "on the due date"}${late}.${money(p.bank_owed_cents) ? ` The bank carries ${eur(p.bank_owed_cents)}.` : ""} ${who} is suspended.` };
    }
    case "credit.requested":
      return { ...base, tone: "wait", text: `${name(p.buyer_id)} asked Bank of Cyprus for ${p.kind === "loan" ? `a ${p.months}-month loan` : `${p.days} more days`} to pay invoice ${p.invoice_number} (${eur(p.face_cents)}).` };
    case "credit.approved": {
      if (!p.invoice_number) { // a holder's view: only its own payment (the terms stay with the bank and the buyer)
        const mine = (p.paid_now || []).reduce((s2, x) => s2 + (x.amount_cents || 0), 0);
        return { ...base, tone: "ok", text: `Bank of Cyprus paid you ${eur(mine)} in full for your piece of the ${p.piece_label || "e-cheque"}, because ${name(p.buyer_id)} was given ${p.kind === "loan" ? "a loan" : "more time"}.` };
      }
      const paid = (p.paid_now || []).map((x) => x.holder_id === me ? `you were paid ${eur(x.amount_cents)} in full` : `${x.name} was paid ${eur(x.amount_cents)}`);
      return { ...base, tone: "ok", text: `Bank of Cyprus approved ${p.kind === "loan" ? `a ${p.months}-month loan for ${name(p.buyer_id)}` : `more time for ${name(p.buyer_id)}, until ${day(p.new_due_date)}`} on invoice ${p.invoice_number}.${paid.length ? ` ${paid.join("; ")}, so nobody waits.` : ""}`, ref: p.reference ? `Jinius: paid · ref ${p.reference}` : undefined };
    }
    case "credit.declined":
      return { ...base, tone: "bad", text: `Bank of Cyprus declined ${name(p.buyer_id)}'s request for ${p.kind === "loan" ? "a loan" : "more time"} on invoice ${p.invoice_number}.` };
    case "clearing.done":
      return { ...base, tone: "ok", text: clearedText(p, name, me), ref: refOf("Recorded in Jinius as paid", p.reference && `ref ${p.reference}`) };
    case "invoice.issued":
      return { ...base, text: p.seller_id ? `${name(p.seller_id)} sent ${name(p.buyer_id)} an invoice${money(p.amount_cents) ? ` for ${eur(p.amount_cents)}` : ""} through Jinius` : "Invoice issued in Jinius", ref: jref(p.external_ref) || undefined };
    case "invoice.approved": {
      const b = ctx.inv[p.invoice_id]?.buyer_id || buyerOf(p.receivable_id);
      return { ...base, text: `${b ? name(b) : "The buyer"} approved ${money(p.face_cents) || "the invoice"}${p.due_date ? `, due ${day(p.due_date)}` : ""}. It is now an e-cheque.`, tone: "ok" };
    }
    case "quote.reserved":
      return { ...base, text: ctx.quote[p.quote_id] ? `${name(ctx.quote[p.quote_id])} asked the bank to be paid early` : "Sent to the bank for approval" };
    case "funding.confirmed":
      return {
        ...base, who: [p.holder_id], tone: "money",
        text: `Bank of Cyprus paid ${name(p.holder_id)} ${eur(p.proceeds_cents)}${money(p.face_cents) ? ` for a ${eur(p.face_cents)} piece` : ""}`,
        ref: refOf(payStatus(p.payout), bocRef(p.payout)),
      };
    case "funding.declined":
      return { ...base, who: [p.holder_id], text: `The bank declined ${name(p.holder_id)}'s request`, tone: "bad" };
    case "assignment.proposed":
      return { ...base, who: [p.to_id], text: `${eur(p.amount_cents)} offered to ${name(p.to_id)}` };
    case "claim.assigned":
      return { ...base, who: [p.from_id, p.to_id], text: `${name(p.from_id)} passed ${eur(p.amount_cents)} to ${name(p.to_id)} (pays the ${p.payable_ref || "bill"})`, tone: "ok" };
    case "delivery.activated":
      return { ...base, text: ctx.dlv[p.delivery_id] ? `${name(ctx.dlv[p.delivery_id].seller_id)} loaded the truck, sticker on the crates` : "Truck loaded, sticker on the crates" };
    case "receipt.confirmed": {
      const got = money(p.accepted_total_cents ?? p.amount_cents);
      return { ...base, tone: "ok", text: `${ctx.dlv[p.delivery_id] ? name(ctx.dlv[p.delivery_id].buyer_id) : "The buyer"} tapped the sticker and accepted ${got || "the delivery"}. Invoice issued from what was accepted.`, ref: p.external_ref ? `Jinius ${short(p.external_ref)} · delivery record attached` : "Delivery record attached in Jinius" };
    }
    case "receipt.flagged":
      return { ...base, tone: "bad", text: `${ctx.dlv[p.delivery_id] ? `${name(ctx.dlv[p.delivery_id].buyer_id)} tapped the sticker too soon. ` : ""}Delivery held for the bank to check${(p.flags || []).includes("IMPLAUSIBLE_TRANSIT") ? " (the truck could not have arrived yet)" : ""}` };
    case "programme.applied":
      return { ...base, text: `${name(p.buyer_id)} asked to become a bank-approved buyer` };
    case "programme.offered":
      return { ...base, text: `The bank approved ${name(p.buyer_id)}${money(p.limit_cents) ? `: limit ${eur(p.limit_cents)}${typeof p.rate_bps === "number" ? ` at ${(p.rate_bps / 100).toFixed(2)}%` : ""}` : ""}`, tone: "ok" };
    case "programme.declined":
      return { ...base, text: `The bank declined ${name(p.buyer_id)}`, tone: "bad" };
    case "programme.joined":
      return { ...base, text: `${name(p.buyer_id)} accepted the agreement and is now a bank-approved buyer`, tone: "money" };
    case "invoice.approved_outside_programme":
      return { ...base, text: `${name(p.buyer_id)} approved ${money(p.amount_cents) || "the invoice"}: an e-cheque, but not from a bank-approved buyer, so no early payment` };
    case "debt.approved":
      return { ...base, text: `${name(p.debtor_id)} approved a ${money(p.amount_cents) ? `${eur(p.amount_cents)} ` : ""}bill from ${name(p.creditor_id)}. It is now an e-cheque between the two of them.` };
    case "debt.paid":
      return { ...base, tone: "ok", text: `${name(p.creditor_id)}'s invoice${p.invoice_number ? ` ${p.invoice_number}` : ""} ${p.fully_paid ? "is paid" : "is partly paid"} with a piece of an e-cheque`, ref: "Recorded in Jinius as paid (method: Other)" };
    case "assignment.declined":
      return { ...base, text: "Offer declined" };
    case "assignment.expired":
      return { ...base, text: "This offer expired" };
    case "settlement.done": {
      const split = (p.allocations || []).map((a) => `${a.holder_id === "bank" ? "Bank of Cyprus" : name(a.holder_id)} ${eur(a.amount_cents)}`).join(", ");
      const who = ctx.rcv[p.receivable_id] ? name(ctx.rcv[p.receivable_id]) : "The buyer";
      return {
        ...base, tone: "money",
        text: (p.direct ? `Paid ${eur(p.amount_cents)} directly to each holder` : `${who} paid ${eur(p.amount_cents)} once`) + (split ? `: ${split}` : ""),
        ref: p.direct || p.payment?.direct ? "Paid directly, recorded in Jinius as Paid"
          : refOf(bocRef(p.payment), "recorded in Jinius as Paid"),
      };
    }
    case "jinius.notice_attached":
      return { ...base, text: `Jinius now tells ${ctx.inv[p.invoice_id] ? name(ctx.inv[p.invoice_id].buyer_id) : "the buyer"} to pay the bank${p.invoice_number ? ` (invoice ${p.invoice_number})` : ""}`,
        ref: refOf(p.file_name && `Notice ${p.file_name} on the invoice`, jref(p.external_ref)) };
    case "settlement.late_allowed":
      return { ...base, text: `The bank allowed ${name(p.buyer_id)} to pay${p.days_late > 0 ? ` ${p.days_late} days` : ""} late` };
    case "receipt.released":
      return { ...base, tone: "ok", text: `The bank released a held delivery: invoice issued${money(p.accepted_total_cents) ? ` for ${eur(p.accepted_total_cents)}` : ""}` };
    case "receipt.rejected":
      return { ...base, tone: "bad", text: "The bank rejected a held delivery: no invoice" };
    default:
      return null;
  }
}

// A company's view of a debt circle: only its own bills, not who else was in the circle.
function clearedMine(p, name, me) {
  const mineBills = (p.bills || []).filter((b) => b.debtor_id === me || b.creditor_id === me);
  const said = mineBills.map((b) => b.debtor_id === me
    ? `you owe ${name(b.creditor_id)} ${eur(b.cleared_cents)} less`
    : `${name(b.debtor_id)} owes you ${eur(b.cleared_cents)} less`).join(" and ");
  return `${p.by === "payoto-auto" ? "Debt circle cleared automatically" : "Debt circle cleared by Bank of Cyprus"}, no cash moved: ${said}.`;
}

// "Bank of Cyprus cancelled a debt circle: ..." in plain words, plus what it means for the company looking.
function clearedText(p, name, me) {
  const bills = p.bills || [];
  const names = p.names || [];
  const round = names.length > 1 ? `${names.slice(0, -1).join(" → ")} → back to ${names[0]}` : names.join("");
  const text = p.by === "payoto-auto"
    ? `PAYOTO cleared a debt circle automatically${p.trigger_invoice ? ` when ${p.trigger_invoice} was approved` : ""}, no cash moved: ${eur(p.amount_cents)} off each of ${bills.length} bills (${round}).`
    : `Bank of Cyprus cancelled a debt circle with no cash: ${eur(p.amount_cents)} off each of ${bills.length} bills (${round}).`;
  const mine = bills.filter((b) => b.debtor_id === me || b.creditor_id === me).map((b) => b.debtor_id === me
    ? `you owe ${name(b.creditor_id)} ${eur(b.cleared_cents)} less`
    : `${name(b.debtor_id)} owes you ${eur(b.cleared_cents)} less`);
  if (!mine.length) return text;
  const said = mine.join(" and ");
  return `${text} For you: ${said}.`;
}
