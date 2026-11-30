import React, { useEffect, useState } from "react";
import { api, day, eur, pct, short } from "./api.js";
import Buyers from "./Buyers.jsx";
import Decision, { Details, VerdictBadge, LATE_OFF, modelOff } from "./Decision.jsx";
import { Avatar, Chip, Hero, SectionTitle, bankPieces, bankSources, hue, owner, shares, shortDay, useRefreshEvent } from "./ui.jsx";
import Trust from "./Trust.jsx";
import Circle, { billsFromCircles, lastClearing } from "./Circle.jsx";
import { CreditRequests } from "./BuyerCredit.jsx";
import { lineSummary } from "./InvoiceLines.jsx";
import { RateParts } from "./Business.jsx";

// The AI late-payment risk the decision used, as one chip on the request card.
const RISK = { low: ["Low", "ok"], medium: ["Medium", "wait"], high: ["High", "bad"] };
function RiskChip({ data }) {
  const ml = data?.lateness_model;
  if (!ml) return null;
  if (modelOff(ml)) return <Chip tone="wait">{LATE_OFF}</Chip>;
  if (ml.error) return <Chip tone="wait">AI late-payment risk: not checked</Chip>;
  const [word, tone] = RISK[ml.risk] || [null, "wait"];
  const score = typeof ml.score === "number" ? `${(ml.score * 100).toFixed(1)}%` : null;
  if (!word && !score) return null;
  return <Chip tone={tone}>AI late-payment risk: {[word, score].filter(Boolean).join(" · ")}</Chip>;
}

// The price of a request in one place, open on the card: the rate and what it is made of.
function PriceInline({ q }) {
  const parts = RateParts({ quote: q });
  return (
    <div className="bank-price">
      {parts || <div className="small">Rate {pct(q.rate_bps)} a year · the bank earns {eur(q.discount_cents)}</div>}
      <div className="bank-price-chips"><RiskChip data={q.decision_data} /></div>
    </div>
  );
}

// "Hand-off 1 of 2": how many times a piece was passed on. The bank's piece was bought, not handed on.
function handOff(c) {
  if (c.holder_id === "bank") return "Bought by the bank";
  if (!c.level) return "First holder";
  return `Handed on: ${c.level} of 2`;
}

// What the invoice behind a funding request was for, when it has lines.
function InvoiceLinesNote({ q, invoices }) {
  const inv = invoices.find((i) => i.id === q.invoice_id) || invoices.find((i) => i.receivable_id === q.receivable_id);
  const lines = q.lines || inv?.lines;
  if (!lines?.length) return null;
  const vat = inv?.vat_cents;
  return (
    <div className="small lines-note">
      Invoice {inv?.number || q.invoice_number || ""}: {lineSummary(lines)}
      {inv?.net_cents !== undefined && inv?.net_cents !== null ? ` · net ${eur(inv.net_cents)}${vat ? `, VAT ${eur(vat)}` : ", no VAT"}` : ""}
    </div>
  );
}

// Decline a request to be paid early. The reason is optional: typed, it is shown to the business; left
// empty, the business sees only that the bank said no.
function DeclineButton({ q, user, run, disabled }) {
  const [open, setOpen] = useState(false);
  const [why, setWhy] = useState("");
  const send = () => run(() => api(user, "POST", `/bank/funding/${q.quote_id}/decline`, why.trim() ? { reason: why.trim() } : {}),
    `Declined ${q.holder_name}'s request${why.trim() ? "" : " (no reason given)"}`);
  if (!open) return <button className="out" disabled={disabled} onClick={() => setOpen(true)}>Decline</button>;
  return (
    <div className="decline-box">
      <label>Reason for {q.holder_name} (optional)
        <input value={why} maxLength={300} autoFocus placeholder="e.g. The buyer is paying late this quarter" onChange={(e) => setWhy(e.target.value)} />
      </label>
      <div className="row">
        <button className="out" disabled={disabled} onClick={send}>Decline</button>
        <button className="out" onClick={() => { setOpen(false); setWhy(""); }}>Cancel</button>
      </div>
    </div>
  );
}

export default function Bank({ user, page, setPage, orgs = {}, run, busy, name, events, deliveries = [], invoices = [] }) {
  const [ov, setOv] = useState(null);
  const [queue, setQueue] = useState([]);
  const [claims, setClaims] = useState([]);
  const [overdue, setOverdue] = useState([]);
  const [circles, setCircles] = useState({ circles: [] });
  const [accounts, setAccounts] = useState(null);
  const [impact, setImpact] = useState(null);
  const canAct = user === "u_bank_operator";
  const loadRef = React.useRef(null);
  // A presenter control that keeps the bank account open: read everything again straight away.
  useRefreshEvent(() => { loadRef.current?.(); if (page === "accounts") api(user, "GET", "/bank/accounts").then(setAccounts).catch(() => {}); });

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const [o, q, c, k, d] = await Promise.all([
          api(user, "GET", "/bank/overview"), api(user, "GET", "/bank/funding-queue"), api(user, "GET", "/bank/claims"),
          api(user, "GET", "/bank/clearing"), api(user, "GET", "/bank/overdue"),
        ]);
        if (alive) { setOv(o); setQueue(q); setClaims(c); setCircles(k); setOverdue(d); }
        api(user, "GET", "/bank/impact").then((x) => { if (alive) setImpact(x); }).catch(() => {});
      } catch { /* the shell shows errors from actions */ }
    };
    loadRef.current = load;
    load();
    const t = setInterval(load, 2500);
    return () => { alive = false; loadRef.current = null; clearInterval(t); };
  }, [user]);

  useEffect(() => {
    if (page === "accounts") api(user, "GET", "/bank/accounts").then(setAccounts).catch(() => setAccounts([]));
  }, [page, user]);

  if (page === "buyers") return <Buyers user={user} canAct={canAct} run={run} busy={busy} />;

  if (page === "holders") {
    // An e-cheque marked as not paid is closed: it is a loss for the bank, not an open piece.
    const gone = new Set(overdue.filter((d) => d.status !== "OPEN").map((d) => d.receivable_id));
    const open = claims.filter((c) => !gone.has(c.receivable_id));
    const byCheque = [...new Set(open.map((c) => c.receivable_id))].map((r) => ({ id: r, pieces: open.filter((c) => c.receivable_id === r) }));
    return (
      <>
        <Hero label="Open e-cheques" cents={open.reduce((s, c) => s + c.amount_cents, 0)}
          sub={`${byCheque.length} e-cheque${byCheque.length === 1 ? "" : "s"} in ${open.length} piece${open.length === 1 ? "" : "s"}`} />
        {open.length === 0 && <div className="panel"><div className="empty">No open e-cheques.{gone.size ? " E-cheques marked as not paid are on Home." : ""}</div></div>}
        {byCheque.map(({ id, pieces }) => {
          const first = pieces[0];
          const inv = invoices.find((x) => x.id === first.invoice_id);
          const total = pieces.reduce((s, c) => s + c.amount_cents, 0);
          const pct100 = shares(pieces.map((c) => c.amount_cents));
          // Who sold each of the bank's pieces to it, matched to the payouts in order.
          const bankPos = pieces.filter((c) => c.holder_id === "bank");
          const sold = bankSources(events, id, bankPos);
          const soldBy = (c) => {
            const ps = sold[bankPos.indexOf(c)] || [];
            if (ps.length) return `Bought from ${[...new Set(ps.map((x) => name(x.holder_id)))].join(" and ")}`;
            return !c.level && inv?.seller_id ? `Bought from ${name(inv.seller_id)}` : "Bought by the bank";
          };
          return (
            <div className="panel holders" key={id}>
              <div className="panel-head">
                <h2>{inv?.number ? `Invoice ${inv.number}` : "E-cheque"} · {eur(total)}</h2>
                <span className="small muted">{name(first.buyer_id)} pays on {shortDay(first.due_date)} · {first.days_to_due} days</span>
              </div>
              {pieces.map((c, k) => {
                const holder = c.holder_id === "bank" ? "Bank of Cyprus" : (name(c.holder_id) || c.holder_name);
                return (
                  <div className="rowc" key={c.position_id}>
                    <span className="well"><Avatar org={c.holder_id} name={holder} /></span>
                    <span className="t">{holder}</span>
                    <span className="a">{eur(c.amount_cents)}</span>
                    <span className="small" style={{ color: "var(--muted)", fontWeight: 700 }}>
                      {c.holder_id === "bank" ? soldBy(c) : handOff(c)}{c.reserved_cents > 0 ? ` · ${eur(c.reserved_cents)} waiting for the bank` : ""}
                    </span>
                    <span className="d">{pct100[k]}%</span>
                  </div>
                );
              })}
            </div>
          );
        })}
      </>
    );
  }

  if (page === "accounts")
    return (
      <>
        <Hero label="Bank of Cyprus balances" cents={(accounts || []).reduce((s, a) => s + (a.available_cents || 0), 0)}
          sub={accounts?.[0]?.source === "MOCK" ? "Practice balances, not a real bank. They move with each payment." : "Sandbox balances, as the Bank of Cyprus sandbox reports them. Test money only."} />
        <div className="panel">
                    {!accounts && <div className="empty">Loading…</div>}
          {accounts?.map((a) => (
            <div className="rowc" key={a.org_id}>
              <span className="well"><Avatar org={a.org_id} name={a.name} /></span>
              <span className="t">{a.name}</span>
              <span className="a">{eur(a.available_cents)}</span>
              <span className="mono" style={{ color: "var(--muted)" }}>{a.account_id}</span>
            </div>
          ))}
        </div>
      </>
    );

  const applied = [...new Set(events.filter((e) => e.type === "programme.applied").map((e) => e.payload.buyer_id))]
    .filter((b) => {
      const last = Math.max(...events.filter((y) => y.type === "programme.applied" && y.payload.buyer_id === b).map((y) => y.seq));
      return !events.some((x) => ["programme.offered", "programme.declined"].includes(x.type) && x.payload.buyer_id === b && x.seq > last);
    });
  const openOverdue = overdue.filter((d) => d.status === "OPEN");
  const held = deliveries.filter((d) => d.status === "REVIEW_REQUIRED");
  void openOverdue;
  // The latest debt circle run, shown once there is nothing left to cancel.
  const done = lastClearing(events);
  const doneBills = billsFromCircles(done);
  const doneAuto = done.some((c) => c.by === "payoto-auto");
  const doneOrgs = [...new Set(doneBills.flatMap((b) => [b.debtor_id, b.creditor_id]))].map(name);
  const doneNames = doneOrgs.length > 1 ? `${doneOrgs.slice(0, -1).join(", ")} and ${doneOrgs[doneOrgs.length - 1]}` : doneOrgs.join("");

  const reviewQ = queue.filter((q) => q.needs_review);
  // Debt removed over all bills: the backend's number when present, else from the bills' before/after.
  const allCleared = (events || []).filter((e) => e.type === "clearing.done");
  const removedAll = impact?.debt_removed_cents ?? (allCleared.length
    ? billsFromCircles(allCleared.map((e) => e.payload)).reduce((s, b) => s + b.before - b.after, 0) : impact?.cleared_cents ?? 0);
  const previewRemoved = circles.debt_removed_cents ?? circles.total_cleared_cents;
  // Everything that needs the bank, in plain words, for the hero line.
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  const lateOpen = overdue.filter((d) => d.status === "OPEN");
  const needs = [
    queue.length > reviewQ.length && plural(queue.length - reviewQ.length, "request to pay", "requests to pay"),
    reviewQ.length && plural(reviewQ.length, "request to review", "requests to review"),
    lateOpen.length && plural(lateOpen.length, "late payment", "late payments"),
    held.length && plural(held.length, "held delivery", "held deliveries"),
    applied.length && plural(applied.length, "buyer to review", "buyers to review"),
    circles.circles.length && "a debt circle",
  ].filter(Boolean);
  const needLine = needs.length
    ? `Needs you: ${needs.length > 1 ? `${needs.slice(0, -1).join(", ")} and ${needs[needs.length - 1]}` : needs[0]}`
    : "Nothing needs you right now";
  const paidOut = ov?.cash_paid_out_cents ?? impact?.cash_paid_out_cents ?? impact?.paid_early_cents ?? 0;

  // The bank's own share of what buyers owe, and what is in default.
  const bankHeld = claims.filter((c) => c.holder_id === "bank");
  const owedToBank = ov?.owed_to_bank_cents ?? bankHeld.reduce((s, c) => s + c.amount_cents, 0);
  const notPaid = ov?.in_default_bank_cents ?? overdue.filter((d) => d.status !== "OPEN").reduce((s, d) => s + (d.bank_owed_cents || 0), 0);
  // Pieces still open, by holder. After a default the e-cheque is closed, so it is not counted here.
  const defaulted = new Set(overdue.filter((d) => d.status !== "OPEN").map((d) => d.receivable_id));
  const openClaims = claims.filter((c) => !defaulted.has(c.receivable_id));
  const openCount = ov?.open_receivables ?? new Set(openClaims.map((c) => c.receivable_id)).size;
  const byHolder = openCount ? Object.entries(openClaims.reduce((m, c) => ({ ...m, [c.holder_id]: (m[c.holder_id] || 0) + 1 }), {}))
    .map(([h, n]) => `${h === "bank" ? "Bank of Cyprus" : name(h)} ${n}`).join(", ") : "";
  const facePaid = ov?.face_bought_cents ?? (events || []).filter((e) => e.type === "funding.confirmed").reduce((s, e) => s + (e.payload.face_cents || 0), 0);

  // The latest payment by a buyer: who paid, which pieces closed, what the bank earned.
  const lastSettle = [...(events || [])].reverse().find((e) => e.type === "settlement.done" && !e.payload?.demo_only);
  const settleCard = lastSettle && !(events || []).some((e) => e.type === "invoice.approved" && e.seq > lastSettle.seq) ? (() => {
    const p = lastSettle.payload || {};
    const inv = invoices.find((x) => x.receivable_id === p.receivable_id);
    const bankAlloc = (p.allocations || []).find((a) => a.holder_id === "bank");
    const pieces = bankPieces(events, p.receivable_id, bankAlloc?.amount_cents, p.bank_pieces);
    const earned = pieces.reduce((s, x) => s + ((x.face_cents || 0) - (x.proceeds_cents || 0)), 0);
    const parts = pieces.length ? pieces.map((x) => `${owner(name(x.holder_id))}'s ${eur(x.face_cents)}`)
      : (p.allocations || []).map((a) => `${a.holder_id === "bank" ? "the bank's" : `${owner(name(a.holder_id))}'s`} ${eur(a.amount_cents)}`);
    return { p, buyer: inv ? name(inv.buyer_id) : "the buyer", parts, earned, pieces };
  })() : null;

  // A held delivery's reason, said the way a person checks it.
  const flagText = (d, f) => {
    if (f.code !== "IMPLAUSIBLE_TRANSIT") return f.message;
    const took = d.received_at && d.activated_at ? Math.max(0, Math.round((Date.parse(d.received_at) - Date.parse(d.activated_at)) / 60000)) : null;
    const need = (f.message.match(/at least (\d+) min/) || [])[1];
    return `The buyer confirmed ${took ?? "a few"} min after the truck left${d.from_city && d.to_city ? ` ${d.from_city}` : ""}. This trip takes ${need || "longer"} min or more. Check with the driver before issuing the invoice.`;
  };

  // Who is asking: the first seller, or a supplier the seller passed a piece to.
  const asks = (q) => {
    const inv = invoices.find((x) => x.receivable_id === q.receivable_id) || invoices.find((x) => x.id === q.invoice_id);
    const seller = inv?.seller_id;
    if (seller && q.holder_id !== seller)
      return `${q.holder_name} (${owner(name(seller))}'s supplier) wants ${eur(q.proceeds_cents)} today for a ${eur(q.face_cents)} piece of ${q.buyer_name}'s e-cheque that ${owner(name(seller))} passed on.`;
    const whole = inv && inv.amount_cents === q.face_cents;
    return `${q.holder_name} wants ${eur(q.proceeds_cents)} today for ${whole ? `the ${eur(q.face_cents)} e-cheque` : `a ${eur(q.face_cents)} piece of an e-cheque`} ${q.buyer_name} approved.`;
  };
  const aiLate = (d) => {
    const v = d.late_risk?.score ?? d.ai_late_score ?? d.predicted_late_score ?? d.lateness_model?.score ?? d.decision_data?.lateness_model?.score;
    return typeof v === "number" ? `AI predicted ${(v * 100).toFixed(1)}% chance of paying 30+ days late` : "";
  };

  return (
    <>
      {paidOut > 0 || needs.length === 0
        ? <Hero label="Paid out early" cents={paidOut} sub={needLine} />
        : <Hero label={needLine} />}

      <div className="auto-row">
        <div><b>Clear debt circles automatically</b>
          <span>{circles.auto ? "On: a circle clears the moment an approval closes it." : "Off: circles wait for you to clear them."}</span></div>
        <button type="button" role="switch" aria-checked={!!circles.auto} aria-label="Clear debt circles automatically"
          className={`switch ${circles.auto ? "on" : ""}`} disabled={busy || !canAct}
          onClick={() => run(() => api(user, "POST", "/bank/clearing/auto", { enabled: !circles.auto }),
            (r) => r?.cleared ? `Automatic clearing on: cancelled ${eur(r.cleared.total_cleared_cents)} of debt` : `Automatic clearing ${r?.auto ? "on" : "off"}`)}><i /></button>
      </div>

      <CreditRequests user={user} canAct={canAct} run={run} busy={busy} name={name} />

      {circles.circles.length === 0 && done.length > 0 && (
        <div className="ccard white wide circle-card">
          <div className="cc-top"><span>{doneAuto ? "Debt circle cleared automatically" : "Debt circle cleared"}</span><Chip tone="ok">No cash moved</Chip></div>
          <Circle bills={doneBills} name={name} done />
          <div className="cc-sub">The bills between {doneNames} got smaller. Nobody is worse off.</div>
          <div className="small muted">Recorded in Jinius · ref {done.map((c) => c.reference).join(", ")}</div>
        </div>
      )}

      {settleCard && (
        <div className="ccard white wide">
          <div className="cc-top"><span>Collected from {settleCard.buyer}</span><Chip tone="ok">Paid</Chip></div>
          <div className="cc-hero">{eur(settleCard.p.amount_cents)}</div>
          <div className="cc-sub">
            {settleCard.parts.join(" + ")} piece{settleCard.parts.length === 1 ? "" : "s"} closed
            {settleCard.earned > 0 ? `. The bank earned ${eur(settleCard.earned)}.` : "."}
          </div>
          {settleCard.p.payment?.ref && <div className="small">Bank of Cyprus ref {short(settleCard.p.payment.ref)}</div>}
        </div>
      )}

      {needs.length > 0 && <SectionTitle title="Needs your OK" />}

      {queue.map((q, idx) => (
        <div key={q.quote_id} className={`ccard ${hue(idx)}`}>
          <div className="cc-top"><span>{q.needs_review ? <span className="review-tag">Needs your review</span> : "Request to be paid early"}</span><span>{shortDay(q.due_date)}</span></div>
          <div className="cc-hero">{eur(q.proceeds_cents)}</div>
          <div className="cc-sub">{asks(q)}</div>
          {q.needs_review && (
            <ul className="review-reasons">{(q.review_reasons || []).map((r, i) => <li key={i}>{r}</li>)}</ul>
          )}
          {orgs[q.buyer_id] && <div style={{ marginTop: 6 }}><Trust org={orgs[q.buyer_id]} /></div>}
          <PriceInline q={q} />
          <div className="cc-foot">
            <button className="white" disabled={busy || !canAct} onClick={() => run(() => api(user, "POST", `/funding/${q.quote_id}/approve`),
              (r) => `Paid ${q.holder_name} ${eur(q.proceeds_cents)} · ref ${short(r?.payout?.ref)}`)}>Pay</button>
            <DeclineButton q={q} user={user} run={run} disabled={busy || !canAct} />
          </div>
          <Details label="Every check">
            <div className="small">{eur(q.face_cents)} due {day(q.due_date)} · bank earns {eur(q.discount_cents)} ({pct(q.rate_bps)} a year)</div>
            <InvoiceLinesNote q={q} invoices={invoices} />
            <Decision verdict={q.verdict} reasons={q.reasons} data={q.decision_data} />
          </Details>
        </div>
      ))}

      {held.map((d) => (
        <div className="ccard white wide" key={d.id}>
          <div className="cc-top"><span>Delivery {d.order_ref} held for review</span><Chip tone="wait">No invoice yet</Chip></div>
          <div className="cc-sub">{name(d.seller_id)} → {name(d.buyer_id)} · accepted {eur(d.accepted_total_cents || 0)} of {eur(d.ordered_total_cents || 0)}</div>
          <ul className="reasons">{(d.flags || []).map((f) => <li key={f.code}>{flagText(d, f)}</li>)}</ul>
          <div className="cc-foot">
            <button disabled={busy || !canAct} onClick={() => run(() => api(user, "POST", `/bank/deliveries/${d.id}/release`), `Released: invoice issued for ${eur(d.accepted_total_cents || 0)}`)}>Release</button>
            <button className="out" disabled={busy || !canAct} onClick={() => run(() => api(user, "POST", `/bank/deliveries/${d.id}/reject`), "Rejected: no invoice")}>Reject</button>
          </div>
        </div>
      ))}

      {applied.map((b) => (
        <div className="ccard white wide act-card" key={b}>
          <Avatar org={b} name={name(b)} lg />
          <div className="act-top"><span className="act-title">{name(b)} wants to join</span></div>
          <div className="cc-sub">Check them and set a limit.</div>
          <div className="row"><button onClick={() => setPage("buyers")}>Review</button></div>
        </div>
      ))}

      {overdue.map((d) => (
        <div className="ccard ink wide" key={d.receivable_id}>
          <div className="cc-top"><span>{d.buyer_name}</span><span>{d.days_late} days late</span></div>
          <div className="cc-hero">{eur(d.face_cents)}</div>
          <div className="cc-sub">{d.status === "OPEN" ? (d.late_allowed ? "Late payment allowed: waiting for the buyer to pay." : "Not paid yet. Review it: allow a late payment, or mark it as not paid.")
            : "Not paid."}</div>
          {d.status === "OPEN" && <div className="small">Bank exposure {eur(d.bank_paid_out_cents || 0)} paid out</div>}
          {aiLate(d) && <div className="small ai-late">{aiLate(d)}</div>}
          {d.status !== "OPEN" && (
            <div className="keeps">
              {(d.paid_early || []).map((x) => <div key={x.holder_id}><b>{x.name}</b> keeps the {eur(x.proceeds_cents)} it was paid.</div>)}
              {(d.still_owed_to || []).map((x) => <div key={x.holder_id}><b>{x.name}</b> is still owed {eur(x.amount_cents)} by {d.buyer_name}.</div>)}
              <div><b>The bank</b> carries {eur(d.bank_owed_cents)}.</div>
              <div className="small">Invoice {d.invoice_number} · the bank paid out {eur(d.bank_paid_out_cents || 0)} early.</div>
            </div>
          )}
          <div className="cc-foot">
            {d.status === "OPEN" && !d.late_allowed && <button className="white" disabled={busy || !canAct} onClick={() => run(() => api(user, "POST", `/bank/receivables/${d.receivable_id}/allow-late`), `${d.buyer_name} can now pay late`)}>Allow late payment (in full, no extra fee)</button>}
            {d.status === "OPEN" && d.late_allowed && <Chip tone="wait">Late payment allowed</Chip>}
            {d.status === "OPEN"
              ? <button className="out" disabled={busy || !canAct} onClick={() => run(() => api(user, "POST", `/bank/receivables/${d.receivable_id}/not-paid`), `Marked as not paid. ${d.buyer_name} is suspended.`)}>Mark as not paid</button>
              : <Chip tone="bad">Not paid</Chip>}
          </div>
        </div>
      ))}

      {circles.circles.length > 0 && (
        <div className="ccard white wide circle-card">
          <div className="cc-top"><span>Debt that goes in a circle</span><Chip tone="wait">Not cleared yet</Chip></div>
          <div className="cc-hero">{eur(previewRemoved)}</div>
          <div className="cc-sub">of debt on approved bills can be cancelled. PAYOTO normally clears this by itself. It has not this time, so you can do it here. Each company owes less and is owed the same amount less, so no cash has to move.</div>
          <ul className="circle-list">
            {circles.circles.map((c, i) => (
              <li key={i}><b>{eur(c.amount_cents)}</b> off each of {c.bills.length} bills (this loop only): {c.names.slice(0, -1).join(" → ")} → back to {c.names[0]}</li>
            ))}
          </ul>
          <Circle bills={billsFromCircles(circles.circles)} name={name} />
          <div className="cc-foot"><button disabled={busy || !canAct} onClick={() => run(() => api(user, "POST", "/bank/clearing"),
            (r) => `Cleared ${eur(r?.total_cleared_cents)} of debt, no cash moved`)}>Clear it now</button></div>
        </div>
      )}

      {ov && (
        <div className="stat-row bank-stats">
          <div><span>Owed to the bank</span><b>{eur(owedToBank)}</b><small>{ov.outstanding_cents ? `its share of ${eur(ov.outstanding_cents)} owed by buyers` : "nothing owed by buyers right now"}</small></div>
          <div><span>Cash paid out</span><b>{eur(paidOut)}</b><small>{facePaid ? `for e-cheques with a face value of ${eur(facePaid)}` : "nothing yet"}</small></div>
          <div><span>Open e-cheques</span><b>{openCount || 0}</b><small>{byHolder ? `pieces held by: ${byHolder}` : "none open"}</small></div>
          {notPaid > 0 && <div className="bad-tile"><span>Not paid, in default</span><b>{eur(notPaid)}</b><small>carried by the bank</small></div>}
        </div>
      )}
      {(ov?.buyers || []).some((b) => b.limit_cents > 0) && typeof ov.available_cents === "number" && (
        <div className="small muted limit-sum">
          Limits {ov.limit_scope === "active programme members only" ? "of active buyers" : "in total"}: {eur(ov.limit_cents)}, {eur(ov.available_cents)} still free
        </div>
      )}
      {(ov?.buyers || []).filter((b) => b.limit_cents > 0).map((b) => {
        const used = b.limit_used_cents ?? (b.funded_cents || 0) + (b.reserved_cents || 0);
        // A suspended buyer keeps its former limit, with nothing left to use: say so, no usage bar.
        const suspended = b.status === "SUSPENDED" || !!b.limit_is_former;
        const pctUsed = suspended ? 0 : Math.min(100, Math.round((b.limit_used_share ?? used / b.limit_cents) * 100));
        return (
          <div className={`limit-row ${suspended ? "suspended" : ""}`} key={b.buyer_id} title={b.limit_note || undefined}>
            <div className="limit-top"><span>{b.name}</span>
              <span>{suspended ? `Suspended · former limit ${eur(b.limit_cents)}` : `Limit used ${eur(used)} of ${eur(b.limit_cents)}`}</span></div>
            {suspended
              ? <div className="small muted">{b.limit_note || "Nothing can be paid early while the buyer is suspended."}</div>
              : <div className="limit-bar"><i style={{ width: `${Math.max(pctUsed, used > 0 ? 2 : 0)}%` }} /></div>}
          </div>
        );
      })}
      {paidOut > 0 && impact && (
        <div className="impact-card">
          <div><b>{impact.businesses}</b><span>business{impact.businesses === 1 ? "" : "es"} paid early</span></div>
          <div><b>{Math.round(impact.days_avoided || 0)}</b><span>days of waiting saved</span></div>
          {/* Next to a default, "earned" would mislead: the unpaid e-cheque is a loss, shown in its own tile. */}
          {!(notPaid > 0) && <div><b>{eur(impact.bank_earned_cents || 0)}</b><span>earned by the bank</span></div>}
          {removedAll > 0 && <div><b>{eur(removedAll)}</b><span>debt removed from all bills, no cash moved</span></div>}
        </div>
      )}
    </>
  );
}
