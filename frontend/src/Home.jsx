import React, { useEffect, useRef, useState } from "react";
import { api, day, eur, health, pct, scaledDecimal, short } from "./api.js";
import { Banknote, ReceiptText } from "lucide-react";
import Activity from "./Activity.jsx";
import History from "./History.jsx";
import { JoinCard } from "./Buyers.jsx";
import { BuyerBadge, DeliveryCard, RateParts, ShipOrder, jiniusLine, offerState, owedOn, settleAndCheck } from "./Business.jsx";
import Decision, { Details, PriceStory, VerdictBadge } from "./Decision.jsx";
import { Avatar, Chip, Hero, SectionTitle, Sheet, daysBetween, hue, shortDay, useRefreshEvent } from "./ui.jsx";
import { isDemo } from "./mode.js";
import { copyText as clipCopy } from "./Phone.jsx";

// The clipboard API needs HTTPS or localhost; a phone on the laptop's plain http falls back to a hidden field.
async function copyText(text) {
  if (await clipCopy(text)) return true;
  try {
    const t = document.createElement("textarea");
    t.value = text; t.setAttribute("readonly", ""); t.style.position = "fixed"; t.style.opacity = "0";
    document.body.appendChild(t); t.select();
    const ok = document.execCommand("copy");
    t.remove();
    return ok;
  } catch { return false; }
}
import { LinesEditor, LinesTable, PdfButton, blankLine, fromLine, readInvoiceLines } from "./InvoiceLines.jsx";
import Circle, { billsFromCircles, lastClearing } from "./Circle.jsx";
import { CreditLink, CreditSheet, creditWindow } from "./BuyerCredit.jsx";

// A piece can be passed on at most twice (backend MAX_LEVELS). level 0 is the seller's own e-cheque.
const MAX_HANDOFFS = 2;
const handoffLabel = (level) => (!level ? "Not passed on yet · can be passed on twice"
  : level >= MAX_HANDOFFS ? `Hand-off ${MAX_HANDOFFS} of ${MAX_HANDOFFS}, cannot be passed on` : `Hand-off ${level} of ${MAX_HANDOFFS}`);

const INV_STATUS ={ ISSUED: ["Waiting for approval", "wait"], APPROVED: ["Approved", "ok"], PAID: ["Paid", "paid"], REJECTED: ["Rejected", "bad"] };

// The floating "+ New invoice" button. When it would sit on top of a card button where the page rests (a banner
// pushes the card down, a small phone), it docks into the page after the last card instead of floating.
function Fab({ onClick }) {
  const ref = useRef(null);
  const [docked, setDocked] = useState(false);
  useEffect(() => {
    let t;
    const measure = () => {
      const f = ref.current?.getBoundingClientRect();
      if (!f || !f.width) return;
      const hit = [...document.querySelectorAll(".home-scene button:not(.fab):not(.fab-dock), .home-scene .link")].some((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.bottom > f.top - 6 && r.top < f.bottom + 6 && r.right > f.left - 6 && r.left < f.right + 6;
      });
      setDocked(hit);
    };
    const later = () => { clearTimeout(t); t = setTimeout(measure, 150); };
    later();
    const mo = new MutationObserver(later);
    const root = document.querySelector(".home-scene");
    if (root) mo.observe(root, { childList: true, subtree: true, characterData: true });
    window.addEventListener("scroll", later, true);
    window.addEventListener("resize", later);
    return () => { clearTimeout(t); mo.disconnect(); window.removeEventListener("scroll", later, true); window.removeEventListener("resize", later); };
  }, []);
  return (
    <>
      <button ref={ref} className={`fab ${docked ? "fab-hidden" : ""}`} aria-hidden={docked} tabIndex={docked ? -1 : 0} onClick={onClick}><span>+</span> New invoice</button>
      {docked && <button className="fab-dock" onClick={onClick}><span>+</span> New invoice</button>}
    </>
  );
}

export default function Home({ user, page, me, orgs, data, run, busy, name, today }) {
  const org = me.org_id;
  const buyer = me.kind === "buyer";
  const { invoices, positions, events, deliveries = [] } = data;
  const [sheet, setSheet] = useState(null); // {kind, ...}
  const close = () => setSheet(null);
  const newInvoice = () => setSheet({ kind: "invoice" });
  const invoiceSheet = sheet?.kind === "invoice" && <NewInvoiceSheet user={user} org={org} orgs={orgs} run={run} busy={busy} today={today} onClose={close}
    onShip={!buyer && page === "home" ? () => setSheet({ kind: "ship" }) : undefined} />;

  if (page === "invoices") return <>
    <InvoicesPage invoices={invoices} events={events} buyer={buyer} org={org} name={name} user={user} run={run} busy={busy} today={today} onNewInvoice={newInvoice} />
    {invoiceSheet}
  </>;
  if (page === "circles") return <CirclesPage user={user} org={org} events={events} name={name} />;
  if (page === "activity") return (
    <>
      <Hero label="What happened" />
      <div className="panel"><Activity events={events} name={name} me={me.org_id} /></div>
    </>
  );

  return (
    <div className="home-scene">
      <Bubbles />
      {buyer
        ? <BuyerHome user={user} org={org} invoices={invoices} events={events} deliveries={deliveries} run={run} busy={busy} name={name} today={today} />
        : <SellerHome user={user} org={org} orgs={orgs} invoices={invoices} positions={positions} events={events} deliveries={deliveries}
            run={run} busy={busy} name={name} today={today} setSheet={setSheet} />}

      {/* With nothing to get paid on yet, the "Start with an order" card has its own + New invoice. */}
      {(buyer || positions.length > 0) && <Fab onClick={newInvoice} />}

      {invoiceSheet}
      {sheet?.kind === "ship" && (
        <Sheet title="Ship an order" onClose={close} wide>
          <div className="muted">A tag goes on the crates. Your customer taps it on arrival, and the invoice is for what they accept.</div>
          <ShipOrder inSheet user={user} sent={deliveries.filter((d) => d.seller_id === org)} canInvoice={false} run={async (fn, ok) => { const r = await run(fn, ok); if (r) close(); return r; }} busy={busy} name={name} />
        </Sheet>
      )}
      {sheet?.kind === "getpaid" && <GetPaidSheet {...sheet} org={org} user={user} run={run} busy={busy} name={name} onClose={close} today={today} />}
      {sheet?.kind === "pass" && <PassSheet {...sheet} user={user} run={run} busy={busy} name={name} onClose={close} />}
    </div>
  );
}

// Soft coloured circles drifting behind the home screen, in the Jinius palette (coral, teal, sun).
// Purely decorative: hidden from screen readers, still under reduced motion.
// [tone, size px, left, top, delay]: placed across the visible screen (left in %, top in vh).
// Kept to the edges and half off the screen, so they never sit behind text or cards (hidden on desktop).
const BUBBLES = [
  ["teal", 170, "84%", "-6vh", 3], ["coral", 96, "-8%", "72vh", 0], ["sun", 54, "92%", "86vh", 6],
];
function Bubbles() {
  return (
    <div className="bubbles" aria-hidden="true">
      {BUBBLES.map(([tone, size, left, top, delay], i) => (
        <i key={i} className={`bubble-dot ${tone}`} style={{ width: size, height: size, left, top, animationDelay: `-${delay * 2.3}s`, animationDuration: `${16 + (i % 4) * 5}s` }} />
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ small business */

function SellerHome({ user, org, orgs, invoices, positions, events, deliveries = [], run, busy, name, today, setSheet }) {
  const onTheWay = deliveries.filter((d) => d.seller_id === org && ["IN_TRANSIT", "REVIEW_REQUIRED"].includes(d.status));
  const sales = invoices.filter((i) => i.seller_id === org);
  const bills = invoices.filter((i) => i.buyer_id === org);
  const posKey = (p) => p.position_id || p.id || p.receivable_id;
  const freshPos = useArrivals(positions.map(posKey));
  const newCheque = positions.find((p) => freshPos.has(posKey(p)) && (p.level || 0) === 0);
  const newInv = newCheque && invoices.find((i) => i.receivable_id === newCheque.receivable_id);
  const sum = (l) => l.reduce((s, i) => s + (i.amount_cents || 0), 0);
  const waiting = sales.filter((i) => i.status === "ISSUED");

  // Bills I owe that a piece of an e-cheque could still pay.
  const os = offerState(events, invoices, positions, today);
  const debts = bills.filter((i) => i.status === "APPROVED" && !i.demo_only).map((i) => ({ ...i, owed: owedOn(i, events, os.live) })).filter((i) => i.owed > 0);

  // Where each piece comes from: my own invoice, or the approval event for a piece passed to me.
  // A reserved piece is either sent to the bank or offered to one of my suppliers: tell them apart.
  const settled = new Set(events.filter((e) => ["claim.assigned", "assignment.declined", "assignment.expired"].includes(e.type)).map((e) => e.payload.assignment_id));
  const myOffers = (p) => events.filter((e) => e.type === "assignment.proposed" && e.payload.from_id === org && !settled.has(e.payload.assignment_id)
    && (!e.payload.receivable_id || e.payload.receivable_id === p.receivable_id)).map((e) => e.payload);
  const paidEv = events.filter((e) => e.type === "funding.confirmed" && e.payload.holder_id === org).pop();
  const lastPaid = paidEv?.payload;
  const notice = events.filter((e) => e.type === "jinius.notice_attached" && e.payload.holder_id === org).pop()?.payload;
  // An offer to me names the e-cheque's buyer and due date (newer servers): used for pieces passed to me.
  const offerFor = (rid) => events.filter((e) => e.type === "assignment.proposed" && e.payload.receivable_id === rid && e.payload.buyer_id).pop()?.payload;
  const info = (p) => {
    const inv = invoices.find((i) => i.receivable_id === p.receivable_id);
    const ev = events.find((e) => e.type === "invoice.approved" && e.payload.receivable_id === p.receivable_id)?.payload;
    const of = offerFor(p.receivable_id);
    const number = inv?.number || events.find((e) => e.type === "jinius.notice_attached" && ev && e.payload.invoice_id === ev.invoice_id)?.payload.invoice_number;
    return { buyerId: p.buyer_id || inv?.buyer_id || ev?.buyer_id || of?.buyer_id, due: p.due_date || inv?.due_date || ev?.due_date || of?.due_date, number };
  };
  // Who pays the bank after a notice: the e-cheque's buyer (for a piece passed to me it is not my customer).
  const noticeBuyer = notice && (invoices.find((i) => i.id === notice.invoice_id)
    || events.find((e) => e.type === "assignment.proposed" && e.payload.to_id === org && e.payload.buyer_id)?.payload);
  // Sent to the bank and not answered yet: what I will get, from the reserved quotes.
  const answeredQ = new Set(events.filter((e) => ["funding.confirmed", "funding.declined"].includes(e.type)).map((e) => e.payload.quote_id));
  const pendingQ = events.filter((e) => e.type === "quote.reserved" && typeof e.payload.proceeds_cents === "number" && !answeredQ.has(e.payload.quote_id)).map((e) => e.payload);

  // Still coming to me: pieces I hold that are not defaulted, less what is sent to the bank or offered to a supplier.
  const comingCents = positions.filter((p) => p.receivable_status !== "DEFAULTED").reduce((t, p) => t + Math.max(0, p.amount_cents - p.reserved_cents), 0);
  // Part of this e-cheque was passed on to a supplier and accepted.
  const passedOn = (p) => events.some((e) => e.type === "claim.assigned" && e.payload.from_id === org && (e.payload.receivable_id || proposal(e.payload.assignment_id)?.receivable_id) === p.receivable_id);

  const clearedOn = (p) => invoices.find((i) => i.receivable_id === p.receivable_id)?.cleared_cents || 0;

  // The bank said no to my latest request to get paid early, and nothing newer replaced it.
  const fundEv = events.filter((e) => (["funding.declined", "funding.confirmed"].includes(e.type) && e.payload.holder_id === org) || e.type === "quote.reserved");
  const bankNo = fundEv.length && fundEv[fundEv.length - 1].type === "funding.declined" ? fundEv[fundEv.length - 1].payload : null;
  // A supplier said no to a piece I offered, and I have not offered that bill again since.
  const proposal = (id) => events.find((e) => e.type === "assignment.proposed" && e.payload.assignment_id === id)?.payload;
  const saidNo = events.map((e, idx) => ({ e, idx })).filter(({ e }) => e.type === "assignment.declined")
    .map(({ e, idx }) => ({ idx, a: proposal(e.payload.assignment_id) }))
    .filter(({ a }) => a && a.from_id === org)
    .filter(({ idx, a }) => !events.slice(idx + 1).some((e) => e.type === "assignment.proposed" && e.payload.from_id === org && e.payload.pays_invoice_id === a.pays_invoice_id))
    .map(({ a }) => a);
  // The buyer paid on the due date and part of it came to me (only my own share is read).
  const inSettle = events.filter((e) => e.type === "settlement.done" && (e.payload.allocations || []).some((a) => a.holder_id === org && a.amount_cents > 0)).pop();
  const received = inSettle && {
    cents: inSettle.payload.allocations.filter((a) => a.holder_id === org).reduce((s, a) => s + a.amount_cents, 0),
    ref: bankRef(inSettle.payload.payment, inSettle.payload.direct),
    direct: !!inSettle.payload.payment?.direct,
    demo: invoices.some((i) => i.receivable_id === inSettle.payload.receivable_id && i.demo_only),
    buyerId: invoices.find((i) => i.receivable_id === inSettle.payload.receivable_id)?.buyer_id
      || events.find((e) => ["invoice.approved", "assignment.proposed"].includes(e.type) && e.payload.receivable_id === inSettle.payload.receivable_id && e.payload.buyer_id)?.payload.buyer_id,
    at: inSettle.at,
  };

  const offers = events.filter((e) => e.type === "assignment.proposed" && e.payload.to_id === org && os.live(e.payload)).map((e) => e.payload);
  const toApprove = bills.filter((i) => i.status === "ISSUED");
  const dueToPay = bills.filter((i) => i.status === "APPROVED" && i.open_cents > 0 && !i.bank_backed && today && today >= i.due_date);
  // Not paid by the buyer: the bank's own record says who was paid early (and keeps it) and who still holds a piece.
  const defaults = events.filter((e) => e.type === "receivable.defaulted").map((e) => e.payload);
  const defaultedIds = new Set(defaults.map((d) => d.receivable_id));
  const defaulted = positions.filter((p) => p.receivable_status === "DEFAULTED" && !defaultedIds.has(p.receivable_id));
  const lossCards = defaults.map((d) => {
    const kept = (d.paid_early || []).filter((x) => x.holder_id === org).reduce((s, x) => s + x.proceeds_cents, 0);
    const held = (d.still_owed_to || []).filter((x) => x.holder_id === org).reduce((s, x) => s + x.amount_cents, 0);
    if (!kept && !held) return null;
    const buyerName = d.buyer_name || name(d.buyer_id);
    const note = kept && held ? `The bank carries the part it bought. You keep the ${eur(kept)} you were paid. The ${eur(held)} you still hold is still owed to you.`
      : kept ? `The bank carries the loss. You keep the ${eur(kept)} you were paid.`
      : `The ${eur(held)} you hold is still owed to you.`;
    return <ActionCard key={`l${d.receivable_id}`} org={d.buyer_id} name={name} title={`${buyerName} did not pay`} amount={kept || held}
      note={`${note}${d.due_date ? ` It was due ${day(d.due_date)}.` : ""}`} tone="bad" />;
  }).filter(Boolean);

  const todo = [
    ...toApprove.map((i) => (
      <ActionCard key={`a${i.id}`} org={i.seller_id} name={name} title={`${name(i.seller_id)} sent you a bill`} amount={i.amount_cents}
        note={i.demo_only ? `Demo invoice · Due ${day(i.due_date)}` : `Due ${day(i.due_date)}. Approve it if the goods arrived.`}>
        <button disabled={busy} onClick={() => run(() => api(user, "POST", `/invoices/${i.id}/approve`), approvedToast(i, false, name))}>Approve</button>
      </ActionCard>
    )),
    ...offers.map((o) => (
      <ActionCard key={`o${o.assignment_id}`} org={o.from_id} name={name} title={`${name(o.from_id) || "A customer"} wants to pay you`} amount={o.amount_cents}
        note={offerNote(o, orgs, name)}>
        <button disabled={busy} onClick={() => run(() => api(user, "POST", `/assignments/${o.assignment_id}/accept`),
          `Accepted. ${o.bill_open_cents > o.amount_cents ? `${eur(o.amount_cents)} of ${name(o.from_id)}'s ${eur(o.bill_open_cents)} bill to you is paid; ${eur(o.bill_open_cents - o.amount_cents)} is still owed.` : `${name(o.from_id)}'s ${eur(o.amount_cents)} bill to you is settled.`}${o.buyer_id ? ` You now hold ${eur(o.amount_cents)} of a ${name(o.buyer_id)} e-cheque.` : ""}`)}>Accept</button>
        <button className="out" disabled={busy} onClick={() => run(() => api(user, "POST", `/assignments/${o.assignment_id}/decline`), "Declined")}>Decline</button>
      </ActionCard>
    )),
    ...dueToPay.map((i) => (
      <ActionCard key={`p${i.id}`} org={i.seller_id} name={name} title={`Pay ${name(i.seller_id)}`} amount={i.open_cents} note={`It was due ${day(i.due_date)}.`}>
        <button disabled={busy} onClick={() => run(() => settleAndCheck(user, { receivable_id: i.receivable_id, amount_cents: i.open_cents }, i.id), paidToast(i.open_cents, name))}>{i.demo_only ? "Simulate payment" : "Pay now"}</button>
      </ActionCard>
    )),
    ...defaulted.map((p) => {
      const { buyerId, due } = info(p);
      return <ActionCard key={`d${p.receivable_id}`} org={buyerId} name={name} title={`${name(buyerId)} has not paid`} amount={p.amount_cents}
        note={due ? `It was due ${day(due)}.` : "It is past its due date."} tone="bad" />;
    }),
  ];

  return (
    <>
      {newInv && <ArrivalBanner title={`${name(newInv.buyer_id)} approved your invoice`}
        sub={`${eur(newInv.amount_cents)} is now an e-cheque · just now`} />}
      <Hero label="Money coming to you" cents={comingCents + sum(waiting)}
        sub={waiting.length ? `${eur(sum(waiting))} is still waiting for approval` : null} />

      {lastPaid && (
        <div className="ccard white wide paid-card">
          <div className="cc-top"><span>Bank of Cyprus paid you{paidEv.at ? ` on ${shortDate(paidEv.at)}` : ""}</span><Chip tone="ok">Paid</Chip></div>
          <div className="cc-hero">{eur(lastPaid.proceeds_cents)}</div>
          <div className="cc-sub">{notice && !notice.invoice_number && (notice.buyer_name || noticeBuyer?.buyer_id)
            ? `For your ${eur(lastPaid.face_cents)} piece of the ${notice.piece_label || `e-cheque from ${name(noticeBuyer.buyer_id)}`}` : `For ${eur(lastPaid.face_cents)} of your e-cheque`}{lastPaid.payout?.ref ? ` · bank reference ${short(lastPaid.payout.ref)}` : ""}</div>
          {notice && !defaults.some((d) => notice.invoice_number && d.invoice_number === notice.invoice_number) && <div className="cc-note">📄 Jinius now tells {notice.buyer_name || (noticeBuyer?.buyer_id ? name(noticeBuyer.buyer_id) : "the buyer")} to pay the bank{noticeBuyer?.due_date ? ` on ${day(noticeBuyer.due_date)}` : ""}{notice.invoice_number ? ` (invoice ${notice.invoice_number})` : " for your piece"}.</div>}
        </div>
      )}

      {received && (
        <div className="ccard white wide paid-card">
          <div className="cc-top"><span>{received.demo ? "Demo payment" : received.buyerId ? `${name(received.buyerId)} paid` : "Your customer paid"}</span><Chip tone="ok">{received.demo ? "Simulated" : "Received"}</Chip></div>
          <div className="cc-hero">{eur(received.cents)}</div>
          <div className="cc-sub">{received.demo ? "Recorded in PAYOTO for this demo." : <>You received {eur(received.cents)}{received.direct ? ", paid to you directly" : " through Bank of Cyprus"}{received.ref ? ` (ref ${received.ref})` : ""}. Recorded in Jinius as Paid.</>}</div>
        </div>
      )}

      {bankNo && (
        <NoticeCard title={`Bank of Cyprus declined your request for ${eur(bankNo.face_cents)}`}
          note={`${realReason(bankNo.decline_reason ?? bankNo.reason) ? `Reason: ${realReason(bankNo.decline_reason ?? bankNo.reason)}. ` : ""}The e-cheque is yours again: wait for the due date, ask for less, or pay a bill with it.`} />
      )}
      {saidNo.map((a) => (
        <NoticeCard key={`n${a.assignment_id}`} title={`${name(a.to_id)} said no to your ${eur(a.amount_cents)} offer`}
          note={`The e-cheque is yours again, and you still owe them ${a.pays_invoice_number ? `invoice ${a.pays_invoice_number}` : "the bill"}.`} />
      ))}

      {lossCards.length > 0 && <><SectionTitle title="Not paid by the buyer" />{lossCards}</>}

      {todo.length > 0 && <><SectionTitle title="Needs your OK" />{todo}</>}

      {onTheWay.length > 0 && <>
        <SectionTitle title="On the way" />
        {onTheWay.map((d) => <DeliveryCard key={d.id} d={d} user={user} run={run} busy={busy} name={name} />)}
      </>}

      <SectionTitle title="Get paid early" icon={<Banknote size={20} strokeWidth={2.2} />} tone="teal"
        sub="Approved invoices you can turn into cash today"
        pill={positions.length ? `${eur(positions.reduce((t, p) => t + Math.max(0, p.amount_cents - p.reserved_cents), 0))} available` : null} />
      {positions.length === 0 ? (
        <div className="ccard white wide">
          <div className="cc-title">{sales.length ? "Nothing to get paid on yet" : "Start with an order"}</div>
          <div className="cc-sub">Send an invoice, or ship an order with an NFC tag. Once your customer approves it, it becomes an e-cheque and you can get the money today.</div>
          <div className="cc-foot gb-start">
            <button className="brand" onClick={() => setSheet({ kind: "invoice" })}>+ New invoice</button>
            <button className="out" onClick={() => setSheet({ kind: "ship" })}>Ship an order with an NFC tag</button>
          </div>
        </div>
      ) : positions.map((p, idx) => {
        const { buyerId, due, number } = info(p);
        const free = p.amount_cents - p.reserved_cents;
        const left = daysBetween(today, due);
        const pastDue = left !== null && left < 0 && p.receivable_status !== "DEFAULTED";
        // After the due date the bank can still pay it today, for a late surcharge, up to 60 days late.
        const lateOk = pastDue && -left <= 60;
        const canFund = p.bank_backed !== false && free > 0 && p.receivable_status !== "DEFAULTED" && (!pastDue || lateOk);
        const offered = myOffers(p), offeredCents = offered.reduce((t, o) => t + o.amount_cents, 0);
        const toBank = Math.max(0, p.reserved_cents - offeredCents);
        const pendFace = pendingQ.reduce((t, q) => t + q.face_cents, 0);
        const onWay = toBank > 0 && pendFace === toBank ? `${eur(pendingQ.reduce((t, q) => t + q.proceeds_cents, 0))} on its way from the bank (for ${eur(toBank)} of your e-cheque)`
          : `${eur(toBank)} of your e-cheque is with the bank`;
        const offeredTo = offered.length ? name(offered[0].to_id) : null;
        const handoff = !p.level && (offeredCents > 0 || passedOn(p)) ? "Part passed on · can be passed on twice" : handoffLabel(p.level);
        // A bill a customer owes me, not an e-cheque: while she offers to pay it with a piece, say so.
        const billInv = invoices.find((i) => i.receivable_id === p.receivable_id);
        const billOffer = billInv && offers.find((o) => o.pays_invoice_id === billInv.id);
        const canPass = !billOffer && !p.demo_only && debts.length > 0 && free > 0 && (p.level || 0) < MAX_HANDOFFS && p.receivable_status !== "DEFAULTED";
        return (
          <div key={posKey(p)} className={`ccard ${hue(idx)} ${freshPos.has(posKey(p)) ? "arrive" : ""}`}>
            <div className="cc-top gb-ectop"><span>{billOffer ? `Bill ${name(buyerId)} owes you` : `${p.demo_only ? "Demo e-cheque" : "E-cheque"} from ${name(buyerId)}`}</span>{due && !billOffer && <span>Due {shortDay(due)}</span>}</div>
            {number && <div className="gb-ecno">Invoice {number}</div>}
            <div className="cc-hero">{eur(free > 0 ? free : p.amount_cents)}</div>
            <div className="cc-sub">
              {billOffer ? `${name(buyerId)} offered to pay it with a piece of an e-cheque. Accept the offer above.`
                : p.receivable_status === "DEFAULTED" ? "Not paid on time"
                : free === 0 && toBank === 0 && offeredTo ? `Offered to ${offeredTo} to pay their bill`
                : free === 0 ? "Sent to the bank for early payment"
                : pastDue ? `Overdue: ${name(buyerId)} is ${-left} days late`
                : left !== null && left > 0 ? `They pay you in ${left} days` : "They pay you on the due date"}
            </div>
            {clearedOn(p) > 0 && <div className="cc-note">{eur(clearedOn(p))} cleared in a debt circle, no cash moved</div>}
            {toBank > 0 && <div className="cc-note">{onWay}</div>}
            {offeredCents > 0 && <div className="cc-note">{eur(offeredCents)} offered to {offeredTo}, waiting for them to accept</div>}
            {!p.demo_only && !billOffer && handoff && <div className="gb-level"><Chip>{handoff}</Chip></div>}
            {!p.demo_only && orgs?.[buyerId] && <div style={{ marginTop: 6 }}><BuyerBadge org={orgs[buyerId]} /></div>}
            <div className="cc-foot">
              {billOffer ? <Chip tone="wait">Offer waiting for you</Chip>
                : canFund ? <button className="white block" disabled={busy} onClick={() => setSheet({ kind: "getpaid", piece: p, free, buyerId, due, debts })}>{pastDue ? "Don't wait: get it today" : "Get it today"}</button>
                : free === 0 && toBank === 0 && offeredTo ? <Chip tone="wait">Waiting for {offeredTo} to accept</Chip>
                : free === 0 ? <Chip tone="wait">Waiting for the bank</Chip>
                : p.receivable_status === "DEFAULTED" ? <Chip tone="bad">Not paid</Chip>
                : pastDue ? <Chip tone="bad">Overdue</Chip>
                : !canPass ? <Chip>Wait for the due date</Chip> : null}
              {canPass && <button className="ghost block" disabled={busy} onClick={() => setSheet({ kind: "pass", piece: p, free, debts })}>Pay a bill with it</button>}
            </div>
          </div>
        );
      })}

      {debts.length > 0 && <>
        <SectionTitle title="Bills you owe" icon={<ReceiptText size={20} strokeWidth={2.2} />} tone="coral"
          sub={positions.some((p) => p.amount_cents - p.reserved_cents > 0 && (p.level || 0) < MAX_HANDOFFS) ? "Pay with cash, or with part of an e-cheque" : "What you owe your suppliers"}
          pill={`${eur(debts.reduce((t, d) => t + d.owed, 0))} owed`} />
        <div className="ccard white wide gb-bills owe">
          {debts.map((d) => {
            const left = daysBetween(today, d.due_date);
            return (
              <div className="gb-bill" key={d.id}>
                <Avatar org={d.seller_id} name={name(d.seller_id)} />
                <span><b>{name(d.seller_id)}</b><small>Invoice <span className="gb-num">{d.number}</span></small></span>
                <span className="gb-bill-amt"><b>{eur(d.owed)}</b>
                  <small className={left !== null && left < 0 ? "late" : left !== null && left <= 7 ? "soon" : ""}>
                    {left === null ? `Due ${day(d.due_date)}` : left < 0 ? `${-left} days late` : left === 0 ? "Due today" : `Due in ${left} days`}</small></span>
              </div>
            );
          })}
        </div>
      </>}
    </>
  );
}

// What a supplier is offered when a customer passes it part of an e-cheque.
function offerNote(o, orgs, name) {
  if (!o.buyer_id) return "They pay your bill with part of an approved invoice.";
  const b = orgs?.[o.buyer_id];
  const grade = b?.trusted ? " (Bank-approved buyer)" : "";
  const after = o.bank_backed === false ? "Accept, and it is paid to you on the due date." : "Accept, then get it today.";
  const level = o.level ? handoffLabel(o.level) : null;
  return `${eur(o.amount_cents)} of ${name(o.buyer_id)}'s e-cheque${grade}, due ${day(o.due_date)}, passed on by ${name(o.from_id)} to pay the bill they owe you${o.pays_invoice_number ? ` (${o.pays_invoice_number})` : ""}. ${after}${level ? ` ${level}.` : ""}`;
}

// A Bank of Cyprus payment reference. A direct payment (no bank) has only PAYOTO's own id: not shown.
const bankRef = (payment, direct) => (payment && !payment.direct && !direct ? payment.ref || null : null);

// The bank's reason for saying no, or null when it gave none (an older bank screen sent "Declined by the bank").
const realReason = (r) => {
  const t = String(r || "").trim().replace(/\.$/, "");
  return t && !/^declined by the bank$/i.test(t) ? t : null;
};

// "28 Nov" from an event time.
const shortDate = (iso) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

/* ------------------------------------------------------------------ big buyer */

// Ids that showed up after this screen opened, for a few seconds: those cards slide in and glow, so an
// invoice sent from another phone is seen arriving. Nothing is "new" on the first render.
function useArrivals(ids, ms = 9000) {
  const seen = useRef(null);
  const [fresh, setFresh] = useState(() => new Set());
  const key = ids.join("|");
  useEffect(() => {
    if (seen.current === null) { seen.current = new Set(ids); return undefined; }
    const add = ids.filter((id) => !seen.current.has(id));
    if (!add.length) return undefined;
    add.forEach((id) => seen.current.add(id));
    setFresh((f) => new Set([...f, ...add]));
    const t = setTimeout(() => setFresh((f) => { const n = new Set(f); add.forEach((id) => n.delete(id)); return n; }), ms);
    return () => clearTimeout(t);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return fresh;
}

// A banner that drops in from the top while something new has just arrived.
function ArrivalBanner({ title, sub }) {
  return (
    <div className="arrival-banner" role="status">
      <span className="arrival-icon" aria-hidden="true"><i /><i /></span>
      <span className="arrival-txt"><b>{title}</b>{sub && <small>{sub}</small>}</span>
    </div>
  );
}

function BuyerHome({ user, org, invoices, events = [], deliveries = [], run, busy, name, today }) {
  const coming = deliveries.filter((d) => d.buyer_id === org && d.status === "IN_TRANSIT");
  const [prog, setProg] = useState(null);
  useRefreshEvent(() => api(user, "GET", "/programme/me").then(setProg).catch(() => {}));
  const [credit, setCredit] = useState(null); // the invoice the buyer wants more time on
  React.useEffect(() => {
    const load = () => api(user, "GET", "/programme/me").then(setProg).catch(() => {});
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [user]);

  const mine = invoices.filter((i) => i.buyer_id === org);
  const toApprove = mine.filter((i) => i.status === "ISSUED");
  const fresh = useArrivals(toApprove.map((i) => i.id));
  const justIn = toApprove.filter((i) => fresh.has(i.id));
  const open = mine.filter((i) => i.status === "APPROVED" && i.receivable_status !== "DEFAULTED" && (i.open_cents ?? i.amount_cents) > 0)
    .sort((a, b) => a.due_date.localeCompare(b.due_date));
  // Marked as not paid by the bank: still owed, and the bank is collecting it.
  const notPaid = mine.filter((i) => i.receivable_status === "DEFAULTED");
  const notPaidCents = notPaid.reduce((s, i) => s + (i.open_cents ?? i.amount_cents - (i.cleared_cents || 0)), 0);
  // What the bank approved for me: a loan is repaid monthly (the invoice itself shows Paid), more time costs a fee.
  const approved = events.filter((e) => e.type === "credit.approved" && e.payload.buyer_id === org)
    .reduce((m, e) => m.set(e.payload.receivable_id, e.payload), new Map());
  const loans = [...approved.values()].filter((c) => c.kind === "loan" && c.monthly_cents && c.months);
  const moreTime = [...approved.values()].filter((c) => c.kind === "time" && mine.some((i) => i.receivable_id === c.receivable_id && open.includes(i)));
  const loanCents = loans.reduce((s, c) => s + c.monthly_cents * c.months, 0);
  const feeCents = moreTime.reduce((s, c) => s + (c.fee_cents || 0), 0);
  const owe = open.reduce((s, i) => s + (i.open_cents ?? i.amount_cents), 0) + notPaidCents + loanCents + feeCents;
  const lateOnes = open.filter((i) => overdue(i, today));
  const upcoming = open.filter((i) => !overdue(i, today));
  const dueNow = upcoming.filter((i) => today && today >= i.due_date);
  const later = upcoming.filter((i) => !(today && today >= i.due_date));
  const heroSub = notPaid.length ? "Overdue, not paid. Bank of Cyprus is collecting."
    : lateOnes.length ? `Overdue since ${day(lateOnes[0].due_date)}`
    : upcoming[0] ? `Next payment ${day(upcoming[0].due_date)}` : loans.length ? "Loan repayments to Bank of Cyprus" : "All paid up";
  const inProgramme = prog?.status === "ACTIVE";

  // The last payment I made through the bank, and how the bank split it between the holders.
  const mineRcv = new Set(mine.map((i) => i.receivable_id));
  const lastSettle = events.filter((e) => e.type === "settlement.done" && mineRcv.has(e.payload.receivable_id)).pop()?.payload;
  const settledInv = lastSettle && mine.find((i) => i.receivable_id === lastSettle.receivable_id);

  const pay = (i) => run(() => settleAndCheck(user, { receivable_id: i.receivable_id, amount_cents: i.open_cents }, i.id),
    paidToast(i.open_cents, name));

  const card = (i, idx) => {
    const left = daysBetween(today, i.due_date);
    const late = overdue(i, today);
    const payable = canPay(i, today);
    return (
      <div key={i.id} className={`ccard ${late ? "ink" : hue(idx)}`}>
        <div className="cc-top gb-ectop"><span>{name(i.seller_id)}</span><span>{late ? `${-left} days late` : `Due ${shortDay(i.due_date)}`}</span></div>
        <div className="gb-ecno">{i.demo_only ? "Demo invoice" : "Invoice"} {i.number}</div>
        <div className="cc-hero">{eur(i.open_cents ?? i.amount_cents)}</div>
        <div className="cc-sub">{i.demo_only ? "Payment is simulated in PAYOTO." : late ? (payable ? "Overdue. The bank allows a late payment now." : "Overdue. The bank reviews late payments before you can pay.")
          : today && today >= i.due_date ? "Due now" : `You pay in ${left} days`}</div>
        {i.cleared_cents > 0 && <div className="cc-note">Was {eur(i.amount_cents)}: {eur(i.cleared_cents)} cleared in a debt circle, no cash moved</div>}
        {payable && !i.demo_only && i.receivable_id && <PayTo i={i} name={name} />}
        {payable && <div className="cc-foot"><button className="white block" disabled={busy} onClick={() => pay(i)}>{i.demo_only ? "Simulate payment" : late ? "Pay now (late)" : "Pay now"}</button></div>}
        {late && !payable && <div className="cc-foot"><Chip tone="wait">Waiting for the bank</Chip></div>}
        {creditWindow(i, left) && <CreditLink invoice={i} events={events} onOpen={() => setCredit(i)} />}
      </div>
    );
  };

  return (
    <>
      {justIn.length > 0 && <ArrivalBanner title={`New invoice from ${name(justIn[0].seller_id)}`}
        sub={`${eur(justIn[0].amount_cents)} · invoice ${justIn[0].number} · just now`} />}
      <Hero label="You owe" cents={owe} sub={heroSub} />

      {prog && prog.status !== "ACTIVE" && <JoinCard user={user} prog={prog} run={run} busy={busy} />}

      {toApprove.length > 0 && <>
        <SectionTitle title="Needs your OK" />
        {toApprove.map((i) => (
          <ActionCard key={i.id} fresh={fresh.has(i.id)} org={i.seller_id} name={name} title={`${name(i.seller_id)} sent you an invoice`} amount={i.amount_cents}
            note={i.demo_only ? `Demo invoice · Due ${day(i.due_date)}` : inProgramme ? `Approve and it becomes an e-cheque. ${name(i.seller_id)} can then be paid today by Bank of Cyprus. You still pay once, on ${day(i.due_date)}.`
              : `Approve and it becomes an e-cheque. You pay it on ${day(i.due_date)}.`}>
            <button disabled={busy} onClick={() => run(() => api(user, "POST", `/invoices/${i.id}/approve`), approvedToast(i, true, name))}>Approve</button>
          </ActionCard>
        ))}
      </>}

      {coming.map((d) => (
        <div key={d.id} className="ccard white">
          <div className="cc-top"><span>{name(d.seller_id)} is delivering</span><span>{d.order_ref}</span></div>
          <div className="cc-title">Tap the tag on the crates when it arrives</div>
          <div className="cc-sub">You only pay for what you accept.</div>
        </div>
      ))}

      {lastSettle && settledInv && (
        <div className="ccard white wide gb-receipt">
          <div className="cc-top"><span>{settledInv.demo_only ? "Demo payment" : lastSettle.direct ? "You paid directly" : "You paid Bank of Cyprus"}</span><Chip tone="ok">{settledInv.demo_only ? "Simulated" : "Paid"}</Chip></div>
          <div className="cc-hero">{eur(lastSettle.amount_cents)}</div>
          <div className="cc-sub">{settledInv.demo_only ? `Simulated payment for invoice ${settledInv.number}` : <>{lastSettle.payment?.direct ? `Paid once, directly, for ${name(settledInv.seller_id)}'s invoice` : `Paid once to Bank of Cyprus for ${name(settledInv.seller_id)}'s invoice`} {settledInv.number}{bankRef(lastSettle.payment, lastSettle.direct) ? ` · ref ${bankRef(lastSettle.payment, lastSettle.direct)}` : ""}</>}</div>
          <div className="small muted">{settledInv.demo_only ? "Recorded in PAYOTO for this demo." : events.some((e) => e.type === "jinius.mirror_failed" && e.payload.invoice_id === settledInv.id) ? "Paid. Jinius has not been updated yet. Nothing more to pay on this invoice." : "Recorded in Jinius as Paid. Nothing more to pay on this invoice."}</div>
        </div>
      )}

      {loans.map((c) => (
        <div key={`ln${c.request_id}`} className="ccard white wide gb-loan">
          <div className="cc-top"><span>Bank of Cyprus loan</span><Chip tone="ok">Approved</Chip></div>
          <div className="cc-hero">{eur(c.monthly_cents * c.months)}</div>
          <div className="cc-sub">You owe the bank {eur(c.monthly_cents * c.months)} in total: {eur(c.monthly_cents)} a month for {c.months} months.</div>
          <div className="cc-note">Invoice {c.invoice_number} is paid to your supplier{c.reference ? ` · reference ${c.reference}` : ""}.</div>
        </div>
      ))}
      {moreTime.map((c) => (
        <div key={`mt${c.request_id}`} className="ccard white wide gb-loan">
          <div className="cc-top"><span>More time from Bank of Cyprus</span><Chip tone="ok">Approved</Chip></div>
          <div className="cc-hero">{c.new_due_date ? `Pay by ${day(c.new_due_date)}` : "More time"}</div>
          <div className="cc-sub">Invoice {c.invoice_number}: fee {eur(c.fee_cents || 0)}, added to what you owe. Your supplier is already paid.</div>
        </div>
      ))}

      {(notPaid.length > 0 || lateOnes.length > 0) && <SectionTitle title="Overdue" />}
      {notPaid.map((i) => (
        <div key={i.id} className="ccard ink">
          <div className="cc-top gb-ectop"><span>{name(i.seller_id)}</span><span>Not paid</span></div>
          <div className="gb-ecno">Invoice {i.number}</div>
          <div className="cc-hero">{eur(i.amount_cents - (i.cleared_cents || 0))}</div>
          <div className="cc-sub">It was due {day(i.due_date)}. Bank of Cyprus marked it as not paid and is collecting it from you.</div>
          <div className="cc-foot"><Chip tone="bad">Overdue, not paid</Chip></div>
        </div>
      ))}
      {lateOnes.map(card)}

      {dueNow.length > 0 && <><SectionTitle title="Due now" />{dueNow.map(card)}</>}

      {(later.length > 0 || dueNow.length === 0) && <SectionTitle title="Coming up" />}
      {later.length === 0 ? (dueNow.length === 0 &&
        <div className="ccard white wide"><div className="cc-title">Nothing else to pay</div><div className="cc-sub">Invoices you approve show up here.</div></div>
      ) : later.map(card)}
      {credit && <CreditSheet invoice={credit} user={user} run={run} busy={busy} name={name} onClose={() => setCredit(null)} />}
    </>
  );
}

/* ------------------------------------------------------------------ shared pieces */

// A cleared debt circle: the loop drawn live, then one line on what changed for this company.
function ClearedCard({ org, runs, name, when }) {
  const bills = billsFromCircles(runs);
  const mine = bills.filter((b) => b.debtor_id === org || b.creditor_id === org);
  if (!mine.length) return null;
  const oweLess = mine.filter((b) => b.debtor_id === org).reduce((s, b) => s + b.before - b.after, 0);
  const owedLess = mine.filter((b) => b.creditor_id === org).reduce((s, b) => s + b.before - b.after, 0);
  const auto = runs.some((c) => c.by === "payoto-auto");
  return (
    <div className="ccard white wide circle-card">
      <div className="cc-top"><span>{auto ? "Latest circle, cleared automatically" : "Latest circle, cleared"}{when ? ` · ${day(when)}` : ""}</span><Chip tone="ok">No cash moved</Chip></div>
      <Circle org={org} bills={bills} name={name} done />
      <div className="cc-sub">{lessLine(oweLess, owedLess)}</div>
      {runs.length > 0 && <div className="small muted">{runs[0].synthetic ? "Sample history" : "Recorded in Jinius as paid"} · ref {runs.map((c) => c.reference).join(", ")}</div>}
    </div>
  );
}

// A short "this did not happen" card: one line, a chip, one sentence. No big amount.
function NoticeCard({ title, note }) {
  return (
    <div className="ccard white wide gb-notice">
      <div className="cc-top"><span>{title}</span><Chip tone="bad">Declined</Chip></div>
      {note && <div className="cc-sub gb-num">{note}</div>}
    </div>
  );
}

const lessLine = (oweLess, owedLess) => (oweLess && owedLess ? `You owe ${eur(oweLess)} less and are owed ${eur(owedLess)} less.`
  : oweLess ? `You owe ${eur(oweLess)} less.` : `You are owed ${eur(owedLess)} less.`);

// One earlier automatic clearing: a line that opens to its loop.
function EarlierCircle({ c, org, name }) {
  const [open, setOpen] = useState(false);
  const loop = (c.names || []).map((n) => n.replace(/^Magics /, "").replace(/ (Ltd|Services|Flour|Farm)$/, "")).join(" → ");
  const oweLess = c.bills.filter((b) => b.debtor_id === org).reduce((s, b) => s + b.cleared_cents, 0);
  const owedLess = c.bills.filter((b) => b.creditor_id === org).reduce((s, b) => s + b.cleared_cents, 0);
  return (
    <li className={`earlier-circle ${open ? "on" : ""}`}>
      <button type="button" className="earlier-row" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="earlier-dot" aria-hidden="true" />
        <span className="earlier-mid">
          <span className="earlier-date">{shortDay(c.date)}</span>
          <b>{eur(c.debt_removed_cents ?? c.amount_cents * c.bills.length)} debt removed</b><span className="small muted">{loop}</span>
          <span className="ev-caret" aria-hidden="true">›</span>
        </span>
      </button>
      {open && (
        <div className="earlier-body">
          <Circle bills={billsFromCircles([c])} name={name} done />
          {(oweLess || owedLess) ? <div className="cc-sub">{lessLine(oweLess, owedLess)}</div> : null}
          <div className="small muted">Ref {c.reference} · {c.bills.length} bills, {eur(c.amount_cents)} off each</div>
        </div>
      )}
    </li>
  );
}

// The Debt circles tab: the latest circle this company was in, drawn live, then the earlier ones
// PAYOTO cleared by itself (sample history), newest first.
function CirclesPage({ user, org, events, name }) {
  const [earlier, setEarlier] = useState([]);
  useEffect(() => {
    // Sample circles are demo data: the real app shows only circles that really cleared.
    if (!isDemo) { setEarlier([]); return; }
    health().then((h) => (h?.demo_login === false ? [] : api(user, "GET", "/circles/earlier")))
      .then((l) => setEarlier(Array.isArray(l) ? l : [])).catch(() => setEarlier([]));
  }, [user, org]);
  const live = lastClearing(events).filter((c) => (c.bills || []).some((b) => b.debtor_id === org || b.creditor_id === org));
  const latest = live.length ? live : earlier.slice(0, 1);
  const rest = live.length ? earlier : earlier.slice(1);
  return (
    <>
      <Hero label="Debt circles" />
      <div className="circles-intro">When companies owe each other in a loop, PAYOTO clears the loop by itself. Nobody pays, and everyone owes less.</div>
      {latest.length ? <ClearedCard org={org} runs={latest} name={name} when={live.length ? null : latest[0].date} /> : (
        <div className="ccard white wide">
          <div className="cc-title">No debt circles yet</div>
          <div className="cc-sub">PAYOTO checks every time a bill is approved and tells you when one clears.</div>
        </div>
      )}
      {rest.length > 0 && (
        <>
          <SectionTitle title="Earlier circles" count={rest.length} />
          <div className="earlier-log">
            <ul className="earlier-list">{rest.map((c) => <EarlierCircle key={c.reference} c={c} org={org} name={name} />)}</ul>
            <div className="small muted earlier-note">All cleared automatically by PAYOTO, no cash moved. Sample history for the demo.</div>
          </div>
        </>
      )}
    </>
  );
}

function ActionCard({ org, name, title, amount, note, tone, children, fresh }) {
  return (
    <div className={`ccard ${tone === "bad" ? "ink" : "white"} ${fresh ? "arrive" : ""}`}>
      <div className="cc-top"><span>{title}</span>{fresh && <span className="new-tag">Just in</span>}</div>
      <div className="cc-hero">{eur(amount)}</div>
      {note && <div className="cc-sub">{note}</div>}
      {children && <div className="cc-foot">{children}</div>}
    </div>
  );
}

// What approving turns an invoice into, said in the toast.
const approvedToast = (i, eCheque, name) => (eCheque
  ? `Approved: it is now an e-cheque, a promise to pay ${eur(i.amount_cents)} on ${day(i.due_date)}`
  : `Approved: you pay ${name(i.seller_id)} ${eur(i.amount_cents)} on ${day(i.due_date)}`);

// After paying: the bank's split of the money between the holders, from the settlement response.
// Through the bank, who holds pieces of the e-cheque is the bank's business: the payer sees one payment.
// Only a direct payment (no bank) names who was paid, because the payer paid them itself.
const paidToast = (amount, name) => (s) => {
  if (s?.payment?.demo_only) return `Simulated payment of ${eur(amount)} recorded in PAYOTO`;
  const split = s?.payment?.direct ? (s?.allocations || []).filter((a) => a.amount_cents > 0).map((a) => `${holderName(a.holder_id, name)} got ${eur(a.amount_cents)}`).join(", ") : "";
  return `Paid ${eur(amount)}${s?.payment?.direct ? "" : " to Bank of Cyprus"}${split ? `. ${split}` : ""}${bankRef(s?.payment, s?.direct) ? ` (ref ${bankRef(s.payment, s.direct)})` : ""}. ${jiniusLine(s)}`;
};

// The bank's own org is named "Bank" in the demo data: say Bank of Cyprus to a business.
const holderName = (id, name) => (id === "bank" ? "Bank of Cyprus" : name(id));

// What the buyer pays: one payment to the bank. Who holds pieces of the e-cheque stays with the bank.
function PayTo({ i, name }) {
  if (i.bank_backed === false) return <div className="cc-note gb-split"><div>Pay {eur(i.open_cents)} once for {name(i.seller_id)}'s invoice.</div></div>;
  return <div className="cc-note gb-split"><div>Pay Bank of Cyprus {eur(i.open_cents)} once ({name(i.seller_id)}'s invoice).</div></div>;
}

// How a paid invoice was paid: the Bank of Cyprus payment, or a piece of an e-cheque. Both are recorded in Jinius as Paid.
function paidInfo(i, events = []) {
  if (i.status !== "PAID") return null;
  const st = [...events].reverse().find((e) => e.type === "settlement.done" && e.payload.receivable_id === i.receivable_id)?.payload;
  if (st) return { ref: bankRef(st.payment, st.direct), how: st.payment?.direct || st.direct ? "direct" : "bank" };
  if (events.some((e) => e.type === "debt.paid" && e.payload.invoice_id === i.id)) return { ref: null, how: "piece" };
  return null;
}

// Overdue: approved, not paid, past its due date. The buyer can then pay only once the bank allows it.
const overdue = (i, today) => i.status === "APPROVED" && i.open_cents > 0 && today && today > i.due_date;
const canPay = (i, today) => i.status === "APPROVED" && i.open_cents > 0 && today && (today === i.due_date || (today > i.due_date && (i.late_allowed || !i.bank_backed)));

function InvoiceRow({ i, org, name, children, today, open, onToggle, paid, run, fresh }) {
  const incoming = i.seller_id === org;
  const other = incoming ? i.buyer_id : i.seller_id;
  const cleared = i.cleared_cents || 0;
  const [label, tone] = i.status === "PAID" && cleared >= i.amount_cents ? ["Cleared, no cash", "paid"] : INV_STATUS[i.status] || [i.status, ""];
  const tap = !!onToggle;
  const stop = (e) => e.stopPropagation();
  return (
    <div className={`rowc ${tap ? "tap" : ""} ${open ? "on" : ""} ${fresh ? "arrive" : ""}`} {...(tap ? {
      role: "button", tabIndex: 0, "aria-expanded": !!open, onClick: onToggle,
      onKeyDown: (e) => { if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); onToggle(); } },
    } : {})}>
      <span className="well"><Avatar org={other} name={name(other)} /></span>
      <span className="t">{name(other)}</span>
      <span className={`a ${incoming ? "plus" : ""}`}>{incoming ? "+" : "−"}{eur(i.amount_cents)}</span>
      <span className="sub"><Chip tone={tone}>{label}</Chip>{i.demo_only && <Chip>Demo invoice</Chip>}{overdue(i, today) && <Chip tone="bad">Overdue</Chip>}<span className="no">{i.number}</span></span>
      <span className="d">Due {shortDay(i.due_date)}</span>
      {cleared > 0 && <span className="clr">{eur(cleared)} cleared in a debt circle{cleared < i.amount_cents ? ` · ${eur(i.amount_cents - cleared)} left` : ""}</span>}
      {paid && <span className="gb-paidref">{i.demo_only ? "Simulated payment recorded in PAYOTO" : <>{paid.how === "bank" ? <>Paid through Bank of Cyprus{paid.ref ? <>, ref <b>{paid.ref}</b></> : ""}</> : paid.how === "direct" ? "Paid directly" : "Paid with a piece of an e-cheque"} · Recorded in Jinius as Paid</>}</span>}
      {i.external_ref && <span className="jref" title="The invoice in Jinius">Jinius ref
        <button className="link" onClick={(e) => {
          stop(e);
          const copy = async () => { if (!(await copyText(i.external_ref))) throw new Error("Could not copy the Jinius reference. Open the invoice to see it."); return true; };
          if (run) run(copy, "Jinius reference copied"); else copy().catch(() => {});
        }} aria-label={`Copy the Jinius reference ${i.external_ref}`}>copy</button></span>}
      {children && <div className="act" onClick={stop} onKeyDown={stop}>{children}</div>}
    </div>
  );
}

// The details under a current invoice: its lines and sums, dates, Jinius reference and the PDF.
function InvoiceDetail({ i, org, name, user, today, paid }) {
  const sent = i.seller_id === org;
  const other = sent ? i.buyer_id : i.seller_id;
  const lines = Array.isArray(i.lines) ? i.lines : [];
  const issued = i.issue_date || i.issued_at || i.created_at;
  const left = daysBetween(today, i.due_date);
  const [label] = INV_STATUS[i.status] || [i.status];
  const hasSums = i.net_cents !== undefined && i.net_cents !== null;
  return (
    <div className="inv-detail">
      {lines.length > 0 && <LinesTable lines={lines} />}
      <dl className="kv">
        {hasSums && <><dt>Net</dt><dd>{eur(i.net_cents)}</dd><dt>VAT</dt><dd>{eur(i.vat_cents || 0)}</dd></>}
        <dt className={hasSums ? "tot" : ""}>{hasSums ? "Total" : "Amount"}</dt><dd className={hasSums ? "tot" : ""}>{eur(i.amount_cents)}</dd>
        <dt>Invoice</dt><dd>{i.number}</dd>
        <dt>{sent ? "Customer" : "Supplier"}</dt><dd>{name(other)}</dd>
        {issued && <><dt>Issued</dt><dd>{day(issued)}</dd></>}
        <dt>Due</dt><dd>{day(i.due_date)}{left !== null && left > 0 ? ` (in ${left} days)` : ""}</dd>
        <dt>Status</dt><dd>{label}</dd>
        {i.open_cents > 0 && i.open_cents !== i.amount_cents && <><dt>Still open</dt><dd>{eur(i.open_cents)}</dd></>}
        {paid?.ref && <><dt>Bank of Cyprus payment</dt><dd className="mono-dd">{paid.ref}</dd></>}
        {paid && !i.demo_only && <><dt>In Jinius</dt><dd>Recorded as Paid</dd></>}
        {i.external_ref && <><dt>Jinius reference</dt><dd className="mono-dd">{i.external_ref}</dd></>}
      </dl>
      {i.pdf_url && <PdfButton user={user} url={i.pdf_url} number={i.number} />}
    </div>
  );
}

function InvoicesPage({ invoices, events = [], buyer, org, name, user, run, busy, today, onNewInvoice }) {
  const [filter, setFilter] = useState("all");
  const [open, setOpen] = useState(null);
  const list = [...invoices].reverse().filter((i) => filter === "all" || (filter === "in" ? i.seller_id === org : i.buyer_id === org));
  const freshInv = useArrivals(invoices.map((i) => `${i.id}:${i.status}`));
  return (
    <>
      <Hero label="Your invoices" />
      <div className="panel gb-inv">
        <div className="panel-head inv-actions">
          <div className="seg" role="tablist">
            {[["all", "All"], ["in", "Sent"], ["out", "Received"]].map(([k, l]) => (
              <button key={k} role="tab" aria-selected={filter === k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{l}</button>
            ))}
          </div>
          <button className="brand sm" onClick={onNewInvoice}>+ New invoice</button>
        </div>
        {list.length === 0 && <div className="empty">No invoices here.</div>}
        {list.length > 0 && <div className="gb-invhead" aria-hidden="true"><span>Company · invoice</span><span>+ you are owed · − you owe</span></div>}
        {list.map((i) => (
          <React.Fragment key={i.id}>
          <InvoiceRow fresh={freshInv.has(`${i.id}:${i.status}`)} i={i} org={org} name={name} today={today} run={run} paid={paidInfo(i, events)} open={open === i.id} onToggle={() => setOpen(open === i.id ? null : i.id)}>
            {i.buyer_id === org && i.status === "ISSUED" && (
              <button className="brand sm" disabled={busy} onClick={() => run(() => api(user, "POST", `/invoices/${i.id}/approve`), approvedToast(i, buyer, name))}>Approve</button>
            )}
            {i.buyer_id === org && overdue(i, today) && !canPay(i, today) && <span className="muted small">Late: waiting for the bank to allow payment</span>}
            {i.buyer_id === org && canPay(i, today) && (
              <button className="brand sm" disabled={busy} onClick={() => run(() => settleAndCheck(user, { receivable_id: i.receivable_id, amount_cents: i.open_cents }, i.id), paidToast(i.open_cents, name))}>{i.demo_only ? "Simulate payment" : "Pay now"}</button>
            )}
          </InvoiceRow>
          {open === i.id && <InvoiceDetail i={i} org={org} name={name} user={user} today={today} paid={paidInfo(i, events)} />}
          </React.Fragment>
        ))}
      </div>
      <History user={user} org={org} name={name} />
    </>
  );
}

/* ------------------------------------------------------------------ sheets */

// The one-time agreement to assign pieces to the bank, kept per company on this device.
const consentKey = (org) => `payoto.consent.${org}`;
const readConsent = (org) => { try { return localStorage.getItem(consentKey(org)) || null; } catch { return null; } };
const saveConsent = (org, at) => { try { localStorage.setItem(consentKey(org), at); } catch { /* private mode: asks again next time */ } };

function GetPaidSheet({ piece, free, buyerId, due, debts = [], org, user, run, busy, name, onClose, today }) {
  // Suggest keeping enough to pay an open bill. Any amount can be asked for: the bank answers above what is free.
  const keep = debts.length ? Math.min(debts[0].owed, free) : 0;
  const suggested = keep && free > keep ? free - keep : free;
  const [amount, setAmount] = useState(String(suggested / 100));
  const [quote, setQuote] = useState(null);
  const [done, setDone] = useState(null);
  const [review, setReview] = useState(null); // null | "sent" | "gone" (the server has no review endpoint)
  const [agreedAt, setAgreedAt] = useState(() => readConsent(org));
  const [tick, setTick] = useState(false);
  const cents = scaledDecimal(amount, 2) || 0; // "1500,50" works; "1.500,50" is refused, not read as 1.50
  const valid = cents > 0;
  const over = cents > free;
  const quick = [...new Set([Math.round(free / 2 / 100) * 100, suggested, free].filter((c) => c > 0 && c <= free))].sort((a, b) => a - b);
  const askOto = () => {
    window.dispatchEvent(new CustomEvent("payoto:ask-oto", { detail: {
      question: `Should I get paid early on my ${eur(piece.amount_cents)} e-cheque from ${name(buyerId)}${due ? ` due ${day(due)}` : ""}?` } }));
    onClose();
  };
  const ask = async () => {
    const q = await run(async () => {
      try {
        return await api(user, "POST", `/receivables/${piece.receivable_id}/quote`, { amount_cents: cents });
      } catch (e) {
        // The bank's own refusal (for example more than is free): shown as its answer, not a toast.
        if (e.status === 409 || e.status === 422) return { refused: true, verdict: "REJECT", face_cents: cents,
          reasons: [String(e.message).replace(/\.?$/, "."),over ? `You asked for ${eur(cents)}, ${eur(cents - free)} more than the ${eur(free)} free on this e-cheque.` : null].filter(Boolean) };
        throw e;
      }
    });
    if (q) setQuote(q);
  };
  const needConsent = !agreedAt;

  if (done)
    return (
      <Sheet title="" onClose={onClose}>
        <div className="done">
          <div className="ping">✓</div>
          <h2>Sent to the bank</h2>
          <div className="muted">You'll get <b>{eur(done.proceeds_cents)}</b> as soon as Bank of Cyprus approves it.</div>
          <button className="brand lg" onClick={onClose}>Done</button>
        </div>
      </Sheet>
    );

  return (
    <Sheet title="Get paid now" onClose={onClose}>
      <div className="muted">E-cheque from <b style={{ color: "var(--ink)" }}>{name(buyerId)}</b>{due ? `, due ${day(due)}` : ""}. Up to {eur(free)} available.</div>
      {due && today && today > due && <div className="late-note">The due date has passed. The bank can still pay you today and collect from {name(buyerId)} later; the price includes a late surcharge.</div>}
      <button className="link gb-askoto" onClick={askOto}>Ask OTO first</button>
      {!quote ? (
        <>
          <label>How much do you want today?
            <input className="money-in" value={amount} inputMode="decimal" autoFocus onChange={(e) => setAmount(e.target.value)} aria-label="Amount in euro" />
          </label>
          <div className="quick">
            {quick.map((c) => <button key={c} className={c === cents ? "on" : ""} onClick={() => setAmount(String(c / 100))}>{c === free ? `All ${eur(c)}` : eur(c)}</button>)}
          </div>
          {!valid && <div className="small" style={{ color: "#b4231a", fontWeight: 700 }}>Type an amount.</div>}
          {valid && !over && debts.length > 0 && cents < free && (
            <div className="small muted">{eur(cents)} leaves {eur(free - cents)}{free - cents >= debts[0].owed ? ` to pay ${name(debts[0].seller_id)}` : ` towards the ${eur(debts[0].owed)} you owe ${name(debts[0].seller_id)}`}.</div>
          )}
          {valid && !over && debts.length > 0 && cents === free && (
            <div className="small gb-hint">This leaves nothing for your {eur(debts[0].owed)} bill to {name(debts[0].seller_id)}. You can still pay that bill with another e-cheque or from your account.</div>
          )}
          {valid && over && <div className="small gb-hint">That is {eur(cents - free)} more than the {eur(free)} available. You can still ask: the bank decides.</div>}
          <button className="brand lg" disabled={busy || !valid} onClick={ask}>See my offer</button>
        </>
      ) : (
        <>
          <div className={`offer ${quote.verdict === "ELIGIBLE" ? "" : "no"}`}>
            <div className="small" style={{ fontWeight: 800, opacity: 0.9 }}>{quote.verdict === "ELIGIBLE" ? "YOU GET TODAY" : quote.refused ? `${eur(quote.face_cents)} ASKED` : "NO OFFER"}</div>
            <div className="cc-hero">{quote.verdict === "ELIGIBLE" ? eur(quote.proceeds_cents) : quote.refused ? "Refused" : "Not today"}</div>
            <div><VerdictBadge verdict={quote.verdict} />{quote.refused && <span className="gb-by"> by Bank of Cyprus</span>}</div>
          </div>
          {!quote.refused && <PriceStory quote={quote} note={`Priced on ${name(buyerId)}, not on ${name(org)}.`} />}
          {quote.verdict === "ELIGIBLE" ? (
            <dl className="kv">
              <dt>E-cheque amount</dt><dd>{eur(quote.face_cents)}</dd>
              <dt>Cost</dt><dd>{eur(quote.discount_cents)}</dd>
              <dt>Rate</dt><dd>{pct(quote.rate_bps)} a year</dd>
              {quote.after_due ? <>
                <dt>Overdue by</dt><dd>{quote.days_overdue} days</dd>
                <dt>Priced for</dt><dd>{quote.days} more days</dd>
              </> : <><dt>Days to due date</dt><dd>{quote.days}</dd></>}
            </dl>
          ) : <ul className="reasons">{(quote.reasons || []).map((r) => <li key={r}>{r}</li>)}</ul>}
          {quote.verdict === "REVIEW_REQUIRED" && !quote.refused && review !== "gone" && (review === "sent"
            ? <Chip tone="wait">Sent to the bank for review</Chip>
            : <button className="out" disabled={busy} onClick={async () => {
              try { await api(user, "POST", `/quotes/${quote.id}/review`); setReview("sent"); }
              catch (e) { if (e.status === 404) setReview("gone"); else await run(() => { throw e; }); }
            }}>Ask the bank to review</button>)}
          {!quote.refused && (
            <Details label="Why this price">
              <RateParts quote={quote} />
              <Decision verdict={quote.verdict} reasons={quote.reasons} data={quote.decision_data} forSeller />
            </Details>
          )}
          {quote.verdict === "ELIGIBLE" && (needConsent ? (
            <label className="gb-consent">
              <input type="checkbox" checked={tick} onChange={(e) => setTick(e.target.checked)} />
              <span>I agree to assign this part of the e-cheque to Bank of Cyprus</span>
            </label>
          ) : <div className="small muted gb-agreed">You agreed to assign pieces to the bank on {day(agreedAt)}.</div>)}
          <div className="row">
            {quote.verdict === "ELIGIBLE" && <button className="brand lg" disabled={busy || (needConsent && !tick)} onClick={async () => {
              const q = await run(() => api(user, "POST", `/quotes/${quote.id}/confirm`));
              if (q) {
                if (needConsent) { const at = new Date().toISOString().slice(0, 10); saveConsent(org, at); setAgreedAt(at); }
                setDone(quote);
              }
            }}>Get {eur(quote.proceeds_cents)}</button>}
            <button className="out" style={{ color: "var(--ink)" }} onClick={() => setQuote(null)}>Change amount</button>
          </div>
        </>
      )}
    </Sheet>
  );
}

function PassSheet({ piece, free, debts, user, run, busy, name, onClose }) {
  const [pick, setPick] = useState(debts[0]?.id);
  const debt = debts.find((d) => d.id === pick) || debts[0];
  const amt = debt ? Math.min(debt.owed, free) : 0;
  return (
    <Sheet title="Pay a bill with it" onClose={onClose}>
      <div className="muted">Pass part of your e-cheque to a supplier you owe. They get paid on the same due date, or early by the bank.</div>
      <label>Bill
        <select value={pick} onChange={(e) => setPick(e.target.value)}>
          {debts.map((d) => <option key={d.id} value={d.id}>{name(d.seller_id)} · {eur(d.owed)}</option>)}
        </select>
      </label>
      {debt && <div className="small muted gb-num">Due {day(debt.due_date)} · invoice {debt.number}</div>}
      <div className="offer"><div className="small" style={{ fontWeight: 800 }}>YOU PASS ON</div><div className="cc-hero">{eur(amt)}</div><div>to {name(debt?.seller_id)}</div></div>
      <div className="gb-handoff">
        <b>Hand-off {(piece.level || 0) + 1} of {MAX_HANDOFFS}</b>
        <span>{(piece.level || 0) + 1 < MAX_HANDOFFS ? "Your supplier can pass it on once more." : "Your supplier cannot pass it on again."}</span>
      </div>
      <button className="brand lg" disabled={busy || !amt} onClick={async () => {
        const r = await run(() => api(user, "POST", `/receivables/${piece.receivable_id}/assignments`,
          { to_id: debt.seller_id, amount_cents: amt, pays_invoice_id: debt.id, payable_ref: `invoice ${debt.number}` }),
          `Passed ${eur(amt)} of the e-cheque to ${name(debt.seller_id)}. They need to accept it.`);
        if (r) onClose();
      }}>Pass {eur(amt)} of the e-cheque</button>
    </Sheet>
  );
}

// A new number after a refused repeat: INV-123456 -> INV-123457, ABC -> ABC-2.
const nextNumber = (n) => {
  const m = String(n).match(/^(.*?)(\d+)$/);
  if (!m) return `${n}-2`;
  return m[1] + String(Number(m[2]) + 1).padStart(m[2].length, "0");
};

// On today's backend an invoice takes only a total: FastAPI then says amount_cents is missing.
const needsAmount = (e) => e?.status === 422 && !e.code && Array.isArray(e.detail)
  && e.detail.some((d) => (d.loc || []).includes("amount_cents"));

const MAX_INVOICE_TERMS = 365;
const datePlus = (date, days) => {
  if (!date) return "";
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
};

function NewInvoiceSheet({ user, org, orgs, run, busy, today, onClose, onShip }) {
  const customers = Object.values(orgs).filter((o) => o.org_id !== org && o.kind !== "bank");
  // Health supplies the live app clock even when the numbering route is unavailable.
  const [win, setWin] = useState(null);
  const invoiceToday = today || win?.today;
  const currentWindow = win?.today === invoiceToday ? win : null;
  const minDue = currentWindow?.min_due_date || datePlus(invoiceToday, 1);
  const maxDue = currentWindow?.max_due_date || datePlus(invoiceToday, MAX_INVOICE_TERMS);
  // The guided demo fills in the story: Eleni invoices the supermarket EUR 8,000; the mill bills Eleni EUR 3,000.
  const story = isDemo ? (org === "biz_mill" ? { to: "biz_bakery", days: 30, line: { description: "Flour", qty: "1", unit: "Pieces", price: "3000.00", vat: "None" } }
    : org === "biz_bakery" ? { to: "biz_market", days: 60, line: { description: "Bread crates", qty: "50", unit: "Boxes", price: "160.00", vat: "None" } } : null) : null;
  const defaultCustomer = story?.to || (org === "biz_mill" ? "biz_bakery" : customers.find((c) => c.kind === "buyer")?.org_id) || customers[0]?.org_id || "";
  const [selectedCustomer, setTo] = useState(null);
  const to = selectedCustomer ?? defaultCustomer;
  const channel = orgs[to]?.invoice_channel;
  const [rows, setRows] = useState(() => [blankLine(story?.line || {})]);
  // Quick terms follow the demo clock. A date entered by hand stays as entered.
  const [dueChoice, setDueChoice] = useState(story?.days || 60);
  const due = typeof dueChoice === "number" ? datePlus(invoiceToday, dueChoice) : dueChoice;
  const [number, setNumber] = useState("");
  const typedNumber = React.useRef(false);
  React.useEffect(() => {
    let active = true;
    api(user, "GET", "/invoices/next-number").then((w) => {
      if (!active) return;
      setWin(w);
      if (!typedNumber.current && w?.number) setNumber(w.number);
    }).catch(() => { if (active && !typedNumber.current) setNumber(`INV-${Date.now().toString().slice(-6)}`); });
    return () => { active = false; };
  }, [user]);

  // Saved formats. null: this server has none (404 or any error), so the feature stays hidden.
  const [tpls, setTpls] = useState(undefined);
  const [pick, setPick] = useState("");
  const [saving, setSaving] = useState(null); // the name being typed, or null
  const [manage, setManage] = useState(false);
  React.useEffect(() => {
    api(user, "GET", "/invoice-templates").then((l) => setTpls(Array.isArray(l) ? l : null)).catch(() => setTpls(null));
  }, [user]);
  const applyTpl = (id) => {
    setPick(id);
    const t = tpls?.find((x) => x.id === id);
    if (!t) return;
    if (t.buyer_id && customers.some((c) => c.org_id === t.buyer_id)) setTo(t.buyer_id);
    if (t.terms_days > 0) setDueChoice(t.terms_days);
    if (t.lines?.length) setRows(t.lines.map(fromLine));
  };
  const terms = daysBetween(invoiceToday, due);
  const amounts = readInvoiceLines(rows);
  const { lines, total } = amounts;
  const canSaveFormat = !!lines?.length;
  const saveTpl = async () => {
    const nm = saving.trim();
    const t = await run(() => api(user, "POST", "/invoice-templates", { name: nm, buyer_id: to, ...(terms > 0 && terms <= MAX_INVOICE_TERMS ? { terms_days: terms } : {}), lines }),
      `Saved the format "${nm}"`);
    if (t) { setTpls([...(tpls || []), t]); setPick(t.id || ""); setSaving(null); }
  };
  const delTpl = async (t) => {
    const r = await run(() => api(user, "DELETE", `/invoice-templates/${t.id}`), `Deleted the format "${t.name}"`);
    if (r) { setTpls(tpls.filter((x) => x.id !== t.id)); if (pick === t.id) setPick(""); }
  };

  const dateProblem = !invoiceToday ? null
    : !due ? "Enter a due date."
    : due < minDue ? `Choose a due date on or after ${day(minDue)}.`
    : due > maxDue ? `Choose a due date on or before ${day(maxDue)}.` : null;
  const ready = invoiceToday && !dateProblem && total > 0 && to && channel !== "unavailable" && number.trim();

  const [dupNote, setDupNote] = useState(null);
  const send = async () => {
    const base = { number, buyer_id: to, due_date: due };
    setDupNote(null);
    try {
      try {
        return await api(user, "POST", "/invoices", { ...base, lines });
      } catch (e) {
        if (needsAmount(e)) return await api(user, "POST", "/invoices", { ...base, amount_cents: total });
        throw e;
      }
    } catch (e) {
      // The number was used before (Jinius refuses repeats): fill in a fresh one, say so, send nothing.
      if (e.code === "DUPLICATE_NUMBER" || e.code === "DUPLICATE_INVOICE_NUMBER") {
        const fresh = e.suggested || nextNumber(number);
        setNumber(fresh);
        const msg = `You already used invoice number ${number}. Try ${fresh}: it is filled in for you.`;
        setDupNote(msg);
        throw new Error(msg);
      }
      throw e;
    }
  };

  return (
    <Sheet title="New invoice" onClose={onClose} wide>
      <div className="invoice-details">
        <div className="inv-field invoice-customer">
          <label>Customer
            <select value={to} onChange={(e) => setTo(e.target.value)}>
              {customers.map((c) => <option key={c.org_id} value={c.org_id}>{c.name}{c.invoice_channel === "demo" ? " · Demo only" : ""}</option>)}
            </select>
          </label>
          {channel === "demo" ? <span className="muted small">Demo only. Approval and payment stay in PAYOTO.</span>
            : channel === "unavailable" ? <span className="invoice-error">Both companies need a Jinius sandbox account.</span>
            : orgs[to]?.trusted && <span className="gb-custnote">Bank-approved buyer</span>}
        </div>
        <div className="inv-field">
          <label>Invoice number<input value={number} placeholder="Numbering…" aria-describedby={dupNote ? "invoice-number-note" : undefined}
            onChange={(e) => { typedNumber.current = true; setNumber(e.target.value); setDupNote(null); }} /></label>
          {dupNote && <div className="invoice-error" id="invoice-number-note" role="status">{dupNote}</div>}
        </div>
        <div className="inv-field">
          <label>Due date<input type="date" value={due} min={minDue} max={maxDue} disabled={!invoiceToday}
            aria-invalid={!!dateProblem} aria-describedby="invoice-date-note" onChange={(e) => setDueChoice(e.target.value)} /></label>
        </div>
        <div className="inv-field invoice-terms">
          <div className="quick" role="group" aria-label="Payment terms">{[30, 60, 90].map((n) => (
            <button key={n} type="button" className={terms === n ? "on" : ""} aria-pressed={terms === n}
              disabled={!invoiceToday} onClick={() => setDueChoice(n)}>{n} days</button>
          ))}</div>
          <div id="invoice-date-note" className={dateProblem ? "invoice-error" : "muted small"} role="status">
            {dateProblem || (invoiceToday ? `App date ${day(invoiceToday)}` : "Loading the app date…")}
          </div>
        </div>
        {tpls?.length > 0 && (
          <label className="invoice-format">Saved format
            <select value={pick} onChange={(e) => applyTpl(e.target.value)}>
              <option value="">Choose a format</option>
              {tpls.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </label>
        )}
      </div>

      <LinesEditor rows={rows} setRows={setRows} amounts={amounts} />

      <div className="invoice-submit">
        <button className="brand lg" disabled={busy || !ready} onClick={async () => {
          const r = await run(send, (invoice) => `${invoice.demo_only ? "Demo invoice" : "Invoice"} ${number} sent to ${orgs[to]?.name || to}`);
          if (r) onClose();
        }}>Send {total > 0 ? eur(total) : "invoice"}</button>
        {channel !== "unavailable" && <span className="muted small">{channel === "demo" ? "Sent in PAYOTO for demo approval." : "Sent through Jinius for customer approval."}</span>}
      </div>

      {tpls && (
        <div className="tpl">
          {saving === null ? (
            <div className="tpl-links">
              <button className="link" disabled={!canSaveFormat} onClick={() => setSaving("")}>Save as a format</button>
              {tpls.length > 0 && <button className="link" aria-expanded={manage} onClick={() => setManage(!manage)}>{manage ? "Done" : "Manage formats"}</button>}
            </div>
          ) : (
            <div className="tpl-save">
              <label style={{ flex: 1 }}>Format name
                <input value={saving} autoFocus placeholder={`e.g. ${orgs[to]?.name || "Weekly"} order`} onChange={(e) => setSaving(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" && saving.trim() && canSaveFormat && !busy) saveTpl(); }} />
              </label>
              <button className="brand sm" disabled={busy || !saving.trim() || !canSaveFormat} onClick={saveTpl}>Save</button>
              <button className="out sm" onClick={() => setSaving(null)}>Cancel</button>
            </div>
          )}
          {manage && tpls.length > 0 && (
            <ul className="tpl-list">
              {tpls.map((t) => (
                <li key={t.id}>
                  <span><b>{t.name}</b><small>{[t.buyer_id && (orgs[t.buyer_id]?.name || t.buyer_id), t.terms_days && `${t.terms_days} days`, `${t.lines?.length || 0} line${t.lines?.length === 1 ? "" : "s"}`].filter(Boolean).join(" · ")}</small></span>
                  <button className="out sm" disabled={busy} onClick={() => delTpl(t)} aria-label={`Delete the format ${t.name}`}>Delete</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {onShip && <button className="link invoice-ship" onClick={onShip}>Ship with an NFC tag</button>}
    </Sheet>
  );
}

