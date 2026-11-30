// Name map: every company is just its name, all of them at once, placed by two measures from its invoices.
//   left → right   mostly buys → mostly sells (its place in the supply chain)
//   top → bottom   pays its own bills on time → pays late (value-weighted days late)
// The generator already moved names apart so none overlap; here they fade in one by one, and the
// whole page zooms like a map. Things to do: search (top bar) · click a name to light up its partners ·
// colour by sector or by payment.
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Stage from "./Stage.jsx";
import { colourOf } from "./data.js";

const PAY = (d) => (d.overdue_out > 0 && d.pays_late > 20 ? "#e85d51" : d.pays_late > 10 ? "#f2d35b" : d.pays_late > 3 ? "#7fd1c7" : "#3ad6a0");
const W = 1000, H = 640;
const FONT = [16, 13, 11]; // world units, same as NAME_FONT in backend/fixtures/generate_economy.py
const REVEAL_S = 2.4;
const MIN_PX = 9.5; // smallest readable name on screen

// World position of a company on the name map (also used by the top bar's search to fly there).
export function namesXY(model, d) {
  return [d.nx * W, d.ny * H];
}

// screen boxes already used by a label (a coarse grid keeps the check cheap); the atlas uses it
export class Labels {
  constructor(cell = 48) { this.cell = cell; this.grid = new Map(); }
  place(x0, y0, x1, y1) {
    const c = this.cell;
    const keys = [];
    for (let gx = Math.floor(x0 / c); gx <= Math.floor(x1 / c); gx++)
      for (let gy = Math.floor(y0 / c); gy <= Math.floor(y1 / c); gy++) {
        const k = gx * 100003 + gy;
        keys.push(k);
        for (const b of this.grid.get(k) || []) if (x0 < b[2] && x1 > b[0] && y0 < b[3] && y1 > b[1]) return false;
      }
    const box = [x0, y0, x1, y1];
    for (const k of keys) { if (!this.grid.has(k)) this.grid.set(k, []); this.grid.get(k).push(box); }
    return true;
  }
}

const font = (model, i) => {
  const r = model.rankOf[i];
  return r < 20 ? FONT[0] : r < 80 ? FONT[1] : FONT[2];
};
const hash = (i) => { const x = Math.sin(i * 12.9898 + 78.233) * 43758.5453; return x - Math.floor(x); };

export default function Names({ model, selected, onSelect, onHover, hidden, colourBy, stageRef }) {
  const n = model.nodes;
  const drawn = useRef([]); // [index, x0, y0, x1, y1] of each name on screen
  const [revealing, setRevealing] = useState(!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
  useEffect(() => {
    const t = setTimeout(() => setRevealing(false), REVEAL_S * 1000 + 500);
    return () => clearTimeout(t);
  }, []);

  // open on the whole cloud; names too small to read wait until you zoom in (see draw)
  const fit = useMemo(() => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const d of n) { x0 = Math.min(x0, d.nx * W); x1 = Math.max(x1, d.nx * W); y0 = Math.min(y0, d.ny * H); y1 = Math.max(y1, d.ny * H); }
    return [x0 - 150, y0 - 50, x1 + 150, y1 + 50]; // room for the longest names at the edges
  }, [n]);
  // reveal order: big names first, then the rest in a scattered order
  const delay = useMemo(() => {
    const order = model.rank.map((i, r) => [i, r < 20 ? r * 0.01 : 0.2 + hash(i)]).sort((a, b) => a[1] - b[1]);
    const d = new Array(n.length);
    order.forEach(([i], k) => { d[i] = (k / order.length) * REVEAL_S; });
    return d;
  }, [model]); // eslint-disable-line react-hooks/exhaustive-deps

  const partners = useMemo(() => {
    if (selected == null) return null;
    const s = new Set([selected]);
    model.out[selected].forEach((ei) => s.add(model.edges[ei].t));
    model.inn[selected].forEach((ei) => s.add(model.edges[ei].s));
    return s;
  }, [selected, model]);

  const draw = useCallback((ctx, v) => {
    drawn.current = [];
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    // links of the selected company, under the names
    if (selected != null) {
      const a = n[selected];
      ctx.lineWidth = 1;
      for (const ei of [...model.out[selected], ...model.inn[selected]]) {
        const e = model.edges[ei];
        const b = n[e.s === selected ? e.t : e.s];
        if (hidden.has(b.sector)) continue;
        ctx.strokeStyle = e.overdue > 0 ? "rgba(232,93,81,0.55)" : e.s === selected ? "rgba(58,214,160,0.4)" : "rgba(242,211,91,0.4)";
        ctx.beginPath(); ctx.moveTo(v.sx(a.nx * W), v.sy(a.ny * H)); ctx.lineTo(v.sx(b.nx * W), v.sy(b.ny * H)); ctx.stroke();
      }
    }
    // Which names show: each name has a fixed spot and a size set by how much it trades (top 20 big,
    // next 60 medium, the rest small), and it grows as you zoom. On screen no name is drawn smaller than
    // MIN_PX. Names are drawn biggest first; a name that would cover one already drawn waits until you
    // zoom in far enough for it to fit. The selected company and its partners always show.
    const taken = new Labels(40);
    const must = (i) => i === selected || (partners && partners.has(i));
    const order = partners ? [...partners, ...model.rank] : model.rank;
    const seen = new Set();
    for (const i of order) {
      if (seen.has(i)) continue;
      seen.add(i);
      const d = n[i];
      if (hidden.has(d.sector)) continue;
      const x = v.sx(d.nx * W), y = v.sy(d.ny * H);
      if (x < -200 || y < -30 || x > v.w + 200 || y > v.h + 30) continue;
      const age = revealing ? (v.t - delay[i]) / 0.35 : 1;
      if (age <= 0) continue;
      const fs = Math.max(MIN_PX, font(model, i) * v.k);
      const name = d.name.replace(/ Ltd$/, "");
      const on = partners ? partners.has(i) : true;
      ctx.font = `${model.rankOf[i] < 80 || i === selected ? 750 : 600} ${fs}px 'Inter Variable', system-ui, sans-serif`;
      const w = ctx.measureText(name).width;
      if (!taken.place(x - w / 2 - 2, y - fs * 0.55, x + w / 2 + 2, y + fs * 0.55) && !must(i)) continue;
      ctx.globalAlpha = Math.min(1, age) * (on ? 1 : 0.14);
      if (i === selected) {
        ctx.strokeStyle = "#1ba2af";
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.roundRect(x - w / 2 - fs * 0.4, y - fs * 0.75, w + fs * 0.8, fs * 1.5, fs * 0.75);
        ctx.stroke();
      }
      ctx.fillStyle = i === selected ? "#ffffff" : colourBy === "pay" ? PAY(d) : colourOf(d.sector);
      ctx.fillText(name, x, y + (age < 1 ? (1 - age) * 4 : 0));
      drawn.current.push([i, x - w / 2 - 4, y - fs * 0.6 - 5, x + w / 2 + 4, y + fs * 0.6 + 5]); // a little slack for fingers
    }
    ctx.globalAlpha = 1;
  }, [model, partners, hidden, colourBy, selected, revealing, delay]); // eslint-disable-line react-hooks/exhaustive-deps

  // hover and click: only names that are on screen now
  const pick = useCallback((sx, sy) => {
    const list = drawn.current;
    for (let k = list.length - 1; k >= 0; k--) {
      const [i, x0, y0, x1, y1] = list[k];
      if (sx >= x0 && sx <= x1 && sy >= y0 && sy <= y1) return i;
    }
    return null;
  }, []);

  return (
    <>
      <Stage ref={stageRef} fit={fit} draw={draw} pick={pick} onHover={onHover} onClick={onSelect}
        animate={revealing} deps={[draw]} minZoom={0.3} maxZoom={6} hoverZoom={2}
        label="Every company shown as its name. Left to right: mostly buys to mostly sells. Top to bottom: pays on time to pays late." />
      {model.kind !== "live" && <>
        <div className="nx-axis ax-l">← Mostly buys</div>
        <div className="nx-axis ax-r">Mostly sells →</div>
        <div className="nx-axis ax-t">↑ Pays its bills on time</div>
        <div className={"nx-axis ax-b" + (colourBy === "pay" ? " pay" : "")}>Pays late ↓</div>
      </>}
    </>
  );
}
