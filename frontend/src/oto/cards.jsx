import React, { useState } from "react";
import { eur, day, pct } from "../api.js";
import { Count, Meter, ScoreRing, SplitBar, TrendBars, toneOfBand, toneOfLate } from "./charts.jsx";

// Evidence cards drawn under each OTO answer, one card type per advisor tool.
// Adding a card for a new tool is one line in CARDS.

export const plain = (n) => (n || "").replace(/\s+Ltd\.?$/, "");
const money = (x) => eur(Math.round(x));
const pctOf = (x) => `${Math.round(x)}%`;
const initials = (n) => plain(n).replace(/^Magics\s+/, "").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
const BAND = { strong: "Strong", moderate: "Moderate", weak: "Weak" };

// Same tool, same subject: keep only the last result, so a repeated call draws one card.
function keyOf(e) {
  const a = e.args || {};
  if (e.tool === "assess_customer") return `a:${a.buyer_id}`;
  if (e.tool === "score_options") return `o:${a.buyer_id}:${a.amount_eur}:${a.days_to_due}`;
  return e.tool;
}

// bank: the bank is looking. A company sees its own invoices' record plus the bank's risk figure,
// never averages built from the buyer's payments to other suppliers.
export function EvidenceStack({ evidence, onAsk, open, bank = false }) {
  const seen = new Map();
  for (const e of evidence || []) if (CARDS[e.tool] && e.result && !e.result.error) seen.set(keyOf(e), e);
  const list = [...seen.values()];
  if (!list.length) return null;
  return (
    <div className="ev-stack">
      {list.map((e, i) => {
        const Card = CARDS[e.tool];
        // Only the newest answer's main card starts open; the rest stay one line until tapped.
        return <Card key={keyOf(e)} r={e.result} onAsk={onAsk} defaultOpen={open && i === list.length - 1} bank={bank} />;
      })}
    </div>
  );
}

// A card that folds to one line. The newest answer's cards start open, older ones folded.
function Fold({ head, defaultOpen, children, className = "" }) {
  const [on, setOn] = useState(defaultOpen);
  return (
    <section className={`ev-card ${className} ${on ? "on" : ""}`}>
      <button type="button" className="ev-head" aria-expanded={on} onClick={() => setOn(!on)}>
        {head}<span className="ev-caret" aria-hidden="true">›</span>
      </button>
      {on && <div className="ev-body">{children}</div>}
    </section>
  );
}

function More({ label, children }) {
  const [on, setOn] = useState(false);
  return (
    <div className="ev-more">
      <button type="button" className="link" aria-expanded={on} onClick={() => setOn(!on)}>{on ? "Hide" : label}</button>
      {on && children}
    </div>
  );
}

const LATE30 = "Chance of paying 30+ days late";
// The backend may still say "paid after the due date": the model's target is 30+ days late.
const lateLabel = (risk) => (risk?.label && /30\+/.test(risk.label) ? risk.label[0].toUpperCase() + risk.label.slice(1) : LATE30);
const ALL_SUPPLIERS = /all suppliers/i;

function ScoreCard({ r, defaultOpen, bank }) {
  const rel = r.relationship || {};
  const tone = toneOfBand(r.band);
  const risk = r.late_risk || r.late_model || {};
  // The bank: the buyer's payments to all suppliers (late_days). A company: its own invoices only.
  const lateDays = bank ? (r.late_days?.avg_days_late ?? rel.recent_avg_days_late) : rel.avg_days_late;
  const lateWhere = bank
    ? `${r.late_days?.window || "last 90 days"}${r.late_days?.scope ? ` (${r.late_days.scope})` : ""}`
    : "on your invoices";
  const factors = (r.factors || []).map((f) => (!bank && ALL_SUPPLIERS.test(f.value || "") ? { ...f, value: "How your own invoices to this customer have been paid lately" } : f));
  return (
    <Fold defaultOpen={defaultOpen} head={<>
      <span className={`ev-dot ${tone}`}>{r.score}</span>
      <span className="ev-title"><b>{plain(r.buyer_name)}</b><span>Payment record · {BAND[r.band] || r.band}</span></span>
    </>}>
      <div className="score-top">
        <ScoreRing score={r.score} band={r.band} />
        <div className="score-side">
          <span className={`chip ${tone}`}><i />{BAND[r.band] || r.band} payer</span>
          {typeof risk.score === "number" ? <>
            <div className="small muted">{lateLabel(risk)}</div>
            <div className="late-line">
              <b className={toneOfLate(risk.score * 30)}><Count value={risk.score * 100} format={pctOf} /></b>
              <Meter value={risk.score * 100} tone={risk.score > 0.4 ? "bad" : risk.score > 0.2 ? "wait" : "ok"} delay={300} />
            </div>
          </> : <div className="small muted">AI late-payment check: not included in this copy</div>}
          {typeof risk.score === "number" && risk.scope ? <div className="small muted">{risk.scope[0].toUpperCase() + risk.scope.slice(1)}</div> : typeof risk.score === "number" && risk.text && <div className="small muted">{risk.text}</div>}
          {r.programme && <div className="small muted">{r.programme.trusted ? "Bank-approved buyer" : "Not approved by the bank"}</div>}
        </div>
      </div>

      <div className="stats">
        <div><b><Count value={rel.on_time_share == null ? null : rel.on_time_share * 100} format={pctOf} /></b><span>paid on time</span></div>
        <div><b className={toneOfLate(lateDays || 0)}><Count value={lateDays} format={(x) => `${x.toFixed(1)} d`} /></b><span>late on average, {lateWhere}</span></div>
        <div><b><Count value={rel.invoices} /></b><span>invoices · {Math.round(rel.months_trading || 0)} months</span></div>
        <div><b className={rel.overdue_cents > 0 ? "bad" : ""}><Count value={rel.overdue_cents / 100} format={(x) => eur(Math.round(x * 100))} /></b><span>{rel.overdue_invoices} overdue now</span></div>
      </div>

      {r.trend?.length > 0 && (
        <div className="ev-block">
          <div className="ev-label">Days late, month by month <span className="limit-key">- - 7 days late</span></div>
          <TrendBars trend={r.trend} />
        </div>
      )}

      <More label={`Why ${r.score}?`}>
        <div className="factors">
          {factors.map((f, i) => (
            <div key={f.factor} className="factor">
              <div className="factor-top"><span>{f.factor}</span><b><Count value={f.points} format={(x) => x.toFixed(0)} delay={i * 120} />/{f.weight}</b></div>
              <Meter value={f.points} max={f.weight} delay={i * 120}
                tone={f.points / f.weight >= 0.7 ? "ok" : f.points / f.weight >= 0.4 ? "wait" : "bad"} />
              <div className="small muted">{f.value}</div>
            </div>
          ))}
        </div>
      </More>
      <More label="Recent invoices">
        <ul className="inv-list">
          {[...(r.worst_invoices || []).filter((w) => !(r.recent_invoices || []).some((x) => x.number === w.number)).slice(0, 2), ...(r.recent_invoices || [])].map((x) => (
            <li key={x.number}>
              <span className="mono">{x.number}</span>
              <span className="small muted">{eur(x.amount_cents)} · due {day(x.due_date)}</span>
              <InvoiceResult x={x} />
            </li>
          ))}
        </ul>
      </More>
      <div className="ev-foot">Sample payment history up to {day(r.as_of)}</div>
    </Fold>
  );
}

function InvoiceResult({ x }) {
  if (x.paid_date) return x.days_late > 0
    ? <span className={`status ${x.days_late >= 7 ? "bad" : "wait"}`}>{x.days_late} d late</span>
    : <span className="status ok">on time</span>;
  return x.overdue_days > 0 ? <span className="status bad">{x.overdue_days} d overdue</span> : <span className="status">open</span>;
}

const VERDICT = { ELIGIBLE: ["Passes", "ok"], REVIEW_REQUIRED: ["Bank review", "wait"], REJECT: ["Refused", "bad"],
  AVAILABLE: ["No fee", "ok"], NOT_AVAILABLE: ["No bank option", "wait"] };
const adviceTone = (pick) => (/careful|refuse|not in/i.test(pick) ? "bad" : /care|^wait$/i.test(pick) ? "wait" : "ok");
const shortNote = (n) => (n || "").split(/;\s*|\.\s+/)[0].replace(/\.$/, "");

function OptionsCard({ r, defaultOpen, bank }) {
  const tone = adviceTone(r.advice.pick);
  const late = (r.late_risk || r.late_score_for_this_invoice)?.score;
  return (
    <Fold defaultOpen={defaultOpen} className="options" head={<>
      <span className={`ev-dot ${tone}`}>€</span>
      <span className="ev-title"><b>{eur(r.amount_cents)} · {plain(r.buyer_name)}</b><span>Options scored · due {day(r.due_date)}</span></span>
    </>}>
      <div className={`opt-pick ${tone}`}><b>{r.advice.pick}</b><span>{r.advice.why}</span></div>
      <div className="opts">
        {r.options.map((x, i) => {
          const v = VERDICT[x.verdict] || [x.verdict, ""];
          const priced = x.proceeds_cents != null;
          const today = x.option.startsWith("Get paid today");
          return (
            <div className="opt" key={x.option}>
              <div className="opt-top">
                <span className="opt-name">{x.option.replace("Get paid today for ", "Today, ")}</span>
                <span className={`status ${v[1]}`}>{v[0]}</span>
              </div>
              <SplitBar total={r.amount_cents} proceeds={priced ? x.proceeds_cents : 0} fee={x.fee_cents} muted={!priced} delay={150 + i * 140} />
              <div className="opt-nums">
                {priced ? <>
                  <span><b className="money"><Count value={x.proceeds_cents} format={money} delay={150 + i * 140} /></b> {today ? "today" : `on ${day(x.cash_on)}`}</span>
                  <span className="muted">{x.fee_cents ? <>fee <Count value={x.fee_cents} format={money} delay={500 + i * 140} />{x.rate_bps ? ` · ${pct(x.rate_bps)}/yr` : ""}</> : "no fee"}</span>
                </> : <span className="muted small">{shortNote(x.note)}</span>}
              </div>
            </div>
          );
        })}
      </div>
      <div className="stats two">
        {late != null && <div><b className={late > 0.4 ? "bad" : late > 0.2 ? "wait" : "ok"}><Count value={late * 100} format={pctOf} /></b><span>chance of paying 30+ days late</span></div>}
        <div><b><Count value={r.expected_delay_days} format={(x) => `${x.toFixed(1)} d`} /></b><span>expected delay after due</span></div>
        {r.bank_fee_full_cents != null && (bank || r.viewer === "bank") && <div><b><Count value={r.bank_fee_full_cents} format={money} /></b><span>bank fee on 100%</span></div>}
      </div>
      <div className="ev-foot">Fees from the bank's rules and its AI late-payment check.</div>
    </Fold>
  );
}

// Companies that use PAYOTO in this demo. Others come from the seller's own Jinius records only.
const ON_PAYOTO = new Set(["biz_market", "biz_city", "biz_hotel", "biz_bakery", "biz_mill"]);

function CustomerRankCard({ r, onAsk, defaultOpen = true, bank = false }) {
  const all = r.customers || [];
  const list = all.filter((c) => ON_PAYOTO.has(c.buyer_id));
  const others = all.filter((c) => !ON_PAYOTO.has(c.buyer_id));
  const top = list[0] || all[0];
  const row = (c, i) => (
    <li key={c.buyer_id}>
      <button type="button" className="rank-row" disabled={!onAsk}
        onClick={() => onAsk?.(`How reliable is ${plain(c.buyer_name)} as a payer?`)}>
        <span className="avatar">{initials(c.buyer_name)}</span>
        <span className="rank-mid">
          <span className="rank-name">{plain(c.buyer_name)}{c.trusted_programme_member && <span className="tag">Bank-approved buyer</span>}</span>
          {c.score != null && <Meter value={c.score} tone={toneOfBand(c.band)} delay={100 + i * 120} />}
          <span className="small muted">{c.on_time_share == null ? "" : `${Math.round(c.on_time_share * 100)}% on time · `}{bank
                ? `${c.late_days?.avg_days_late ?? c.recent_avg_days_late ?? 0} d late on average, ${c.late_days?.window || "recently"} (all suppliers)`
                : `${c.avg_days_late ?? 0} d late on average on your invoices`}{typeof c.late_risk?.score === "number" ? ` · ${(c.late_risk.score * 100).toFixed(1)}% chance of paying 30+ days late` : ""}{c.overdue_cents > 0 ? ` · ${eur(c.overdue_cents)} overdue` : ""}</span>
        </span>
        <b className={`rank-score ${toneOfBand(c.band)}`}>{c.score == null ? "" : <Count value={c.score} delay={100 + i * 120} />}</b>
      </button>
    </li>
  );
  return (
    <Fold defaultOpen={defaultOpen} head={<>
      <span className="ev-dot brand">{list.length || all.length}</span>
      <span className="ev-title"><b>Customers, safest first</b><span>{plain(r.seller_name)} · 0 to 100 score from past payments</span></span>
    </>}>
      <ul className="rank">{(list.length ? list : all).map(row)}</ul>
      {top?.score != null && (
        <More label="How is the score made?">
          <div className="ev-foot why-score">
            Out of 100: up to 55 points for a low late-payment risk (the AI check is not included in this copy), 20 for a long record, 15 for nothing overdue now and 10 for a steady trend.
          </div>
        </More>
      )}
      {list.length > 0 && others.length > 0 && (
        <details className="rank-others">
          <summary>{others.length} more from {plain(r.seller_name)}'s Jinius records (not on PAYOTO)</summary>
          <ul className="rank">{others.map((c, i) => row(c, list.length + i))}</ul>
        </details>
      )}
    </Fold>
  );
}

function OpenInvoicesCard({ r, onAsk, defaultOpen }) {
  const list = r.open_invoices || [];
  const max = Math.max(1, ...list.map((x) => x.days_to_due));
  return (
    <Fold defaultOpen={defaultOpen} head={<>
      <span className="ev-dot brand">{list.length}</span>
      <span className="ev-title"><b>Open invoices</b><span><Count value={list.reduce((s, x) => s + x.amount_cents, 0)} format={money} /> waiting to be paid</span></span>
    </>}>
      {list.length === 0 ? <p className="muted small">Nothing open in the ledger right now.</p> : (
        <ul className="rank">
          {list.map((x, i) => (
            <li key={x.receivable_id}>
              <button type="button" className="rank-row" disabled={!onAsk}
                onClick={() => onAsk?.(`Should I get paid early on ${x.invoice_number || "my invoice"} to ${plain(x.buyer_name)} (${eur(x.amount_cents)}, due in ${x.days_to_due} days)?`)}>
                <span className="avatar">{initials(x.buyer_name)}</span>
                <span className="rank-mid">
                  <span className="rank-name">{plain(x.buyer_name)} <span className="mono small muted">{x.invoice_number}</span></span>
                  <Meter value={x.days_to_due} max={max} tone="brand" delay={100 + i * 100} />
                  <span className="small muted">due {day(x.due_date)} · in {x.days_to_due} days</span>
                </span>
                <b className="rank-score money"><Count value={x.amount_cents} format={money} delay={100 + i * 100} /></b>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Fold>
  );
}

const CARDS = {
  assess_customer: ScoreCard,
  score_options: OptionsCard,
  list_customers: CustomerRankCard,
  my_open_invoices: OpenInvoicesCard,
};

export { CustomerRankCard };
