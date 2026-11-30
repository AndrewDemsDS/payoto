import React, { useEffect, useState } from "react";
import { api, day, eur, pct } from "./api.js";
import { Chip, Sheet } from "./ui.jsx";

// The big buyer asks Bank of Cyprus for more time or for a loan to pay an invoice
// (backend/app/core/buyer_credit.py). When the bank says yes, every small business holding the
// e-cheque is paid in full at once, so nobody waits for the buyer.

// On the buyer's "Coming up" card: the link, or where the request stands.
export function CreditLink({ invoice, events = [], onOpen }) {
  const rid = invoice.receivable_id;
  const mine = events.filter((e) => e.type?.startsWith("credit.") && e.payload?.receivable_id === rid);
  const last = mine[mine.length - 1];
  if (last?.type === "credit.requested") return <div className="cc-foot"><Chip tone="wait">Asked Bank of Cyprus{last.payload.kind === "loan" ? " for a loan" : " for more time"}</Chip></div>;
  if (last?.type === "credit.approved" && last.payload.kind === "time") return <div className="cc-note">Bank of Cyprus gave you {last.payload.new_due_date ? `until ${day(last.payload.new_due_date)}` : "more time"}. Your suppliers are already paid.</div>;
  if (last?.type === "credit.declined") return (
    <div className="invoice-credit-decision">
      <b>{last.payload.kind === "loan" ? "Loan" : "More time"}: declined by Bank of Cyprus</b>
      {last.payload.reason && <span>{last.payload.reason}</span>}
    </div>
  );
  return <button className="link cc-link" onClick={onOpen}>Need more time to pay?</button>;
}

// Shown on the buyer's card when it is close to the due date or a little past it.
export const creditWindow = (invoice, left) =>
  invoice.bank_backed && invoice.receivable_id && left !== null && left <= 7 && left >= -60 && invoice.status === "APPROVED";

export function CreditSheet({ invoice, user, run, busy, name, onClose }) {
  const [o, setO] = useState(null);
  const [kind, setKind] = useState("time");
  const [pick, setPick] = useState(null);
  const [done, setDone] = useState(null);
  useEffect(() => {
    api(user, "GET", `/receivables/${invoice.receivable_id}/buyer-credit`).then((x) => { setO(x); setPick(x.time[1]?.days); }).catch(() => setO({ allowed: false, why_not: "Could not load the options" }));
  }, [user, invoice.receivable_id]);

  if (done) return (
    <Sheet title="" onClose={onClose}>
      <div className="done">
        <div className="ping">✓</div>
        <h2>Sent to Bank of Cyprus</h2>
        <div className="muted">If the bank says yes, {name(invoice.seller_id)} is paid in full straight away{done.kind === "time" ? ` and you pay the bank on ${day(done.new_due_date)}` : ", and you repay the bank monthly"}.</div>
        <button className="brand lg" onClick={onClose}>Done</button>
      </div>
    </Sheet>
  );

  const list = kind === "time" ? o?.time || [] : o?.loan || [];
  const chosen = list.find((x) => (kind === "time" ? x.days : x.months) === pick) || list[0];
  return (
    <Sheet title="Need more time to pay?" onClose={onClose}>
      <div className="muted">Invoice from <b style={{ color: "var(--ink)" }}>{name(invoice.seller_id)}</b>, {eur(invoice.open_cents ?? invoice.amount_cents)}, due {day(invoice.due_date)}. Your supplier is paid in full either way: the bank pays them now and you pay the bank later.</div>
      {!o ? <div className="muted">Loading…</div> : !o.allowed ? <div className="late-note">{o.why_not}</div> : (
        <>
          <div className="seg" role="tablist">
            <button role="tab" aria-selected={kind === "time"} className={kind === "time" ? "on" : ""} onClick={() => { setKind("time"); setPick(o.time[1]?.days); }}>More time</button>
            <button role="tab" aria-selected={kind === "loan"} className={kind === "loan" ? "on" : ""} onClick={() => { setKind("loan"); setPick(o.loan[1]?.months); }}>Bank of Cyprus loan</button>
          </div>
          <div className="credit-opts">
            {list.map((x) => {
              const v = kind === "time" ? x.days : x.months;
              return (
                <button key={v} className={`credit-opt ${chosen === x ? "on" : ""}`} onClick={() => setPick(v)}>
                  <b>{kind === "time" ? `${x.days} more days` : `${x.months} months`}</b>
                  <span>{kind === "time" ? `Pay ${day(x.new_due_date)} · fee ${eur(x.fee_cents)}` : `${eur(x.monthly_cents)} a month · interest ${eur(x.interest_cents)}`}</span>
                </button>
              );
            })}
          </div>
          {chosen && <div className="muted small">{kind === "time" ? `Fee at ${pct(chosen.rate_bps)} a year for ${chosen.days} days.` : `Loan at ${pct(chosen.rate_bps)} a year. The invoice is paid off today.`} Bank of Cyprus decides.</div>}
          <button className="brand lg" disabled={busy || !chosen} onClick={async () => {
            const r = await run(() => api(user, "POST", `/receivables/${invoice.receivable_id}/buyer-credit`,
              kind === "time" ? { kind, days: chosen.days } : { kind, months: chosen.months }), "Sent to Bank of Cyprus");
            if (r) setDone(r);
          }}>Ask Bank of Cyprus</button>
        </>
      )}
    </Sheet>
  );
}

// On the bank's home: buyers waiting for an answer.
export function CreditRequests({ user, canAct, run, busy, name }) {
  const [list, setList] = useState([]);
  useEffect(() => {
    let alive = true;
    const load = () => api(user, "GET", "/bank/credit-requests").then((l) => alive && setList(l)).catch(() => {});
    load();
    const t = setInterval(load, 2500);
    return () => { alive = false; clearInterval(t); };
  }, [user]);
  const waiting = list.filter((r) => r.status === "REQUESTED");
  if (!waiting.length) return null;
  return waiting.map((r) => (
    <div className="ccard white wide credit-card" key={r.id}>
      <div className="cc-top"><span>{name(r.buyer_id)} asks for {r.kind === "loan" ? "a loan" : "more time"}</span><Chip tone="wait">Waiting</Chip></div>
      <div className="cc-hero">{eur(r.face_cents)}</div>
      <div className="cc-sub">Invoice {r.invoice_number} from {name(r.seller_id)}, due {day(r.due_date)}. {r.kind === "time"
        ? `${r.days} more days, to ${day(r.new_due_date)}; fee ${eur(r.fee_cents)} (${pct(r.rate_bps)} a year).`
        : `${r.months} monthly payments of ${eur(r.monthly_cents)} (${pct(r.rate_bps)} a year).`}</div>
      <div className={`credit-view ${r.assessment?.tone || ""}`}><b>OTO on {name(r.buyer_id)}'s record</b><span>{r.assessment?.view}</span></div>
      <div className="cc-note">If you approve, {name(r.seller_id)} and anyone else holding this e-cheque are paid in full now.</div>
      <div className="cc-foot">
        <button disabled={busy || !canAct} onClick={() => run(() => api(user, "POST", `/bank/credit-requests/${r.id}/approve`),
          (x) => `Approved. Paid ${(x?.paid_now || []).map((p) => `${p.name} ${eur(p.amount_cents)}`).join(", ") || "the holders"} now.`)}>Approve</button>
        <button className="out" disabled={busy || !canAct} onClick={() => run(() => api(user, "POST", `/bank/credit-requests/${r.id}/decline`, { reason: "" }), "Declined")}>Decline</button>
      </div>
    </div>
  ));
}
