// Environment: PLAYWRIGHT = path or module specifier for playwright-core (default: import "playwright-core");
//              CHROME = path to a Chrome/Chromium binary (default: the browser Playwright installed).
// Regression check for the home-screen bugs (buyer, mill, Eleni, quote text, phone button).
// Runs against a real mock backend that also serves frontend/dist at /ui, and drives it with the demo
// scenarios, so what is checked is what a person sees:
//   1  buyer: a bill the bank marked not paid shows once and is counted once, with no "more time" link
//   2  buyer: an approved loan shows its total, monthly amount, months and reference, and counts in "You owe"
//   4  mill: a bill Eleni owes, while she offers a piece to pay it, is not shown as an e-cheque from her
//   5  Eleni: "Money coming to you" drops by what was taken early, passed on or defaulted
//   6  the late quote's rate breakdown adds up to the rate
//   9  phone: the floating "+ New invoice" button never sits on a card button (390x844 and 360x640)
// Start the backend first (from backend/):
//   JINIUS_MODE=mock BOC_MODE=mock PAYOTO_OPEN_DEMO=1 PAYOTO_STATE_FILE=/tmp/qa/s.sqlite OPENROUTER_API_KEY= \
//     python -m uvicorn app.main:app --host 127.0.0.1 --port 8063
// Run: cd frontend && npm run build && node ../tools/qa/home-bugs.mjs   (BASE=http://127.0.0.1:8063)
const CHROME = process.env.CHROME; // optional: path to a Chrome or Chromium binary (default: Playwright's own browser)
const BASE = process.env.BASE || "http://127.0.0.1:8063";
const { chromium } = await import(process.env.PLAYWRIGHT || "playwright-core");

let failures = 0;
const check = (label, ok, extra = "") => { console.log(`${ok ? "PASS" : "FAIL"}  ${label}${ok ? "" : "  " + extra}`); if (!ok) failures++; };

const tokens = {};
async function api(user, method, path, body) {
  tokens[user] ??= (await (await fetch(`${BASE}/api/v1/auth/demo-login`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ user_id: user }) })).json()).token;
  const r = await fetch(`${BASE}/api/v1${path}`, { method, headers: { "content-type": "application/json", authorization: `Bearer ${tokens[user]}` }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  let j; try { j = JSON.parse(text); } catch { j = text; }
  if (!r.ok) throw Object.assign(new Error(`${method} ${path} ${r.status} ${text.slice(0, 200)}`), { status: r.status });
  return j;
}
const OP = "u_bank_operator", ELENI = "u_bakery_owner", MILL = "u_mill_owner", BUYER = "u_market_approver";
const scenario = (n) => api(OP, "POST", `/demo/scenario/${n}`);
const myInvoice = async (u, seller) => (await api(u, "GET", "/invoices")).find((i) => i.seller_id === seller);

const browser = await chromium.launch(CHROME ? { executablePath: CHROME } : {});
async function view(user, vp, fn) {
  const ctx = await browser.newContext({ viewport: vp, isMobile: vp.width < 600, hasTouch: vp.width < 600 });
  await ctx.addInitScript((u) => { try { localStorage.setItem("payoto.user", u); sessionStorage.setItem("payoto.mode", "demo"); } catch {} }, user);
  const page = await ctx.newPage();
  await page.goto(`${BASE}/ui/?mode=demo`);
  await page.waitForTimeout(2200);
  try { return await fn(page); } finally { await ctx.close(); }
}
const text = (page) => page.locator("body").innerText();
const heroOf = async (page) => (await page.locator(".hero-amount").first().innerText()).replace(/\s+/g, " ");
const count = (s, re) => (s.match(re) || []).length;
const PHONE = { width: 390, height: 844 };

// ---- 1: not paid shows once, counts once
{
  console.log("\n== 1 buyer: bank marked an EUR 8,000 invoice not paid");
  await scenario("funded"); await scenario("late");
  const inv = await myInvoice(BUYER, "biz_bakery");
  await api(OP, "POST", `/bank/receivables/${inv.receivable_id}/not-paid`, {});
  await view(BUYER, PHONE, async (page) => {
    const t = await text(page);
    check("hero says YOU OWE EUR 8,000.00 (not 16,000)", /8,000\.00/.test(await heroOf(page)) && !/16,000/.test(t), await heroOf(page));
    check("the invoice amount appears on one card only", count(t, /Invoice [A-Z0-9-]+/g) === 1 && !/Overdue, waiting for the bank/.test(t), `8,000 x${count(t, /€8,000\.00/g)}`);
    check('no "Need more time to pay?" on it', !/Need more time to pay\?/.test(t));
  });
}

// ---- 2: approved loan counts
{
  console.log("\n== 2 buyer: bank approved a 6 month loan");
  await scenario("due");
  const inv = await myInvoice(BUYER, "biz_bakery");
  const req = await api(BUYER, "POST", `/receivables/${inv.receivable_id}/buyer-credit`, { kind: "loan", months: 6 });
  await api(OP, "POST", `/bank/credit-requests/${req.id}/approve`, {});
  const total = req.monthly_cents * req.months;
  const fmt = (c) => (c / 100).toLocaleString("en-US", { minimumFractionDigits: 2 });
  await view(BUYER, PHONE, async (page) => {
    const t = await text(page);
    check(`hero says YOU OWE EUR ${fmt(total)}, not 0`, (await heroOf(page)).includes(fmt(total)), await heroOf(page));
    check("not 'All paid up'", !/All paid up/.test(t));
    check(`loan card: ${fmt(req.monthly_cents)} a month for ${req.months} months`, t.includes(`€${fmt(req.monthly_cents)} a month for ${req.months} months`), t.slice(0, 300));
    check("loan card shows the bank reference", /reference PAYOTO-LOAN-/.test(t));
  });
}

// ---- 4: the mill's bill is not an e-cheque
{
  console.log("\n== 4 mill: Eleni offers a piece to pay her bill");
  await scenario("approved");
  const bill = await myInvoice(ELENI, "biz_mill");
  const mine = await myInvoice(ELENI, "biz_bakery");
  await api(ELENI, "POST", `/receivables/${mine.receivable_id}/assignments`, { to_id: "biz_mill", amount_cents: 300000, pays_invoice_id: bill.id, payable_ref: `invoice ${bill.number}` });
  await view(MILL, PHONE, async (page) => {
    const t = await text(page);
    check('no "E-cheque from Eleni\'s Bakery"', !/E-cheque from Eleni/.test(t));
    check("the card says it is a bill Eleni owes and she offered a piece", /Bill Eleni's Bakery owes you/.test(t) && /offered to pay it with a piece/.test(t));
    check("no conflicting due date on the bill card", !/They pay you in 30 days/.test(t) && !/Due 29 DEC/i.test(t));
  });
}

// ---- 5: Eleni's hero follows what is still coming
{
  console.log("\n== 5 Eleni: money coming to you");
  await scenario("approved");
  const mine = await myInvoice(ELENI, "biz_bakery");
  const bill = await myInvoice(ELENI, "biz_mill");
  const q = await api(ELENI, "POST", `/receivables/${mine.receivable_id}/quote`, { amount_cents: 500000 });
  await api(ELENI, "POST", `/quotes/${q.id}/confirm`);
  await view(ELENI, PHONE, async (page) => check("5,000 asked from the bank: hero is EUR 3,000.00 (the rest is on its way from the bank)", /3,000\.00/.test(await heroOf(page)) && /on its way from the bank/.test(await text(page)), await heroOf(page)));
  await api(OP, "POST", `/funding/${q.id}/approve`);
  await api(ELENI, "POST", `/receivables/${mine.receivable_id}/assignments`, { to_id: "biz_mill", amount_cents: 300000, pays_invoice_id: bill.id, payable_ref: `invoice ${bill.number}` });
  await view(ELENI, PHONE, async (page) => {
    const t = await text(page);
    check("3,000 offered to the mill: hero is EUR 0.00", /€0\.00/.test(await heroOf(page)), await heroOf(page));
    check('chip says part was passed on, not "Not passed on yet"', !/Not passed on yet/.test(t) && /Part passed on/.test(t));
  });
  const offer = (await api(MILL, "GET", "/events?after=0")).filter((e) => e.type === "assignment.proposed").pop();
  await api(MILL, "POST", `/assignments/${offer.payload.assignment_id}/accept`);
  await view(ELENI, PHONE, async (page) => check("3,000 accepted by the mill: still EUR 0.00", /€0\.00/.test(await heroOf(page)), await heroOf(page)));
  // defaulted
  await scenario("funded"); await scenario("late");
  const inv = await myInvoice(ELENI, "biz_bakery");
  await api(OP, "POST", `/bank/receivables/${inv.receivable_id}/not-paid`, {});
  await view(ELENI, PHONE, async (page) => {
    const pos = await api(ELENI, "GET", "/positions");
    const stillComing = pos.filter((p) => p.receivable_status !== "DEFAULTED").reduce((t, p) => t + p.amount_cents - p.reserved_cents, 0);
    check("buyer defaulted: hero counts only pieces that are not defaulted", (await heroOf(page)).includes((stillComing / 100).toLocaleString("en-US", { minimumFractionDigits: 2 })), `${await heroOf(page)} vs ${stillComing}`);
  });
}

// ---- 6: the late quote adds up
{
  console.log("\n== 6 quote: the breakdown adds up to the rate (the late scenario leaves nothing free to quote, so the on-time quote is read)");
  await scenario("approved");
  const m = /([\d.]+)% a year = (.+)/;
  await view(ELENI, PHONE, async (page) => {
    await page.getByRole("button", { name: /get it today/i }).first().dispatchEvent("click");
    await page.waitForTimeout(500);
    await page.getByRole("button", { name: /See my offer/ }).dispatchEvent("click");
    await page.waitForTimeout(1500);
    const line = (await page.locator(".gb-story").first().innerText()).split("\n")[0];
    const hit = line.match(m);
    const sum = hit ? [...hit[2].matchAll(/([\d.]+)%/g)].reduce((t, x) => t + Number(x[1]), 0) : null;
    check(`"${line}" sums to the rate (or shows the rate alone)`, !hit ? /^[\d.]+% a year$/.test(line) : Math.abs(sum - Number(hit[1])) < 0.001, `sum ${sum}`);
  });
}

// ---- 9: the floating button never covers a card button
{
  console.log("\n== 9 phone: + New invoice never overlaps a card button");
  const states = {
    "after a bank decline": async () => {
      await scenario("approved");
      const mine = await myInvoice(ELENI, "biz_bakery");
      const q = await api(ELENI, "POST", `/receivables/${mine.receivable_id}/quote`, { amount_cents: 300000 });
      await api(ELENI, "POST", `/quotes/${q.id}/confirm`);
      await api(OP, "POST", `/bank/funding/${q.id}/decline`, { reason: "test" });
    },
    "late": async () => { await scenario("late"); },
    "not paid": async () => {
      await scenario("funded"); await scenario("late");
      const inv = await myInvoice(ELENI, "biz_bakery");
      await api(OP, "POST", `/bank/receivables/${inv.receivable_id}/not-paid`, {});
    },
  };
  for (const [state, setup] of Object.entries(states)) {
    await setup();
    for (const vp of [PHONE, { width: 360, height: 640 }]) {
      await view(ELENI, vp, async (page) => {
        await page.waitForTimeout(600);
        const hits = await page.evaluate(() => {
          const f = [...document.querySelectorAll(".fab")].find((e) => getComputedStyle(e).visibility !== "hidden")?.getBoundingClientRect();
          if (!f) return { floating: false, hits: [] };
          const bad = [...document.querySelectorAll(".home-scene button:not(.fab):not(.fab-dock)")].filter((b) => {
            const r = b.getBoundingClientRect();
            return r.width > 0 && r.bottom > f.top && r.top < f.bottom && r.right > f.left && r.left < f.right;
          }).map((b) => b.innerText.trim());
          return { floating: true, hits: bad };
        });
        const reachable = (await page.locator(".fab:visible, .fab-dock").count()) + (await page.locator(".fab").count() === 0 ? 1 : 0); // no pieces left: the page has no button at all
        check(`${state}, ${vp.width}x${vp.height}: button ${hits.floating ? "floats clear of card buttons" : "docked into the page"}, still reachable`, hits.hits.length === 0 && reachable > 0, JSON.stringify(hits));
      });
    }
  }
}

await browser.close();
console.log(failures ? `\n${failures} check(s) failed` : "\nall checks passed");
process.exit(failures ? 1 : 0);
