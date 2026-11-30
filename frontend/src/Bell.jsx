import React, { useEffect, useRef, useState } from "react";
import { api, day } from "./api.js";
import { Bell as BellIcon } from "lucide-react";
import { useRefreshEvent } from "./ui.jsx";

// The bell in the top bar: what happened to this company's e-cheques (for now: the bank bought a piece).
// The list comes from the server; which ones were read is remembered in this browser, per company.
export default function Bell({ user }) {
  const [notes, setNotes] = useState([]);
  const [open, setOpen] = useState(false);
  const [seen, setSeen] = useState(() => readSeen(user));
  const box = useRef(null);
  useRefreshEvent(() => api(user, "GET", "/notifications").then(setNotes).catch(() => {}));

  useEffect(() => {
    setSeen(readSeen(user));
    setOpen(false);
    let alive = true;
    const load = () => api(user, "GET", "/notifications").then((n) => { if (alive) setNotes(n); }).catch(() => {});
    load();
    const t = setInterval(load, 2500);
    return () => { alive = false; clearInterval(t); };
  }, [user]);

  // Close when clicking outside.
  useEffect(() => {
    if (!open) return;
    const close = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  // Read state by time, not by number: "Start again" restarts the numbering.
  const newest = notes.reduce((m, n) => (n.at && n.at > m ? n.at : m), "");
  const isNew = (n) => !!n.at && n.at > seen;
  const unread = notes.filter(isNew).length;
  const toggle = () => {
    if (!open && newest > seen) { setSeen(newest); writeSeen(user, newest); }
    setOpen(!open);
  };

  return (
    <div className="bell" ref={box}>
      <button className={`bell-btn ${unread ? "has" : ""}`} onClick={toggle}
        aria-label={unread ? `${unread} new notification${unread === 1 ? "" : "s"}` : "Notifications"}>
        <BellIcon size={18} strokeWidth={1.8} aria-hidden />{unread > 0 && <span className="bell-count">{unread}</span>}
      </button>
      {open && (
        <div className="bell-list" role="dialog" aria-label="Notifications">
          <div className="bell-head">Notifications</div>
          {notes.length === 0 ? <div className="muted small bell-empty">Nothing yet.</div> : notes.map((n, idx) => {
            const title = n.title || kindTitle(n.kind || n.type);
            const body = n.text || n.message || n.body || "";
            return (
              <div className={`bell-item ${isNew(n) ? "new" : ""} ${toneOf(n)}`} key={n.id ?? n.seq ?? idx}>
                <b>{title}</b>
                {body && <div className="small">{body}</div>}
                {n.at && <div className="muted small">{day(n.at)}</div>}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// Any kind the server adds later still reads well: a known title, else its name in words.
const KINDS = {
  "funding.confirmed": "Bank of Cyprus paid you early", "funding.declined": "Bank of Cyprus said no",
  "assignment.proposed": "You were offered part of an e-cheque", "assignment.declined": "Your offer was declined",
  "claim.assigned": "Your offer was accepted", "settlement.done": "A payment came in", "invoice.approved": "Invoice approved",
  "invoice.issued": "New invoice", "receivable.defaulted": "Not paid on time", "clearing.done": "Cleared in a debt circle",
};
const kindTitle = (k) => {
  if (!k) return "Update";
  if (KINDS[k]) return KINDS[k];
  const w = String(k).replace(/[._-]+/g, " ").trim().toLowerCase();
  return w.charAt(0).toUpperCase() + w.slice(1);
};
const toneOf = (n) => (n.tone === "bad" || /declin|default|refus|reject/.test(String(n.kind || n.type || "")) ? "bad" : "");

const key = (user) => `payoto.seen.${user}`;
function readSeen(user) { try { return localStorage.getItem(key(user)) || ""; } catch { return ""; } }
function writeSeen(user, seq) { try { localStorage.setItem(key(user), String(seq)); } catch { /* private window */ } }
