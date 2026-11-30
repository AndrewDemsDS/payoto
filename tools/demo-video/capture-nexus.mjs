// Captures only the two Nexus shots (Atlas, then Names) and adds or replaces them in public/shots.json
// and public/shots/. The other shots stay as they are.
//
//   BASE=http://localhost:8099 node capture-nexus.mjs     (a server in mock mode is enough, see README)
import { chromium } from "playwright-core";
import fs from "fs";
import path from "path";

const BASE = process.env.BASE || "http://localhost:8099";
const OUT = path.resolve("public/shots");
const exe = process.env.CHROME; // optional: path to Chrome/Chromium (default: Playwright's own browser)
const SCALE = 1920 / 1440;                                    // 1440x912 viewport -> 1920x1216 like the other desktop shots
const view = { width: 1440, height: 912 };

const browser = await chromium.launch(exe ? { executablePath: exe } : {});
const ctx = await browser.newContext({ viewport: view, deviceScaleFactor: SCALE });
const page = await ctx.newPage();
page.on("pageerror", (e) => console.log("PAGE ERROR", e.message));
await page.goto(`${BASE}/nexus`);
await page.waitForTimeout(5000);

const found = [];
async function shot(id, file, target) {
  let box = null;
  if (target) {
    const b = await target.boundingBox();
    box = { x: b.x * SCALE, y: b.y * SCALE, w: b.width * SCALE, h: b.height * SCALE };
  }
  await page.screenshot({ path: path.join(OUT, file) });
  found.push({ id, kind: "desktop", file, w: 1920, h: 1216, target: box, url: "https://payoto.example/nexus" });
  console.log("shot", file, box ? "tap" : "");
}

// Atlas: pick a company so its links and card show
const fb = page.getByRole("button", { name: "Find a company by name" }); if (await fb.isVisible()) await fb.click();
await page.getByRole("combobox").fill(process.env.COMPANY || "bak");
await page.waitForTimeout(500);
await page.getByRole("option").first().click();
await page.waitForTimeout(1500);
await page.getByRole("button", { name: "Show the whole map" }).click();
await page.waitForTimeout(2500);
await page.mouse.move(1, 1);
await shot("nexusAtlas", "35-nexusAtlas.png", page.getByRole("button", { name: /^Names/ }).first());

// Names: colour by how each company pays
await page.getByRole("button", { name: /^Names/ }).first().click();
await page.waitForTimeout(1500);
await page.getByRole("button", { name: "How it pays" }).click();
await page.getByRole("button", { name: "Close" }).first().click().catch(() => {});
await page.getByRole("button", { name: "Show the whole map" }).click();
await page.waitForTimeout(2500);
await page.mouse.move(1, 1);
await shot("nexusNames", "36-nexusNames.png", null);
await browser.close();

const jf = path.resolve("public/shots.json");
const j = JSON.parse(fs.readFileSync(jf, "utf8"));
for (const s of found) { const i = j.shots.findIndex((x) => x.id === s.id); if (i >= 0) j.shots[i] = s; else j.shots.push(s); }
fs.writeFileSync(jf, JSON.stringify(j, null, 2));
