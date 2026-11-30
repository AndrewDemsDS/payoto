import React, { useEffect, useState } from "react";
import { api, day, eur } from "./api.js";
import { Avatar, Chip, shortDay, useRefreshEvent } from "./ui.jsx";

// Jinius's own status names, in plain words. An unknown one is split into words ("PartiallyPaid" -> "Partially paid").
const JINIUS_STATUS = {
  WaitingApproval: "Waiting for approval", PendingApproval: "Waiting for approval", Draft: "Draft", Issued: "Sent",
  Approved: "Approved", Rejected: "Rejected", Paid: "Paid", PartiallyPaid: "Part paid", PaymentPending: "Payment on its way",
  PaymentAccepted: "Paid", Cancelled: "Cancelled", Canceled: "Cancelled", Overdue: "Overdue", Settled: "Paid",
};
export const jiniusStatus = (s) => {
  if (!s) return "Not known";
  if (JINIUS_STATUS[s]) return JINIUS_STATUS[s];
  const words = String(s).replace(/[_-]+/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").trim().toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
};

// Earlier invoices from the company's Jinius history (the sample year the advisor and the decision model read).
export default function History({ user, org, name }) {
  const [h, setH] = useState(null);
  const [all, setAll] = useState(false);
  const [open, setOpen] = useState(null);
  const load = () => api(user, "GET", "/advisor/history?limit=500").then(setH).catch(() => setH({ invoices: [], total: 0 }));
  useEffect(() => { load(); }, [user]); // eslint-disable-line react-hooks/exhaustive-deps
  useRefreshEvent(load);
  if (!h) return <div className="panel"><div className="empty">Loading the history…</div></div>;
  if (!h.invoices.length) return null;
  const nm = (id) => h.names?.[id] || name(id);
  const rows = all ? h.invoices : h.invoices.slice(0, 12);
  const outcome = (r) => r.paid_date
    ? (r.days_late > 0 ? [`Paid ${r.days_late} day${r.days_late === 1 ? "" : "s"} late`, r.days_late > 7 ? "bad" : "wait"] : ["Paid on time", "ok"])
    : r.overdue_days > 0 ? [`Overdue ${r.overdue_days} days`, "bad"]
    : [r.status ? jiniusStatus(r.status) : "Not paid yet", "wait"]; // the same plain status as the detail below
  return (
    <div className="panel history">
      <div className="panel-head"><b>Earlier invoices</b><span className="muted small">Jinius history, not financeable in PAYOTO · {h.total} invoices (sample data)</span></div>
      {rows.map((r) => {
        const sent = r.seller_id === org;
        const other = sent ? r.buyer_id : r.seller_id;
        const [label, tone] = outcome(r);
        return (
          <React.Fragment key={r.number + r.seller_id}>
          <div className={`rowc tap ${open === r.number ? "on" : ""}`} role="button" tabIndex={0} aria-expanded={open === r.number}
            onClick={() => setOpen(open === r.number ? null : r.number)}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(open === r.number ? null : r.number); } }}>
            <span className="well"><Avatar org={other} name={nm(other)} /></span>
            <span className="t">{nm(other)}</span>
            <span className={`a ${sent ? "plus" : ""}`}>{sent ? "+" : "−"}{eur(r.amount_cents)}</span>
            <span className="sub"><Chip tone={tone}>{label}</Chip><span className="no">{r.number}</span></span>
            <span className="d">Due {shortDay(r.due_date)}</span>
          </div>
          {open === r.number && (
            <dl className="kv hist-detail">
              <dt>Invoice</dt><dd>{r.number}</dd>
              <dt>{sent ? "Customer" : "Supplier"}</dt><dd>{nm(other)}</dd>
              <dt>Issued</dt><dd>{day(r.issue_date)}</dd>
              <dt>Due</dt><dd>{day(r.due_date)} ({r.terms_days} days)</dd>
              <dt>Amount</dt><dd>{eur(r.amount_cents)}</dd>
              <dt>Paid</dt><dd>{eur(r.paid_cents)}{r.part_payments ? " (in parts)" : ""}</dd>
              <dt>Paid on</dt><dd>{r.paid_date ? day(r.paid_date) : "Not yet"}</dd>
              <dt>Timing</dt><dd>{r.paid_date ? (r.days_late > 0 ? `${r.days_late} days late` : r.days_late < 0 ? `${-r.days_late} days early` : "On the due date")
                : r.overdue_days > 0 ? `${r.overdue_days} days overdue` : "Not due yet"}</dd>
              <dt>Status in Jinius</dt><dd>{jiniusStatus(r.status)}</dd>
            </dl>
          )}
          </React.Fragment>
        );
      })}
      {h.invoices.length > 12 && <button className="link" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show ${h.invoices.length - 12} more`}</button>}
    </div>
  );
}
