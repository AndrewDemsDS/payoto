// Atlas: the whole network as glowing clusters (one colour per sector), faint links between trading
// partners, names on the biggest companies and on everyone as you zoom in.
// Things to do: click a company · find debt circles · switch sample / live (in the top bar).
import React, { useCallback, useMemo } from "react";
import Stage from "./Stage.jsx";
import { colourOf } from "./data.js";
import { Labels } from "./Names.jsx";

// a soft glow per colour, drawn once and stamped for every dot
const sprites = {};
function sprite(colour) {
  if (sprites[colour]) return sprites[colour];
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d");
  const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grad.addColorStop(0, colour);
  grad.addColorStop(0.28, colour);
  grad.addColorStop(0.42, colour + "88");
  grad.addColorStop(1, colour + "00");
  g.fillStyle = grad;
  g.fillRect(0, 0, 64, 64);
  return (sprites[colour] = c);
}

export function radius(model, i, zoom) {
  // live: only six companies, some with no trade yet, so no dot is too small to see or tap
  return ((model.kind === "live" ? 5 : 2) + 8 * model.weight[i]) * Math.min(2.2, Math.pow(zoom, 0.35));
}

export default function Atlas({ model, selected, onSelect, onHover, hidden, circle, stageRef }) {
  const n = model.nodes;
  const bounds = useMemo(() => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const d of n) { x0 = Math.min(x0, d.ax); x1 = Math.max(x1, d.ax); y0 = Math.min(y0, d.ay); y1 = Math.max(y1, d.ay); }
    const p = Math.max(x1 - x0, y1 - y0) * 0.08 + 0.05;
    return [x0 - p, y0 - p, x1 + p, y1 + p];
  }, [n]);

  // links batched by the seller's colour, cached in world units
  const paths = useMemo(() => {
    const by = {};
    for (const e of model.edges) {
      const a = n[e.s], b = n[e.t];
      if (hidden.has(a.sector) || hidden.has(b.sector)) continue;
      const p = (by[a.sector] ||= new Path2D());
      p.moveTo(a.ax, a.ay);
      p.lineTo(b.ax, b.ay);
    }
    return by;
  }, [model, hidden]); // eslint-disable-line react-hooks/exhaustive-deps

  const centroids = useMemo(() => {
    const c = {};
    n.forEach((d, i) => {
      const s = (c[d.sector] ||= { x: 0, y: 0, w: 0 });
      const w = model.weight[i] + 0.05;
      s.x += d.ax * w; s.y += d.ay * w; s.w += w;
    });
    return Object.entries(c).map(([k, v]) => ({ key: k, x: v.x / v.w, y: v.y / v.w }));
  }, [model]); // eslint-disable-line react-hooks/exhaustive-deps

  // which nodes and edges stand out right now
  const focus = useMemo(() => {
    if (circle) {
      const nodes = new Set(circle.members);
      const loop = circle.members.map((m, i) => [m, circle.members[(i + 1) % circle.members.length]]);
      return { nodes, loop };
    }
    if (selected == null) return null;
    const nodes = new Set([selected]);
    const edges = [...model.out[selected], ...model.inn[selected]];
    edges.forEach((ei) => { nodes.add(model.edges[ei].s); nodes.add(model.edges[ei].t); });
    return { nodes, edges };
  }, [selected, circle, model]);

  const draw = useCallback((ctx, v) => {
    // links
    v.world(ctx);
    ctx.lineWidth = 0.9 / v.k;
    ctx.globalAlpha = focus ? 0.025 : Math.min(0.11, 0.045 * Math.pow(v.zoom, 0.4));
    for (const [sector, p] of Object.entries(paths)) {
      ctx.strokeStyle = colourOf(sector);
      ctx.stroke(p);
    }
    ctx.globalAlpha = 1;
    if (focus?.edges) {
      ctx.lineWidth = 1.3 / v.k;
      for (const ei of focus.edges) {
        const e = model.edges[ei];
        const a = n[e.s], b = n[e.t];
        if (hidden.has(a.sector) || hidden.has(b.sector)) continue;
        ctx.strokeStyle = e.overdue > 0 ? "rgba(232,93,81,0.85)" : e.s === selected ? "rgba(58,214,160,0.7)" : "rgba(242,211,91,0.65)";
        ctx.beginPath(); ctx.moveTo(a.ax, a.ay); ctx.lineTo(b.ax, b.ay); ctx.stroke();
      }
    }
    if (focus?.loop) {
      ctx.lineWidth = 2.4 / v.k;
      ctx.strokeStyle = "#e85d51";
      ctx.setLineDash([8 / v.k, 6 / v.k]);
      ctx.lineDashOffset = -v.t * 30 / v.k;
      for (const [a, b] of focus.loop) {
        ctx.beginPath(); ctx.moveTo(n[a].ax, n[a].ay); ctx.lineTo(n[b].ax, n[b].ay); ctx.stroke();
      }
      ctx.setLineDash([]);
      // an arrowhead halfway along each bill: from the company that owes to the one it owes
      ctx.fillStyle = "#e85d51";
      for (const [a, b] of focus.loop) {
        const mx = (n[a].ax + n[b].ax) / 2, my = (n[a].ay + n[b].ay) / 2;
        const ang = Math.atan2(n[b].ay - n[a].ay, n[b].ax - n[a].ax), s = 9 / v.k;
        ctx.beginPath();
        ctx.moveTo(mx + Math.cos(ang) * s, my + Math.sin(ang) * s);
        ctx.lineTo(mx + Math.cos(ang + 2.5) * s, my + Math.sin(ang + 2.5) * s);
        ctx.lineTo(mx + Math.cos(ang - 2.5) * s, my + Math.sin(ang - 2.5) * s);
        ctx.closePath(); ctx.fill();
      }
    }

    // dots
    v.screen(ctx);
    ctx.globalCompositeOperation = "lighter";
    for (let i = 0; i < n.length; i++) {
      const d = n[i];
      if (hidden.has(d.sector)) continue;
      const x = v.sx(d.ax), y = v.sy(d.ay);
      if (x < -20 || y < -20 || x > v.w + 20 || y > v.h + 20) continue;
      const r = radius(model, i, v.zoom) * 2.4;
      ctx.globalAlpha = focus && !focus.nodes.has(i) ? 0.18 : 0.92;
      ctx.drawImage(sprite(colourOf(d.sector)), x - r, y - r, r * 2, r * 2);
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;

    // the selected company: a teal ring
    for (let i = 0; i < n.length; i++) {
      const d = n[i];
      if (i !== selected || hidden.has(d.sector)) continue;
      const r = radius(model, i, v.zoom) + 4;
      ctx.beginPath();
      ctx.arc(v.sx(d.ax), v.sy(d.ay), r, 0, Math.PI * 2);
      ctx.strokeStyle = "#1ba2af";
      ctx.lineWidth = 2.5;
      ctx.stroke();
    }

    // sector names when zoomed out, company names as you zoom in
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    const taken = new Labels(); // sector names claim their space first, then company names fit round them
    if (v.zoom < 2.4 && !focus && model.kind !== "live") { // live: one company per sector, its name is enough
      ctx.globalAlpha = Math.max(0, Math.min(1, (2.4 - v.zoom) / 0.8)) * 0.95;
      const fs = v.w < 520 ? 11 : 13; // a phone-sized box gets smaller sector names
      ctx.font = `800 ${fs}px 'Inter Variable', system-ui, sans-serif`;
      for (const c of centroids) {
        if (hidden.has(c.key)) continue;
        const label = model.sectors.find((s) => s.key === c.key)?.label.toUpperCase() || c.key;
        ctx.lineWidth = 4; ctx.strokeStyle = "rgba(5,9,11,0.85)";
        const lw = ctx.measureText(label).width;
        // keep the whole name inside the box while its cluster is on screen, and step it down or up
        // a line if another sector name is already there
        let x = v.sx(c.x), y = v.sy(c.y);
        if (x > 0 && x < v.w) x = Math.max(lw / 2 + 8, Math.min(v.w - lw / 2 - 8, x));
        // a name that has nearly faded out no longer holds its space
        if (ctx.globalAlpha > 0.3) for (const dy of [0, fs + 5, -(fs + 5), 2 * (fs + 5), -2 * (fs + 5)]) {
          if (taken.place(x - lw / 2 - 4, y + dy - 9, x + lw / 2 + 4, y + dy + 9)) { y += dy; break; }
        }
        ctx.strokeText(label, x, y);
        ctx.fillStyle = colourOf(c.key);
        ctx.fillText(label, x, y);
      }
      ctx.globalAlpha = 1;
    }
    // Which company names show: the biggest companies (by money billed plus bought) first. At the
    // starting zoom the 20 biggest; the number grows with the square of the zoom (80 at 2x, so all of
    // them). A name is skipped if it would cover one already drawn. Selected or circle companies always show.
    const count = n.length <= 15 ? n.length : Math.round(20 * v.zoom * v.zoom);
    const must = new Set(focus ? focus.nodes : []);
    // while a debt circle is open only its own companies are named, so the loop reads cleanly
    const labelled = circle ? [...must] : [...must, ...model.rank.slice(0, count).filter((i) => !must.has(i))];
    for (const i of labelled) {
      const d = n[i];
      if (hidden.has(d.sector)) continue;
      const gap = radius(model, i, v.zoom) + 9;
      let x = v.sx(d.ax), y = v.sy(d.ay) - gap;
      if (x < -100 || y < -20 || x > v.w + 100 || y > v.h + 20) continue;
      const big = model.rankOf[i] < 12 || i === selected;
      ctx.font = `${big ? 800 : 650} ${big ? 13 : 11.5}px 'Inter Variable', system-ui, sans-serif`;
      ctx.lineWidth = 3.5; ctx.strokeStyle = "rgba(5,9,11,0.9)";
      const name = d.name.replace(/ Ltd$/, "");
      const w = ctx.measureText(name).width;
      // a company whose dot is in view keeps its whole name inside the box
      if (x > 0 && x < v.w && w + 12 < v.w) x = Math.max(w / 2 + 6, Math.min(v.w - w / 2 - 6, x));
      // the name goes just above its dot; if that spot is taken, just below it
      if (!taken.place(x - w / 2 - 2, y - 8, x + w / 2 + 2, y + 8)) {
        const below = v.sy(d.ay) + gap;
        if (taken.place(x - w / 2 - 2, below - 8, x + w / 2 + 2, below + 8)) y = below;
        else if (!must.has(i)) continue;
      }
      ctx.strokeText(name, x, y);
      ctx.fillStyle = focus && !focus.nodes.has(i) ? "rgba(244,247,248,0.4)" : "#f4f7f8";
      ctx.fillText(name, x, y);
    }
  }, [model, paths, centroids, focus, hidden, selected, circle]); // eslint-disable-line react-hooks/exhaustive-deps

  const pick = useCallback((sx, sy, v) => {
    let best = null, bd = Infinity;
    for (let i = 0; i < n.length; i++) {
      const d = n[i];
      if (hidden.has(d.sector)) continue;
      const dx = v.sx(d.ax) - sx, dy = v.sy(d.ay) - sy;
      const dd = dx * dx + dy * dy;
      const r = Math.max(12, radius(model, i, v.zoom) + 3); // small dots still get a finger-sized target; the nearest wins
      if (dd < r * r && dd < bd) { bd = dd; best = i; }
    }
    return best;
  }, [model, hidden]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <Stage ref={stageRef} fit={bounds} draw={draw} pick={pick} onHover={onHover} onClick={onSelect}
      animate={!!circle} deps={[draw]} maxZoom={60} hoverZoom={2.5}
      label="Map of companies as dots, grouped and coloured by sector, with lines between companies that trade." />
  );
}
