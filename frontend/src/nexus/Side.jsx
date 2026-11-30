// The side panel: the headline numbers and a few small charts, all from the same model the map draws.
// The "owed to each sector" bars double as the legend: click one to hide or show that sector on the map.
import React from "react";
import { colourOf, eur, eurShort, num } from "./data.js";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const monthName = (m) => MONTHS[Number(m.slice(5, 7)) - 1];

function Stat({ label, value, note, tone }) {
  return (
    <div className={"sd-stat " + (tone || "")}>
      <span>{label}</span><b>{value}</b>{note && <i>{note}</i>}
    </div>
  );
}

function Section({ title, note, children }) {
  return (
    <section className="sd-sec">
      <h2>{title}</h2>
      {children}
      {note && <p className="sd-note">{note}</p>}
    </section>
  );
}

// columns: billed per month
function Columns({ data }) {
  const max = Math.max(...data.map((d) => d.billed), 1);
  const peak = data.reduce((a, d) => (d.billed > a.billed ? d : a), data[0]);
  const W = 268, H = 92, gap = 4, bw = (W - gap * (data.length - 1)) / data.length;
  return (
    <svg className="sd-svg" viewBox={`0 0 ${W} ${H + 16}`} role="img"
      aria-label={`Billed per month, highest in ${monthName(peak.month)}: ${eur(peak.billed)}`}>
      {data.map((d, i) => {
        const h = Math.max(2, (d.billed / max) * H);
        return (
          <g key={d.month}>
            <rect x={i * (bw + gap)} y={H - h} width={bw} height={h} rx="3" fill={d === peak ? "#1ba2af" : "rgba(27,162,175,0.45)"}>
              <title>{monthName(d.month)} {d.month.slice(0, 4)}: {eur(d.billed)}</title>
            </rect>
            <text x={i * (bw + gap) + bw / 2} y={H + 12} textAnchor="middle" className="sd-tick">{i % 2 === 0 ? monthName(d.month) : ""}</text>
          </g>
        );
      })}
      <text x={data.indexOf(peak) * (bw + gap) + bw / 2} y={H - (peak.billed / max) * H - 5} textAnchor="middle" className="sd-val">{eur(peak.billed)}</text>
    </svg>
  );
}

// a small line: share paid over a week late
function Line({ data }) {
  const pts = data.filter((d) => d.late_share != null);
  if (pts.length < 2) return null;
  const W = 268, H = 76;
  const max = Math.max(0.5, ...pts.map((d) => d.late_share));
  const x = (i) => (i / (pts.length - 1)) * (W - 8) + 4;
  const y = (v) => H - (v / max) * (H - 24) - 2; // the top 22px stay free for the value label
  const path = pts.map((d, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(d.late_share).toFixed(1)}`).join(" ");
  const last = pts[pts.length - 1];
  return (
    <svg className="sd-svg" viewBox={`0 0 ${W} ${H + 14}`} role="img" aria-label={`Share of bills paid over a week late, ${Math.round(last.late_share * 100)}% in ${monthName(last.month)}`}>
      <path d={`${path} L${x(pts.length - 1)},${H} L${x(0)},${H} Z`} fill="rgba(242,211,91,0.12)" />
      <path d={path} fill="none" stroke="#f2d35b" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
      {pts.map((d, i) => <circle key={d.month} cx={x(i)} cy={y(d.late_share)} r="2.5" fill="#f2d35b"><title>{monthName(d.month)}: {Math.round(d.late_share * 100)}%</title></circle>)}
      <text x={x(0)} y={H + 12} className="sd-tick">{monthName(pts[0].month)}</text>
      <text x={x(pts.length - 1)} y={H + 12} textAnchor="end" className="sd-tick">{monthName(last.month)}</text>
      <text x={W - 2} y={11} textAnchor="end" className="sd-val">{Math.round(last.late_share * 100)}% in {monthName(last.month)}</text>
    </svg>
  );
}

// horizontal bars, optional overdue part in coral
function Bars({ rows, onToggle, hidden }) {
  const max = Math.max(...rows.map((r) => r.value), 1);
  const Row = onToggle ? "button" : "div"; // only the sector rows can be clicked
  return (
    <div className="sd-bars">
      {rows.map((r) => (
        <Row key={r.key} type={onToggle ? "button" : undefined} className={"sd-bar" + (hidden?.has(r.key) ? " off" : "")} onClick={onToggle ? () => onToggle(r.key) : undefined}
          aria-pressed={onToggle ? !hidden?.has(r.key) : undefined}
          aria-label={onToggle ? `${r.label}, ${eur(r.value)} owed to it, show on the map` : undefined}
          title={onToggle ? `${r.label}: ${eur(r.value)} owed to it, ${eur(r.overdue)} of that overdue. Click to ${hidden?.has(r.key) ? "show" : "hide"} it on the map.`
            : r.overdue ? `${r.label}: ${eur(r.value)} owed to it, ${eur(r.overdue)} of that overdue` : `${r.label}: ${eur(r.value)}`}>
          <span className="lbl"><i className="dot" style={{ background: r.colour }} />{r.label}</span>
          <span className="v">{eurShort(r.value)}</span>
          <span className="trk">
            <span className="fill" style={{ width: `${(r.value / max) * 100}%`, background: r.colour }} />
            {r.overdue > 0 && <span className="od" style={{ width: `${(Math.min(r.overdue, r.value) / max) * 100}%` }} />}
          </span>
        </Row>
      ))}
    </div>
  );
}

// The sector bars are also the legend. The note says where sectors come from, and offers a way back
// when some are hidden.
function Sectors({ title, rows, hidden, toggle, showAll }) {
  return (
    <Section title={title}>
      <Bars rows={rows} onToggle={toggle} hidden={hidden} />
      <p className="sd-note">The coral part is overdue. Click a sector to hide it on the map.
        {hidden.size > 0 && <> <button type="button" className="sd-link" onClick={showAll}>Show all sectors ({hidden.size} hidden)</button></>}
      </p>
      <p className="sd-note">Sectors are PAYOTO's own labels, not read from Jinius.</p>
    </Section>
  );
}

export default function Side({ model, hidden, toggle, showAll }) {
  const t = model.totals;
  const sectors = model.sectors.map((s) => {
    const list = model.nodes.filter((n) => n.sector === s.key);
    return { key: s.key, label: s.label, colour: colourOf(s.key), count: list.length,
      value: list.reduce((a, n) => a + n.receivable, 0), overdue: list.reduce((a, n) => a + n.overdue_in, 0) };
  }).filter((s) => s.count > 0).sort((a, b) => b.value - a.value);

  if (model.kind === "live") {
    const companies = model.nodes.map((n, i) => ({ key: i, label: n.name, colour: colourOf(n.sector), value: n.receivable, overdue: n.overdue_in }))
      .sort((a, b) => b.value - a.value);
    return (
      <aside className="nx-side nx-glass" aria-label="Numbers">
        <div className="sd-head"><span className="nx-badge sm live">Live</span>The running demo, today</div>
        <p className="sd-intro">{t.invoices === 0
          ? "The six demo companies. No e-cheques (digital cheques) yet, so every figure is zero."
          : "The six demo companies and the e-cheques (digital cheques) between them."}</p>
        <div className="sd-grid">
          <Stat label="Companies" value={num(t.companies)} note={`${num(t.invoices)} e-cheque${t.invoices === 1 ? "" : "s"}`} />
          <Stat label="Owed now" value={eur(t.open)} note="unpaid e-cheques, all holders" />
          <Stat label="Overdue" value={eur(t.overdue)} note="past the due date" tone={t.overdue > 0 ? "warn" : ""} />
          <Stat label="Paid early" value={eur(t.paid_early)} note={`bank fees ${eur(t.bank_earned)}`} tone="good" />
          <Stat label="Cleared in circles" value={eur(t.cleared)} note={t.could_clear ? `${eur(t.could_clear)} more could clear` : "debt cancelled, no cash moved"} tone="good" />
          {t.limit_used != null && <Stat label="Buyer limit used" value={Math.round(t.limit_used * 100) + "%"} note="across the programme" />}
        </div>
        <Section title="Owed to each company now" note="What each company is still waiting for itself. The coral part is overdue.">
          <Bars rows={companies} />
        </Section>
        <Sectors title="Owed to each sector now" rows={sectors} hidden={hidden} toggle={toggle} showAll={showAll} />
      </aside>
    );
  }

  const ageing = Object.entries(model.ageing || {}).map(([k, v], i) => ({ key: k, label: `${k} days`, value: v,
    colour: ["#f4a29b", "#ee7d72", "#e85d51", "#b4231a"][i] }));
  const monthly = model.monthly || [];
  // the same sum the three circle cards show, so the headline and the cards add up to the euro
  const couldClear = model.circles.reduce((a, c) => a + c.amount * c.members.length, 0);
  return (
    <aside className="nx-side nx-glass" aria-label="Numbers">
      <div className="sd-head"><span className="nx-badge sm">Sample data</span>12 months to {new Date(model.asOf).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}</div>
      <p className="sd-intro">{num(t.companies)} invented companies and the invoices between them. Not real data.</p>
      <div className="sd-grid">
        <Stat label="Companies" value={num(t.companies)} note={`${num(t.links)} pairs that trade`} />
        <Stat label="Invoices" value={num(t.invoices)} note={`${eur(t.volume)} billed`} />
        <Stat label="Owed now" value={eur(t.open)} note="unpaid invoices" />
        <Stat label="Overdue" value={eur(t.overdue)} note={`${Math.round((t.overdue / Math.max(1, t.open)) * 100)}% of what is owed`} tone="warn" />
      </div>
      <div className="sd-hero">
        <span>Debt circles could clear</span>
        <b>{eur(couldClear)}</b>
        <i>{num(t.circles)} loops of unpaid bills where each company owes the next. The same amount can come off every bill, with no cash moving.</i>
      </div>
      <Section title="Billed per month" note="The sample is built with seasons: more trade in the tourist summer and before Christmas.">
        <Columns data={monthly} />
      </Section>
      <Sectors title="Owed to each sector now" rows={sectors} hidden={hidden} toggle={toggle} showAll={showAll} />
      <Section title="Overdue, by how many days">
        <Bars rows={ageing} />
      </Section>
      <Section title="Bills paid over a week late" note="Share, by value, of the bills due each month that were paid over a week late. The last two months are left out: many of their bills are not paid yet.">
        <Line data={monthly.slice(0, -2)} />
      </Section>
    </aside>
  );
}
