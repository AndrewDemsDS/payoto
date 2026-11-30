import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, day, eur, newKey, pct, scaledDecimal, short } from "./api.js";
import Activity from "./Activity.jsx";
import { JoinCard } from "./Buyers.jsx";
import Decision, { Details, VerdictBadge } from "./Decision.jsx";
import { OPERATOR } from "./Guide.jsx";
import { QR, canWriteTags, copyText, writeTag } from "./Phone.jsx";
import { BUYERS, ShipForm, bindSticker, minTransit, nextOrderRef } from "./Ship.jsx";
import { isReal } from "./mode.js";


// ---- offers, owed amounts and the Jinius mirror (shared with Home.jsx) ----

const DEAD = new Set(["SETTLED", "PAID", "DEFAULTED"]);
// An offer is closed once it was answered or expired, or its e-cheque is settled, paid or defaulted,
// or its due date has passed. The server's own "assignment.expired" event wins when present.
export function offerState(events, invoices = [], positions = [], today) {
  const closed = new Set(events.filter((e) => ["claim.assigned", "assignment.declined", "assignment.expired"].includes(e.type)).map((e) => e.payload.assignment_id));
  const gone = new Set(events.filter((e) => ["settlement.done", "receivable.defaulted"].includes(e.type)).map((e) => e.payload.receivable_id));
  const dead = (o) => {
    const rid = o.receivable_id;
    if (rid && gone.has(rid)) return true;
    const inv = rid && invoices.find((i) => i.receivable_id === rid);
    const pos = rid && positions.find((p) => p.receivable_id === rid);
    if ((inv && (DEAD.has(inv.receivable_status) || inv.status === "PAID")) || (pos && DEAD.has(pos.receivable_status))) return true;
    const due = o.due_date || inv?.due_date || pos?.due_date;
    return !!(due && today && due < today);
  };
  const live = (o) => !closed.has(o.assignment_id) && !dead(o);
  return { closed, live };
}

// What is still owed on a bill I pay: the server's figure. Older servers send only the e-cheque's open
// amount: take the offers still waiting away from it, as the backend does. Never recompute from the invoice amount.
export function owedOn(inv, events, live) {
  if (typeof inv.owed_cents === "number") return inv.owed_cents;
  const pending = events.filter((e) => e.type === "assignment.proposed" && e.payload.pays_invoice_id === inv.id && live(e.payload))
    .reduce((s, e) => s + e.payload.amount_cents, 0);
  return Math.max(0, (inv.open_cents || 0) - pending);
}

// Pay an e-cheque, then check whether the Jinius mirror worked. The reply carries jinius_state:
// "ok" (settlement and no mirror failure on record), "failed" (with the message) or "unknown".
export async function settleAndCheck(user, body, invoiceId) {
  const s = await api(user, "POST", "/settlements", body);
  if (s?.payment?.demo_only) return s;
  if (s?.jinius_mirrored === false || s?.jinius?.ok === false) return { ...s, jinius_state: "failed" };
  try {
    const ev = await api(user, "GET", "/events?after=0");
    const failed = ev.find((e) => e.type === "jinius.mirror_failed" && e.payload.invoice_id === invoiceId);
    const done = ev.some((e) => e.type === "settlement.done" && e.payload.receivable_id === body.receivable_id);
    return { ...s, jinius_state: failed ? "failed" : done || s?.jinius_mirrored === true ? "ok" : "unknown", jinius_message: failed?.payload.message };
  } catch { return { ...s, jinius_state: "unknown" }; }
}
export const jiniusLine = (s) => s?.jinius_state === "ok" ? "Jinius: Paid"
  : s?.jinius_state === "failed" ? `Jinius was not updated${s.jinius_message ? ` (${s.jinius_message})` : ""}. The payment itself went through`
  : "Paid. Jinius will be updated shortly";

const STATUS = { ISSUED: ["Submitted", "wait"], APPROVED: ["Approved", "ok"], PAID: ["Paid", "paid"], REJECTED: ["Rejected", "bad"] };

export default function Business({ user, page, me, orgs, data, run, busy, name, today, showDeliveries = false, setPage }) {
  const org = me.org_id;
  const buyer = me.kind === "buyer";
  const { invoices, positions, events, deliveries = [] } = data;

  const paidToMe = useMemo(() => events.reduce((sum, e) => {
    const p = e.payload || {};
    if (e.type === "funding.confirmed" && p.holder_id === org) return sum + p.proceeds_cents;
    if (e.type === "settlement.done") return sum + (p.allocations || []).filter((a) => a.holder_id === org).reduce((s, a) => s + a.amount_cents, 0);
    return sum;
  }, 0), [events, org]);

  const sum = (list) => list.reduce((s, i) => s + i.amount_cents, 0);
  // For a supplier, the tiles count its sales. Bills it has to pay are shown in the next-step card.
  const mine = buyer ? invoices : invoices.filter((i) => i.seller_id === org);
  const submitted = mine.filter((i) => i.status === "ISSUED");
  const approved = mine.filter((i) => i.status === "APPROVED");
  const paid = mine.filter((i) => i.status === "PAID");
  const held = positions.reduce((s, p) => s + p.amount_cents, 0);
  const [prog, setProg] = useState(null);
  useEffect(() => {
    if (!buyer) return;
    const load = () => api(user, "GET", "/programme/me").then(setProg).catch(() => {});
    load();
    const t = setInterval(load, 2500);
    return () => clearInterval(t);
  }, [user, buyer]);
  const member = !buyer || prog?.status === "ACTIVE";

  // The latest early payment from the bank to this company: the moment the product exists for.
  const lastPaid = [...events].reverse().find((e) => e.type === "funding.confirmed" && e.payload.holder_id === org)?.payload;

  if (page === "invoices") return <Invoices invoices={invoices} org={org} name={name} run={run} />;

  return (
    <>
      <div>
        <h1>Hello, {name(org)}</h1>
        <div className="muted">{buyer ? "Approve what was delivered. Pay once, on the due date." : "Approved invoices become e-cheques. Get one paid today, or pay a bill with it."}</div>
      </div>

      {!buyer && lastPaid && (
        <div className="card paid-banner">
          <span className="money big">{eur(lastPaid.proceeds_cents)}</span>
          <div>
            <b>Bank of Cyprus paid you today</b>
            <div className="muted small">For a {eur(lastPaid.face_cents)} piece of your e-cheque{lastPaid.payout?.ref ? ` · bank reference ${short(lastPaid.payout.ref)}` : ""}</div>
          </div>
        </div>
      )}
      {buyer && <JoinCard user={user} prog={prog} run={run} busy={busy} />}
      {member && <NextStep user={user} org={org} buyer={buyer} invoices={invoices} positions={positions} events={events}
        deliveries={deliveries} orgs={orgs} run={run} busy={busy} name={name} today={today} showDeliveries={showDeliveries} setPage={setPage} />}

      <div className="tiles">
        {buyer ? (
          <>
            <Tile tone="plum" label="Submitted" count={submitted.length} cents={sum(submitted)} />
            <Tile tone="teal" label="Approved" count={approved.length} cents={sum(approved)} />
            <Tile label="Paid" count={paid.length} cents={sum(paid)} />
          </>
        ) : (
          <>
            <Tile tone="plum" label="Waiting for approval" count={submitted.length} cents={sum(submitted)} />
            <Tile tone="teal" label="E-cheques you hold" count={positions.length} unit="piece" cents={held} />
            <Tile label="Paid to you by the bank" cents={paidToMe} />
          </>
        )}
      </div>

      <Activity events={events} name={name} />
    </>
  );
}

// A company sees only whether the bank approved the buyer. The letter grade is the bank's own rating
// and stays on the bank's screens (Trust.jsx).
export function BuyerBadge({ org }) {
  if (!org || org.kind !== "buyer") return null;
  // Only "approved" is ever said to a company, and only for its own customers: a missing key says nothing.
  if ((org.bank_approved ?? org.trusted) !== true) return null;
  return <span className="status ok" title={`The bank approved ${org.name}. Early payment is priced on its risk.`}>Bank-approved buyer</span>;
}

function Tile({ tone = "", label, count, unit = "invoice", cents }) {
  if (!count && !cents) return null; // nothing to show yet
  return (
    <div className={`tile ${tone}`}>
      <div className="t-label">{label}</div>
      <div className="t-row"><span className="t-count">{count ? `${count} ${unit}${count === 1 ? "" : "s"}` : ""}</span><span>{eur(cents)}</span></div>
    </div>
  );
}

// One card, one thing to do.
function NextStep({ user, org, buyer, invoices, positions, events, deliveries, orgs, run, busy, name, today, showDeliveries, setPage }) {
  const [quote, setQuote] = useState(null);

  const os = offerState(events, invoices, positions, today);
  const offer = events.find((e) => e.type === "assignment.proposed" && e.payload.to_id === org && os.live(e.payload))?.payload;
  const usable = positions.filter((p) => p.amount_cents - p.reserved_cents > 0 && p.receivable_status !== "DEFAULTED");
  const piece = usable.find((p) => p.bank_backed) || usable[0];
  const waiting = positions.find((p) => p.reserved_cents > 0);
  const billToApprove = invoices.find((i) => i.buyer_id === org && i.status === "ISSUED");
  // Open bills I owe, and how much is still owed on each after pieces offered or accepted.
  const debt = invoices.filter((i) => i.buyer_id === org && i.status === "APPROVED")
    .map((i) => ({ ...i, owed: owedOn(i, events, os.live) })).find((i) => i.owed > 0);

  const inTransitToMe = deliveries.find((d) => d.buyer_id === org && d.status === "IN_TRANSIT");

  if (buyer) {
    // The action card (approve or pay) and a delivery on its way are stacked: neither hides the other.
    const toApprove = invoices.find((i) => i.status === "ISSUED");
    const toPay = invoices.find((i) => i.status === "APPROVED" && i.buyer_id === org && i.open_cents > 0);
    let action = null;
    if (toApprove)
      action = <Next title={`${name(toApprove.seller_id)} sent ${eur(toApprove.amount_cents)}`} note="Approving makes it an e-cheque: a promise to pay on the due date.">
        <button disabled={busy} onClick={() => run(() => api(user, "POST", `/invoices/${toApprove.id}/approve`), "Approved in Jinius")}>Approve</button>
      </Next>;
    else if (toPay && today && today < toPay.due_date)
      action = <Next title="Nothing to do now" note={`You pay ${eur(toPay.open_cents)} once, on ${day(toPay.due_date)}.`} />;
    else if (toPay)
      action = <Next title={<>Pay <span className="money">{eur(toPay.open_cents)}</span> once</>}
        note={toPay.bank_backed === false ? "No bank: you pay each holder directly." : `Pay Bank of Cyprus ${eur(toPay.open_cents)} once.`}>
        <button disabled={busy} onClick={() => run(() => settleAndCheck(user, { receivable_id: toPay.receivable_id, amount_cents: toPay.open_cents }, toPay.id),
          (s) => s?.payment?.direct ? `Paid ${eur(toPay.open_cents)} directly to each holder · ${jiniusLine(s)}`
            : `Paid ${eur(toPay.open_cents)} · Bank of Cyprus ref ${short(s?.payment?.ref)} · ${jiniusLine(s)}`)}>Pay now</button>
      </Next>;
    const onTheWay = inTransitToMe && <Next title={`A delivery from ${name(inTransitToMe.seller_id)} is on its way`}
      note="Tap the tag on the crates when it arrives." />;
    if (!action && !onTheWay) return <Idle buyer setPage={setPage} />;
    return <>{action}{onTheWay}</>;
  }

  // A supplier sees its next money step plus its deliveries, stacked. A truck on the road stays
  // visible whatever else is on screen, and a held delivery never blocks loading the next one.
  const sent = deliveries.filter((d) => d.seller_id === org);
  const moving = sent.filter((d) => d.status === "IN_TRANSIT");
  const latest = sent[sent.length - 1];
  const held = latest?.status === "REVIEW_REQUIRED" ? latest : null;

  const step = supplierStep({ user, org, invoices, positions, orgs, events, billToApprove, offer, waiting, piece, debt, run, busy, name, today });
  const cards = [
    step && <React.Fragment key="step">{step}</React.Fragment>,
    ...moving.map((d) => <DeliveryCard key={d.id} d={d} user={user} run={run} busy={busy} name={name} />),
    held && <DeliveryCard key={held.id} d={held} user={user} run={run} busy={busy} name={name} />,
    // The guided demo ships one order (the bakery's), then the form goes so the story stays on screen.
    showDeliveries && (isReal || (org === "biz_bakery" && !sent.length && !invoices.some((i) => i.seller_id === org))) && <ShipOrder key="ship" user={user} sent={sent} canInvoice={org === "biz_bakery" && !invoices.some((i) => i.seller_id === org)} run={run} busy={busy} name={name} />,
  ].filter(Boolean);
  return cards.length ? <>{cards}</> : <Idle setPage={setPage} />;
}

// Nothing waiting: say so, and point to where the money is.
function Idle({ buyer, setPage }) {
  return (
    <Next title="Nothing waiting for you"
      note={buyer ? "New invoices from your suppliers show up here." : "Approved invoices show up here, ready to get paid early."}>
      {setPage && <div className="next-links">
        <button className="out" onClick={() => setPage("invoices")}>See invoices</button>
        <button className="out" onClick={() => setPage("network")}>Where the money went</button>
      </div>}
    </Next>
  );
}

// The supplier's money step: one card, or null when there is none (delivery cards may still show).
function supplierStep({ user, org, invoices, positions, orgs, events, billToApprove, offer, waiting, piece, debt, run, busy, name, today }) {
  if (billToApprove)
    return <Next title={<>{name(billToApprove.seller_id)} sent you a bill: {eur(billToApprove.amount_cents)}</>} note="Approve it if the goods arrived.">
      <button disabled={busy} onClick={() => run(() => api(user, "POST", `/invoices/${billToApprove.id}/approve`), "Bill approved in Jinius")}>Approve bill</button>
    </Next>;

  const dueEcheque = invoices.find((i) => i.buyer_id === org && i.status === "APPROVED" && i.open_cents > 0
    && !i.bank_backed && today && today >= i.due_date);
  if (dueEcheque)
    return <Next title={<>Pay <span className="money">{eur(dueEcheque.open_cents)}</span> on your e-cheque to {name(dueEcheque.seller_id)}</>}
      note="It is due. No bank: you pay each holder directly.">
      <button disabled={busy} onClick={() => run(() => settleAndCheck(user, { receivable_id: dueEcheque.receivable_id, amount_cents: dueEcheque.open_cents }, dueEcheque.id),
        (s) => `Paid ${eur(dueEcheque.open_cents)} directly: ` + (s?.allocations || []).map((a) => `${name(a.holder_id)} ${eur(a.amount_cents)}`).join(", ") + `. ${jiniusLine(s)}`)}>Pay the holders</button>
    </Next>;

  if (offer)
    return <Next title={<>{eur(offer.amount_cents)} offered to you</>} note="Part of an approved e-cheque, instead of cash. Keep it until it is due, or get it paid today.">
      <button disabled={busy} onClick={() => run(() => api(user, "POST", `/assignments/${offer.assignment_id}/accept`), "Accepted")}>Accept</button>
      <button className="out" disabled={busy} onClick={() => run(() => api(user, "POST", `/assignments/${offer.assignment_id}/decline`), "Declined")}>Decline</button>
    </Next>;

  const unpaid = positions.find((p) => p.receivable_status === "DEFAULTED");
  if (unpaid) {
    const by = events.find((e) => e.type === "receivable.defaulted" && e.payload.receivable_id === unpaid.receivable_id)?.payload;
    return <Next title={<>{by?.buyer_name || "The buyer"} has not paid your <span className="money">{eur(unpaid.amount_cents)}</span></>}
      note={`It was due ${day(by?.due_date)}. You are still owed it. The buyer is no longer a bank-approved buyer.`} />;
  }

  // A reserved piece is either offered to my supplier (waiting for them) or sent to the bank.
  const settled = new Set(events.filter((e) => ["claim.assigned", "assignment.declined"].includes(e.type)).map((e) => e.payload.assignment_id));
  const myOffer = events.find((e) => e.type === "assignment.proposed" && e.payload.from_id === org && !settled.has(e.payload.assignment_id))?.payload;
  if (waiting && !piece && myOffer)
    return <Next title={`Waiting for ${name(myOffer.to_id)} to accept`} note={`${eur(myOffer.amount_cents)} of your e-cheque offered to pay their bill.`} />;
  if (waiting && !piece)
    return <Next title="Waiting for the bank" note={`${eur(waiting.reserved_cents)} sent for approval.`} />;

  if (piece)
    return <HoldCard piece={piece} debt={debt} events={events} orgs={orgs} user={user} run={run} busy={busy} name={name} today={today} />;

  if (org === "biz_mill" && !invoices.some((i) => i.seller_id === org && i.buyer_id === "biz_bakery")) return <FlourBill user={user} run={run} busy={busy} name={name} />;
  return null;
}

// How today's rate is made up: it is worked out again on every request.
export function RateParts({ quote }) {
  const p = quote.decision_data?.pricing;
  if (!p || p.mode !== "dynamic") return null;
  const extra = quote.decision_data?.lateness_model?.extra_bps || 0;
  // The server's own words for the record line; "no history" only when it says there is none.
  const record = p.record_label || (p.record_has_history === false ? "Buyer's payment record (no history yet)" : "Buyer's payment record, as rated by the bank");
  return (
    <div className="rate-parts">
      <div><b>Rate today {pct(quote.rate_bps)}</b>, worked out on this request:</div>
      <div className="rate-row"><span>Bank base rate</span><b>{pct(p.base_bps)}</b></div>
      <div className="rate-row"><span>{record}</span><b>+{pct(p.record_bps)}</b></div>
      {p.held_at_agreed && <div className="rate-row"><span>Held at the rate agreed with the buyer</span><b>{pct(p.agreed_bps)}</b></div>}
      {p.term_bps > 0 && <div className="rate-row"><span>Longer than 60 days to the due date</span><b>+{pct(p.term_bps)}</b></div>}
      {p.after_due_bps > 0 && <div className="rate-row"><span>{`Paid after the due date (${p.days_overdue} days late)`}</span><b>+{pct(p.after_due_bps)}</b></div>}
      {extra > 0 && <div className="rate-row"><span>Medium late-payment risk (AI model)</span><b>+{pct(extra)}</b></div>}
      <div className="muted small">A buyer who starts paying late costs more next time.</div>
    </div>
  );
}

// "You hold EUR X" with the due date, a free choice of how much to get today, and paying a bill with it.
function HoldCard({ piece, debt, events, orgs = {}, user, run, busy, name, today }) {
  const free = piece.amount_cents - piece.reserved_cents;
  const approved = events.find((e) => e.type === "invoice.approved" && e.payload.receivable_id === piece.receivable_id)?.payload;
  const buyerId = piece.buyer_id || approved?.buyer_id || "biz_market";
  const due = piece.due_date || approved?.due_date;
  const bankBacked = piece.bank_backed ?? true;
  const daysLeft = due && today ? Math.round((Date.parse(due) - Date.parse(today)) / 864e5) : null;

  // Passing is only allowed to pay a real, approved bill, and only up to what is still owed.
  const supplier = debt?.seller_id;
  const passAmt = debt ? Math.min(debt.owed, free) : 0;
  const canPass = !!debt && passAmt > 0;
  // Suggest keeping enough to pay the bill; the holder may still choose any amount.
  const suggested = canPass && free > passAmt ? free - passAmt : free;
  const [amount, setAmount] = useState(String(suggested / 100));
  const [quote, setQuote] = useState(null);
  const askCents = scaledDecimal(amount, 2) || 0; // "1500,50" and "1500.50" both work; "2,500" is refused
  const valid = askCents > 0 && askCents <= free;
  const leavesTooLittle = canPass && valid && free - askCents < passAmt;
  const showGet = bankBacked && !(canPass && free === passAmt); // after funding, the next step is paying the bill

  const quick = [...new Set([suggested, free].filter((c) => c > 0))];

  return (
    <div className="card">
      <div className="big">You hold an e-cheque for <span className="money">{eur(free)}</span> from {name(buyerId)} <BuyerBadge org={orgs[buyerId]} /></div>
      {!bankBacked && <div className="muted">The bank only pays early for trusted big buyers. Use it to pay a bill, or wait for {name(buyerId)} to pay you directly{due ? ` on ${day(due)}` : ""}.</div>}
      <Details label="About this e-cheque">
        <div className="muted small">
          {due ? <>Paid on <b>{day(due)}</b>{daysLeft !== null ? ` (in ${daysLeft} days)` : ""}. </> : "Paid on the due date. "}
          Wait for it, get part of it today, or use it to pay a bill.
        </div>
      </Details>

      {showGet && !quote && (
        <div className="quote">
          <div className="row" style={{ alignItems: "flex-end" }}>
            <label>Get paid today (€)<input value={amount} inputMode="decimal" onChange={(e) => setAmount(e.target.value)} /></label>
            {quick.length > 1 && quick.map((c) => (
              <button key={c} className="out" disabled={busy} onClick={() => setAmount(String(c / 100))}>{c === free ? `All ${eur(c)}` : eur(c)}</button>
            ))}
            <button disabled={busy || !valid} onClick={async () => {
              const q = await run(() => api(user, "POST", `/receivables/${piece.receivable_id}/quote`, { amount_cents: askCents }));
              if (q) setQuote(q);
            }}>See the price</button>
          </div>
          {!valid && <div className="muted small">Choose an amount up to {eur(free)}.</div>}
          {leavesTooLittle && <div className="muted small">That leaves too little to pay {name(supplier)}'s {eur(passAmt)} bill.</div>}
        </div>
      )}

      {quote && (
        <div className="quote">
          <div className="quote-top">
            <span className="big">{quote.verdict === "ELIGIBLE" ? `${eur(quote.proceeds_cents)} today` : "No offer"}</span>
            <VerdictBadge verdict={quote.verdict} />
          </div>
          {quote.verdict !== "ELIGIBLE" && <ul className="reasons">{(quote.reasons || []).map((r) => <li key={r}>{r}</li>)}</ul>}
          <div className="key-idea">The bank prices this on <b>{name(buyerId)}</b>'s credit, not yours.</div>
          <Details label="Why this price">
            {quote.verdict === "ELIGIBLE" && <div className="muted small">For {eur(quote.face_cents)} · cost {eur(quote.discount_cents)} · {pct(quote.rate_bps)} a year · {quote.days} days until {due ? day(due) : "the due date"}</div>}
            {quote.verdict === "ELIGIBLE" && <RateParts quote={quote} />}
            <Decision verdict={quote.verdict} reasons={quote.reasons} data={quote.decision_data} forSeller />
          </Details>
          <div className="row">
            <button disabled={busy || quote.verdict !== "ELIGIBLE"} onClick={async () => {
              const q = await run(() => api(user, "POST", `/quotes/${quote.id}/confirm`), "Sent to the bank");
              if (q) setQuote(null);
            }}>Send to the bank</button>
            <button className="out" onClick={() => setQuote(null)}>Change amount</button>
          </div>
        </div>
      )}

      {isReal && !debt && !quote && <div className="muted small" style={{ marginTop: 10 }}>No approved bill to pay with it yet.</div>}
      {canPass && !quote && (
        <div className="row" style={{ marginTop: 14 }}>
          <button className={showGet ? "out" : ""} disabled={busy} onClick={() => run(() => api(user, "POST", `/receivables/${piece.receivable_id}/assignments`,
            { to_id: supplier, amount_cents: passAmt, pays_invoice_id: debt.id, payable_ref: `invoice ${debt.number}` }),
            `Offered ${eur(passAmt)} to ${name(supplier)} to pay invoice ${debt.number}`)}>Pay {name(supplier)}'s {eur(passAmt)} bill with it</button>
        </div>
      )}
    </div>
  );
}

function Next({ title, note, children }) {
  return (
    <div className="card">
      <div className="next">
        <div><div className="big">{title}</div>{note && <div className="muted">{note}</div>}</div>
        {children && <div className="row">{children}</div>}
      </div>
    </div>
  );
}

// Local date n days from today (toISOString would use UTC and be a day short after midnight).
function inDays(n) {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// Real app: an invoice without a delivery, for any amount, customer and due date.
function InvoiceForm({ user, run, busy, buyers, days, name }) {
  const fresh = () => ({ buyer_id: buyers.length === 1 ? buyers[0][0] : "", amount: "", due: inDays(days), number: `INV-${Date.now().toString().slice(-8)}` });
  const [f, setF] = useState(fresh);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const cents = scaledDecimal(f.amount, 2); // NaN for "2,500" or "1.500,50", so it is refused below
  const problem = !f.number.trim() ? "Enter an invoice number."
    : !f.buyer_id ? "Choose a customer."
    : !Number.isFinite(cents) || cents <= 0 || cents > 100000000 ? "Amount: more than €0, at most €1,000,000, with up to 2 decimals (e.g. 2500.50)."
    : !/^\d{4}-\d{2}-\d{2}$/.test(f.due) || f.due <= inDays(0) ? "Choose a due date after today."
    : null;
  return (
    <div className="card">
      <div className="big">Send an invoice</div>
      <div className="muted" style={{ marginBottom: 12 }}>Sent through Jinius. Once the customer approves it, it becomes an e-cheque.</div>
      <div className="ship-grid">
        <label>Invoice number<input className="mono" value={f.number} maxLength={40} onChange={set("number")} /></label>
        <label>Customer
          <select className="field" value={f.buyer_id} onChange={set("buyer_id")}>
            {!f.buyer_id && <option value="" disabled>Choose a customer</option>}
            {buyers.map(([id, n]) => <option key={id} value={id}>{n}</option>)}
          </select>
        </label>
        <label>Amount (€)<input value={f.amount} inputMode="decimal" placeholder="e.g. 2500" onChange={set("amount")} /></label>
        <label>Due date<input type="date" value={f.due} onChange={set("due")} /></label>
      </div>
      <div className="muted small" style={{ margin: "8px 0" }}>{problem || <>Total <b className="money">{eur(cents)}</b> · due {day(f.due)}</>}</div>
      <div className="row">
        <button disabled={busy || !!problem} onClick={async () => {
          const inv = await run(() => api(user, "POST", "/invoices", {
            number: f.number.trim(), buyer_id: f.buyer_id, amount_cents: cents, due_date: f.due,
          }), (i) => `Invoice ${i.number} sent to ${name(f.buyer_id)} through Jinius`);
          if (inv) setF(fresh());
        }}>Send invoice</button>
      </div>
    </div>
  );
}

function NewInvoice({ user, run, busy, name }) {
  if (isReal) return <InvoiceForm user={user} run={run} busy={busy} buyers={BUYERS} days={60} name={name} />;
  // Local date + 60 days (toISOString would use UTC and be a day short after midnight).
  const d = new Date();
  d.setDate(d.getDate() + 60);
  const due = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return (
    <Next title={<>Send your invoice: <span className="money">€8,000.00</span></>} note={`50 crates delivered to Magics Fresh Market · due ${day(due)} · sent through Jinius`}>
      <button disabled={busy} onClick={() => run(() => api(user, "POST", "/invoices", {
        number: `PAYOTO-${Date.now().toString().slice(-8)}`, buyer_id: "biz_market", amount_cents: 800000, due_date: due,
      }), (inv) => `Invoice ${inv.number} sent through Jinius`)}>Send invoice</button>
    </Next>
  );
}

// Ship an order, always available to a supplier. The sticker goes on the crates. Demo mode prefills
// the pitch's demo order (step 1 of the story: the bakery loads the truck), so one click still works.
const NO_STICKER = "none";
export function ShipOrder({ user, sent, canInvoice, run, busy, name, inSheet }) {
  const [plain, setPlain] = useState(false);
  // Bank-issued stickers, written once and reused. A one-off QR link only when chosen explicitly.
  const [free, setFree] = useState([]);
  const [sticker, setSticker] = useState(""); // "" = nothing chosen yet
  const [listError, setListError] = useState(null);
  // Order number: the next free one (see nextOrderRef). Fixed until a ship succeeds
  // or it is edited, so a retry after a refused sticker reuses the same delivery.
  const [orderRef, setOrderRef] = useState(null);
  useEffect(() => { if (orderRef === null) setOrderRef(nextOrderRef(sent)); }, [orderRef, sent]);
  const loadStickers = useCallback(() => api(user, "GET", "/stickers")
    .then((list) => {
      const ids = list.filter((s) => s.status === "FREE").map((s) => s.sticker_id);
      setFree(ids);
      setListError(null);
      setSticker((cur) => (cur === NO_STICKER || ids.includes(cur) ? cur : ids[0] || NO_STICKER));
    })
    .catch((e) => { setFree([]); setListError(e.message); setSticker((cur) => (cur === NO_STICKER ? cur : "")); }), [user]);
  useEffect(() => { loadStickers(); }, [loadStickers]);
  // Created earlier but not loaded (its sticker was refused): load it with the chosen sticker.
  const pending = sent.filter((d) => d.status === "CREATED" && d.tag_state === "UNASSIGNED");
  const bindKeys = useRef({});

  const load = (d) => run(async () => {
    try {
      return await bindSticker(user, d.id, sticker === NO_STICKER ? null : sticker, (bindKeys.current[`${d.id}-${sticker}`] ??= newKey()));
    } finally {
      loadStickers();
    }
  }, loaded);

  const ship = async (body, keys) => {
    const out = await run(async () => {
      if (sticker !== NO_STICKER) {
        // Check first, so a sticker already on a truck never leaves a new delivery behind.
        const s = await api(user, "GET", `/stickers/${sticker}`);
        if (s.status === "BOUND") { loadStickers(); throw new Error(`Sticker ${sticker} is already on a delivery that has not arrived yet. Pick another sticker.`); }
      }
      // The same keys until this succeeds: a retry or double click is one delivery, bound once.
      const d = await api(user, "POST", "/deliveries", body, keys.create);
      try {
        return await bindSticker(user, d.id, sticker === NO_STICKER ? null : sticker, keys.activate);
      } catch (e) {
        // Never swap in another tag silently: the sticker on the crates must be the one bound.
        loadStickers();
        throw new Error(`Sticker ${sticker} could not be used: ${e.message}. ${d.order_ref} is not loaded yet, pick another sticker.`);
      }
    }, loaded);
    if (out) { setOrderRef(null); loadStickers(); }
    return !!out;
  };

  if (plain && canInvoice) return <NewInvoice user={user} run={run} busy={busy} name={name} />;
  return (
    <div className={inSheet ? "gb-ship" : "card"}>
      {!inSheet && <div className="big">Ship an order</div>}
      {!inSheet && <div className="muted" style={{ marginBottom: 12 }}>The buyer taps the sticker on arrival. You invoice what they accept.</div>}
      {listError && <div className="muted small">Could not list the stickers: {listError}</div>}
      {pending.map((d) => (
        <div className="warn-box" key={d.id}>
          <b>{d.order_ref}</b> to {name(d.buyer_id)} is created but not loaded.
          <div className="row" style={{ marginTop: 8 }}>
            <button className="out" disabled={busy || !sticker} onClick={() => load(d)}>Load it with {sticker === NO_STICKER ? "a QR code" : `sticker ${sticker}`}</button>
          </div>
        </div>
      ))}
      <ShipForm orderRef={orderRef ?? ""} setOrderRef={setOrderRef} busy={busy || !sticker} label="Load the truck" onShip={ship}
        extra={<>
          <label className="muted small">Sticker
            <select className="field mono" value={sticker} onChange={(e) => setSticker(e.target.value)} aria-label="Sticker on the crates">
              {!sticker && <option value="" disabled>{free.length ? "Choose a sticker" : "No free sticker"}</option>}
              {free.map((id) => <option key={id} value={id}>{id}</option>)}
              <option value={NO_STICKER}>No sticker (QR only)</option>
            </select>
          </label>
        </>}
        footnote={canInvoice && <button className="link" onClick={() => setPlain(true)}>No delivery? Send a plain invoice instead</button>} />
    </div>
  );
}

const loaded = (out) => (out?.sticker_id ? `Truck loaded. Sticker ${out.sticker_id} is on the crates.` : "Truck loaded. Show the QR code to the buyer.");

export function DeliveryCard({ d, user, run, busy, name }) {
  // tag_link is the full URL a phone on the same network can open; it goes on the NFC sticker.
  const tagLink = d.tag_link || (d.tag_url ? `${window.location.origin}${d.tag_url}` : null);
  const [tagNote, setTagNote] = useState(null);
  if (d.status === "REVIEW_REQUIRED")
    return (
      <div className="card">
        <div className="big">Delivery {d.order_ref} is held for review</div>
        <ul className="reasons">{(d.flags || []).map((f) => <li key={f.code}>{f.message}</li>)}</ul>
        <div className="muted small">No invoice until the bank reviews it.</div>
      </div>
    );
  return (
    <div className="card">
      <div className="next">
        <div>
          <div className="big">On the way to {name(d.buyer_id)}</div>
          <div className="muted">{d.lines.map((l) => `${l.quantity_ordered} ${l.description.toLowerCase()}`).join(", ")} · {d.from_city} → {d.to_city} · tag on the crates</div>
        </div>
        <div className="row">
          {tagLink && !isReal && <button className="out" disabled={busy} onClick={() => run(async () => {
            await api(OPERATOR, "POST", `/demo/deliveries/${d.id}/age`, { minutes: 60 }); // the truck has arrived
            window.location.href = d.tag_url;
          })}>Open the sticker here</button>}
        </div>
      </div>
      {tagLink && (
        <div className="tag-box">
          <QR text={tagLink} size={132} />
          <div className="tag-info">
            {d.sticker_id
              ? <>
                  <div><b className="mono">Sticker {d.sticker_id}</b></div>
                  <div className="muted small">On the crates. The buyer taps it on arrival, or scans the code.</div>
                </>
              : <div className="muted small">Write this link to the sticker with Chrome on Android or an NFC app, or show the QR code.</div>}
            <details className="tag-more"><summary className="muted small">Link and writing the sticker</summary>
            <div className="mono tag-link">{tagLink}</div>
            <div className="row">
              <button className="out" onClick={async () => setTagNote((await copyText(tagLink)) ? "Link copied" : "Select the link and copy it")}>Copy link</button>
              {canWriteTags && <button className="out" onClick={async () => {
                setTagNote("Hold the sticker to the back of the phone…");
                try { await writeTag(tagLink); setTagNote("Written to the sticker ✓"); }
                catch (e) { setTagNote(`Could not write the sticker: ${e.message}`); }
              }}>Write to NFC tag</button>}
              {tagNote && <span className="muted small">{tagNote}</span>}
            </div>
            </details>
          </div>
        </div>
      )}
      <div className="row" style={{ marginTop: 6 }}>
        {!isReal && <button className="link" disabled={busy} onClick={() => run(() => api(OPERATOR, "POST", `/demo/deliveries/${d.id}/age`, { minutes: 60 }), "Demo: the truck has arrived (60 min later)")}>Demo: the truck arrived</button>}
        <span className="muted small">{d.from_city} → {d.to_city} takes at least {minTransit(d.from_city, d.to_city)} minutes. A tap sooner is held for review.</span>
      </div>
    </div>
  );
}

function FlourBill({ user, run, busy, name }) {
  if (isReal) return <InvoiceForm user={user} run={run} busy={busy} buyers={[["biz_bakery", name("biz_bakery")]]} days={30} name={name} />;
  const d = new Date();
  d.setDate(d.getDate() + 30);
  const due = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return (
    <Next title={<>Send your flour invoice: <span className="money">€3,000.00</span></>} note={`Flour delivered to Eleni's Bakery · due ${day(due)} · sent through Jinius`}>
      <button disabled={busy} onClick={() => run(() => api(user, "POST", "/invoices", {
        number: `FLOUR-${Date.now().toString().slice(-8)}`, buyer_id: "biz_bakery", amount_cents: 300000, due_date: due,
      }), (inv) => `Invoice ${inv.number} sent to Eleni's Bakery through Jinius`)}>Send invoice</button>
    </Next>
  );
}

function Invoices({ invoices, org, name, run }) {
  return (
    <div className="card">
      <div className="tabs"><a className="on">All invoices</a></div>
      <table>
        <thead><tr><th>Number</th><th>Type</th><th>Company</th><th className="num">Amount</th><th>Due date</th><th>Status</th><th>Jinius reference</th></tr></thead>
        <tbody>
          {invoices.length === 0 && <tr><td colSpan="7" className="empty">No invoices yet.</td></tr>}
          {invoices.map((i) => {
            const [label, tone] = STATUS[i.status] || [i.status, ""];
            return (
              <tr key={i.id}>
                <td className="mono">{i.number}</td>
                <td>{i.buyer_id === org ? "Your bill" : "Your sale"}</td>
                <td>{name(i.buyer_id === org ? i.seller_id : i.buyer_id)}</td>
                <td className="num">{eur(i.amount_cents)}{i.cleared_cents ? <div className="muted small">{eur(i.cleared_cents)} cleared in a debt circle</div> : null}</td>
                <td>{day(i.due_date)}</td>
                <td><span className={`status ${tone}`}>{label}</span></td>
                <td className="mono">{i.external_ref ? <CopyRef value={i.external_ref} run={run} /> : null}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// A long reference, shortened; the whole one shows on hover and is copied on click or Enter.
function CopyRef({ value, run }) {
  const copy = () => run(async () => { if (!(await copyText(value))) throw new Error("Could not copy the reference."); }, `Copied ${value}`);
  return (
    <span className="copy-ref" role="button" tabIndex={0} title={`${value} (click to copy)`}
      onClick={copy} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); copy(); } }}>{short(value)}</span>
  );
}
