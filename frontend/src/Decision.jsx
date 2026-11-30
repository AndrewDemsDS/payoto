import React, { useState } from "react";
import { eur, pct } from "./api.js";
import { isReal } from "./mode.js";

// A small "Details" link that opens extra information. Keeps cards to one number and one button.
export function Details({ label = "Details", children }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="details">
      <button className="link" onClick={() => setOpen(!open)}>{open ? "Hide details ▴" : `${label} ▾`}</button>
      {open && <div className="details-body">{children}</div>}
    </div>
  );
}

export function VerdictBadge({ verdict }) {
  const [label, tone] = VERDICT[verdict] || [verdict || "Unknown", ""];
  return <span className={`status ${tone}`}>{label}</span>;
}

// What the decision model said about a request to get paid early, and what it checked.
const VERDICT = {
  ELIGIBLE: ["Passes the bank's checks", "ok"],  // the bank still has to fund it: never "Approved" here
  REVIEW_REQUIRED: ["Needs review", "wait"],
  REJECT: ["Refused", "bad"],
};

const RISK = {
  low: ["Low", " · normal price", "ok"],
  medium: ["Medium", " · higher price", "wait"],
  high: ["High", " · refused", "bad"],
};

function checks(d, forSeller) {
  const out = [];
  const paid = d.completed_invoices ?? d.completed_fixture_payments;
  const late = d.late_invoices ?? d.late_fixture_payments;
  if (d.history_error) out.push(["Buyer's payment record", "could not be read from Jinius", "bad"]);
  else if (paid !== undefined && typeof d.pricing?.recent_days_late === "number") {
    // Same measure the rate uses: days late on average over the last 90 days (5 or less is on time).
    const days = d.pricing.recent_days_late;
    out.push(["Buyer's payment record",
      `${paid} paid invoices, ${days.toFixed(1)} days late on average${d.pricing.recent_window ? ` (${d.pricing.recent_window})` : ""}${d.history_source === "jinius" ? " (from Jinius)" : " (demo data)"}`,
      days > 5 ? "wait" : "ok"]);
  } else if (paid !== undefined)
    out.push(["Buyer's payment record",
      `${paid} paid invoice${paid === 1 ? "" : "s"}, ${late || 0} late${d.history_source === "jinius" ? " (from Jinius)" : " (demo data)"}`,
      paid === 0 || late * 10 > paid ? "wait" : "ok"]);  // a rare late payment is normal
  // The buyer's limit with the bank is the bank's business: the bank's own screens show it, a seller's do not.
  if (d.buyer_limit_left_cents !== undefined && d.buyer_limit_left_cents !== null && !forSeller)
    out.push(["Buyer limit left", eur(d.buyer_limit_left_cents), d.buyer_limit_left_cents > 0 ? "ok" : "bad"]);
  if (d.bank_error) out.push(["Bank of Cyprus balance", "could not be checked", "bad"]);
  else if (d.balance_verified) out.push(["Bank of Cyprus balance", "checked", "ok"]);
  const rule = d.overdue_rule;
  if (rule)
    out.push([`Invoices more than ${rule.days} days overdue`,
      rule.triggered ? `${rule.over_limit} (the oldest by ${rule.oldest_days} days) · a person must look` : "none",
      rule.triggered ? "bad" : "ok"]);
  const ml = d.lateness_model;
  if (modelOff(ml)) out.push(["AI late-payment check", "not included in this copy", "wait"]);
  else if (ml && ml.source === "v2") {
    const watch = ml.mode === "shadow" ? " · watch only" : "";
    if (ml.error) out.push(["Late-payment risk (AI model)", "could not be checked" + (ml.mode === "decide" ? " · a person must look" : watch), "wait"]);
    else {
      const [word, effect, tone] = RISK[ml.risk] || ["Unknown", "", "wait"];
      const priced = typeof ml.extra_bps === "number";
      const extra = ml.risk === "medium" && priced ? ` · +${ml.extra_bps / 100}% a year (rises with risk)` : effect;
      const review = ml.decided === "MEDIUM_LATE_PAYMENT_RISK" && !priced ? " · a person must look" : extra;
      const pct = typeof ml.score === "number" ? ` (${(ml.score * 100).toFixed(1)}%)` : "";
      out.push(["Chance of paying 30+ days late (AI model)", (pct ? pct.slice(2, -1) + " · " : "") + word.toLowerCase() + (ml.mode === "decide" ? review : watch), tone]);
    }
  } else if (ml) {
    if (ml.error) out.push(["Late-payment score", "not available", "wait"]);
    else if (typeof ml.score === "number")
      out.push([ml.source === "v2" ? "Late-payment score (team model, a guide)" : "Late-payment score",
        `${Math.round(ml.score * 100)}%`
          + (typeof ml.threshold === "number" ? ` (refuse at ${Math.round(ml.threshold * 100)}%)` : "")
          + (ml.mode === "shadow" ? " · watch only" : ""),
        ml.veto ? "bad" : "wait"]);
  }
  return out;
}

// The price story in one or two plain lines, shown openly under an offer (the full checklist stays in the fold).
export const LATE_OFF = "AI late-payment check: not included in this copy";
export const modelOff = (ml) => !!ml && (ml.mode === "off" || ml.reason === "MODEL_NOT_INCLUDED");

export function PriceStory({ quote, note }) {
  const d = quote?.decision_data || {};
  const p = d.pricing;
  const ml = d.lateness_model;
  const lines = [];
  if (quote?.verdict === "ELIGIBLE") {
    if (p && p.mode === "dynamic" && p.held_at_agreed) lines.push(`${pct(quote.rate_bps)} a year, the rate agreed with the buyer`);
    else if (p && p.mode === "dynamic") {
      // The breakdown must add up to the rate: the server's parts when it sends them, else the old fields.
      const extra = ml?.extra_bps || 0;
      const parts = Array.isArray(p.parts) ? p.parts : [
        { name: "bank base", bps: p.base_bps }, { name: "the buyer's payment record", bps: p.record_bps },
        ...(p.term_bps > 0 ? [{ name: "longer term", bps: p.term_bps }] : []),
        ...(p.after_due_bps > 0 ? [{ name: "paid after the due date", bps: p.after_due_bps }] : []),
        ...(extra > 0 ? [{ name: "late-payment risk", bps: extra }] : [])];
      const adds = parts.length > 1 && parts.every((x) => typeof x.bps === "number") && parts.reduce((t, x) => t + x.bps, 0) === quote.rate_bps;
      lines.push(`${pct(quote.rate_bps)} a year` + (adds ? ` = ${parts.map((x) => `${pct(x.bps)} ${x.label || x.name}`).join(" + ")}` : ""));
    } else lines.push(`${pct(quote.rate_bps)} a year`);
  }
  if (ml && !ml.error && typeof ml.score === "number")
    lines.push(`AI late-payment check: ${(ml.score * 100).toFixed(1)}% chance of paying 30+ days late, ${ml.risk || "unknown"} risk${ml.mode === "shadow" ? " (a guide only)" : ""}`);
  else if (modelOff(ml)) lines.push(LATE_OFF);
  else lines.push("AI check unavailable, a person reviews");
  if (note && quote?.verdict === "ELIGIBLE") lines.push(note);
  return (
    <div className="gb-story">
      {lines.map((l) => <div key={l}>{l}</div>)}
    </div>
  );
}

export default function Decision({ verdict, reasons = [], data = {}, forSeller = false }) {
  const [label, tone] = VERDICT[verdict] || [verdict || "Unknown", ""];
  const rows = checks(data || {}, forSeller);
  return (
    <div className="decision">
      <div className="decision-head">
        <span className="muted small">Bank checks</span>
        <span className={`status ${tone}`}>{label}</span>
      </div>
      {reasons.length > 0 && verdict !== "ELIGIBLE" && <ul className="reasons">{reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
      {rows.length > 0 && (
        <div className="checks">
          <div className="muted small">What we checked</div>
          {rows.map(([what, value, t]) => (
            <div className="check" key={what}><i className={t} /><span>{what}</span><b>{value}</b></div>
          ))}
          {data?.lateness_model?.history_source === "demo" && (
            <div className="muted small">{isReal
              ? "Payment history used by the AI model: demo data (the Jinius sandbox holds only test invoices)."
              : "The AI model reads the demo payment history: the Jinius sandbox holds only test invoices."}</div>
          )}
        </div>
      )}
    </div>
  );
}
