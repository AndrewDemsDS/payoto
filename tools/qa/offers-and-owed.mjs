// Environment: PLAYWRIGHT = path or module specifier for playwright-core (default: import "playwright-core");
//              CHROME = path to a Chrome/Chromium binary (default: the browser Playwright installed).
// Regression check for issue #110 item 6 (frontend). Starts a mock API that serves the built
// frontend (frontend/dist) and asserts, on a phone and a desktop viewport:
//   1. an expired piece offer shows no Accept button, and the Activity feed says "This offer expired"
//   2. the "owed" figure follows the server's open amount (minus offers still waiting), not a recomputation
//   3. the payment toast says "Jinius: Paid" only when the Jinius mirror worked
// Run: cd frontend && npm run build && node ../tools/qa/offers-and-owed.mjs   (PORT=8063 by default)
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const CHROME = process.env.CHROME; // optional: path to a Chrome or Chromium binary (default: Playwright's own browser)
const PORT = Number(process.env.PORT || 8063);
const DIST = process.env.DIST || path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../frontend/dist");
const { chromium } = await import(process.env.PLAYWRIGHT || "playwright-core");

const TODAY = "2026-11-29";
const ORGS = [
  { org_id: "biz_bakery", name: "Eleni's Bakery", kind: "sme" },
  { org_id: "biz_mill", name: "Stonegrind Flour", kind: "sme" },
  { org_id: "biz_market", name: "Magics Fresh Market", kind: "buyer", trusted: true },
  { org_id: "bank", name: "Bank", kind: "bank" },
];
const USERS = { u_bakery_owner: "biz_bakery", u_market_approver: "biz_market" };

let state;
function reset(mirrorFails = false) {
  let seq = 0;
  const ev = (type, payload) => ({ seq: ++seq, type, at: `${TODAY}T09:00:00Z`, payload });
  const offer = (id, rid, due) => ev("assignment.proposed", { assignment_id: id, receivable_id: rid, from_id: "biz_mill", to_id: "biz_bakery",
    amount_cents: 20000, buyer_id: "biz_market", due_date: due, bill_open_cents: 20000, bank_backed: true, pays_invoice_id: "inv_x", level: 1 });
  state = {
    mirrorFails,
    events: [
      offer("a_live", "r_live", "2026-12-20"),
      offer("a_old", "r_old", "2026-11-01"),
      offer("a_evt", "r_evt", "2026-12-20"),
      ev("assignment.expired", { assignment_id: "a_evt", receivable_id: "r_evt" }),
      offer("a_set", "r_set", "2026-12-20"),
      ev("settlement.done", { receivable_id: "r_set", amount_cents: 20000, allocations: [], payment: { ref: "BOC-1" } }),
      // a bill the bakery owes: the server says 600.00 is open; 100.00 of it is offered and still waiting
      ev("assignment.proposed", { assignment_id: "a_mine", receivable_id: "r_mill", from_id: "biz_bakery", to_id: "biz_mill", amount_cents: 10000, pays_invoice_id: "inv_b" }),
    ],
    invoices: [
      { id: "inv_b", number: "SF-1", seller_id: "biz_mill", buyer_id: "biz_bakery", status: "APPROVED", amount_cents: 100000, cleared_cents: 0, open_cents: 60000,
        receivable_id: "r_mill", receivable_status: "OPEN", due_date: "2027-01-10", bank_backed: true },
      { id: "inv_pay", number: "EB-9", seller_id: "biz_bakery", buyer_id: "biz_market", status: "APPROVED", amount_cents: 50000, open_cents: 50000,
        receivable_id: "r_pay", receivable_status: "OPEN", due_date: TODAY, bank_backed: true },
    ],
    seq: () => ++seq,
  };
}
reset();

const body = (req) => new Promise((ok) => { let b = ""; req.on("data", (c) => (b += c)); req.on("end", () => ok(b ? JSON.parse(b) : {})); });
const server = http.createServer(async (req, res) => {
  const u = new URL(req.url, "http://x");
  const json = (o, code = 200) => { res.writeHead(code, { "Content-Type": "application/json" }); res.end(JSON.stringify(o)); };
  const p = u.pathname;
  if (p === "/__reset") { reset(u.searchParams.get("fail") === "1"); return json({}); }
  if (p === "/health") return json({ today: TODAY, status: "ok" });
  if (p.startsWith("/api/v1/")) {
    const r = p.slice(8);
    const who = ORGS.find((o) => o.org_id === USERS[(req.headers.authorization || "").replace("Bearer ", "")]);
    if (r === "auth/demo-login") { const b = await body(req); return json({ token: b.user_id }); }
    if (r === "me") return json(who);
    if (r === "orgs") return json(ORGS);
    if (r === "events") return json(state.events);
    if (r === "invoices") return json(state.invoices.filter((i) => [i.seller_id, i.buyer_id].includes(who?.org_id)));
    if (r === "programme/me") return json({ status: "ACTIVE" });
    if (r === "settlements" && req.method === "POST") {
      const b = await body(req);
      state.events.push({ seq: state.seq(), type: "settlement.done", at: `${TODAY}T10:00:00Z`, payload: { receivable_id: b.receivable_id, amount_cents: b.amount_cents, allocations: [{ holder_id: "bank", amount_cents: b.amount_cents }], payment: { ref: "BOC-PAY-1" } } });
      if (state.mirrorFails) state.events.push({ seq: state.seq(), type: "jinius.mirror_failed", at: `${TODAY}T10:00:01Z`, payload: { invoice_id: "inv_pay" } });
      return json({ receivable_id: b.receivable_id, allocations: [{ holder_id: "bank", amount_cents: b.amount_cents }], payment: { ref: "BOC-PAY-1" } }, 201);
    }
    return json(req.method === "GET" ? [] : {});
  }
  let f = p.replace(/^\/ui\/?/, "") || "index.html";
  let file = path.join(DIST, f);
  if (!file.startsWith(DIST) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(DIST, "index.html");
  const types = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".woff2": "font/woff2", ".svg": "image/svg+xml" };
  res.writeHead(200, { "Content-Type": types[path.extname(file)] || "application/octet-stream" });
  fs.createReadStream(file).pipe(res);
});
await new Promise((ok) => server.listen(PORT, "127.0.0.1", ok));

let failures = 0;
const check = (label, ok, extra = "") => { console.log(`${ok ? "PASS" : "FAIL"}  ${label}${ok ? "" : "  " + extra}`); if (!ok) failures++; };

const browser = await chromium.launch(CHROME ? { executablePath: CHROME } : {});
const open = async (vp, user, fail = false) => {
  await fetch(`http://127.0.0.1:${PORT}/__reset?fail=${fail ? 1 : 0}`);
  const ctx = await browser.newContext({ viewport: vp });
  await ctx.addInitScript((u) => { try { localStorage.setItem("payoto.user", u); sessionStorage.setItem("payoto.mode", "demo"); } catch {} }, user);
  const page = await ctx.newPage();
  await page.goto(`http://127.0.0.1:${PORT}/ui/?mode=demo`);
  await page.waitForTimeout(2500);
  return { ctx, page };
};

for (const [label, vp] of [["phone 390x844", { width: 390, height: 844 }], ["desktop 1440x900", { width: 1440, height: 900 }]]) {
  console.log(`\n== ${label}`);
  // 1 + 2: the bakery
  {
    const { ctx, page } = await open(vp, "u_bakery_owner");
    const text = await page.locator("body").innerText();
    const accepts = await page.getByRole("button", { name: "Accept", exact: true }).count();
    check("only the live offer shows Accept (expired, past-due and settled offers hidden)", accepts === 1, `Accept buttons: ${accepts}`);
    check("owed pill uses the server's open amount less waiting offers (EUR 500.00)", /€500\.00 owed/.test(text), (text.match(/€[\d,.]+ owed/g) || ["none"]).join(", "));
    await page.getByText("Activity", { exact: true }).first().click().catch(() => {});
    await page.waitForTimeout(600);
    check('Activity says "This offer expired"', /This offer expired/.test(await page.locator("body").innerText()));
    await ctx.close();
  }
  // 3: the buyer pays
  for (const fail of [false, true]) {
    const { ctx, page } = await open(vp, "u_market_approver", fail);
    await page.getByRole("button", { name: /^Pay now/ }).first().click();
    await page.waitForSelector(".toast", { timeout: 5000 });
    const toast = await page.locator(".toast").first().innerText();
    if (fail) check("mirror failed: toast does not say \"Jinius: Paid\"", !/Jinius: Paid/.test(toast) && /Jinius/.test(toast), toast);
    else check('mirror worked: toast says "Jinius: Paid"', /Jinius: Paid/.test(toast), toast);
    await ctx.close();
  }
}
await browser.close();
server.close();
console.log(failures ? `\n${failures} check(s) failed` : "\nall checks passed");
process.exit(failures ? 1 : 0);
