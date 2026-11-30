import React from "react";
import { AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame } from "remotion";
import shotsJson from "../public/shots.json";
import { Beat, Card as CardSpec, STORY } from "./story";

// ---------- layout: the phone app on white (Jinius colours), the story told on the left ----------
export const FPS = 30;
const W = 1920, H = 1080;
const IMG = { w: 780, h: 1688 };              // captured phone screen
const SCREEN_H = 930;                          // phone screen height on the canvas
const S = SCREEN_H / IMG.h;                    // screenshot -> canvas
const SCREEN = { w: IMG.w * S, h: SCREEN_H };
const PHONE = { cx: 1330, cy: H / 2 };         // phone centre
const BG = "#ffffff", TEAL = "#1ba2af", CORAL = "#e85d51", INK = "#2f3337", SUBTXT = "#5d6469", TEXT_X = 150, TEXT_W = 760;

// Desktop shots (the bank and the big buyer): a 1200x760 browser captured at 1.6x, shown in a plain
// browser window on the right, about 1:1 with the app's own pixels so its text stays readable.
const DIMG = { w: 1920, h: 1216 };
const BAR = 46;                                // the window's address bar
const DW = 1190;                               // browser viewport width on the canvas
const DS = DW / DIMG.w;
const DSCREEN = { w: DW, h: DIMG.h * DS };
const DORIGIN = { x: W - DW - 70, y: (H - DSCREEN.h - BAR) / 2 + BAR };
const DTEXT_X = 90, DTEXT_W = DORIGIN.x - DTEXT_X - 60;
type Kind = "phone" | "desktop";
const geo = (k: Kind) => k === "desktop"
  ? { S: DS, img: DIMG, origin: DORIGIN }
  : { S, img: IMG, origin: { x: PHONE.cx - SCREEN.w / 2, y: PHONE.cy - SCREEN.h / 2 } };
const FONT = "Nunito, system-ui, sans-serif";

type Shot = { id: string; kind: Kind; file: string; url?: string; target: { x: number; y: number; w: number; h: number } | null };
const SHOTS: Record<string, Shot> = Object.fromEntries((shotsJson as { shots: Shot[] }).shots.map((s) => [s.id, s]));

// ---------- timeline ----------
type Pt = [number, number];
type Zoom = { x: number; y: number; s: number };
type Seg = Beat & { i: number; start: number; dur: number; kind: "phone" | "card"; dev: Kind; shotObj?: Shot;
  readF: number; moveF: number; clickAt: number; from?: Pt; to?: Pt; bend: number; zoomNow: Zoom; title: string; sub: string; who: string };

const rand = (i: number, k: number) => { const v = Math.sin(i * 12.9898 + k * 78.233) * 43758.5453; return v - Math.floor(v); };
const aim = (t: Shot["target"]): Pt => [t!.x + t!.w * (0.4 + 0.2 * rand(t!.x, 1)), t!.y + t!.h * (0.42 + 0.16 * rand(t!.y, 2))];
const NO_ZOOM: Zoom = { x: IMG.w / 2, y: IMG.h / 2, s: 1 };

function build(): { segs: Seg[]; total: number } {
  const segs: Seg[] = [];
  let f = 0, title = "", sub = "", who = "";
  const last: Record<Kind, Pt> = { phone: [IMG.w * 0.5, IMG.h * 0.62], desktop: [DIMG.w * 0.62, DIMG.h * 0.45] };
  STORY.forEach((b, i) => {
    const shotObj = b.shot ? SHOTS[b.shot] : undefined;
    if (b.shot && !shotObj) throw new Error(`story.ts: no captured shot "${b.shot}" (run npm run capture)`);
    const kind = b.card ? "card" : "phone";
    const dev: Kind = shotObj?.kind === "desktop" ? "desktop" : "phone";
    if (b.title !== undefined) { title = b.title; sub = b.sub ?? ""; }
    if (b.who !== undefined) who = b.who;
    const readF = Math.round((b.read ?? 0.5) * FPS);
    let moveF = 0, clickAt = readF, from: Pt | undefined, to: Pt | undefined, dur = readF;
    if (shotObj?.target) {
      from = last[dev]; to = aim(shotObj.target);
      const dist = Math.hypot(to[0] - from[0], to[1] - from[1]) * geo(dev).S;
      moveF = Math.round(Math.min(1.1, Math.max(0.6, 0.45 + dist / 900)) * FPS);
      clickAt = readF + moveF + Math.round(0.18 * FPS);
      dur = clickAt + Math.round(0.25 * FPS);
      last[dev] = to;
    }
    segs.push({ ...b, i, start: f, dur, kind, dev, shotObj, readF, moveF, clickAt, from, to,
      bend: (rand(i, 3) < 0.5 ? -1 : 1) * (0.1 + 0.12 * rand(i, 4)), zoomNow: dev === "phone" ? (b.zoom ?? NO_ZOOM) : (b.zoom ?? { x: DIMG.w / 2, y: DIMG.h / 2, s: 1 }), title, sub, who });
    f += dur;
  });
  return { segs, total: f };
}
export const TIMELINE = build();

// ---------- helpers ----------
const ease = Easing.bezier(0.45, 0, 0.25, 1);
const clamp01 = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
const ORIGIN = { x: PHONE.cx - SCREEN.w / 2, y: PHONE.cy - SCREEN.h / 2 };

// The camera: the phone grows toward a point of its screen and eases back.
function zoomAt(segs: Seg[], idx: number, local: number): Zoom {
  const cur = segs[idx].zoomNow;
  let prev = cur;
  for (let j = idx - 1; j >= 0; j--) if (segs[j].kind === "phone") { if (segs[j].dev === segs[idx].dev) prev = segs[j].zoomNow; break; }
  const t = interpolate(local, [0, 0.8 * FPS], [0, 1], { ...clamp01, easing: ease });
  return { x: prev.x + (cur.x - prev.x) * t, y: prev.y + (cur.y - prev.y) * t, s: prev.s + (cur.s - prev.s) * t };
}
// The phone is scaled by z.s around the zoom point; this maps a screenshot point to the canvas.
function toCanvas(p: Pt, z: Zoom, dev: Kind = "phone"): Pt {
  const g = geo(dev), o = g.origin;
  const zx = o.x + z.x * g.S, zy = o.y + z.y * g.S;
  return [zx + (o.x + p[0] * g.S - zx) * z.s, zy + (o.y + p[1] * g.S - zy) * z.s];
}

// A finger: a curved path, slow-fast-slow, a small overshoot that settles, then a press.
function finger(seg: Seg, local: number): { p: Pt; press: number } | null {
  if (!seg.from || !seg.to) return null;
  const [x0, y0] = seg.from, [x1, y1] = seg.to;
  const t = interpolate(local, [seg.readF, seg.readF + seg.moveF], [0, 1], clamp01);
  const e = Easing.bezier(0.42, 0, 0.2, 1)(t);
  const dx = x1 - x0, dy = y1 - y0, len = Math.hypot(dx, dy) || 1, nx = -dy / len, ny = dx / len, bend = seg.bend * len;
  const c1: Pt = [x0 + dx * 0.3 + nx * bend, y0 + dy * 0.3 + ny * bend], c2: Pt = [x0 + dx * 0.8 + nx * bend * 0.3, y0 + dy * 0.8 + ny * bend * 0.3];
  const over = Math.min(14, len * 0.03) * Math.sin(Math.PI * Math.min(1, Math.max(0, (t - 0.82) / 0.18)));
  const b = (a: number, p1: number, p2: number, d: number) => (1 - e) ** 3 * a + 3 * (1 - e) ** 2 * e * p1 + 3 * (1 - e) * e * e * p2 + e ** 3 * d;
  const p: Pt = [b(x0, c1[0], c2[0], x1) + (dx / len) * over, b(y0, c1[1], c2[1], y1) + (dy / len) * over];
  const press = interpolate(local, [seg.clickAt - 4, seg.clickAt, seg.clickAt + 5], [0, 1, 0], clamp01);
  return { p, press };
}

const Finger: React.FC<{ at: Pt; press: number; show: number }> = ({ at, press, show }) => (
  <div style={{ position: "absolute", left: at[0] - 26, top: at[1] - 26, width: 52, height: 52, borderRadius: 26, opacity: show,
    background: `rgba(47,51,55,${0.28 + 0.25 * press})`, border: "3px solid rgba(255,255,255,.95)",
    boxShadow: "0 4px 14px rgba(0,0,0,.28)", transform: `scale(${1 - 0.22 * press})` }} />
);
// A mouse pointer for desktop shots: a plain arrow that dips slightly on click.
const Cursor: React.FC<{ at: Pt; press: number; show: number }> = ({ at, press, show }) => (
  <svg width={34} height={44} viewBox="0 0 17 22" style={{ position: "absolute", left: at[0] - 2, top: at[1] - 2, opacity: show,
    transform: `scale(${1 - 0.12 * press})`, transformOrigin: "2px 2px", filter: "drop-shadow(0 2px 3px rgba(0,0,0,.35))" }}>
    <path d="M1 1 L1 17 L5 13 L8 20 L11 19 L8 12 L14 12 Z" fill="#111" stroke="#fff" strokeWidth={1.3} strokeLinejoin="round" />
  </svg>
);
const Ripple: React.FC<{ at: Pt; age: number }> = ({ at, age }) => {
  if (age < 0 || age > 16) return null;
  const t = age / 16;
  return <div style={{ position: "absolute", left: at[0] - 34, top: at[1] - 34, width: 68, height: 68, borderRadius: 34, border: `3px solid ${TEAL}`, opacity: 1 - t, transform: `scale(${0.4 + 0.9 * t})` }} />;
};

// ---------- the e-cheque: one approved invoice as a cheque, and the same cheque cut into pieces ----------
const CW = 1180, CH = 470;                       // cheque size on the canvas
const PIECE_A = 5000, PIECE_B = 3000, CUT = CW * PIECE_A / (PIECE_A + PIECE_B);
const LINE = "#d8e7ea", PAPER = "#f6fbfc", GREEN = "#2e9e5b";

const Stamp: React.FC<{ show: number }> = ({ show }) => (
  <div style={{ position: "absolute", right: 50, top: 150, border: `5px solid ${GREEN}`, color: GREEN, borderRadius: 14, padding: "6px 20px",
    fontSize: 34, fontWeight: 800, letterSpacing: 3, transform: `rotate(-8deg) scale(${1.6 - 0.6 * show})`, opacity: show }}>APPROVED</div>
);

// Everything printed on the whole €8,000 cheque.
const ChequeFace: React.FC<{ stamp: number }> = ({ stamp }) => (
  <>
    <div style={{ position: "absolute", left: 50, top: 38, fontSize: 24, fontWeight: 800, letterSpacing: 4, color: TEAL }}>INVOICE WITH A PROMISE DATE · JINIUS</div>
    <div style={{ position: "absolute", right: 50, top: 34, fontSize: 30, fontWeight: 800, color: INK }}>Due 28 Jan 2027</div>
    <div style={{ position: "absolute", left: 50, top: 110, fontSize: 28, fontWeight: 700, color: SUBTXT }}>Magics Fresh Market promises to pay</div>
    <div style={{ position: "absolute", left: 50, top: 150, fontSize: 46, fontWeight: 800, color: INK }}>Eleni's Bakery Ltd</div>
    <div style={{ position: "absolute", left: 50, top: 222, fontSize: 132, fontWeight: 800, color: INK, letterSpacing: -3 }}>€8,000.00</div>
    <div style={{ position: "absolute", left: 50, right: 50, bottom: 34, borderTop: `3px solid ${LINE}`, paddingTop: 16, display: "flex", justifyContent: "space-between",
      fontSize: 25, fontWeight: 700, color: SUBTXT }}>
      <span>Invoice approved in Jinius · 60 days</span><span>Can be split and passed on</span>
    </div>
    <Stamp show={stamp} />
  </>
);

// What each piece says once the cheque is cut.
const PieceFace: React.FC<{ amount: string; to: string; w: number }> = ({ amount, to, w }) => (
  <div style={{ position: "absolute", left: 0, top: 0, width: w, height: CH, padding: "38px 44px", boxSizing: "border-box" }}>
    <div style={{ fontSize: 22, fontWeight: 800, letterSpacing: 3, color: TEAL }}>PIECE OF THE PROMISE</div>
    <div style={{ fontSize: 26, fontWeight: 700, color: SUBTXT, marginTop: 30 }}>Magics Fresh Market pays</div>
    <div style={{ fontSize: 36, fontWeight: 800, color: INK, marginTop: 4 }}>{to}</div>
    <div style={{ fontSize: w > 600 ? 112 : 76, fontWeight: 800, color: INK, letterSpacing: -3, marginTop: 14 }}>{amount}</div>
    <div style={{ fontSize: 26, fontWeight: 800, color: INK, marginTop: 8 }}>Due 28 Jan 2027</div>
  </div>
);

const Cheque: React.FC<{ spec: CardSpec; local: number }> = ({ spec, local }) => {
  const split = spec.kind === "split";
  const stamp = split ? 1 : interpolate(local, [26, 36], [0, 1], { ...clamp01, easing: ease });
  // split: the dashed cut draws, the pieces move apart, the faces change, then where each piece goes
  const cut = split ? interpolate(local, [14, 34], [0, 1], clamp01) : 0;
  const apart = split ? interpolate(local, [36, 54], [0, 1], { ...clamp01, easing: ease }) : 0;
  const faces = split ? interpolate(local, [50, 58], [0, 1], clamp01) : 0;
  const labels = (k: number) => split ? interpolate(local, [66 + k * 16, 80 + k * 16], [0, 1], clamp01) : 0;
  const gap = 90 * apart;
  const paper: React.CSSProperties = { position: "absolute", top: 0, height: CH, background: PAPER, border: `4px solid ${TEAL}`,
    boxShadow: `0 30px 70px rgba(20,60,70,${(0.16 * apart).toFixed(3)})`, overflow: "hidden", boxSizing: "border-box" };
  const head = interpolate(local, [0, 12], [0, 1], clamp01);
  const label = (k: number, big: string, small: string): React.ReactNode => (
    <div style={{ opacity: labels(k), transform: `translateY(${(1 - labels(k)) * 14}px)`, marginTop: 34 }}>
      <div style={{ fontSize: 36, fontWeight: 800, color: k ? INK : CORAL }}>{big}</div>
      <div style={{ fontSize: 27, fontWeight: 600, color: SUBTXT, marginTop: 6 }}>{small}</div>
    </div>
  );
  return (
    <AbsoluteFill style={{ background: BG, alignItems: "center", justifyContent: "center", fontFamily: FONT, color: INK }}>
      {spec.kicker && <div style={{ fontSize: 26, fontWeight: 800, letterSpacing: 3, textTransform: "uppercase", background: CORAL, color: "#fff",
        borderRadius: 30, padding: "8px 22px", marginBottom: 26, opacity: head }}>{spec.kicker}</div>}
      <div style={{ fontSize: 58, fontWeight: 800, marginBottom: 46, opacity: head }}>{spec.lines[0]}</div>
      <div style={{ position: "relative", width: CW + gap, height: CH + 150 }}>
        {/* one shadow for the whole cheque, fading as the pieces get their own */}
        <div style={{ position: "absolute", left: 0, top: 0, width: CW, height: CH, borderRadius: 26, boxShadow: "0 30px 70px rgba(20,60,70,.16)", opacity: 1 - apart }} />
        {/* left piece (or the left part of the whole cheque) */}
        <div style={{ ...paper, left: 0, width: CUT, borderRadius: "26px 0 0 26px", borderRight: "none",
          transform: `rotate(${-1.2 * apart}deg)` }}>
          <div style={{ position: "absolute", left: -4, top: -4, width: CW, height: CH, opacity: 1 - faces }}><ChequeFace stamp={stamp} /></div>
          <div style={{ opacity: faces }}><PieceFace amount="€5,000.00" to="Eleni's Bakery" w={CUT} /></div>
        </div>
        {/* right piece */}
        <div style={{ ...paper, left: CUT + gap, width: CW - CUT, borderRadius: "0 26px 26px 0", borderLeft: "none",
          transform: `translateY(${18 * apart}px) rotate(${1.6 * apart}deg)` }}>
          <div style={{ position: "absolute", left: -CUT, top: -4, width: CW, height: CH, opacity: 1 - faces }}><ChequeFace stamp={stamp} /></div>
          <div style={{ opacity: faces }}><PieceFace amount="€3,000.00" to="Stonegrind Flour" w={CW - CUT} /></div>
        </div>
        {/* the dashed cut */}
        {split && apart < 1 && <div style={{ position: "absolute", left: CUT - 2 + gap / 2, top: 0, width: 0, height: CH * cut,
          borderLeft: `5px dashed ${CORAL}`, opacity: 1 - apart }} />}
        {split && (<>
          <div style={{ position: "absolute", left: 0, top: CH, width: CUT }}>{label(0, "Option 3 · paid today by the bank", "€4,958.90 · fee €41.10")}</div>
          <div style={{ position: "absolute", left: CUT + gap, top: CH + 18, width: CW - CUT + 80 }}>{label(1, "Option 2 · passed to her mill", "Pays her €3,000 flour bill")}</div>
        </>)}
      </div>
      {spec.note && <div style={{ fontSize: 32, fontWeight: 700, color: SUBTXT, marginTop: 10, opacity: split ? labels(2) : interpolate(local, [40, 54], [0, 1], clamp01) }}>{spec.note}</div>}
    </AbsoluteFill>
  );
};

// ---------- why the risk is low: numbers that appear one by one ----------
const Risk: React.FC<{ spec: CardSpec; local: number }> = ({ spec, local }) => {
  const head = interpolate(local, [0, 12], [0, 1], clamp01);
  const stats = spec.stats ?? [];
  const tile = (k: number) => interpolate(local, [24 + k * 22, 38 + k * 22], [0, 1], { ...clamp01, easing: ease });
  const note = interpolate(local, [24 + stats.length * 22 + 6, 24 + stats.length * 22 + 20], [0, 1], clamp01);
  return (
    <AbsoluteFill style={{ background: BG, alignItems: "center", justifyContent: "center", fontFamily: FONT, color: INK }}>
      {spec.kicker && <div style={{ fontSize: 26, fontWeight: 800, letterSpacing: 3, textTransform: "uppercase", background: TEAL, color: "#fff",
        borderRadius: 30, padding: "8px 22px", marginBottom: 26, opacity: head }}>{spec.kicker}</div>}
      <div style={{ fontSize: 62, fontWeight: 800, marginBottom: 60, opacity: head }}>{spec.lines[0]}</div>
      <div style={{ display: "flex", gap: 32 }}>
        {stats.map((s, k) => (
          <div key={k} style={{ width: spec.kind === "options" ? 500 : 390, minHeight: 250, position: "relative", boxSizing: "border-box", padding: "38px 32px", borderRadius: 28, background: PAPER,
            border: `4px solid ${TEAL}`, boxShadow: "0 24px 60px rgba(20,60,70,.12)", opacity: tile(k), transform: `translateY(${(1 - tile(k)) * 30}px)` }}>
            {spec.kind === "options" && <div style={{ position: "absolute", right: 26, top: 26, width: 62, height: 62, borderRadius: 31,
              background: k === 2 ? CORAL : TEAL, color: "#fff", fontSize: 36, fontWeight: 800, display: "flex", alignItems: "center", justifyContent: "center" }}>{k + 1}</div>}
            <div style={{ fontSize: spec.kind === "options" ? 62 : s.big.length > 6 ? 58 : 80, fontWeight: 800, color: TEAL, letterSpacing: -1.5, lineHeight: 1.05, whiteSpace: "nowrap", height: 84, display: "flex", alignItems: "flex-end" }}>{s.big}</div>
            <div style={{ fontSize: 30, fontWeight: 700, color: SUBTXT, marginTop: 18, lineHeight: 1.3 }}>{s.small}</div>
          </div>
        ))}
      </div>
      {spec.note && <div style={{ fontSize: 38, fontWeight: 800, color: CORAL, marginTop: 60, opacity: note }}>{spec.note}</div>}
    </AbsoluteFill>
  );
};

// ---------- debt circles: the app's Circle.jsx animation (frontend/src/Circle.jsx), driven by the frame ----------
// Same geometry, colours and timing as the app: the companies appear, each bill draws as an arrow with its
// amount counting up, then every amount counts down by what is cancelled and the settled arrows fade.
const C_DRAW = 900, C_GAP = 200, C_HOLD = 600, C_CLEAR = 1500, C_DELAY = 500; // ms, as in the app (+ a short delay)
const C_OK = "#2e8b57", C_GONE = "#c3ccd3";
const easeOut = (x: number) => (x <= 0 ? 0 : x >= 1 ? 1 : 1 - Math.pow(1 - x, 3));
const cl = (x: number) => Math.max(0, Math.min(1, x));
const euro = (v: number) => "€" + Math.round(Math.max(0, v)).toLocaleString("en-GB");

const Circles: React.FC<{ spec: CardSpec; local: number }> = ({ spec, local }) => {
  const head = interpolate(local, [0, 12], [0, 1], clamp01);
  const t = (local / FPS) * 1000 - C_DELAY;
  const raw = spec.bills ?? [];
  // the order the money goes round (A owes B, B owes C, C owes A), so the bills draw as a loop
  const left = [...raw], bills: typeof raw = [];
  while (left.length) {
    const prev = bills[bills.length - 1];
    const i = prev ? left.findIndex((b) => b.from === prev.to) : 0;
    bills.push(left.splice(i < 0 ? 0 : i, 1)[0]);
  }
  const step = C_DRAW + C_GAP, drawn = bills.length * step;
  const q = easeOut((t - drawn - C_HOLD) / C_CLEAR);

  const W = 560, NODE = 34, FONT_PX = 15, BEND = 28, TILT = 0.38, SCALE = 1.9;
  const orgs: string[] = [];
  for (const b of bills) for (const o of [b.from, b.to]) if (!orgs.includes(o)) orgs.push(o);
  const rx = Math.min(170, W / 2 - NODE - 56), ry = 98;
  const start = orgs.length === 2 ? Math.PI : -Math.PI / 2;
  const pos: Record<string, { x: number; y: number }> = Object.fromEntries(orgs.map((o, i) => {
    const a = start + (i * 2 * Math.PI) / orgs.length;
    return [o, { x: W / 2 + rx * Math.cos(a), y: ry * Math.sin(a) }];
  }));
  const edges = bills.map((b, i) => {
    const p = pos[b.from], r = pos[b.to];
    const dx = r.x - p.x, dy = r.y - p.y, len = Math.hypot(dx, dy) || 1;
    const ux = dx / len, uy = dy / len, nx = uy, ny = -ux;
    const cos = Math.cos(TILT), sin = Math.sin(TILT);
    const s0 = { x: p.x + NODE * (cos * ux + sin * nx), y: p.y + NODE * (cos * uy + sin * ny) };
    const R2 = NODE + 3;
    const e = { x: r.x + R2 * (-cos * ux + sin * nx), y: r.y + R2 * (-cos * uy + sin * ny) };
    const m = { x: (s0.x + e.x) / 2, y: (s0.y + e.y) / 2 };
    const c = { x: m.x + nx * BEND, y: m.y + ny * BEND };
    const lw = 7 * FONT_PX * 0.62, lh = FONT_PX + 6;
    const off = BEND / 2 + 8 + Math.abs(nx) * lw / 2 + Math.abs(ny) * lh / 2;
    const label = { x: m.x + nx * off, y: m.y + ny * off };
    const p1 = cl((t - i * step) / C_DRAW);
    const value = b.before * easeOut(p1) - (b.before - b.after) * q;
    return { b, d: `M ${s0.x} ${s0.y} Q ${c.x} ${c.y} ${e.x} ${e.y}`, label, p1, value, lh, key: `${b.from}-${b.to}-${i}` };
  });
  const ys = [...Object.values(pos).flatMap((p) => [p.y - NODE, p.y + NODE]), ...edges.flatMap(({ label, lh }) => [label.y - lh / 2, label.y + lh / 2])];
  const top = Math.min(...ys) - 6, H = Math.max(...ys) + 6 - top;
  const before = bills.reduce((s, b) => s + b.before, 0), after = bills.reduce((s, b) => s + b.after, 0);
  const shown = edges.reduce((s, e) => s + e.value, 0), cleared = (before - after) * q;
  const settled = (b: (typeof raw)[number]) => q >= 1 && b.after === 0;

  return (
    <AbsoluteFill style={{ background: BG, alignItems: "center", justifyContent: "center", fontFamily: FONT, color: INK }}>
      {spec.kicker && <div style={{ fontSize: 26, fontWeight: 800, letterSpacing: 3, textTransform: "uppercase", background: CORAL, color: "#fff",
        borderRadius: 30, padding: "8px 22px", marginBottom: 22, opacity: head }}>{spec.kicker}</div>}
      <div style={{ fontSize: 58, fontWeight: 800, marginBottom: 30, opacity: head }}>{spec.lines[0]}</div>
      <svg width={W * SCALE} height={H * SCALE} viewBox={`0 ${top} ${W} ${H}`} style={{ overflow: "visible" }}>
        <defs>
          {[["arrow", TEAL], ["arrow-done", C_GONE]].map(([id, fill]) => (
            <marker key={id} id={`v-${id}`} viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="11" markerHeight="11" orient="auto">
              <path d="M 0 0 L 10 5 L 0 10 z" fill={fill} />
            </marker>
          ))}
        </defs>
        {edges.map(({ b, d, p1, key }) => {
          const gone = settled(b);
          return <path key={key} d={d} fill="none" pathLength={1} stroke={gone ? C_GONE : TEAL}
            strokeWidth={3 - q * (b.after === 0 ? 1.5 : 0.8)} strokeLinecap="round"
            strokeDasharray={gone ? "0.025 0.025" : "1 1"} strokeDashoffset={gone ? 0 : 1 - easeOut(p1)}
            markerEnd={p1 >= 1 ? `url(#v-${gone ? "arrow-done" : "arrow"})` : undefined} />;
        })}
        {orgs.map((o, i) => (
          <g key={o} style={{ opacity: easeOut(cl(t / 300 - i * 0.3)) }}>
            <circle cx={pos[o].x} cy={pos[o].y} r={NODE} fill="#fff" stroke={q > 0 ? C_OK : TEAL} strokeWidth={2 + q} />
            <text x={pos[o].x} y={pos[o].y} textAnchor="middle" dominantBaseline="central" fontSize={12} fontWeight={800} fill={INK}>{o}</text>
          </g>
        ))}
        {edges.map(({ b, label, p1, value, key }) => p1 > 0 && (
          <text key={key} x={label.x} y={label.y} textAnchor="middle" dominantBaseline="central" fontSize={FONT_PX} fontWeight={800}
            fill={settled(b) ? C_OK : INK} stroke="#fff" strokeWidth={4} strokeLinejoin="round" style={{ paintOrder: "stroke", fontVariantNumeric: "tabular-nums" }}>
            {settled(b) ? "€0 ✓" : euro(value)}
          </text>
        ))}
      </svg>
      <div style={{ textAlign: "center", marginTop: 26, fontVariantNumeric: "tabular-nums", minHeight: 110 }}>
        {q > 0
          ? <><div style={{ fontSize: 30, fontWeight: 700 }}><span style={{ fontSize: 56, fontWeight: 800, color: C_OK }}>{euro(cleared)}</span> cleared</div>
              <div style={{ fontSize: 28, fontWeight: 700, color: SUBTXT, marginTop: 6 }}>No cash moved · debt {euro(before)} → {euro(before - cleared)}</div></>
          : <><div style={{ fontSize: 30, fontWeight: 700 }}>Debt in the circle <span style={{ fontSize: 56, fontWeight: 800 }}>{euro(shown)}</span></div>
              <div style={{ fontSize: 28, fontWeight: 700, color: SUBTXT, marginTop: 6 }}>Each company owes the next one round the loop</div></>}
      </div>
    </AbsoluteFill>
  );
};

// ---------- cards ----------
const Card: React.FC<{ spec: CardSpec; local: number }> = ({ spec, local }) => {
  if (spec.kind === "cheque" || spec.kind === "split") return <Cheque spec={spec} local={local} />;
  if (spec.kind === "risk" || spec.kind === "options") return <Risk spec={spec} local={local} />;
  if (spec.kind === "circles") return <Circles spec={spec} local={local} />;
  const show = interpolate(local, [0, 12], [0, 1], clamp01);
  const rise = interpolate(local, [0, 16], [22, 0], { ...clamp01, easing: ease });
  const line = (i: number) => interpolate(local, [5 + i * 9, 18 + i * 9], [0, 1], clamp01);
  return (
    <AbsoluteFill style={{ background: BG, alignItems: "center", justifyContent: "center", fontFamily: FONT, color: INK }}>
      <div style={{ textAlign: "center", opacity: show, transform: `translateY(${rise}px)`, maxWidth: 1500 }}>
        {spec.kind === "title" && (<>
          <Img src={LOGO} style={{ height: 170, display: "block", margin: "0 auto" }} />
          <div style={{ fontSize: 30, fontWeight: 700, color: SUBTXT, marginTop: 18 }}>powered by <span style={{ color: TEAL, letterSpacing: 3 }}>JINIUS</span></div>
          <div style={{ fontSize: 50, fontWeight: 800, marginTop: 40, color: TEAL, opacity: line(1) }}>{spec.lines[1]}</div>
        </>)}
        {spec.kind === "text" && (<>
          {spec.kicker && <div style={{ display: "inline-block", fontSize: 26, fontWeight: 800, letterSpacing: 3, textTransform: "uppercase", background: CORAL, color: "#fff", borderRadius: 30, padding: "8px 22px", marginBottom: 34 }}>{spec.kicker}</div>}
          {spec.lines.map((l, i) => <div key={i} style={{ fontSize: spec.lines.length === 1 ? 92 : 62, fontWeight: 800, lineHeight: 1.22, marginTop: i ? 16 : 0, opacity: line(i) }}>{l}</div>)}
          {spec.note && <div style={{ fontSize: 34, fontWeight: 600, color: SUBTXT, marginTop: 44, opacity: line(spec.lines.length + 1) }}>{spec.note}</div>}
        </>)}
        {spec.kind === "end" && (<>
          {spec.lines.map((l, i) => <div key={i} style={{ fontSize: 58, fontWeight: 800, lineHeight: 1.45, opacity: line(i) }}>{l}</div>)}
          <Img src={LOGO} style={{ height: 120, display: "block", margin: "44px auto 0", opacity: line(spec.lines.length) }} />
          <div style={{ fontSize: 28, fontWeight: 700, color: SUBTXT, marginTop: 14, opacity: line(spec.lines.length) }}>powered by <span style={{ color: TEAL, letterSpacing: 3 }}>JINIUS</span></div>
          {spec.note && <div style={{ fontSize: 36, fontWeight: 800, color: TEAL, marginTop: 26, opacity: line(spec.lines.length + 1) }}>{spec.note}</div>}
        </>)}
      </div>
    </AbsoluteFill>
  );
};

// ---------- the video ----------
// The team logo (from the PAYOTO wordmark, letters recoloured to INK for the white background): large on the
// opening and end cards, small in the top-left corner of every scene in between.
const LOGO = staticFile("payoto-logo.png");
const CornerLogo: React.FC = () => (
  <Img src={LOGO} style={{ position: "absolute", left: 64, top: 46, height: 46, zIndex: 5 }} />
);

export const Demo: React.FC = () => {
  const frame = useCurrentFrame();
  const { segs } = TIMELINE;
  const idx = Math.max(0, segs.findIndex((s) => frame >= s.start && frame < s.start + s.dur));
  const seg = segs[idx], local = frame - seg.start;
  if (seg.kind === "card") {
    const big = seg.card!.kind === "title" || seg.card!.kind === "end";
    return <AbsoluteFill style={{ background: BG }}><Card spec={seg.card!} local={local} />{!big && <CornerLogo />}</AbsoluteFill>;
  }
  return <AbsoluteFill style={{ background: BG }}><Stage segs={segs} idx={idx} frame={frame} /><CornerLogo /></AbsoluteFill>;
};

// One phone or desktop scene: the story on the left, the device on the right.
const Stage: React.FC<{ segs: Seg[]; idx: number; frame: number }> = ({ segs, idx, frame }) => {
  const seg = segs[idx], local = frame - seg.start;

  // screen: a quick blend from the previous screen of the same person, a clean cut when the person changes
  let prev: Seg | undefined;
  for (let j = idx - 1; j >= 0; j--) if (segs[j].kind === "phone") { prev = segs[j]; break; }
  const blend = prev && prev.shot !== seg.shot && prev.who === seg.who ? interpolate(local, [0, 4], [0, 1], clamp01) : 1;
  const z = zoomAt(segs, idx, local);

  // the stage fades in after a card and out before the next one
  let prevCard = -1, nextCard = Infinity;
  for (let j = idx; j >= 0; j--) if (segs[j].kind === "card") { prevCard = segs[j].start + segs[j].dur; break; }
  for (let j = idx; j < segs.length; j++) if (segs[j].kind === "card") { nextCard = segs[j].start; break; }
  const stage = Math.min(interpolate(frame, [prevCard, prevCard + 10], [0, 1], clamp01), interpolate(frame, [nextCard - 10, nextCard], [1, 0], clamp01));

  // left column: animates when the title or the person changes
  const since = (same: (s: Seg) => boolean) => { let k = 0; for (let j = idx; j >= 0 && segs[j].kind === "phone" && same(segs[j]); j--) k = frame - segs[j].start; return k; };
  const titleSince = since((s) => s.title === seg.title), whoSince = since((s) => s.who === seg.who);
  const tIn = interpolate(titleSince, [0, 10], [0, 1], clamp01), tRise = interpolate(titleSince, [0, 12], [16, 0], { ...clamp01, easing: ease });
  const wPop = interpolate(whoSince, [0, 6, 14], [0.85, 1.06, 1], clamp01);

  const desk = seg.dev === "desktop";
  // switching between the phone and the desktop: the new device slides in from the right (no fade)
  let prevDev: Kind | undefined;
  for (let j = idx - 1; j >= 0 && segs[j].kind === "phone"; j--) { prevDev = segs[j].dev; if (prevDev !== seg.dev) break; }
  const devSince = since((s) => s.dev === seg.dev);
  const slide = prevDev && prevDev !== seg.dev ? interpolate(devSince, [0, 14], [140, 0], { ...clamp01, easing: ease }) : 0;

  const g = geo(seg.dev);
  const zx = g.origin.x + z.x * g.S, zy = g.origin.y + z.y * g.S;
  const devStyle: React.CSSProperties = { position: "absolute", left: 0, top: 0, width: W, height: H, transformOrigin: `${zx}px ${zy}px`, transform: `translateX(${slide}px) scale(${z.s})` };

  const f = finger(seg, local);
  const pointerAt = f ? toCanvas(f.p, z, seg.dev) : null;
  const pointerShow = f ? interpolate(local, [seg.readF - 6, seg.readF + 2], [0, 1], clamp01) : 0;
  const tx = desk ? DTEXT_X : TEXT_X, tw = desk ? DTEXT_W : TEXT_W;
  const screen = (w: number, h: number) => (<>
    {prev && blend < 1 && prev.dev === seg.dev && <Img src={staticFile(`shots/${prev.shotObj!.file}`)} style={{ position: "absolute", width: w, height: h }} />}
    <Img src={staticFile(`shots/${seg.shotObj!.file}`)} style={{ position: "absolute", width: w, height: h, opacity: prev && prev.dev === seg.dev ? blend : 1 }} />
  </>);

  return (
    <AbsoluteFill style={{ background: BG, fontFamily: FONT, opacity: stage }}>
      <div style={{ position: "absolute", left: tx, top: 0, bottom: 0, width: tw, display: "flex", flexDirection: "column", justifyContent: "center" }}>
        {seg.who && <div style={{ alignSelf: "flex-start", fontSize: desk ? 22 : 24, fontWeight: 800, letterSpacing: 2.5, textTransform: "uppercase", background: TEAL, color: "#fff",
          borderRadius: 30, padding: "8px 20px", marginBottom: 30, transform: `scale(${wPop})`, transformOrigin: "0 50%" }}>{seg.who}</div>}
        <div style={{ opacity: tIn, transform: `translateY(${tRise}px)` }}>
          <div style={{ fontSize: desk ? 50 : 58, fontWeight: 800, color: INK, lineHeight: 1.16, letterSpacing: -0.5 }}>{seg.title}</div>
          {seg.sub && <div style={{ fontSize: desk ? 34 : 38, fontWeight: 600, color: SUBTXT, lineHeight: 1.35, marginTop: 22 }}>{seg.sub}</div>}
        </div>
      </div>

      <div style={devStyle}>
        {desk ? (<>
          <div style={{ position: "absolute", left: DORIGIN.x - 1, top: DORIGIN.y - BAR - 1, width: DSCREEN.w + 2, height: DSCREEN.h + BAR + 2, borderRadius: 14,
            background: "#eef1f2", border: "1px solid #d5dbdd", boxShadow: "0 40px 90px rgba(20,60,70,.20)" }} />
          <div style={{ position: "absolute", left: DORIGIN.x, top: DORIGIN.y - BAR, width: DSCREEN.w, height: BAR, display: "flex", alignItems: "center", gap: 9, paddingLeft: 18 }}>
            {["#e85d51", "#e8c547", "#5cb85c"].map((c) => <i key={c} style={{ width: 12, height: 12, borderRadius: 6, background: c, opacity: 0.75 }} />)}
            <div style={{ marginLeft: 18, flex: "0 0 520px", height: 28, borderRadius: 14, background: "#fff", border: "1px solid #dde3e5", fontSize: 16, color: SUBTXT,
              display: "flex", alignItems: "center", paddingLeft: 14 }}>{seg.shotObj?.url ?? "https://payoto.example/ui/"}</div>
          </div>
          <div style={{ position: "absolute", left: DORIGIN.x, top: DORIGIN.y, width: DSCREEN.w, height: DSCREEN.h, overflow: "hidden", background: BG, borderRadius: "0 0 13px 13px" }}>
            {screen(DSCREEN.w, DSCREEN.h)}
          </div>
        </>) : (<>
          <div style={{ position: "absolute", left: ORIGIN.x - 20, top: ORIGIN.y - 20, width: SCREEN.w + 40, height: SCREEN.h + 40, borderRadius: 70, background: "#101416", boxShadow: "0 40px 90px rgba(20,60,70,.22)" }} />
          <div style={{ position: "absolute", left: ORIGIN.x, top: ORIGIN.y, width: SCREEN.w, height: SCREEN.h, borderRadius: 52, overflow: "hidden", background: BG }}>
            {screen(SCREEN.w, SCREEN.h)}
          </div>
        </>)}
      </div>

      {seg.to && <Ripple at={toCanvas(seg.to, z, seg.dev)} age={local - seg.clickAt} />}
      {pointerAt && (desk ? <Cursor at={pointerAt} press={f!.press} show={pointerShow} /> : <Finger at={pointerAt} press={f!.press} show={pointerShow} />)}
    </AbsoluteFill>
  );
};
