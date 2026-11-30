// The start page at /: choose PAYOTO Business (the app for companies) or PAYOTO Nexus (the analytics
// dashboard for supply chains, businesses and sectors).
import React, { useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import { ArrowRight } from "lucide-react";
import "@fontsource-variable/inter";
import "./nexus.css";
import logoLight from "../assets/logo.png";

// faint drifting dots and links behind the two cards
function Backdrop() {
  const ref = useRef(null);
  useEffect(() => {
    const c = ref.current;
    const ctx = c.getContext("2d");
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const cols = ["#1ba2af", "#e85d51", "#b7558f", "#f2d35b", "#4aa8ff", "#3ad6a0"];
    let w = 0, h = 0, raf;
    const pts = Array.from({ length: 90 }, (_, i) => ({
      x: Math.random(), y: Math.random(), vx: (Math.random() - 0.5) * 0.00012, vy: (Math.random() - 0.5) * 0.00012,
      r: 0.8 + Math.random() * 2.4, c: cols[i % cols.length],
    }));
    const size = () => {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      w = c.clientWidth; h = c.clientHeight;
      c.width = w * dpr; c.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    const frame = () => {
      ctx.clearRect(0, 0, w, h);
      for (const p of pts) {
        if (!still) { p.x = (p.x + p.vx + 1) % 1; p.y = (p.y + p.vy + 1) % 1; }
      }
      ctx.lineWidth = 0.6;
      for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) {
        const a = pts[i], b = pts[j];
        const d = Math.hypot((a.x - b.x) * w, (a.y - b.y) * h);
        if (d < 150) {
          ctx.strokeStyle = `rgba(160,190,200,${0.12 * (1 - d / 150)})`;
          ctx.beginPath(); ctx.moveTo(a.x * w, a.y * h); ctx.lineTo(b.x * w, b.y * h); ctx.stroke();
        }
      }
      for (const p of pts) {
        ctx.fillStyle = p.c; ctx.globalAlpha = 0.55;
        ctx.beginPath(); ctx.arc(p.x * w, p.y * h, p.r, 0, Math.PI * 2); ctx.fill();
      }
      ctx.globalAlpha = 1;
      if (!still) raf = requestAnimationFrame(frame);
    };
    size(); frame();
    window.addEventListener("resize", size);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("resize", size); };
  }, []);
  return <canvas ref={ref} className="ch-bg" aria-hidden="true" />;
}

// One card per part of PAYOTO. Each says what it is in one line, then what you can do there.
const PARTS = [
  {
    cls: "biz", href: "/ui/?mode=demo", name: "Business", nameCls: "ch-sub-biz",
    what: "The app companies use",
    points: [
      "Send invoices to your customers",
      "Get paid before the due date",
      "Pay your own suppliers with an e-cheque",
    ],
    go: "Open the app", note: "Opens in demo mode. No sign-up.",
  },
  {
    cls: "nexus", href: "/nexus", name: "Nexus", nameCls: "ch-sub-nexus",
    what: "The dashboard for the data in PAYOTO Business",
    points: [
      "Who trades with whom",
      "Who owes what, and what is late",
      "Unpaid bills that cancel each other out",
    ],
    go: "Open the dashboard", note: "Opens with sample companies. Switch to Live to see the companies from the app.",
  },
];

function Start() {
  return (
    <main className="ch">
      <Backdrop />
      <header className="ch-head">
        <h1>Where would you like to go?</h1>
        <p>PAYOTO helps businesses in Cyprus send invoices and get paid. It has two parts.</p>
      </header>
      <div className="ch-grid">
        {PARTS.map((part) => (
          <a key={part.name} className={"ch-card " + part.cls} href={part.href}>
            <span className="ch-brand">
              <img src={logoLight} alt="PAYOTO" />
              <span className={part.nameCls}>{part.name}</span>
            </span>
            <strong className="ch-what">{part.what}</strong>
            <ul className="ch-list">
              {part.points.map((point) => <li key={point}>{point}</li>)}
            </ul>
            <span className="ch-go">{part.go}<ArrowRight aria-hidden="true" /></span>
            <small className="ch-note">{part.note}</small>
          </a>
        ))}
      </div>
      <div className="ch-foot">Bank of Cyprus Fintech Hackathon 7.0 · built on Jinius</div>
      <div className="ch-foot ch-disc">Student hackathon prototype. Not affiliated with or endorsed by Bank of Cyprus or Jinius. Sandbox and synthetic data only.</div>
    </main>
  );
}

createRoot(document.getElementById("root")).render(<Start />);
