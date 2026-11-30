import React, { useEffect, useState } from "react";

// Small animated charts for OTO's evidence cards. Plain SVG and CSS, no chart library.
// Every animation starts when the card mounts and is skipped for people who ask for reduced motion.

const reduced = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const ease = (p) => 1 - Math.pow(1 - p, 3);

// A number that counts up from 0 to `target`.
export function useCountUp(target, ms = 900, delay = 0) {
  const [v, setV] = useState(() => (reduced() ? target : 0));
  useEffect(() => {
    if (target == null || !Number.isFinite(target) || reduced()) { setV(target); return undefined; }
    let raf, start;
    const tick = (t) => {
      start ??= t;
      const p = Math.min(1, Math.max(0, (t - start - delay) / ms));
      setV(target * ease(p));
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, ms, delay]);
  return v;
}

export function Count({ value, format = (x) => Math.round(x), ms, delay }) {
  const v = useCountUp(value, ms, delay);
  return <span className="tnum">{value == null ? "—" : format(v)}</span>;
}

// True one frame after mount, so CSS transitions can run from the empty state to the real value.
export function useGrown() {
  const [on, setOn] = useState(reduced());
  useEffect(() => {
    let b;
    const a = requestAnimationFrame(() => { b = requestAnimationFrame(() => setOn(true)); });
    return () => { cancelAnimationFrame(a); cancelAnimationFrame(b); };
  }, []);
  return on;
}

export const toneOfBand = (band) => (band === "strong" ? "ok" : band === "moderate" ? "wait" : "bad");
export const toneOfLate = (d) => (d >= 7 ? "bad" : d >= 3 ? "wait" : "ok");

// 0-100 score as a ring that fills while the number counts up.
export function ScoreRing({ score, band, size = 76 }) {
  const grown = useGrown();
  const r = 31, c = 2 * Math.PI * r;
  return (
    <div className={`ring ${toneOfBand(band)}`} style={{ width: size, height: size }} role="img" aria-label={`Score ${score} out of 100, ${band}`}>
      <svg viewBox="0 0 76 76" width={size} height={size}>
        <circle cx="38" cy="38" r={r} className="ring-track" />
        <circle cx="38" cy="38" r={r} className="ring-fill" strokeDasharray={c}
          strokeDashoffset={grown ? c * (1 - Math.max(0, Math.min(100, score)) / 100) : c} />
      </svg>
      <div className="ring-num"><b><Count value={score} ms={1000} /></b><span>/100</span></div>
    </div>
  );
}

// A horizontal bar that fills to `value` of `max`.
export function Meter({ value, max = 100, tone = "brand", delay = 0, label }) {
  const grown = useGrown();
  const w = max > 0 ? Math.max(0, Math.min(100, (100 * value) / max)) : 0;
  return (
    <div className="meter" role={label ? "img" : undefined} aria-label={label}>
      <i className={tone} style={{ width: grown ? `${w}%` : 0, transitionDelay: `${delay}ms` }} />
    </div>
  );
}

// Average days late per month as bars that grow one after another, with the 7-day line dashed.
export function TrendBars({ trend }) {
  const W = 300, H = 96, top = 8, bottom = 18;
  const max = Math.max(10, ...trend.map((t) => t.avg_days_late || 0)) * 1.15;
  const y = (v) => top + (H - top - bottom) * (1 - v / max);
  const step = W / Math.max(1, trend.length);
  const bw = Math.min(22, step * 0.62);
  const limit = y(7);
  return (
    <svg className="trend" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Average days late per month">
      <line x1="0" x2={W} y1={H - bottom} y2={H - bottom} className="axis" />
      {trend.map((t, i) => {
        const v = t.avg_days_late || 0;
        const x = i * step + (step - bw) / 2;
        const h = Math.max(2, H - bottom - y(v));
        return (
          <g key={t.month}>
            <rect x={x} y={H - bottom - h} width={bw} height={h} rx="3" className={`bar-${toneOfLate(v)} grow`}
              style={{ animationDelay: `${120 + i * 55}ms` }}>
              <title>{`${t.month}: ${v} days late on average, ${t.paid} paid`}</title>
            </rect>
            {(i % 2 === trend.length % 2 || trend.length <= 6) && (
              <text x={x + bw / 2} y={H - 4} textAnchor="middle" className="tick">{MONTHS[Number(t.month.slice(5)) - 1]}</text>
            )}
          </g>
        );
      })}
      <line x1="0" x2={W} y1={limit} y2={limit} className="limit" />
    </svg>
  );
}
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// One option: what you get today (teal) and the fee (coral) as a share of the whole invoice.
export function SplitBar({ total, proceeds, fee, muted, delay = 0 }) {
  const grown = useGrown();
  const p = total > 0 ? (100 * (proceeds || 0)) / total : 0;
  const f = total > 0 && fee ? Math.max(1.2, (100 * fee) / total) : 0;
  return (
    <div className={`split ${muted ? "muted-bar" : ""}`}>
      {muted ? <i className="none" style={{ width: grown ? "100%" : 0, transitionDelay: `${delay}ms` }} /> : <>
        <i className="get" style={{ width: grown ? `${p}%` : 0, transitionDelay: `${delay}ms` }} />
        <i className="fee" style={{ width: grown ? `${f}%` : 0, transitionDelay: `${delay + 350}ms` }} />
      </>}
    </div>
  );
}
