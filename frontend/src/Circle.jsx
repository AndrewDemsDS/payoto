import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { eur } from "./api.js";

const money = (c) => "€" + Math.round(Math.max(0, c) / 100).toLocaleString("en-GB");
const ease = (x) => (x <= 0 ? 0 : x >= 1 ? 1 : 1 - Math.pow(1 - x, 3));
const clamp = (x) => Math.max(0, Math.min(1, x));
const DRAW = 900, GAP = 200, HOLD = 600, CLEAR = 1500; // ms: each arrow draws, a short hold, then the amounts count down

// Put the bills in the order the money goes round (A owes B, B owes C, C owes A), so they draw as a loop.
function inOrder(bills) {
  const left = [...bills], out = [];
  while (left.length) {
    const prev = out[out.length - 1];
    const i = prev ? left.findIndex((b) => b.debtor_id === prev.creditor_id) : 0;
    out.push(left.splice(i < 0 ? 0 : i, 1)[0]);
  }
  return out;
}

const reduced = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

// Plays once when it scrolls into view, and again on Replay. Reduced motion: shows the end at once.
function useTimeline(total, box) {
  const [t, setT] = useState(0);
  const [run, setRun] = useState(0);
  useEffect(() => {
    if (reduced()) { setT(total); return undefined; }
    let raf = 0, start = 0, io = null;
    const tick = (now) => {
      if (!start) start = now;
      const v = now - start;
      setT(v);
      if (v < total) raf = requestAnimationFrame(tick);
    };
    const go = () => { setT(0); start = 0; raf = requestAnimationFrame(tick); };
    if (!run && typeof IntersectionObserver !== "undefined" && box.current) {
      io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { io.disconnect(); go(); } }, { threshold: 0.3 });
      io.observe(box.current);
    } else go();
    return () => { cancelAnimationFrame(raf); if (io) io.disconnect(); };
  }, [total, run, box]);
  return [t, () => setRun((r) => r + 1)];
}

// A debt circle drawn live: the companies appear as dots, then each bill is drawn as an arrow from who
// owes to who is owed, one after the other, its amount counting up on top. Once the loop closes (done),
// every amount counts down by what was cancelled and the settled arrows fade: the debt is gone, no cash moved.
//   bills: [{ id, debtor_id, creditor_id, before, after }]
//   done:  true once the debt is cancelled; false shows the loop and what could be cancelled
export default function Circle({ bills: raw, name, done = false, org }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return undefined;
    setWidth(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const bills = inOrder(raw);
  const step = DRAW + GAP;
  const drawn = bills.length * step;
  const total = drawn + (done ? HOLD + CLEAR : 0);
  const [t, replay] = useTimeline(total, box);
  // The clearing, 0..1: the amounts on the arrows count down. The headline totals below are final
  // from the first frame, so no in-between number is ever shown as the total.
  const q = done ? ease((t - drawn - HOLD) / CLEAR) : 0;

  const W = Math.max(280, Math.min(560, width || 520));
  const compact = W < 420;
  const NODE = compact ? 30 : 34, FONT = compact ? 14 : 15, BEND = compact ? 22 : 28, TILT = 0.38;

  const orgs = [];
  for (const b of bills) for (const o of [b.debtor_id, b.creditor_id]) if (!orgs.includes(o)) orgs.push(o);
  const rx = Math.min(170, W / 2 - NODE - (compact ? 24 : 56)), ry = compact ? 86 : 98;
  const start = orgs.length === 2 ? Math.PI : -Math.PI / 2;
  const pos = Object.fromEntries(orgs.map((o, i) => {
    const a = start + (i * 2 * Math.PI) / orgs.length;
    return [o, { x: W / 2 + rx * Math.cos(a), y: ry * Math.sin(a) }];
  }));

  const short = (o) => {
    const s = name(o).replace(/ (Ltd|Services|Flour|Farm)$/, "").replace("Magics ", "").replace(/'s Bakery$/, "");
    const max = compact ? 8 : 10;
    return s.length > max ? s.slice(0, max - 1) + "…" : s;
  };

  const edges = bills.map((b, i) => {
    const p = pos[b.debtor_id], r = pos[b.creditor_id];
    const dx = r.x - p.x, dy = r.y - p.y, len = Math.hypot(dx, dy) || 1;
    const ux = dx / len, uy = dy / len, nx = uy, ny = -ux; // the bend side depends on the direction
    const cos = Math.cos(TILT), sin = Math.sin(TILT);
    const s0 = { x: p.x + NODE * (cos * ux + sin * nx), y: p.y + NODE * (cos * uy + sin * ny) };
    const R2 = NODE + 3;
    const e = { x: r.x + R2 * (-cos * ux + sin * nx), y: r.y + R2 * (-cos * uy + sin * ny) };
    const m = { x: (s0.x + e.x) / 2, y: (s0.y + e.y) / 2 };
    const c = { x: m.x + nx * BEND, y: m.y + ny * BEND };
    const lw = 7 * FONT * 0.62, lh = FONT + 6;
    const off = BEND / 2 + 8 + Math.abs(nx) * lw / 2 + Math.abs(ny) * lh / 2;
    const label = { x: Math.min(W - lw / 2 - 2, Math.max(lw / 2 + 2, m.x + nx * off)), y: m.y + ny * off };
    const p1 = clamp((t - i * step) / DRAW);
    const value = b.before - (b.before - b.after) * q;
    return { b, d: `M ${s0.x} ${s0.y} Q ${c.x} ${c.y} ${e.x} ${e.y}`, label, p1, value, lh };
  });

  const ys = [...Object.values(pos).flatMap((p) => [p.y - NODE, p.y + NODE]),
    ...edges.flatMap(({ label, lh }) => [label.y - lh / 2, label.y + lh / 2])];
  const top = Math.min(...ys) - 6, H = Math.max(...ys) + 6 - top;

  const before = bills.reduce((s, b) => s + b.before, 0);
  const afterSum = bills.reduce((s, b) => s + b.after, 0);
  const removed = before - afterSum; // the debt removed from the bills drawn here
  const mine = org ? bills.filter((b) => b.debtor_id === org || b.creditor_id === org) : [];
  const oweLess = mine.filter((b) => b.debtor_id === org).reduce((s, b) => s + b.before - b.after, 0);
  const owedLess = mine.filter((b) => b.creditor_id === org).reduce((s, b) => s + b.before - b.after, 0);
  const lessLine = oweLess && owedLess ? `You owe ${money(oweLess)} less and are owed ${money(owedLess)} less`
    : oweLess ? `You owe ${money(oweLess)} less` : `You are owed ${money(owedLess)} less`;
  const finished = t >= total;
  const settled = (b) => done && q >= 1 && b.after === 0;

  return (
    <div className={`circle-pic ${q > 0 ? "clearing" : ""}`} ref={box} data-edges={edges.length}>
      <svg width={W} height={H} viewBox={`0 ${top} ${W} ${H}`} role="img"
        aria-label={`${bills.length} bills in a circle: debt ${eur(before)}${done ? `, cleared to ${eur(afterSum)} with no cash` : ""}`}>
        <defs>
          {[["arrow", "cp-arrow"], ["arrow-done", "cp-arrow-done"]].map(([id, cls]) => (
            <marker key={id} id={`circle-${id}`} viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse"
              markerWidth="11" markerHeight="11" orient="auto">
              <path d="M 0 0 L 10 5 L 0 10 z" className={cls} />
            </marker>
          ))}
        </defs>
        {edges.map(({ b, d, p1 }) => {
          const gone = settled(b);
          return (
            <path key={b.id} d={d} fill="none" data-edge={b.id} pathLength="1" className={gone ? "cp-edge gone" : "cp-edge"}
              strokeWidth={3 - q * (b.after === 0 ? 1.5 : 0.8)} strokeLinecap="round"
              strokeDasharray={gone ? "0.025 0.025" : "1 1"} strokeDashoffset={gone ? 0 : 1 - ease(p1)}
              markerEnd={p1 >= 1 ? `url(#circle-${gone ? "arrow-done" : "arrow"})` : undefined} />
          );
        })}
        {orgs.map((o, i) => (
          <g key={o} style={{ opacity: ease(clamp(t / 300 - i * 0.3)) }}>
            <circle cx={pos[o].x} cy={pos[o].y} r={NODE} className={`cp-node ${q > 0 ? "ok" : ""}`} strokeWidth={2 + q} />
            <text x={pos[o].x} y={pos[o].y} textAnchor="middle" dominantBaseline="central" fontSize={compact ? 11 : 12}
              fontWeight="800" className="cp-name">{short(o)}</text>
          </g>
        ))}
        {edges.map(({ b, label, p1, value }) => p1 > 0 && (
          <text key={b.id} x={label.x} y={label.y} textAnchor="middle" dominantBaseline="central" fontSize={FONT} fontWeight="800"
            className={settled(b) ? "cp-amt ok" : "cp-amt"}>
            {settled(b) ? "€0 ✓" : money(value)}
          </text>
        ))}
      </svg>
      <div className="circle-sum">
        {done
          ? <><b className="money">{org && mine.length ? lessLine : `${money(removed)} of debt removed`}</b>
            <span className="circle-sum-sub">No cash moved{org ? "" : ` · the ${bills.length} bills went from ${money(before)} to ${money(afterSum)}`}</span></>
          : <>{org && mine.length ? <b>{lessLine} once cleared</b> : <>Debt in the circle <b>{money(before)}</b></>}
            <span className="circle-sum-sub">{org ? "No cash moves" : `${money(removed)} of it can be cancelled, no cash moves`}</span></>}
      </div>
      {finished && !reduced() && <button type="button" className="circle-replay" onClick={replay}>↻ Replay</button>}
    </div>
  );
}

// Bills for the picture, from the bank's preview (planned) or from clearing.done events (done).
export function billsFromCircles(circles) {
  const by = {};
  for (const c of circles) for (const b of c.bills || []) {
    const x = by[b.invoice_id] || (by[b.invoice_id] = { id: b.invoice_id, debtor_id: b.debtor_id, creditor_id: b.creditor_id, before: b.owed_before_cents, after: b.owed_before_cents });
    x.after -= b.cleared_cents;
  }
  return Object.values(by);
}

// The clearing.done events of the latest run (one run emits one event per circle, back to back).
// PAYOTO clears circles by itself after each approval, so automatic runs since the last reset count
// as one result: the whole debt it cleared.
export function lastClearing(events) {
  const auto = events.filter((e) => e.type === "clearing.done" && e.payload?.by === "payoto-auto");
  const last = [...events].reverse().find((e) => e.type === "clearing.done");
  if (last?.payload?.by === "payoto-auto") return auto.map((e) => e.payload);
  const out = [];
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e.type === "clearing.done") out.unshift(e.payload);
    else if (out.length && !e.type.startsWith("jinius.")) break;
  }
  return out;
}
