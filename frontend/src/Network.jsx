import React, { useEffect, useRef, useState } from "react";
import { api, day, eur } from "./api.js";
import Trust from "./Trust.jsx";
import { Pause, Play, SkipForward, X } from "lucide-react";
import { bankSources, owner, useRefreshEvent } from "./ui.jsx";

const money = (c) => "€" + (c / 100).toLocaleString("en-GB", { maximumFractionDigits: 0 });
const FILTERS = [["all", "All"], ["open", "Open"], ["overdue", "Overdue"]];
const STATUS = { open: "Open", overdue: "Overdue", paid: "Paid", not_paid: "Not paid" };
const isLate = (e) => e.status === "overdue" || e.status === "not_paid";
// Settled entirely by cancelling it in a debt circle (no cash ever moved on it).
const isCleared = (e) => e.status === "paid" && e.cleared_cents > 0 && e.cleared_cents >= e.face_cents;
const colour = (e) => (e.status === "paid" ? "#b9c9ca" : isLate(e) ? "var(--bad)" : "#00989b");
const marker = (e) => (e.status === "paid" ? "paid" : isLate(e) ? "late" : "open");

// The supply chain, laid out as a chain: suppliers on the left, big buyers on the right (goods
// flow left to right). Each e-cheque is an arrow from the company that owes to the company owed.
const CARD_W = 172, CARD_H = 60, COL_GAP = 120, ROW_GAP = 34, ARC = 70;
const BANK_ROOM = CARD_H + 56; // space above the chain for the Bank of Cyprus card (replay only)
const STEP_MS = 3000, CAPTION_MS = 2200;
// Phone: one column, top to bottom (bank, buyers, their suppliers...).
const V_CARD_W = 196, V_ROW_GAP = 86, V_W = 400;

// How far each company is from the end customer: big buyers are 0, whoever sells to them 1, and so on
// (shortest distance, so circles of debt do not loop). Companies with no path go furthest left.
function tiers(nodes, edges) {
  const depth = {};
  // The chain ends at the big buyers. A company's own view may show none, so then it ends at whoever
  // only buys (never sells) on this map; failing that, at the first company.
  let ends = nodes.filter((n) => n.kind === "buyer").map((n) => n.org_id);
  if (!ends.length) ends = nodes.filter((n) => !edges.some((e) => e.creditor_id === n.org_id)).map((n) => n.org_id);
  if (!ends.length && nodes.length) ends = [nodes[0].org_id];
  const queue = [...ends];
  queue.forEach((id) => { depth[id] = 0; });
  while (queue.length) {
    const buyer = queue.shift();
    for (const e of edges) {
      if (e.debtor_id === buyer && depth[e.creditor_id] === undefined) { // the creditor sold to this buyer
        depth[e.creditor_id] = depth[buyer] + 1;
        queue.push(e.creditor_id);
      }
    }
  }
  // Anyone not reached that way (e.g. a company's own view of a side deal) goes one step left of a
  // company it deals with, so related companies sit side by side; strangers go furthest left.
  for (let grew = true; grew;) {
    grew = false;
    for (const e of edges) {
      const [x, y] = [e.debtor_id, e.creditor_id];
      if (depth[x] !== undefined && depth[y] === undefined) { depth[y] = depth[x] + 1; grew = true; }
      else if (depth[y] !== undefined && depth[x] === undefined) { depth[x] = depth[y] + 1; grew = true; }
    }
  }
  const max = Math.max(0, ...Object.values(depth));
  nodes.forEach((n) => { if (depth[n.org_id] === undefined) depth[n.org_id] = max + 1; });
  return depth;
}

// An open e-cheque split by holder: the buyer now owes each holder its piece (the bank's pieces one by one,
// when the events say whose they were). Paid or cleared e-cheques stay one arrow to the first seller.
function splitByHolder(edges, events, nm) {
  const out = [];
  for (const e of edges) {
    const hs = e.holders || [];
    const moved = e.status !== "paid" && hs.length > 0 && hs.some((h) => h.holder_id !== e.creditor_id);
    if (!moved) { out.push({ ...e, key: e.invoice_id }); continue; }
    // The bank keeps one position per piece it bought: each is labelled by who sold it to the bank.
    const bankHs = hs.filter((h) => h.holder_id === "bank");
    const sources = bankSources(events, e.receivable_id || e.invoice_id, bankHs);
    hs.forEach((h, hi) => {
      const pieces = h.holder_id === "bank" ? sources[bankHs.indexOf(h)] || [] : [];
      const list = pieces.length ? pieces.map((x) => ({ cents: x.face_cents, of: x.holder_id })) : [{ cents: h.amount_cents, of: null }];
      list.forEach((x, i) => out.push({
        ...e, key: `${e.invoice_id}|${h.holder_id}|${hi}|${i}`, creditor_id: h.holder_id, seller_id: e.creditor_id,
        piece_cents: x.cents, open_cents: x.cents, face_cents: x.cents, piece_of: x.of,
        piece_label: x.of ? `${owner(nm(x.of))}'s piece` : h.holder_id === e.creditor_id ? null
          : h.holder_id === "bank" && bankHs.length > 1 ? "a piece" : `${owner(nm(e.creditor_id))}'s e-cheque`,
      }));
    });
  }
  return out;
}

function useNarrow() {
  const [narrow, setNarrow] = useState(() => window.matchMedia("(max-width: 720px)").matches);
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 720px)");
    const m = () => setNarrow(mq.matches);
    mq.addEventListener("change", m);
    return () => mq.removeEventListener("change", m);
  }, []);
  return narrow;
}

// The bank sees the whole chain: every piece, who holds it, and the money replay. A company sees only
// its own direct deals (who it owes, who owes it, face amounts): no holders, no bank payouts.
export default function Network({ user, orgs, name, events = [], isBank = false }) {
  const narrow = useNarrow();
  const [net, setNet] = useState(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("all");
  const [everyone, setEveryone] = useState(false);
  const [sel, setSel] = useState(null); // { kind: "edge" | "node", id }
  const replay = useReplay(net ? (isBank ? net.flows || [] : []) : null); // null while loading or after a switch
  const loadRef = useRef(null);
  useRefreshEvent(() => loadRef.current?.());

  useEffect(() => {
    let alive = true;
    const load = () => api(user, "GET", "/network")
      .then((n) => { if (alive) { setNet(n); setError(""); } })
      .catch((e) => { if (alive) setError(e.message); });
    setNet(null); setSel(null);
    loadRef.current = load;
    load();
    const t = setInterval(load, 2500);
    return () => { alive = false; loadRef.current = null; clearInterval(t); };
  }, [user]);

  if (!net) return <div className="card">{error || "Loading…"}</div>;

  const nm0 = (id) => net.nodes.find((n) => n.org_id === id)?.name || name(id);
  const own = (e) => e.debtor_id === net.viewer || e.creditor_id === net.viewer;
  const edges = isBank ? splitByHolder(net.edges, events, nm0)
    : net.edges.filter(own).map((e) => ({ ...e, key: e.invoice_id, holders: [] }));
  const shown = edges.filter((e) => filter === "all" || (filter === "open" ? e.status === "open" : isLate(e)));
  const allNodes = net.nodes.filter((n) => n.kind !== "bank"); // the bank is not a company in the chain
  const chainEdges = shown.map((e) => (e.seller_id ? { ...e, creditor_id: e.seller_id } : e)).filter((e) => e.creditor_id !== "bank");
  const used = new Set(shown.flatMap((e) => [e.debtor_id, e.creditor_id]));
  const nodes = allNodes.filter((n) => (isBank && everyone) || used.has(n.org_id) || n.org_id === net.viewer);
  const hidden = allNodes.length - nodes.length;
  const maxFace = Math.max(1, ...edges.map((e) => e.face_cents));
  const nodeOf = Object.fromEntries(allNodes.map((n) => [n.org_id, n]));
  const nm = (id) => nodeOf[id]?.name || name(id);
  const orgOf = (id) => ({ ...(orgs[id] || {}), ...(nodeOf[id] || {}) });

  // ---- layout: one column per tier, deepest suppliers on the left
  const depth = tiers(nodes, chainEdges);
  const pos0 = (e) => depth[e.debtor_id] !== undefined && depth[e.creditor_id] !== undefined;
  const maxDepth = Math.max(0, ...nodes.map((n) => depth[n.org_id]));
  const cols = {};
  [...nodes].sort((a, b) => a.name.localeCompare(b.name)).forEach((n) => { (cols[depth[n.org_id]] ||= []).push(n); });
  const rows = Math.max(1, ...Object.values(cols).map((c) => c.length));
  const flows = isBank ? net.flows || [] : [];
  const hasBank = isBank && (flows.some((f) => f.from_id === "bank" || f.to_id === "bank") || shown.some((e) => e.creditor_id === "bank"));
  const cw = narrow ? V_CARD_W : CARD_W;
  const W = narrow ? V_W : Math.max(760, (maxDepth + 1) * (CARD_W + COL_GAP) + 80);
  // Room above/below the cards only for the arcs that need it (long jumps alternate top, bottom, top...).
  const longJumps = shown.filter((e) => pos0(e) && Math.abs(depth[e.debtor_id] - depth[e.creditor_id]) !== 1).length;
  const TOP = (longJumps > 0 ? ARC + 30 : 16) + (hasBank ? BANK_ROOM : 0), BOTTOM = longJumps > 1 ? ARC + 20 : 16;
  let H = TOP + rows * (CARD_H + ROW_GAP) - ROW_GAP + BOTTOM;
  const pos = {};
  if (narrow) {
    // One column: the bank on top, then the big buyers, then whoever sells to them, and so on.
    const order = Object.keys(cols).map(Number).sort((a, b) => a - b).flatMap((d) => cols[d]);
    const list = [...(hasBank ? [{ org_id: "bank" }] : []), ...order];
    // Two cards with several arrows between them (pieces, or a bill each way) get more room, so the
    // amount labels stack between the cards instead of on them.
    const between = (a, b) => shown.filter((e) => (e.debtor_id === a && e.creditor_id === b) || (e.debtor_id === b && e.creditor_id === a)).length;
    let y = 20 + CARD_H / 2;
    list.forEach((n, i) => {
      if (i) y += CARD_H + V_ROW_GAP + Math.max(0, between(list[i - 1].org_id, n.org_id) - 1) * 48;
      pos[n.org_id] = { x: W / 2, y, row: i };
    });
    H = y + CARD_H / 2 + 20;
  } else Object.entries(cols).forEach(([d, list]) => {
    const x = maxDepth === 0 ? W / 2 : 40 + CARD_W / 2 + (maxDepth - Number(d)) * ((W - 80 - CARD_W) / maxDepth);
    const top = TOP + ((rows - list.length) * (CARD_H + ROW_GAP)) / 2;
    list.forEach((n, i) => { pos[n.org_id] = { x, y: top + i * (CARD_H + ROW_GAP) + CARD_H / 2 }; });
  });
  if (hasBank && !narrow) pos.bank = { x: W / 2, y: 16 + CARD_H / 2 };

  // ---- arrows: neighbours join side to side; longer jumps arc over the top (or under, if one is already there)
  const drawn = shown.filter((e) => pos[e.debtor_id] && pos[e.creditor_id]);
  const ends = {}; // org -> side -> list of {edge, other y} to spread attach points along the card's side
  const pairs = {}; // debtor|creditor -> edges, to fan out several arrows between the same two cards
  // Arrows either way between the same two cards share one fan, so a bill and the bill back never overlap.
  const pairKey = (e) => [e.debtor_id, e.creditor_id].sort().join("|");
  drawn.forEach((e) => { (pairs[pairKey(e)] ||= []).push(e); });
  const fan = (e) => { const l = pairs[pairKey(e)]; const i = l.indexOf(e); return l.length <= 1 ? 0 : (i - (l.length - 1) / 2); };
  const stack = (e, m) => ({ x: m.x, y: m.y + fan(e) * 42 });
  const plan = drawn.map((e) => {
    const a = pos[e.debtor_id], b = pos[e.creditor_id];
    if (narrow) return { e, kind: Math.abs(a.row - b.row) === 1 ? "vline" : "varc" };
    if (e.creditor_id === "bank") return { e, kind: "bank" };
    const gap = Math.round(Math.abs(a.x - b.x) / ((W - 80 - CARD_W) / Math.max(1, maxDepth)));
    const kind = gap === 1 ? "side" : gap === 0 ? "same" : "arc";
    if (kind === "side") {
      const aSide = b.x < a.x ? "left" : "right", bSide = aSide === "left" ? "right" : "left";
      ((ends[e.debtor_id] ||= {})[aSide] ||= []).push({ e, y: b.y });
      ((ends[e.creditor_id] ||= {})[bSide] ||= []).push({ e, y: a.y });
    }
    return { e, kind };
  });
  const slot = (org, side, e) => {
    const list = (ends[org]?.[side] || []).slice().sort((p, q) => p.y - q.y || p.e.invoice_id.localeCompare(q.e.invoice_id));
    const i = list.findIndex((x) => x.e === e);
    return list.length <= 1 ? 0 : -CARD_H / 2 + 12 + (i * (CARD_H - 24)) / (list.length - 1);
  };
  let arcs = 0, sames = 0, varcs = 0;
  const geo = ({ e, kind }) => {
    const a = pos[e.debtor_id], b = pos[e.creditor_id];
    if (kind === "vline") {
      const dir = b.y < a.y ? -1 : 1, off = fan(e) * 62;
      const s = { x: a.x + off, y: a.y + dir * CARD_H / 2 }, t = { x: b.x + off, y: b.y - dir * (CARD_H / 2 + 4) };
      const c1 = { x: s.x, y: s.y + dir * 20 }, c2 = { x: t.x, y: t.y - dir * 20 };
      return { d: `M ${s.x} ${s.y} C ${c1.x} ${c1.y} ${c2.x} ${c2.y} ${t.x} ${t.y}`, m: mid(s, c1, c2, t) };
    }
    if (kind === "varc") {
      const side = varcs++ % 2 === 0 ? 1 : -1, lift = 46 + 14 * Math.floor(varcs / 2);
      const s = { x: a.x + side * cw / 2, y: a.y + fan(e) * 14 }, t = { x: b.x + side * (cw / 2 + 4), y: b.y + fan(e) * 14 };
      const c1 = { x: s.x + side * lift, y: s.y }, c2 = { x: t.x + side * lift, y: t.y };
      return { d: `M ${s.x} ${s.y} C ${c1.x} ${c1.y} ${c2.x} ${c2.y} ${t.x} ${t.y}`, m: mid(s, c1, c2, t) };
    }
    if (kind === "bank") {
      // From the top of the buyer's card up to the bank card, fanned out side by side.
      const off = fan(e) * 70;
      const s = { x: a.x + off * 0.6, y: a.y - CARD_H / 2 };
      const t = { x: b.x + (a.x > b.x ? CARD_W / 2 + 4 : -(CARD_W / 2 + 4)), y: b.y + off * 0.25 };
      const c1 = { x: s.x, y: t.y + 10 }, c2 = { x: (s.x + t.x) / 2, y: t.y };
      return { d: `M ${s.x} ${s.y} C ${c1.x} ${c1.y} ${c2.x} ${c2.y} ${t.x} ${t.y}`, m: mid(s, c1, c2, t) };
    }
    if (kind === "side") {
      const dir = b.x < a.x ? -1 : 1;
      const s = { x: a.x + dir * CARD_W / 2, y: a.y + slot(e.debtor_id, dir < 0 ? "left" : "right", e) };
      const t = { x: b.x - dir * (CARD_W / 2 + 4), y: b.y + slot(e.creditor_id, dir < 0 ? "right" : "left", e) };
      const k = Math.abs(t.x - s.x) / 2;
      const c1 = { x: s.x + dir * k, y: s.y }, c2 = { x: t.x - dir * k, y: t.y };
      return { d: `M ${s.x} ${s.y} C ${c1.x} ${c1.y} ${c2.x} ${c2.y} ${t.x} ${t.y}`, m: mid(s, c1, c2, t) };
    }
    // over the top for the first long jump, under the bottom for the next, and so on
    const up = kind === "same" || arcs++ % 2 === 0, sign = up ? -1 : 1;
    const lift = kind === "same" ? 50 + 45 * sames++ : ARC + 10 * Math.floor(arcs / 2);
    const s = { x: a.x + (kind === "same" ? CARD_W / 2 : 0), y: a.y + (kind === "same" ? 0 : sign * CARD_H / 2) };
    const t = { x: b.x + (kind === "same" ? CARD_W / 2 + 4 : 0), y: b.y + (kind === "same" ? 0 : sign * (CARD_H / 2 + 4)) };
    const c1 = kind === "same" ? { x: s.x + lift, y: s.y } : { x: s.x, y: s.y + sign * lift };
    const c2 = kind === "same" ? { x: t.x + lift, y: t.y } : { x: t.x, y: t.y + sign * lift };
    return { d: `M ${s.x} ${s.y} C ${c1.x} ${c1.y} ${c2.x} ${c2.y} ${t.x} ${t.y}`, m: mid(s, c1, c2, t) };
  };

  const edge = sel?.kind === "edge" ? edges.find((e) => e.key === sel.id) : null;
  const node = sel?.kind === "node" ? nodeOf[sel.id] : null;

  return (
    <div className="net">
      <Totals net={net} isBank={isBank} />
      <div className="card">
        <div className="card-head">
          <h2>Who owes whom</h2>
          <div className="net-filters">
            {isBank && <button className="replay-btn" disabled={!flows.length} onClick={replay.start}
              title={flows.length ? "Watch every payment, in order" : "No money has moved yet"}><Play size={15} strokeWidth={2} fill="currentColor" aria-hidden /> Replay the money</button>}
            {FILTERS.map(([id, label]) => (
              <button key={id} className={filter === id ? "" : "out"} onClick={() => setFilter(id)}>{label}</button>
            ))}
          </div>
        </div>
        {edges.length === 0 ? (
          <div className="muted net-empty">{isBank ? "No e-cheques yet. They appear here once an invoice is approved." : "No deals of yours yet. Your approved invoices and bills appear here."}</div>
        ) : (
          <>
            <div className="net-legend">
              <span><i className="l-open" />Open</span><span><i className="l-late" />Overdue or not paid</span>
              <span><i className="l-paid" />Paid or cleared</span><span><i className="l-dash" />Not backed by the bank</span>
              <span className="muted">The arrow points to who gets paid</span>
              {isBank && (hidden > 0 || everyone) && (
                <label className="net-all"><input type="checkbox" checked={everyone} onChange={(ev) => setEveryone(ev.target.checked)} /> Show all companies{hidden > 0 ? ` (${hidden} more)` : ""}</label>
              )}
            </div>
            <div className={`net-scroll ${narrow ? "vertical" : ""}`}>
            <svg className="net-map" style={{ maxWidth: narrow ? W : W * 1.15 }} viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Who owes whom" onClick={() => setSel(null)}>
              <defs>
                {[["open", "#00989b"], ["late", "#b4231a"], ["paid", "#b9c9ca"]].map(([id, fill]) => (
                  <marker key={id} id={`net-arrow-${id}`} viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="14" markerHeight="14" orient="auto-start-reverse">
                    <path d="M 0 0 L 10 5 L 0 10 z" fill={fill} />
                  </marker>
                ))}
              </defs>
              {placeLabels(plan.map((pl) => {
                const e = pl.e, g0 = geo(pl), g = { ...g0, m: stack(e, g0.m) };
                const label = isCleared(e) ? "cleared" : e.status === "paid" ? "paid"
                  : money(e.open_cents);
                const pieceNote = e.piece_label && !(e.cleared_cents > 0) ? e.piece_label : null;
                // Partly cancelled in a debt circle: a second, smaller line under what is still open.
                const note = !isCleared(e) && e.status !== "paid" && e.cleared_cents > 0 ? `${money(e.cleared_cents)} cleared` : pieceNote;
                const lw = Math.max(14 + label.length * 7.5, note ? 14 + note.length * 6.2 : 0);
                const lh = note ? 36 : 24;
                return { e, g, label, pieceNote, note, lw, lh };
              }), W).map(({ e, g, label, pieceNote, note, lw, lh }) => {
                const on = sel?.kind === "edge" && sel.id === e.key;
                return (
                  <g key={e.key} className="net-edge" onClick={(ev) => { ev.stopPropagation(); setSel({ kind: "edge", id: e.key }); }}>
                    <path d={g.d} fill="none" stroke="transparent" strokeWidth="16" />
                    <path d={g.d} fill="none" stroke={colour(e)} strokeWidth={2 + (5 * e.face_cents) / maxFace}
                      strokeDasharray={e.bank_backed ? undefined : "8 6"} opacity={sel && !on ? 0.35 : 1}
                      markerEnd={`url(#net-arrow-${marker(e)})`} />
                    <g opacity={sel && !on ? 0.5 : 1}>
                      <rect x={g.m.x - lw / 2} y={g.m.y - lh / 2} width={lw} height={lh} rx="12" fill="#fff" stroke={colour(e)} strokeWidth={on ? 2.5 : 1.5} />
                      <text x={g.m.x} y={g.m.y + (note ? -1.5 : 4.5)} textAnchor="middle" fontSize="13" fontWeight="700" fill="#0e2a2d">{label}</text>
                      {note && <text x={g.m.x} y={g.m.y + 12} textAnchor="middle" fontSize="10.5" fontWeight="700" fill={pieceNote ? "#5d7275" : "#2e8b57"}>{note}</text>}
                    </g>
                  </g>
                );
              })}
              {hasBank && pos.bank && (
                <g className="net-node bank-node" onClick={(ev) => { ev.stopPropagation(); setSel({ kind: "node", id: "bank" }); }}>
                  <rect x={pos.bank.x - cw / 2} y={pos.bank.y - CARD_H / 2} width={cw} height={CARD_H} rx="14"
                    fill="#fbf3f8" stroke="#9e4c7c" strokeWidth="2.5" />
                  <text x={pos.bank.x} y={pos.bank.y - 3} textAnchor="middle" fontSize="14" fontWeight="700" fill="#333">Bank of Cyprus</text>
                  <text x={pos.bank.x} y={pos.bank.y + 16} textAnchor="middle" fontSize="11.5" fill="#9e4c7c">Pays early, collects once</text>
                </g>
              )}
              {nodes.map((n) => {
                const p = pos[n.org_id], me = n.org_id === net.viewer;
                const on = sel?.kind === "node" && sel.id === n.org_id;
                // A company is told only whether its own customers are bank-approved: a missing key says
                // nothing, so it never reads as "Not approved" or "Suspended". The bank sees the full status.
                const approved = n.bank_approved ?? n.trusted;
                const sub = n.kind === "buyer"
                  ? (isBank
                    ? (n.programme_status === "SUSPENDED" ? ["Suspended", "#b4231a"] : approved ? [n.grade ? `Bank-approved · Grade ${n.grade}` : "Bank-approved buyer", "#007274"] : ["Not approved by the bank", "#5d7275"])
                    : me ? ["You", "#5d7275"] : approved === true ? ["Bank-approved buyer", "#007274"] : ["Buyer", "#5d7275"])
                  : [me ? "You" : "Small business", "#5d7275"];
                const label = n.name.length > 22 ? n.name.slice(0, 21) + "…" : n.name;
                return (
                  <g key={n.org_id} className="net-node" onClick={(ev) => { ev.stopPropagation(); setSel({ kind: "node", id: n.org_id }); }}>
                    <rect x={p.x - cw / 2} y={p.y - CARD_H / 2} width={cw} height={CARD_H} rx="14"
                      fill={me ? "#eef5f5" : "#fff"} stroke={on || me ? "#007274" : n.kind === "buyer" ? "#5a55b0" : "#00989b"} strokeWidth={on ? 3.5 : me ? 3 : 2} />
                    <text x={p.x} y={p.y - 3} textAnchor="middle" fontSize="14" fontWeight="700" fill="#0e2a2d">{label}</text>
                    <text x={p.x} y={p.y + 16} textAnchor="middle" fontSize="11.5" fill={sub[1]}>{sub[0]}</text>
                  </g>
                );
              })}
              <Coin flow={replay.flow} k={replay.k} pos={pos} />
            </svg>
            </div>
            {replay.flow && (
              <div className="replay-ctl">
                <span className="replay-step">Step {replay.i} of {replay.n}</span>
                <button className="out" onClick={replay.pause} aria-label={replay.paused ? "Play" : "Pause"}>{replay.paused ? <Play size={14} aria-hidden /> : <Pause size={14} aria-hidden />}{replay.paused ? "Play" : "Pause"}</button>
                <button className="out" onClick={replay.next} aria-label="Next step"><SkipForward size={14} aria-hidden />Next</button>
                <button className="out" onClick={replay.stop} aria-label="Stop the replay"><X size={14} aria-hidden />Stop</button>
              </div>
            )}
            {isBank && <div className={`replay-caption ${replay.flow ? "on" : ""}`} aria-live="polite">
              {replay.flow ? replay.flow.caption : flows.length ? "Press Replay the money to watch every payment, in order."
                : "No money has moved yet. Once a business is paid early or a buyer pays, press Replay the money to watch it."}
            </div>}
            <Panel edge={edge} node={isBank && sel?.kind === "node" && sel.id === "bank" ? { org_id: "bank", name: "Bank of Cyprus" } : node} nm={nm} orgOf={orgOf} viewer={net.viewer} edges={edges} isBank={isBank} />
          </>
        )}
      </div>
    </div>
  );
}

// Plays money movements one after another, about 3 s each. start() replays all; new movements (polling)
// play live. Pause, Next and Stop, with "Step i of n".
function useReplay(flows) {
  const [state, setState] = useState({ flow: null, k: 0, i: 0, n: 0, paused: false });
  const queue = useRef([]);
  const raf = useRef(0);
  const seen = useRef(null); // highest seq already shown; null until the first load
  const cur = useRef({ flow: null, k: 0, i: 0, n: 0, paused: false });
  const set = (x) => { cur.current = { ...cur.current, ...x }; setState({ ...cur.current }); };

  const play = (flow, k0) => {
    cancelAnimationFrame(raf.current);
    const ms = flow.kind === "cleared" ? CAPTION_MS : STEP_MS;
    const t0 = performance.now() - k0 * ms;
    const tick = (now) => {
      const k = Math.min(1, (now - t0) / ms);
      set({ flow, k });
      if (k < 1) raf.current = requestAnimationFrame(tick);
      else raf.current = requestAnimationFrame(() => next());
    };
    raf.current = requestAnimationFrame(tick);
  };
  const next = () => {
    cancelAnimationFrame(raf.current);
    const flow = queue.current.shift();
    if (!flow) { set({ flow: null, k: 0, i: 0, n: 0, paused: false }); return; }
    set({ flow, k: 0, i: cur.current.i + 1, paused: false });
    play(flow, 0);
  };
  const begin = (list) => { queue.current = [...list]; set({ i: 0, n: list.length, paused: false }); next(); };

  useEffect(() => {
    if (flows === null) {
      // Loading (first open or another person): stop any replay and treat the next answer as the start.
      cancelAnimationFrame(raf.current);
      queue.current = [];
      seen.current = null;
      set({ flow: null, k: 0, i: 0, n: 0, paused: false });
      return;
    }
    const top = flows.reduce((m, f) => Math.max(m, f.seq), 0);
    if (seen.current === null) { seen.current = top; return; }
    if (top < seen.current) { seen.current = top; return; } // Start again: numbering restarted
    const fresh = flows.filter((f) => f.seq > seen.current);
    seen.current = top;
    if (fresh.length && !cur.current.flow) begin(fresh);
    else if (fresh.length) { queue.current.push(...fresh); set({ n: cur.current.n + fresh.length }); }
  }, [flows]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => cancelAnimationFrame(raf.current), []);

  const start = () => begin(flows || []);
  const pause = () => {
    if (!cur.current.flow) return;
    if (cur.current.paused) { set({ paused: false }); play(cur.current.flow, cur.current.k); }
    else { cancelAnimationFrame(raf.current); set({ paused: true }); }
  };
  const stop = () => { cancelAnimationFrame(raf.current); queue.current = []; set({ flow: null, k: 0, i: 0, n: 0, paused: false }); };
  // The Next button: while paused it shows the next payment and stays paused (half way, so the coin
  // and its amount are in view); while playing it skips ahead and keeps playing.
  const step = () => {
    if (!cur.current.paused) { next(); return; }
    cancelAnimationFrame(raf.current);
    const flow = queue.current.shift();
    if (!flow) { set({ flow: null, k: 0, i: 0, n: 0, paused: false }); return; }
    set({ flow, k: flow.kind === "cleared" ? 1 : 0.5, i: cur.current.i + 1, paused: true });
  };
  return { ...state, start, pause, next: step, stop };
}

// A € coin with its amount, travelling from one card to the other on a gentle curve.
function Coin({ flow, k, pos }) {
  if (!flow || flow.kind === "cleared") return null;
  const a = pos[flow.from_id], b = pos[flow.to_id];
  if (!a || !b) return null; // a company not on the map right now: caption only
  const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2; // ease in-out
  const c = { x: (a.x + b.x) / 2, y: Math.min(a.y, b.y) - 40 };
  const x = (1 - e) * (1 - e) * a.x + 2 * (1 - e) * e * c.x + e * e * b.x;
  const y = (1 - e) * (1 - e) * a.y + 2 * (1 - e) * e * c.y + e * e * b.y;
  const label = eur(flow.amount_cents);
  const lw = 16 + label.length * 7.6;
  const fade = k > 0.92 ? (1 - k) / 0.08 : 1;
  const showLabel = k > 0.3 && k < 0.7; // near either card the label would sit on the company name
  return (
    <g className="coin" opacity={fade} pointerEvents="none">
      <path d={`M ${a.x} ${a.y} Q ${c.x} ${c.y} ${b.x} ${b.y}`} fill="none" stroke="#e0a43a" strokeWidth="2" strokeDasharray="4 6" opacity="0.6" />
      <circle cx={x} cy={y} r="15" fill="#f2b632" stroke="#b8861b" strokeWidth="2" />
      <text x={x} y={y + 5} textAnchor="middle" fontSize="15" fontWeight="700" fill="#6b4a00">€</text>
      {showLabel && <>
        <rect x={x - lw / 2} y={y - 44} width={lw} height="24" rx="12" fill="#fff" stroke="#e0a43a" strokeWidth="1.5" />
        <text x={x} y={y - 27} textAnchor="middle" fontSize="13" fontWeight="700" fill="#333">{label}</text>
      </>}
    </g>
  );
}

// Move arrow labels apart so none sits on another (and each stays clickable): a label that overlaps
// one already placed moves down (then up) by its height until it is clear. Kept inside the width.
function placeLabels(list, W) {
  const placed = [];
  const hit = (a, b) => Math.abs(a.x - b.x) * 2 < a.w + b.w + 6 && Math.abs(a.y - b.y) * 2 < a.h + b.h + 4;
  const clampX = (x, w) => Math.min(W - w / 2 - 2, Math.max(w / 2 + 2, x));
  return list.map((l) => {
    const x = clampX(l.g.m.x, l.lw);
    let box = { x, y: l.g.m.y, w: l.lw, h: l.lh };
    const free = (b) => !placed.some((p) => hit(p, b));
    if (!free(box)) {
      // First beside the label in the way (same height), then above or below it.
      const side = placed.filter((p) => hit(p, box)).flatMap((p) => [p.x + (p.w + l.lw) / 2 + 8, p.x - (p.w + l.lw) / 2 - 8])
        .map((nx) => ({ ...box, x: clampX(nx, l.lw) })).sort((a, b) => Math.abs(a.x - x) - Math.abs(b.x - x)).find(free);
      if (side) box = side;
    }
    for (let k = 1; k < 12 && !free(box); k++) {
      const step = Math.ceil(k / 2) * (l.lh + 6) * (k % 2 ? 1 : -1);
      box = { ...box, x, y: l.g.m.y + step };
    }
    placed.push(box);
    return { ...l, g: { ...l.g, m: { x: box.x, y: box.y } } };
  });
}

// The point halfway along a cubic curve.
function mid(s, c1, c2, t) {
  return { x: (s.x + 3 * c1.x + 3 * c2.x + t.x) / 8, y: (s.y + 3 * c1.y + 3 * c2.y + t.y) / 8 };
}

function Totals({ net, isBank }) {
  const t = net.totals || {};
  const items = isBank && "open_debt_cents" in t
    ? [["Open debt", t.open_debt_cents], ["Paid early by the bank", t.paid_early_cents], ["Cancelled in circles", t.cleared_cents]]
    : [["You owe", t.owes_cents], ["Still owed to you", t.owed_cents], ["E-cheques you hold", t.holds_cents]];
  // All zero: say why in one line instead of three empty cards.
  if (items.every(([, c]) => !c)) {
    return <div className="card net-zero muted">{isBank ? "Nothing open right now." : "Nothing open in your name right now."}</div>;
  }
  return (
    <div className="net-totals">
      {items.map(([label, c]) => (
        <div key={label} className="card"><div className="muted small">{label}</div><div className="big">{eur(c || 0)}</div></div>
      ))}
    </div>
  );
}


// "Owes Bank of Cyprus €8,000 (Eleni's piece €5,000 + Stonegrind's piece €3,000)".
function owesLines(orgId, edges, nm) {
  const open = edges.filter((e) => e.debtor_id === orgId && e.status !== "paid");
  const by = {};
  open.forEach((e) => { (by[e.creditor_id] ||= []).push(e); });
  return Object.entries(by).map(([to, list]) => {
    const total = list.reduce((s, e) => s + e.open_cents, 0);
    const parts = list.filter((e) => e.piece_label).map((e) => `${e.piece_label} ${eur(e.open_cents)}`);
    return `Owes ${to === "bank" ? "Bank of Cyprus" : nm(to)} ${eur(total)}${parts.length > 1 ? ` (${parts.join(" + ")})` : parts.length ? ` (${parts[0]})` : ""}`;
  });
}

function Panel({ edge, node, nm, orgOf, viewer, edges = [], isBank = false }) {
  if (edge) {
    const e = edge;
    const party = isBank || viewer === e.debtor_id || viewer === e.creditor_id;
    // The bank: the pieces of this e-cheque, each with its holder and its own amount.
    const pieces = isBank ? edges.filter((x) => x.invoice_id === e.invoice_id && x.status !== "paid") : [];
    const cls = e.status === "paid" ? "paid" : isLate(e) ? "bad" : "wait";
    return (
      <div className="net-panel">
        {e.piece_label && <div className="small muted">{e.piece_label}: {eur(e.open_cents)} of {e.number}, now owed to {e.creditor_id === "bank" ? "Bank of Cyprus" : nm(e.creditor_id)}</div>}
        <div className="row"><b>E-cheque {e.number}</b><span className={`status ${cls}`}>{isCleared(e) ? "Cleared in a debt circle" : STATUS[e.status] || e.status}</span></div>
        <dl>
          <dt>From (owes)</dt><dd>{nm(e.debtor_id)}</dd>
          <dt>To (owed)</dt><dd>{e.creditor_id === "bank" ? "Bank of Cyprus" : nm(e.creditor_id)}</dd>
          <dt>Face value</dt><dd>{eur(e.face_cents)}</dd>
          <dt>Still open</dt><dd>{eur(e.open_cents)}</dd>
          <dt>Due</dt><dd>{day(e.due_date)}</dd>
          <dt>Bank</dt><dd>{e.bank_backed ? "Backed by the bank" : "Not backed by the bank"}</dd>
          {party ? (
            <>
              <dt>Cancelled in circles</dt><dd>{eur(e.cleared_cents)}</dd>
              <dt>Paid with pieces</dt><dd>{eur(e.paid_with_pieces_cents)}</dd>
              <dt>Jinius reference</dt><dd className="mono">{e.jinius_ref || "—"}</dd>
            </>
          ) : null}
        </dl>
        {isBank && <>
          <div className="small"><b>Who holds it</b></div>
          {pieces.length === 0 ? <div className="muted small">Nobody holds a piece.</div> : (
            <ul className="net-holders">
              {pieces.map((x) => (
                <li key={x.key} className={x.key === e.key ? "on" : ""}>
                  <span>{x.creditor_id === "bank" ? "Bank of Cyprus" : nm(x.creditor_id)}{x.piece_label ? ` (${x.piece_label})` : ""}</span>
                  <b>{eur(x.open_cents)}</b>
                </li>
              ))}
            </ul>
          )}
        </>}
      </div>
    );
  }
  if (node) {
    const o = orgOf(node.org_id), t = node.totals;
    const owes = owesLines(node.org_id, edges, nm);
    const owedToBank = edges.filter((e) => e.creditor_id === "bank" && e.status !== "paid");
    if (node.org_id === "bank")
      return (
        <div className="net-panel">
          <div className="row"><b>Bank of Cyprus</b></div>
          {owedToBank.length === 0 ? <div className="muted small">Holds no open e-cheques.</div>
            : owedToBank.map((e) => <div className="small" key={e.key}>{nm(e.debtor_id)} owes the bank {eur(e.open_cents)}{e.piece_label ? ` (${e.piece_label})` : ""}, due {day(e.due_date)}</div>)}
        </div>
      );
    return (
      <div className="net-panel">
        <div className="row"><b>{node.name}</b><Trust org={o} /></div>
        {owes.map((l) => <div className="small owes-line" key={l}>{l}</div>)}
        {node.rate_bps != null && (isBank || node.org_id === viewer) && <div className="muted small">Early payment rate {(node.rate_bps / 100).toFixed(2)}%</div>}
        {t ? (
          <dl>
            <dt>Owes</dt><dd>{eur(t.owes_cents)}</dd>
            <dt>Is owed</dt><dd>{eur(t.owed_cents)}</dd>
            <dt>Holds</dt><dd>{eur(t.holds_cents)}</dd>
          </dl>
        ) : <div className="muted small">Totals are shown for your own company.</div>}
      </div>
    );
  }
  return <div className="net-panel muted">Click a company or an arrow to see details.</div>;
}
