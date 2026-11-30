import React, { useEffect, useState } from "react";
import { api, day } from "./api.js";

// The story guide: says which step we are on, who acts, and what to press.
// It reads the shared event feed, so it is the same whoever you are acting as.

const WHO = {
  bakery: { user: "u_bakery_owner", label: "Eleni's Bakery" },
  mill: { user: "u_mill_owner", label: "Stonegrind Flour" },
  market: { user: "u_market_approver", label: "Fresh Market" },
  bank: { user: "u_bank_operator", label: "Bank of Cyprus" },
};

export function storyStep(events, today) {
  const has = (type, test = () => true) => events.some((e) => e.type === type && !e.payload?.demo_only && test(e.payload || {}));
  const count = (type) => events.filter((e) => e.type === type).length;
  const funded = (org) => has("funding.confirmed", (p) => p.holder_id === org);
  const waitingForBank = count("quote.reserved") > count("funding.confirmed") + count("funding.declined");
  const answered = new Set(events.filter((e) => ["claim.assigned", "assignment.declined"].includes(e.type)).map((e) => e.payload.assignment_id));
  const openOffer = events.some((e) => e.type === "assignment.proposed" && !answered.has(e.payload.assignment_id));

  const flourApproved = has("debt.approved", (p) => p.creditor_id === "biz_mill" && p.debtor_id === "biz_bakery");
  const flourSent = has("invoice.issued", (p) => p.seller_id === "biz_mill" && p.buyer_id === "biz_bakery");

  // A side scenario (Debt circles) is not part of the story: no step to show.
  if (has("clearing.done") && !has("invoice.approved") && !has("delivery.activated") && !has("receipt.flagged")) return { side: true, n: 0 };
  if (has("receivable.defaulted"))
    return { n: STEPS, done: true, title: "The supermarket did not pay", text: "The bank carries the loss. Eleni and Stonegrind keep their money." };
  if (has("settlement.done")) return { n: STEPS, done: true, title: "Story complete", text: "One payment from the supermarket paid everyone." };

  // Before the e-cheque: Eleni ships with a sticker, the supermarket taps it and approves the invoice.
  if (!has("invoice.approved")) {
    const invoiced = has("invoice.issued", (p) => p.seller_id === "biz_bakery" && p.buyer_id === "biz_market");
    if (invoiced)
      return { n: 3, who: "market", title: "The supermarket approves the invoice", text: "In Jinius. Approved, it becomes an e-cheque.", action: "Approve" };
    if (has("receipt.flagged"))
      return { n: 2, who: "bank", title: "Held: the tap came too soon", text: "The truck cannot have arrived yet, so no invoice until the bank checks." };
    if (has("delivery.activated"))
      return { n: 2, who: "market", tap: true, title: "The supermarket taps the sticker", text: "It counts what arrived: 50 of 52 crates. Only that is invoiced." };
    if (flourApproved)
      return { n: 1, who: "bakery", title: "Eleni ships 52 crates of bread", text: "A sticker goes on the crates.", action: "Load the truck" };
    return { n: 0, start: true, title: "Start the story", text: "Eleni's Bakery sells bread to a big supermarket and owes €3,000 to her flour mill." };
  }
  if (waitingForBank)
    return { n: funded("biz_bakery") ? 9 : 5, who: "bank", title: "The bank pays", text: "It lends against the supermarket's promise.", action: "Pay" };
  if (!funded("biz_bakery"))
    return { n: 4, who: "bakery", title: "Eleni gets cash today", text: "She takes €5,000 now and keeps €3,000 for her flour bill.", action: "See the price → Send to the bank" };
  // Eleni can only pass a piece to pay a real, approved flour bill. "Start" seeds one; without it
  // the mill sends the bill and the bakery approves it first.
  if (!has("assignment.proposed") && !flourApproved && !flourSent)
    return { n: 6, who: "mill", title: "Stonegrind sends its flour bill", text: "€3,000, through Jinius.", action: "Send invoice" };
  if (!has("assignment.proposed") && !flourApproved)
    return { n: 6, who: "bakery", title: "Eleni approves the flour bill", text: "Then she can pay it with her e-cheque.", action: "Approve bill" };
  if (!has("assignment.proposed"))
    return { n: 6, who: "bakery", title: "Eleni pays her flour bill with the rest", text: "She passes €3,000 of the e-cheque to Stonegrind.", action: "Pay Stonegrind Flour's €3,000.00 bill with it" };
  if (openOffer)
    return { n: 7, who: "mill", title: "Stonegrind accepts", text: "The flour bill is paid.", action: "Accept" };
  if (!funded("biz_mill"))
    return { n: 8, who: "mill", title: "Stonegrind gets cash today too", text: "One invoice, two businesses paid early.", action: "See the price → Send to the bank" };
  const due = events.filter((e) => e.type === "invoice.approved").map((e) => e.payload.due_date).sort().pop();
  if (today && due && today > due)
    return { n: 10, who: "bank", title: "The supermarket has not paid", text: "The due date has passed. The bank marks the e-cheque as not paid.", action: "Mark as not paid" };
  return { n: 10, who: "market", clock: true, title: "Due date: the supermarket pays once", text: "The bank splits the €8,000 between the holders.", action: "Pay now" };
}

const STEPS = 10;
// Demo controls need the bank operator role when the server runs against the live sandboxes.
export const OPERATOR = "u_bank_operator";
export const START = () => api(OPERATOR, "POST", "/demo/scenario/start");
export const START_TOAST = "Start: Eleni owes Stonegrind €3,000 for flour";
// Presenter fallback when the NFC part is not wanted: the invoice is already approved.
export const SKIP_DELIVERY = () => api(OPERATOR, "POST", "/demo/scenario/approved");

// One slim line above the screen: the step, who acts, and one button. Dismissible.
// The presenter's guide follows the whole story, so it reads the bank's feed itself. Only the step
// (fixed story text) reaches the screen: the feed never goes to a company's own screens.
function useStoryFeed() {
  const [events, setEvents] = useState([]);
  useEffect(() => {
    let alive = true;
    const load = () => api(OPERATOR, "GET", "/events?after=0").then((e) => alive && setEvents(e)).catch(() => {});
    load();
    const t = setInterval(load, 2500);
    return () => { alive = false; clearInterval(t); };
  }, []);
  return events;
}

export default function Guide({ user, setUser, run, busy, today, onClose }) {
  const events = useStoryFeed();
  const step = storyStep(events, today);
  const who = step.who ? WHO[step.who] : null;
  const due = events.filter((e) => e.type === "invoice.approved").map((e) => e.payload.due_date).sort().pop();
  const beforeDue = step.clock && today && due && today < due;
  const here = who && who.user === user;

  // Make the button to press glow, so nobody hunts for it on stage.
  useEffect(() => {
    const wanted = here && step.action && !beforeDue ? step.action.split(" → ").map((t) => t.trim()) : [];
    document.querySelectorAll(".content button.pulse").forEach((b) => b.classList.remove("pulse"));
    if (!wanted.length) return;
    document.querySelectorAll(".content button").forEach((b) => {
      if (!b.closest(".guide-line") && wanted.includes(b.textContent.trim())) b.classList.add("pulse");
    });
  });

  if (step.side) return null;
  const count = step.done ? "Done" : step.start ? "Ready" : `${step.n}/${STEPS}`;
  const doing = here && step.action && !beforeDue ? ` · press ${step.action}` : "";
  const full = `${step.done ? "Done" : step.start ? "Ready" : `Step ${step.n} of ${STEPS}`}${who ? `, ${who.label} acts` : ""}: ${step.title}. ${step.text}`;
  return (
    <div className="guide-line" role="status" title={full}>
      <span className="gl-n">{count}</span>
      <span className="gl-text">{who && <b>{here ? "You" : who.label}:</b>} {step.title}{doing}</span>
      <span className="gl-act">
        {step.done || step.start ? (
          <button disabled={busy} onClick={() => run(async () => { await START(); setUser(WHO.bakery.user); }, START_TOAST)}>{step.done ? "Start again" : "Start"}</button>
        ) : beforeDue ? (
          <button disabled={busy} onClick={() => run(async () => { await api(OPERATOR, "POST", "/demo/clock", { today: due }); setUser(WHO.market.user); }, `It is now ${day(due)}, the due date`)}>Go to the due date</button>
        ) : who && !here ? (
          <button onClick={() => setUser(who.user)}>Switch to {who.label}</button>
        ) : step.tap ? (
          <TapButton run={run} busy={busy} />
        ) : null}
      </span>
      {onClose && <button className="gl-x" aria-label="Hide the story guide" onClick={onClose}>✕</button>}
      <i className="gl-bar" style={{ width: `${Math.min(100, (step.n / STEPS) * 100)}%` }} />
    </div>
  );
}

// Step 2 on one screen: what the buyer's phone does when it taps the sticker. On stage the phone taps
// the real sticker; this opens the same page here. The truck is moved to "arrived" first, else the
// transit check holds a tap that comes minutes after loading.
function TapButton({ run, busy }) {
  return <button disabled={busy} onClick={() => run(async () => {
    const all = await api(WHO.bakery.user, "GET", "/deliveries"); // the seller's view carries the sticker link
    const d = all.find((x) => x.status === "IN_TRANSIT" && x.tag_url);
    if (!d) throw new Error("No truck on the road");
    await api(OPERATOR, "POST", `/demo/deliveries/${d.id}/age`, { minutes: 60 });
    window.location.href = d.tag_url;
  })}>Open the sticker here</button>;
}
