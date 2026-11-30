// PAYOTO Nexus: an analytics dashboard for supply chains, businesses and sectors. One data model,
// drawn two ways (Atlas and Names), with the numbers in a side panel.
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, ChevronLeft, ChevronRight, Maximize2, Minus, Network, Palette, Plus, RefreshCw, Search, Type, X } from "lucide-react";
import logo from "../assets/logo.png";
import Atlas from "./Atlas.jsx";
import Names, { namesXY } from "./Names.jsx";
import Side from "./Side.jsx";
import { colourOf, eur, loadLive, loadSample } from "./data.js";

const VIEWS = [
  ["atlas", "Atlas", Network, "Atlas: companies as dots, grouped by sector"],
  ["names", "Names", Type, "Names: every company by name, buyers on the left, sellers on the right"],
];
// One line at the top of the map: what you are looking at, then the first thing to do.
const HINTS = {
  // [the full line, what to click, the short line for a phone]
  atlas: ["Each dot is a company. Colour is its sector, size is how much it trades.", "a dot", "Each dot is a company."],
  names: ["Every company by name. Left: mostly buys. Right: mostly sells. Lower down: pays late.", "a name", "Every company by name."],
  live: ["The six demo companies and today's e-cheques (digital cheques).", null, "The six demo companies."],
};
const LINKS = [["#3ad6a0", "sells to"], ["#f2d35b", "buys from"], ["#e85d51", "has an overdue bill"]];
const PAY_KEY = [["#3ad6a0", "On time"], ["#7fd1c7", "A few days late"], ["#f2d35b", "10+ days late"], ["#e85d51", "Late, owes overdue"]];
const CARD_ROOM = 190; // half the card's width plus a gap: camera moves leave this much room on the right
// on a narrow screen the card is a sheet at the bottom, not on the map, so no room is needed
const room = () => (window.matchMedia?.("(max-width: 860px)").matches ? 0 : CARD_ROOM);
const short = (name) => name.replace(/ Ltd$/, "");
const fromHash = () => { const h = window.location.hash.slice(1); return VIEWS.some(([k]) => k === h) ? h : "atlas"; };

export default function NexusApp() {
  const [view, setView] = useState(fromHash);
  const [kind, setKind] = useState("sample");
  const [models, setModels] = useState({});
  const [error, setError] = useState(null);
  const [selected, setSelected] = useState(null);
  const [hover, setHover] = useState(null);
  const [hidden, setHidden] = useState(() => new Set());
  const [colourBy, setColourBy] = useState("sector");
  const [circleAt, setCircleAt] = useState(null);
  const stage = useRef(null);
  const stageBox = useRef(null);
  const card = useRef(null);
  const now = useRef({});

  useEffect(() => {
    loadSample().then((m) => setModels((s) => ({ ...s, sample: m }))).catch(() => setError("The sample data did not load. Reload the page to try again."));
    const onHash = () => { setView(fromHash()); setCircleAt(null); setHover(null); };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (kind !== "live" || !models.sample) return;
    let alive = true;
    loadLive(models.sample.sectors)
      .then((m) => alive && setModels((s) => ({ ...s, live: m })))
      .catch(() => alive && setError("Live data is not available right now."));
    return () => { alive = false; };
  }, [kind, models.sample]);

  const model = models[kind];
  now.current = { model, view };
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "Escape" || e.target.closest?.("input")) return;
      setSelected(null); setHover(null); setCircleAt(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const go = (v) => { window.location.hash = v; setView(v); setCircleAt(null); setHover(null); };
  const switchKind = (k) => {
    setKind(k); setSelected(null); setHover(null); setCircleAt(null); setHidden(new Set());
    if (models.sample) setError(null);
  };
  const unhide = (sectors) => setHidden((h) => {
    if (!sectors.some((s) => h.has(s))) return h;
    const n = new Set(h); sectors.forEach((s) => n.delete(s)); return n;
  });

  // A click on the map. If the card would then cover the company just picked, slide the map left.
  const select = useCallback((i) => {
    setSelected(i); setCircleAt(null);
    if (i == null) return;
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const { model: m, view: vw } = now.current;
      const st = stage.current, box = stageBox.current?.getBoundingClientRect(), c = card.current?.getBoundingClientRect();
      const d = m?.nodes[i];
      if (!st || !box || !c || !d) return;
      const v = st.view();
      const [wx, wy] = vw === "atlas" ? [d.ax, d.ay] : namesXY(m, d);
      const x = box.left + v.sx(wx), y = box.top + v.sy(wy);
      if (c.width > box.width * 0.9) { if (y > c.top - 50) st.panBy(0, y - (c.top - 90)); } // a sheet at the bottom: slide up
      else if (x > c.left - 120 && x < c.right && y > c.top - 30 && y < c.bottom + 30) st.panBy(x - (c.left - 140)); // room for its name too
    }));
  }, []);
  const circle = model && circleAt != null ? model.circles[circleAt] : null;

  const focusCard = () => requestAnimationFrame(() => requestAnimationFrame(() => card.current?.focus({ preventScroll: true })));
  const flyTo = (i) => {
    const d = model.nodes[i];
    focusCard();
    unhide([d.sector]);
    setSelected(i);
    setCircleAt(null);
    if (view === "atlas") stage.current?.focus(d.ax, d.ay, 2.6, room()); // close enough for the hover card, wide enough to keep its partners in view
    else { const [x, y] = namesXY(model, d); stage.current?.focus(x, y, 2, room()); }
  };

  const showCircle = (at) => {
    if (!model?.circles.length) return;
    const k = Math.max(0, Math.min(model.circles.length - 1, at));
    setCircleAt(k);
    setSelected(null);
    if (circleAt == null) focusCard();
    const c = model.circles[k];
    unhide(c.members.map((m) => model.nodes[m].sector));
    const xs = c.members.map((m) => model.nodes[m].ax), ys = c.members.map((m) => model.nodes[m].ay);
    const span = Math.max(0.05, Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys));
    const narrow = room() === 0;
    stage.current?.focus((Math.max(...xs) + Math.min(...xs)) / 2, (Math.max(...ys) + Math.min(...ys)) / 2, Math.min(8, (narrow ? 1.3 : 1.1) / span), room());
  };

  if (!model) {
    return (
      <div className="nx">
        <Top view={view} go={go} kind={kind} setKind={switchKind} model={null} flyTo={() => {}} />
        <div className="nx-loading" role="status">
          {error ? <>
            <span>{error}</span>
            {kind === "live" && models.sample && <button type="button" className="nx-btn" onClick={() => switchKind("sample")}>Back to sample data</button>}
          </> : <><div className="nx-spin" /><span>{kind === "live" ? "Reading the live demo…" : "Drawing the map…"}</span></>}
        </div>
      </div>
    );
  }

  const shown = hover ?? selected;
  const toggle = (k) => {
    const hiding = !hidden.has(k);
    // a hidden sector takes its open card or debt circle with it
    if (hiding && selected != null && model.nodes[selected].sector === k) setSelected(null);
    if (hiding && circle?.members.some((m) => model.nodes[m].sector === k)) setCircleAt(null);
    setHidden((h) => { const n = new Set(h); n.has(k) ? n.delete(k) : n.add(k); return n; });
  };
  const live = model.kind === "live";
  const empty = live && model.edges.length === 0;
  const hint = live ? [HINTS.live[0], HINTS[view][1], HINTS.live[2]] : HINTS[view];
  const allHidden = model.nodes.every((n) => hidden.has(n.sector));

  return (
    <div className={"nx" + (circle || shown != null ? " has-card" : "")}>
      <Top view={view} go={go} kind={kind} setKind={switchKind} model={model} flyTo={flyTo} error={error} />
      <div className="nx-stage" ref={stageBox}>
        {view === "names" && <Names key={kind} model={model} selected={selected} onSelect={select} onHover={setHover} hidden={hidden}
          colourBy={colourBy} stageRef={stage} />}
        {view === "atlas" && <Atlas key={kind} model={model} selected={selected} onSelect={select} onHover={setHover} hidden={hidden}
          circle={circle} stageRef={stage} />}
      </div>

      {circle ? <CircleCard ref={card} model={model} at={circleAt} circle={circle} step={(d) => showCircle(circleAt + d)} close={() => setCircleAt(null)} />
        : shown != null ? <CompanyCard ref={card} model={model} i={shown} pinned={shown === selected} close={() => setSelected(null)} />
          : null}

      {empty && shown == null && (
        <div className="nx-empty nx-glass" role="status">
          <h3>Nothing to show in Live yet</h3>
          <p>The demo has no e-cheques (digital cheques) today. Run a demo step in the Business app, then come back to Live.</p>
          <div className="acts">
            <button type="button" className="nx-btn" onClick={() => switchKind("sample")}>Back to sample data</button>
            <a className="nx-btn" href="/ui/?mode=demo">Open the Business app<ArrowUpRight aria-hidden="true" /></a>
          </div>
        </div>)}

      <div className="nx-ctl">
        {view === "names" && colourBy === "pay" && (
          <div className="nx-key nx-glass">
            {PAY_KEY.map(([c, l]) => <span key={l}><i className="dot" style={{ background: c }} />{l}</span>)}
          </div>)}
        {view === "names" && (
          <div className="nx-seg nx-glass" role="group" aria-label="Colour the names by">
            <Palette aria-hidden="true" /><span>Colour by</span>
            <button type="button" aria-pressed={colourBy === "sector"} className={colourBy === "sector" ? "on" : ""} onClick={() => setColourBy("sector")}>Sector</button>
            <button type="button" aria-pressed={colourBy === "pay"} className={colourBy === "pay" ? "on" : ""} onClick={() => setColourBy("pay")}
              title="Colour each name by how it pays its own bills">How it pays</button>
          </div>)}
        {view === "atlas" && model.circles.length > 0 && !circle && (
          <button type="button" className="nx-btn primary" onClick={() => showCircle(0)}
            title="A debt circle is a loop of unpaid bills: each company owes the next one"><RefreshCw aria-hidden="true" />Find debt circles</button>)}
        <div className="nx-zoom nx-glass" role="group" aria-label="Zoom">
          <button type="button" aria-label="Zoom in" title="Zoom in" onClick={() => stage.current?.zoomBy(1.6)}><Plus /></button>
          <button type="button" aria-label="Zoom out" title="Zoom out" onClick={() => stage.current?.zoomBy(1 / 1.6)}><Minus /></button>
          <button type="button" aria-label="Show the whole map" title="Show the whole map" onClick={() => stage.current?.reset()}><Maximize2 /></button>
        </div>
      </div>
      {shown == null && !circle && !empty && (
        <div className="nx-hint" role="note">
          {allHidden ? <b>Every sector is hidden. Choose "Show all sectors" in the numbers panel to bring them back.</b> : <>
            <span className="what">{hint[0]} </span><span className="what short">{hint[2]} </span>
            {hint[1] && <b><span className="d">Click</span><span className="m">Tap</span> {hint[1]} to see who it trades with.</b>}
          </>}
        </div>)}
      <Side model={model} hidden={hidden} toggle={toggle} showAll={() => setHidden(new Set())} />
      <div className="nx-sr" aria-live="polite">
        {circle ? `Debt circle ${circleAt + 1} of ${model.circles.length}` : selected != null ? `${model.nodes[selected].name} selected` : ""}
      </div>
    </div>
  );
}

function Top({ view, go, kind, setKind, model, flyTo, error }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(0);
  const [finding, setFinding] = useState(false); // narrow screens: the search row is folded behind an icon
  const input = useRef(null);
  const blur = useRef(null);
  useEffect(() => { setQ(""); setOpen(false); }, [kind]);
  useEffect(() => { if (finding) input.current?.focus(); }, [finding]);
  useEffect(() => () => clearTimeout(blur.current), []);
  const term = q.trim();
  const hits = useMemo(() => {
    if (!model || term.length < 2) return [];
    const s = term.toLowerCase();
    const out = [];
    for (const i of model.rank) {
      if (model.nodes[i].name.toLowerCase().includes(s)) out.push(i);
      if (out.length >= 8) break;
    }
    return out;
  }, [term, model]);
  const choose = (i) => { flyTo(i); setOpen(false); setFinding(false); setQ(short(model.nodes[i].name)); input.current?.blur(); };
  const listed = open && term.length >= 2;
  return (
    <div className="nx-top">
      <a className="nx-brand" href="/" aria-label="PAYOTO Nexus, back to the start page" title="Back to the start page">
        <img src={logo} alt="" /><h1 className="nx-word">Nexus</h1>
      </a>
      <div className="nx-pills" role="group" aria-label="View">
        {VIEWS.map(([k, label, Icon, tip]) => (
          <button key={k} type="button" aria-pressed={view === k} title={tip} className={"nx-pill" + (view === k ? " on" : "")} onClick={() => go(k)}>
            <Icon aria-hidden="true" />{label}
          </button>
        ))}
      </div>
      <div className={"nx-search" + (finding ? " open" : "")}>
        <Search aria-hidden="true" />
        <input ref={input} value={q} placeholder="Find a company by name" aria-label="Find a company by name" disabled={!model}
          role="combobox" aria-expanded={listed} aria-controls="nx-results" aria-autocomplete="list"
          aria-activedescendant={listed && hits[at] != null ? "nx-hit-" + at : undefined}
          onChange={(e) => { setQ(e.target.value); setOpen(true); setAt(0); }}
          onFocus={() => setOpen(true)}
          onBlur={() => { blur.current = setTimeout(() => { setOpen(false); setFinding(false); }, 150); }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setAt((a) => Math.max(0, Math.min(hits.length - 1, a + 1))); }
            if (e.key === "ArrowUp") { e.preventDefault(); setAt((a) => Math.max(0, a - 1)); }
            if (e.key === "Enter" && listed && hits[at] != null) choose(hits[at]);
            if (e.key === "Escape") { setOpen(false); setFinding(false); input.current?.blur(); } // the next Escape closes the card
          }} />
        {listed && (
          <div className="nx-results nx-glass" role="listbox" id="nx-results" aria-label="Companies">
            {hits.map((i, j) => (
              <button key={i} id={"nx-hit-" + j} type="button" role="option" tabIndex={-1} aria-selected={j === at} className={j === at ? "on" : ""}
                onMouseDown={(e) => { e.preventDefault(); choose(i); }}>
                <i className="dot" style={{ background: colourOf(model.nodes[i].sector) }} />
                {short(model.nodes[i].name)}
                <small>{model.nodes[i].town}</small>
              </button>
            ))}
            {hits.length === 0 && <div className="none" role="status">No company name contains “{term}”. Try a shorter part of the name.</div>}
          </div>
        )}
      </div>
      <div className="nx-right">
        <button type="button" className="nx-find" aria-label="Find a company by name" title="Find a company by name" disabled={!model}
          onClick={() => setFinding(true)}><Search aria-hidden="true" /></button>
        <div className="nx-pills" role="group" aria-label="Data">
          <button type="button" aria-pressed={kind === "sample"} title="Sample: 69 invented companies and their invoices"
            className={"nx-pill" + (kind === "sample" ? " on" : "")} onClick={() => setKind("sample")}>Sample</button>
          <button type="button" aria-pressed={kind === "live"} title="Live: the six demo companies in the running PAYOTO demo"
            className={"nx-pill" + (kind === "live" ? " on" : "")} onClick={() => setKind("live")}>Live</button>
        </div>
        <span className={"nx-badge" + (kind === "live" ? " live" : "")} title={kind === "sample"
          ? "Invented companies and invoices in the Jinius invoice format. Not real data. Sectors are PAYOTO's own labels, not read from Jinius."
          : error ? "The last read from the running PAYOTO demo failed. These are the figures from before." : "Read now from the running PAYOTO demo"}>
          {kind === "sample" ? "Sample data" : error ? "Live, not updated" : "Live"}
        </span>
        <a className="nx-back" href="/ui/?mode=demo" title="Open PAYOTO Business, the app for companies" aria-label="Open PAYOTO Business, the app for companies">
          <span>Business app</span><ArrowUpRight aria-hidden="true" /></a>
      </div>
    </div>
  );
}

const CompanyCard = React.forwardRef(function CompanyCard({ model, i, pinned, close }, ref) {
  const d = model.nodes[i];
  const sector = model.sectors.find((s) => s.key === d.sector)?.label || d.sector;
  const live = model.kind === "live";
  // "on time" only when it has bills and none of them is overdue now
  const pays = d.pays_late == null || !(d.suppliers > 0) ? null
    : d.pays_late > 1 ? [`${Math.round(d.pays_late)} days late on average`, d.pays_late > 10 ? "warn" : d.pays_late <= 3 ? "good" : ""]
      : d.overdue_out > 0 ? ["on time so far, some overdue now", ""] : ["on time", "good"];
  return (
    <div ref={ref} tabIndex={-1} className="nx-card nx-glass" role="region" aria-label={"Company: " + d.name}>
      {pinned && <button type="button" className="x" aria-label="Close" title="Close (Esc)" onClick={close}><X /></button>}
      <div className="kicker"><i className="dot" style={{ background: colourOf(d.sector) }} />{sector}
        <span className={"tag " + (d.live ? "live" : "sample")}>{d.live ? "Demo company" : "Sample"}</span>
      </div>
      <h3>{d.name}</h3>
      <div className="sub">{d.town} · {d.customers} customer{d.customers === 1 ? "" : "s"} · {d.suppliers} supplier{d.suppliers === 1 ? "" : "s"}</div>
      <dl>
        <dt>{live ? "Sold on PAYOTO" : "Sold, 12 months"}</dt><dd>{eur(d.sales)}</dd>
        <dt>{live ? "Bought on PAYOTO" : "Bought, 12 months"}</dt><dd>{eur(d.purchases)}</dd>
        <dt>Owed to it now</dt><dd>{eur(d.receivable)}</dd>
        <dt>It owes now</dt><dd>{eur(d.payable)}</dd>
        {d.overdue_out > 0 && <><dt>It owes, overdue</dt><dd className="warn">{eur(d.overdue_out)}</dd></>}
        {d.overdue_in > 0 && <><dt>Owed to it, overdue</dt><dd className="warn">{eur(d.overdue_in)}</dd></>}
        {pays && <><dt>Pays its bills</dt><dd className={pays[1]}>{pays[0]}</dd></>}
        {d.circle > 0 && <><dt>{live ? "Its debt cleared in circles" : "Could clear in debt circles"}</dt><dd className="good">{eur(d.circle)}</dd></>}
        {live && d.holds > 0 && <><dt>Holds in e-cheques</dt><dd>{eur(d.holds)}</dd></>}
      </dl>
      {pinned && d.customers + d.suppliers > 0 && (
        <div className="lines"><span>Lines on the map:</span>
          {LINKS.map(([c, l]) => <span key={l}><i style={{ background: c }} />{l}</span>)}
        </div>)}
      {!live && <div className="note">{d.live ? "One of the six demo companies, with its sample history. Switch to Live for today's numbers." : "Invented company. Its numbers are added up from its sample invoices."}</div>}
    </div>
  );
});

const CircleCard = React.forwardRef(function CircleCard({ model, at, circle, step, close }, ref) {
  const names = circle.members.map((m) => short(model.nodes[m].name));
  const many = model.circles.length > 1;
  return (
    <div ref={ref} tabIndex={-1} className="nx-card nx-glass" role="region" aria-label="Debt circle">
      <button type="button" className="x" aria-label="Close" title="Close (Esc)" onClick={close}><X /></button>
      <div className="kicker"><i className="dot" style={{ background: "#e85d51" }} />Debt circle {at + 1} of {model.circles.length}
        {model.kind === "sample" && <span className="tag sample">Sample</span>}
      </div>
      <h3>{names.length} companies owe each other in a loop</h3>
      <p className="chain">
        {names.map((n, j) => <React.Fragment key={j}><b>{n}</b><span> owes </span></React.Fragment>)}<b>{names[0]}</b>
      </p>
      <div className="note">Each company owes the next one, so PAYOTO can take the same amount off every bill in the loop. No cash has to move.</div>
      <dl>
        <dt>Comes off each bill</dt><dd className="good">{eur(circle.amount)}</dd>
        <dt>Debt that would go ({names.length} bills), no cash moved</dt><dd className="good">{eur(circle.amount * names.length)}</dd>
      </dl>
      {many && (
        <div className="acts">
          <button type="button" className="nx-btn" disabled={at === 0} onClick={() => step(-1)}><ChevronLeft aria-hidden="true" />Previous</button>
          <button type="button" className="nx-btn" disabled={at === model.circles.length - 1} onClick={() => step(1)}>Next<ChevronRight aria-hidden="true" /></button>
        </div>)}
    </div>
  );
});
