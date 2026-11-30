// Runs the demo once and saves what the video needs: a sharp screenshot of every screen before each
// tap, the box of the thing tapped, and a few result screens. Small businesses (Eleni, the mill) are
// shot on a phone, the bank and the big buyer on a desktop browser (the web view). The video (src/)
// is built from these, so captions and timing can change without running the demo again.
// Run this again only when the app's screens change.
//
//   BASE=http://localhost:8099 node capture.mjs        (server in sandbox mode, see README)
import { chromium } from "playwright-core";
import fs from "fs";
import path from "path";

const BASE = process.env.BASE || "http://localhost:8099";
const OUT = path.resolve("public/shots");
const exe = process.env.CHROME; // optional: path to Chrome/Chromium (default: Playwright's own browser)
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });

const USERS = { bakery: "u_bakery_owner", mill: "u_mill_owner", market: "u_market_approver", bank: "u_bank_operator" };

async function token(user) {
  const r = await fetch(`${BASE}/api/v1/auth/demo-login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ user_id: user }) });
  return (await r.json()).token;
}
async function call(user, method, p, body) {
  const r = await fetch(`${BASE}/api/v1${p}`, { method, headers: { "Content-Type": "application/json", Authorization: `Bearer ${await token(user)}`, "Idempotency-Key": String(Math.random()) }, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}
const scenario = (name) => call(USERS.bank, "POST", `/demo/scenario/${name}`);

const browser = await chromium.launch(exe ? { executablePath: exe } : {});
// Phone: 390x844 at 2x -> 780x1688. Desktop: a 1200x760 browser at 1.6x -> 1920x1216, wide enough for
// the web layout with its labelled side menu, small enough that the app's text stays readable on video.
async function device(kind) {
  const opts = kind === "phone"
    ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true }
    : { viewport: { width: 1200, height: 760 }, deviceScaleFactor: 1.6 };
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  page.on("pageerror", (e) => console.log(kind, "PAGE ERROR", e.message));
  let inflight = 0;
  page.on("request", (r) => { if (r.url().includes("/api/")) inflight++; });
  for (const ev of ["requestfinished", "requestfailed"]) page.on(ev, (r) => { if (r.url().includes("/api/")) inflight = Math.max(0, inflight - 1); });
  const settle = async () => { let calm = 0; while (calm < 5) { await page.waitForTimeout(100); calm = inflight === 0 ? calm + 1 : 0; } await page.waitForTimeout(450); };
  return { kind, page, scale: opts.deviceScaleFactor, settle, view: opts.viewport };
}
const phone = await device("phone");
const desk = await device("desktop");

// Open the app as one company (the demo remembers the account on the device).
async function as(d, who) {
  await d.page.goto(`${BASE}/ui/`);
  await d.page.evaluate((u) => localStorage.setItem("payoto.user", u), USERS[who]);
  await d.page.goto(`${BASE}/ui/?v=${Math.random()}`);
  await d.settle(); await d.page.waitForTimeout(700); await d.settle();
}

const shots = [];
async function shot(d, id, target) {
  const p = d.page;
  let box = null;
  if (target) {
    await target.scrollIntoViewIfNeeded();
    // Keep the button clear of the phone's tab bar and the header; on a desktop only scroll when it is off screen.
    await target.evaluate((el, desk) => { const r = el.getBoundingClientRect(); if (r.bottom > innerHeight - (desk ? 30 : 120) || r.top < 90) el.scrollIntoView({ block: "center" }); }, d.kind === "desktop");
    await p.waitForTimeout(400);
    const b = await target.boundingBox();
    box = { x: b.x * d.scale, y: b.y * d.scale, w: b.width * d.scale, h: b.height * d.scale };
  }
  const file = `${String(shots.length).padStart(2, "0")}-${id}.png`;
  await p.screenshot({ path: path.join(OUT, file) });
  shots.push({ id, kind: d.kind, file, w: d.view.width * d.scale, h: d.view.height * d.scale, target: box });
  console.log("shot", d.kind, file, box ? "tap" : "");
}
async function step(d, id, target) {
  await shot(d, id, target);
  if (target) {
    try { await target.click({ timeout: 8000 }); } catch { await target.dispatchEvent("click"); }
    await d.settle();
  }
}
// Scroll a card to the top of the content (under the header) before a still shot.
async function show(d, locator, offset = 90) {
  const el = locator.first();
  if (await el.count()) { await el.evaluate((n) => n.scrollIntoView({ block: "start" })); await d.page.evaluate((o) => scrollBy(0, -o), offset); await d.page.waitForTimeout(500); }
}

const btn = (d, name) => d.page.getByRole("button", { name, exact: true }).first();
const btnRe = (d, re) => d.page.getByRole("button", { name: re }).first();
const tab = (d, name) => d.page.locator("nav button", { hasText: name }).first();
async function tick(d) {
  const box = d.page.locator("label", { hasText: "I agree to assign" }).locator("input[type=checkbox]").first();
  if (await box.count()) { await box.dispatchEvent("click"); await d.page.waitForTimeout(250); }
}

// ---- the story: Eleni already owes her flour mill EUR 3,000 (an approved bill)
await scenario("start");

// 1. e-invoice through Jinius (the demo prefills EUR 8,000 to Magics Fresh Market)
await as(phone, "bakery");
await step(phone, "home0", btnRe(phone, /New invoice/));
await step(phone, "invoice", btnRe(phone, /^Send /));
await shot(phone, "sent", null);

// 2. the big buyer approves on its desktop: now an e-cheque
await as(desk, "market");
await step(desk, "approve", btn(desk, "Approve"));
await desk.page.waitForTimeout(600);
await shot(desk, "approved", null);

// 3. Eleni: OTO, then get paid today
await as(phone, "bakery");
await shot(phone, "echeque", null);
await step(phone, "otoTab", tab(phone, "OTO"));
const chip = phone.page.locator("button.chip", { hasText: /paid early/i }).first();
await step(phone, "otoAsk", (await chip.count()) ? chip : phone.page.locator("button.chip").first());
await phone.page.waitForTimeout(1500);
await phone.page.locator(".bubble.assistant").last().evaluate((el) => { const log = el.closest(".oto-log, .chat-log"); if (log) log.scrollTop = el.offsetTop - log.offsetTop - 8; else el.scrollIntoView({ block: "start" }); });
await phone.page.waitForTimeout(500);
await shot(phone, "otoAnswer", null);
await step(phone, "homeTab", tab(phone, "Home"));
await step(phone, "getIt", btn(phone, "Get it today"));
await step(phone, "amount", btn(phone, "See my offer"));
await shot(phone, "offer", null);
await tick(phone);
await step(phone, "confirm", btnRe(phone, /^Get €/));
await step(phone, "sentBank", btn(phone, "Done"));

// 4. the bank decides on its desktop and pays
await as(desk, "bank");
await show(desk, desk.page.locator(".ccard", { hasText: /wants €/ }), 80);
await step(desk, "bankPay", btn(desk, "Pay"));
await desk.page.waitForTimeout(2500); await desk.settle();
await desk.page.evaluate(() => scrollTo(0, 0)); await desk.page.waitForTimeout(400);
await shot(desk, "bankPaid", null);

// 5. Eleni pays her flour mill with EUR 3,000 of it; the mill gets paid early too
await as(phone, "bakery");
await step(phone, "passOpen", btn(phone, "Pay a bill with it"));
await step(phone, "pass", btnRe(phone, /^Pass €/));
await as(phone, "mill");
await step(phone, "accept", btn(phone, "Accept"));
await step(phone, "millGet", btn(phone, "Get it today"));
await step(phone, "millAmount", btn(phone, "See my offer"));
await shot(phone, "millOffer", null);
await tick(phone);
await step(phone, "millConfirm", btnRe(phone, /^Get €/));
await step(phone, "millDone", btn(phone, "Done"));
await as(desk, "bank");
await show(desk, desk.page.locator(".ccard", { hasText: /wants €/ }), 80);
await step(desk, "bankPay2", btn(desk, "Pay"));
await desk.page.waitForTimeout(2000); await desk.settle();
await desk.page.evaluate(() => scrollTo(0, 0)); await desk.page.waitForTimeout(400);
await shot(desk, "bank2Paid", null);

// 6. 60 days later the supermarket pays once (the demo clock moves off camera)
await scenario("due");
await as(desk, "market");
await step(desk, "payNow", btn(desk, "Pay now"));
await desk.page.waitForTimeout(1500); await desk.settle();
await desk.page.evaluate(() => scrollTo(0, 0)); await desk.page.waitForTimeout(400);
await shot(desk, "paid", null);

// 7. What if the buyer does not pay: 5 days late, the bank marks it, Eleni keeps her money
await scenario("late");
await as(desk, "bank");
await show(desk, desk.page.locator(".ccard", { hasText: /days late/i }), 100);
await step(desk, "lateCard", btn(desk, "Mark as not paid"));
await desk.page.waitForTimeout(1500); await desk.settle();
await show(desk, desk.page.locator(".ccard", { hasText: /carries/i }), 100);
await shot(desk, "notPaid", null);
await as(phone, "bakery");
await show(phone, phone.page.locator(".ccard", { hasText: /carries the loss/i }), 110);
await shot(phone, "keeps", null);

// 8. Debt circles: bills owed in a loop clear automatically on approval, no cash moves
await scenario("circle");
await as(desk, "bank");
await show(desk, desk.page.locator(".ccard", { hasText: /Cleared automatically/i }), 100);
await desk.page.waitForTimeout(6000);
await shot(desk, "circles", null);
await as(phone, "bakery");
await step(phone, "circlesTab", tab(phone, "Debt circles"));
await phone.page.waitForTimeout(6000);
await shot(phone, "circlesDone", null);

fs.writeFileSync(path.resolve("public/shots.json"), JSON.stringify({ captured: new Date().toISOString(), base: "phone 780x1688, desktop 1920x1216", shots }, null, 2));
await browser.close();
console.log(`saved ${shots.length} shots`);
