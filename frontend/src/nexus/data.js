// Nexus data: one model that both views (Atlas and Names) draw.
//
//   sample  the invented economy from backend/fixtures/generate_economy.py (69 companies)
//   live    the demo's own six companies, read from the running app (GET /network as the bank)
//
// Model: { kind, nodes[], edges[], circles[], totals, sectors[] }
//   node: id, name, sector, town, live, sales, purchases, receivable, payable, overdue_in, overdue_out,
//         pays_late, customers, suppliers, circle, ax/ay (atlas position), nx/ny (name map position)
//   edge: { s, t, n, vol, open, overdue, late, terms } with s = seller index, t = buyer index
import { api } from "../api.js";

// Nexus only reads: it signs in as the read-only bank analyst (backend/app/shared/auth.py DEMO_USERS).
const ANALYST = "u_bank_analyst";

export const SECTOR_COLOURS = {
  agriculture: "#a6e05a",
  materials: "#ff9a3c",
  manufacturing: "#8b6cff",
  food: "#f2d35b",
  logistics: "#4aa8ff",
  wholesale: "#3ad6a0",
  construction: "#e85d51",
  professional: "#c9d3d8",
  retail: "#1ba2af",
  foodservice: "#ff5fa2",
  hospitality: "#c56a9f", // the brand plum, lightened to read on the dark map
  public: "#6f86ff",
};
export const colourOf = (sector) => SECTOR_COLOURS[sector] || "#8a979d";

// Money: whole euros up to €99,999 (so the rows of one card can be checked against each other),
// then thousands, then millions. Rounded first, so a value never lands on "€1000k".
export const eur = (x) => {
  const v = Math.round(Math.abs(x));
  const s = v >= 999500000 ? (v / 1e9).toFixed(2) + "B" : v >= 999500 ? (v / 1e6).toFixed(v >= 99950000 ? 0 : 1) + "M"
    : v >= 1e5 ? Math.round(v / 1e3) + "k" : v.toLocaleString("en-GB");
  return (x < 0 ? "−€" : "€") + s;
};
// Short money for the bar lists, where one column mixes small and large sums: thousands from €10,000.
export const eurShort = (x) => (Math.round(Math.abs(x)) >= 1e4 && Math.round(Math.abs(x)) < 1e5 ? (x < 0 ? "−€" : "€") + Math.round(Math.abs(x) / 1e3) + "k" : eur(x));
export const num = (x) => Math.round(x).toLocaleString("en-GB");

function finish(model) {
  // neighbours, for "light up partners" and the card
  const out = model.nodes.map(() => []);
  const inn = model.nodes.map(() => []);
  model.edges.forEach((e, i) => { out[e.s].push(i); inn[e.t].push(i); });
  model.out = out;
  model.inn = inn;
  model.volume = model.nodes.map((n) => n.sales + n.purchases);
  const max = Math.max(1, ...model.volume);
  model.weight = model.volume.map((v) => Math.sqrt(v / max)); // 0..1, area ∝ volume
  model.rank = model.volume.map((v, i) => [v, i]).sort((a, b) => b[0] - a[0]).map((x) => x[1]);
  model.rankOf = new Array(model.nodes.length);
  model.rank.forEach((i, r) => { model.rankOf[i] = r; });
  return model;
}

export async function loadSample() {
  const r = await fetch(import.meta.env.BASE_URL + "nexus/economy.json");
  if (!r.ok) throw new Error("Could not load the sample economy");
  const d = await r.json();
  const edges = d.edges.map(([s, t, n, vol, open, overdue, late, terms]) => ({ s, t, n, vol, open, overdue, late, terms }));
  return finish({ kind: "sample", nodes: d.nodes, edges, circles: d.circles, totals: d.totals, sectors: d.sectors,
    asOf: d.as_of, from: d.from, monthly: d.monthly, ageing: d.ageing });
}

// Sector of each demo company (the app itself has no sector: these are PAYOTO's own labels).
const LIVE_SECTOR = { biz_bakery: "food", biz_mill: "food", biz_farmer: "agriculture", biz_market: "retail",
  biz_city: "public", biz_hotel: "hospitality" };
const LIVE_TOWN = { biz_bakery: "Nicosia", biz_mill: "Strovolos", biz_farmer: "Lakatamia", biz_market: "Nicosia",
  biz_city: "Nicosia", biz_hotel: "Limassol" };

export async function loadLive(sectors) {
  const [net, impact, overview, clearing] = await Promise.all([
    api(ANALYST, "GET", "/network"),
    api(ANALYST, "GET", "/bank/impact").catch(() => null),
    api(ANALYST, "GET", "/bank/overview").catch(() => null),
    api(ANALYST, "GET", "/bank/clearing").catch(() => null),
  ]);
  const orgs = net.nodes.filter((n) => n.kind !== "bank");
  const idx = Object.fromEntries(orgs.map((n, i) => [n.org_id, i]));
  const pairs = {};
  for (const e of net.edges) {
    const s = idx[e.creditor_id], t = idx[e.debtor_id];
    if (s === undefined || t === undefined) continue;
    const k = s + ":" + t;
    const p = (pairs[k] ||= { s, t, n: 0, vol: 0, open: 0, overdue: 0, ownOverdue: 0, late: 0, terms: 0, cleared: 0 });
    p.n += 1;
    p.vol += e.face_cents / 100;
    p.open += e.open_cents / 100;
    p.cleared += e.cleared_cents / 100;
    if ((e.status === "overdue" || e.status === "not_paid") && e.open_cents > 0) {
      p.overdue += e.open_cents / 100;
      // the part of an overdue e-cheque the seller still holds itself (it may have passed the rest on)
      p.ownOverdue += (e.holders || []).filter((h) => h.holder_id === e.creditor_id).reduce((a, h) => a + h.amount_cents, 0) / 100;
    }
  }
  const edges = Object.values(pairs);
  const nodes = orgs.map((o, i) => {
    const sales = edges.filter((e) => e.s === i).reduce((a, e) => a + e.vol, 0);
    const purchases = edges.filter((e) => e.t === i).reduce((a, e) => a + e.vol, 0);
    return {
      id: o.org_id, name: o.name, sector: LIVE_SECTOR[o.org_id] || "professional", town: LIVE_TOWN[o.org_id] || "Cyprus",
      live: true, sales, purchases,
      receivable: (o.totals?.owed_cents || 0) / 100, payable: (o.totals?.owes_cents || 0) / 100,
      holds: (o.totals?.holds_cents || 0) / 100,
      overdue_in: edges.filter((e) => e.s === i).reduce((a, e) => a + e.ownOverdue, 0),
      overdue_out: edges.filter((e) => e.t === i).reduce((a, e) => a + e.overdue, 0),
      pays_late: null,
      customers: edges.filter((e) => e.s === i).length, suppliers: edges.filter((e) => e.t === i).length,
      circle: edges.filter((e) => e.t === i).reduce((a, e) => a + e.cleared, 0), // its own debt that was cleared
    };
  });
  // positions: a ring by sector order for the atlas; a ring for the name map too
  const order = sectors.map((s) => s.key);
  // six evenly spaced spots, neighbours by sector, so no two companies share a spot
  const ring = nodes.map((_, i) => i).sort((p, q) => order.indexOf(nodes[p].sector) - order.indexOf(nodes[q].sector) || p - q);
  ring.forEach((i, slot) => {
    const a = (slot / nodes.length) * Math.PI * 2 - Math.PI / 2;
    nodes[i].ax = Math.cos(a) * 0.6;
    nodes[i].ay = Math.sin(a) * 0.6;
    // only six names: a ring keeps them apart (the sample's chain-and-payment axes need many companies)
    const b = (i / nodes.length) * Math.PI * 2 - Math.PI / 2;
    nodes[i].nx = 0.5 + Math.cos(b) * 0.28;
    nodes[i].ny = 0.5 + Math.sin(b) * 0.36;
  });
  const circles = (clearing?.circles || []).map((c) => ({
    members: (c.bills || []).map((b) => idx[b.debtor_id ?? b.buyer_id]).filter((x) => x !== undefined),
    amount: (c.amount_cents || 0) / 100,
  })).filter((c) => c.members.length >= 2);
  const open = edges.reduce((a, e) => a + e.open, 0);
  return finish({
    kind: "live", nodes, edges, circles, sectors,
    totals: {
      companies: nodes.length, links: edges.length, invoices: edges.reduce((a, e) => a + e.n, 0),
      volume: edges.reduce((a, e) => a + e.vol, 0), open,
      overdue: edges.reduce((a, e) => a + e.overdue, 0),
      cleared: (impact?.cleared_cents || 0) / 100,
      could_clear: (clearing?.total_cleared_cents || 0) / 100,
      paid_early: (impact?.paid_early_cents || 0) / 100,
      bank_earned: (impact?.bank_earned_cents || 0) / 100,
      limit_used: overview?.limit_cents ? overview.limit_used_cents / overview.limit_cents : null,
    },
  });
}
