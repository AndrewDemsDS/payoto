import React, { useEffect, useId, useState } from "react";
import { api, day, eur, pct, scaledDecimal } from "./api.js";
import { Hero, useRefreshEvent } from "./ui.jsx";
import { isReal } from "./mode.js";

const STATUS = {
  NONE: ["Not joined", ""], APPLIED: ["Asked to join", "wait"], OFFERED: ["Offer sent", "ok"],
  ACTIVE: ["Active", "paid"], DECLINED: ["Declined", "bad"], SUSPENDED: ["Suspended", "bad"],
};
const MAX_RATE_BPS = 4_999;
const RATE_RANGE = `0.01% to ${pct(MAX_RATE_BPS)} a year`;

// Nexus page: the bank approves big buyers into the programme (step 0).
export default function Buyers({ user, canAct, run, busy }) {
  const [rows, setRows] = useState([]);
  const load = () => api(user, "GET", "/programme/buyers").then(setRows).catch(() => {});
  useRefreshEvent(load);
  useEffect(() => {
    load();
    const t = setInterval(load, 2500);
    return () => clearInterval(t);
  }, [user]);

  return (
    <>
      <Hero label="Big buyers"
        cents={rows.filter((b) => b.status === "ACTIVE").reduce((s, b) => s + (b.limit_cents || 0), 0)}
        sub={`${rows.filter((b) => b.status === "ACTIVE").length} of ${rows.length} can get their suppliers paid early`} />
      {rows.map((b) => <BuyerCard key={b.buyer_id} b={b} user={user} canAct={canAct} run={async (fn, ok) => { const r = await run(fn, ok); load(); return r; }} busy={busy} />)}
    </>
  );
}

function BuyerCard({ b, user, canAct, run, busy }) {
  const [label, tone] = STATUS[b.status] || [b.status, ""];
  const s = b.suggestion || {};
  const h = s.history || {};
  const [limit, setLimit] = useState(String((s.limit_cents || 0) / 100));
  const [rate, setRate] = useState(String((s.rate_bps || 0) / 100));
  const termsId = useId();
  const limitCents = scaledDecimal(limit, 2);
  const rateBps = scaledDecimal(rate, 2);
  const limitError = Number.isNaN(limitCents) || limitCents <= 0 ? "Enter a limit above €0 with up to 2 decimal places."
    : !Number.isSafeInteger(limitCents) ? "Enter a smaller limit." : null;
  const rateError = !(rateBps >= 1 && rateBps <= MAX_RATE_BPS) ? `Enter ${RATE_RANGE} with up to 2 decimal places.` : null;
  // Empty until the operator writes a reason. The API's own suggestion, when it has one, is the hint.
  const [why, setWhy] = useState("");
  const hint = s.decline_reason || b.decline_reason_suggestion || null;

  return (
    <div className="card">
      <div className="card-head">
        <h2>{b.name}</h2>
        <span className="row" style={{ gap: 8 }}>{b.status === "ACTIVE" && b.grade && <span className="status ok">Bank-approved buyer · Grade {b.grade}</span>}<span className={`status ${tone}`}>{label}</span></span>
      </div>
      <div className="muted">
        Jinius payment history{h.scope ? ` (${h.scope})` : ""}: {h.payments ?? 0} payments ·
        {" "}{h.avg_window || "all recorded payments"}: {h.avg_days_late ?? "n/a"} days late on average ·
        {" "}{h.recent_window || `last ${h.recent_window_days ?? 90} days`}: {h.recent_avg_days_late ?? "n/a"} days late on average
      </div>

      {b.status === "ACTIVE" && (
        <div style={{ marginTop: 10 }}>Limit <b>{eur(b.limit_cents)}</b> · rate <b>{pct(b.rate_bps)}</b> a year · agreement accepted {day(b.agreement_accepted_at)}</div>
      )}
      {b.status === "OFFERED" && (
        <div style={{ marginTop: 10 }}>Offered limit <b>{eur(b.limit_cents)}</b> at <b>{pct(b.rate_bps)}</b>. Waiting for {b.name} to accept the agreement.</div>
      )}
      {b.status === "NONE" && <div style={{ marginTop: 10 }} className="muted">Has not asked to join yet.</div>}
      {b.status === "SUSPENDED" && <div style={{ marginTop: 10 }} className="muted">Suspended: {b.suspended_reason}. Its invoices can no longer be paid early by the bank.</div>}
      {b.status === "DECLINED" && <div style={{ marginTop: 10 }} className="muted">Declined{b.decline_reason ? `: ${b.decline_reason}` : ""}. The buyer may apply again.</div>}

      {b.status === "APPLIED" && (
        <div className="quote">
          <div><b>Suggested:</b> limit {eur(s.limit_cents)} at {pct(s.rate_bps)} a year.{s.reason ? ` ${String(s.reason).replace(/\.$/, "")}.` : ""}</div>
          <div className="buyer-terms">
            <div>
              <label>Limit (€)<input value={limit} onChange={(e) => setLimit(e.target.value)} inputMode="decimal"
                aria-invalid={!!limitError} aria-describedby={limitError ? `${termsId}-limit` : undefined} /></label>
              {limitError && <div id={`${termsId}-limit`} className="buyer-term-error" role="status">{limitError}</div>}
            </div>
            <div>
              <label>Rate (% a year)<input value={rate} onChange={(e) => setRate(e.target.value)} inputMode="decimal"
                aria-invalid={!!rateError} aria-describedby={`${termsId}-rate`} /></label>
              <div id={`${termsId}-rate`} className={rateError ? "buyer-term-error" : "muted small"} role="status">{rateError || RATE_RANGE}</div>
            </div>
          </div>
          <div className="row">
            <button disabled={busy || !canAct || !!limitError || !!rateError} onClick={() => run(() => api(user, "POST", `/programme/buyers/${b.buyer_id}/offer`, {
              limit_cents: limitCents, rate_bps: rateBps,
            }), `Offer sent to ${b.name}`)}>Send offer</button>
          </div>
          <label className="gb-why">Reason if you decline
            <input value={why} maxLength={200} placeholder={hint ? `e.g. ${String(hint).replace(/\.$/, "")}` : "Say why, the buyer sees it"} onChange={(e) => setWhy(e.target.value)} />
          </label>
          {hint && !why && <button type="button" className="link gb-why-use" onClick={() => setWhy(String(hint).replace(/\.$/, ""))}>Use the suggested reason</button>}
          <div className="row">
            <button className="out" disabled={busy || !canAct || !why.trim()} onClick={() => run(() => api(user, "POST", `/programme/buyers/${b.buyer_id}/decline`,
              { reason: why.trim() }), (r) => `${b.name} declined: ${(r?.decline_reason || why.trim()).replace(/\.$/, "")}.`)}>Decline</button>
          </div>
        </div>
      )}
    </div>
  );
}

// Buyer side: join, wait, then read and accept the agreement.
export function JoinCard({ user, prog, run, busy }) {
  const [agreement, setAgreement] = useState(null);
  const [agree, setAgree] = useState(false);
  useEffect(() => {
    if (prog?.status === "OFFERED") run(() => api(user, "GET", "/programme/agreement")).then((a) => a && setAgreement(a));
  }, [prog?.status, user]);

  if (!prog || prog.status === "ACTIVE") return null;

  if (prog.status === "SUSPENDED")
    return <div className="card"><div className="big">No longer a bank-approved buyer</div><div className="muted">{prog.suspended_reason}. Your suppliers can no longer be paid early by the bank on your invoices.</div></div>;

  if (prog.status === "NONE" || prog.status === "DECLINED")
    return (
      <div className="card"><div className="next">
        <div>
          <div className="big">Become a bank-approved buyer</div>
          <div className="muted">{prog.status === "DECLINED" ? `The bank declined last time${prog.decline_reason ? `: ${String(prog.decline_reason).replace(/\.$/, "")}` : ""}. You can apply again.` : "Then your suppliers can get paid early on the invoices you approve. Your payment terms stay the same."}</div>
        </div>
        <div className="row"><button disabled={busy} onClick={() => run(() => api(user, "POST", "/programme/apply"), "Application sent to the bank")}>Ask to join</button></div>
      </div></div>
    );

  if (prog.status === "APPLIED")
    return <div className="card"><div className="big">Waiting for the bank</div><div className="muted">The bank is checking your Jinius payment history and will offer a limit.</div></div>;

  return (
    <div className="card">
      <div className="big">The bank approved you: limit <span className="money">{eur(prog.limit_cents)}</span> at {pct(prog.rate_bps)} a year</div>
      <div className="muted">Accept the bank's agreement to start.</div>
      {agreement && (
        <div className="quote">
          <b>{agreement.version}</b>
          <ol className="reasons">{agreement.clauses.map((c) => <li key={c}>{c}</li>)}</ol>
          <label style={{ flexDirection: "row", alignItems: "center", gap: 8, color: "inherit" }}>
            <input type="checkbox" style={{ minWidth: 0 }} checked={agree} onChange={(e) => setAgree(e.target.checked)} /> We agree to these terms
          </label>
          <div className="row"><button disabled={busy || !agree} onClick={() => run(() => api(user, "POST", "/programme/accept", { agree: true }), "You are now a bank-approved buyer")}>Accept and join</button></div>
        </div>
      )}
    </div>
  );
}
