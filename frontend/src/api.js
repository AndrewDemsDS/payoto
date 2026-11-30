// Thin client for the PAYOTO API. Demo login per user; tokens kept in memory only.
import { isReal } from "./mode.js";

const tokens = {};
// Users signed in for real (Jinius or bank staff). Their token came from that sign-in, so an expired
// token means "sign in again", never a silent demo login.
const sessions = new Set();
export function setSession(userId, token) {
  if (token) { tokens[userId] = token; sessions.add(userId); } else { delete tokens[userId]; sessions.delete(userId); }
}

// A phone logs in with the demo access key it got from the laptop's "Connect a phone" QR.
// The laptop itself needs no key. Kept on this device only.
const KEY = "payoto.accessKey";
export function saveAccessKey(key) {
  try { key ? localStorage.setItem(KEY, key) : localStorage.removeItem(KEY); } catch { /* private mode: key lasts this page only */ }
  memoryKey = key || "";
}
let memoryKey = "";
function accessKey() {
  try { return localStorage.getItem(KEY) || memoryKey; } catch { return memoryKey; }
}

async function login(userId) {
  if (sessions.has(userId)) {
    const e = new Error("Your session has ended. Sign in again.");
    e.code = "SESSION_ENDED";
    window.dispatchEvent(new Event("payoto:session-ended"));
    throw e;
  }
  const key = accessKey();
  const r = await fetch("/api/v1/auth/demo-login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(key ? { user_id: userId, access_key: key } : { user_id: userId }),
  });
  if (r.status === 401) {
    const e = new Error(isReal
      ? "This phone is not connected. On the computer open Connect a phone and scan the QR code."
      : "This phone is not connected. On the demo laptop open Demo, Connect a phone, and scan the QR code.");
    e.code = "ACCESS_KEY";
    throw e;
  }
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw new Error(`Demo login failed: ${errorText(r.status, d)}`);
  }
  const d = await r.json();
  tokens[userId] = d.token || d.access_token;
  return d;
}

// crypto.randomUUID exists only on HTTPS or localhost. A phone opening the laptop over plain http
// (the NFC tap) lacks it, so fall back to getRandomValues, which works everywhere.
export function newKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

// key: an Idempotency-Key to reuse, so a retried or double-tapped action is done once.
export async function api(userId, method, path, body, key) {
  if (userId && !tokens[userId]) await login(userId);
  const send = () =>
    fetch("/api/v1" + path, {
      method,
      headers: {
        "Content-Type": "application/json",
        ...(userId ? { Authorization: "Bearer " + tokens[userId] } : {}),
        ...(method !== "GET" ? { "Idempotency-Key": key || newKey() } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
  let r = await send();
  if (r.status === 401 && userId) {
    await login(userId);
    r = await send();
  }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    // The server's own message (for example "Jinius is not set up for Stonegrind Flour: ...")
    // is what the toast shows. status and code let a screen react to a specific answer.
    const e = new Error(errorText(r.status, d));
    e.status = r.status;
    e.code = d?.error?.code;
    e.detail = d?.detail; // FastAPI's own validation errors (no error.code)
    const x = d?.error || {};
    e.info = x; // the rest of the server's answer (extra fields a screen may use)
    e.suggested = x.suggested_number || x.suggestion || x.details?.suggested_number || null;
    throw e;
  }
  return d;
}

// Field names in FastAPI's validation errors, in plain words.
const FIELDS = {
  quantity: "Quantity", unit_price_cents: "Unit price", amount_cents: "Amount", due_date: "Due date", number: "Invoice number",
  buyer_id: "Customer", description: "Description", lines: "Invoice lines", vat: "VAT", unit: "Unit", limit_cents: "Limit",
  rate_bps: "Rate", reason: "Reason", to_id: "Supplier", accepted: "Accepted quantities",
};
const fieldName = (loc = []) => {
  const parts = loc.filter((p) => p !== "body" && p !== "query" && p !== "path");
  const line = parts.find((p) => typeof p === "number");
  const key = [...parts].reverse().find((p) => typeof p === "string");
  const label = FIELDS[key] || (key ? key.replace(/_cents$/, "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()) : "A value");
  return parts.includes("lines") && line !== undefined && key !== "lines" ? `Line ${line + 1}, ${label.toLowerCase()}` : label;
};
const plainMsg = (m = "") => String(m)
  .replace(/^Value error, /, "")
  .replace(/^Input should be /, "must be ")
  .replace(/^String should have /, "must have ")
  .replace(/^Field required$/, "is missing")
  .replace(/greater than or equal to/, "at least").replace(/less than or equal to/, "at most")
  .replace(/greater than/, "above").replace(/less than/, "below")
  .replace(/\b\d{4,}\b/g, (n) => Number(n).toLocaleString("en-IE"));

// One readable sentence for a failed call. Never a bare "422 Unprocessable Content".
export function errorText(status, d) {
  if (d?.error?.message) return d.error.message;
  if (Array.isArray(d?.detail) && d.detail.length) {
    const parts = [...new Set(d.detail.slice(0, 3).map((x) => `${fieldName(x.loc)} ${plainMsg(x.msg)}`.trim()))];
    return parts.map((t) => t.replace(/\.$/, "") + ".").join(" ");
  }
  if (typeof d?.detail === "string" && d.detail) return d.detail;
  if (status === 400 || status === 422) return "Some of the details are not right. Check them and try again.";
  if (status === 403) return "Your company cannot do this.";
  if (status === 404) return "That was not found. It may have been removed.";
  if (status === 409) return "This was already done, or something changed. Refresh and try again.";
  if (status === 429) return "Too many tries. Wait a moment and try again.";
  if (status >= 500) return "The server had a problem. Try again in a moment.";
  return "Something went wrong. Try again.";
}

// A file behind the Bearer token (an invoice PDF). path is either "/api/v1/..." or relative to it.
export async function apiBlob(userId, path) {
  if (userId && !tokens[userId]) await login(userId);
  const url = path.startsWith("/api/") ? path : "/api/v1" + path;
  const send = () => fetch(url, { headers: userId ? { Authorization: "Bearer " + tokens[userId] } : {} });
  let r = await send();
  if (r.status === 401 && userId) {
    await login(userId);
    r = await send();
  }
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw new Error(errorText(r.status, d));
  }
  return r.blob();
}

// Sign-in calls for the real app (no token yet). Returns the JSON or throws with the server's message.
export async function signIn(path, body) {
  const r = await fetch("/api/v1/auth" + path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = new Error(errorText(r.status, d));
    e.status = r.status;
    throw e;
  }
  return d;
}

// Is demo login on? A newer server says so in /health (demo_login). Otherwise log in as the account
// this device would open anyway: that answers 200 when on (and the token is kept), "Demo login is off"
// when off. No made-up user, so no 404 in the console on every load.
export async function demoLoginOn(userId) {
  try {
    const h = await health();
    const flag = h?.demo_login ?? h?.demo_login_on ?? h?.demo?.login;
    if (typeof flag === "boolean") return flag;
  } catch { /* no health answer: ask by logging in */ }
  try {
    await login(userId);
    return true;
  } catch (e) {
    return !/demo login is off/i.test(e?.message || "");
  }
}

export async function health() {
  const r = await fetch("/health");
  return r.json();
}

export const eur = (cents) =>
  "€" + (Number(cents || 0) / 100).toLocaleString("en-IE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// Read a decimal input as an integer in the units the API expects.
export function scaledDecimal(text, places) {
  const match = String(text).trim().match(/^(-?)(\d*)(?:[.,](\d*))?$/);
  if (!match) return NaN;
  const [, sign, whole, fraction = ""] = match;
  if ((!whole && !fraction) || fraction.length > places) return NaN;
  return Number(`${sign}${whole}${fraction.padEnd(places, "0")}`);
}

export const short = (ref) => (!ref ? "—" : String(ref).length > 14 ? String(ref).slice(0, 8) + "…" : String(ref));

// "2027-01-27" -> "27 Jan 2027" (read as a calendar date, so no time-zone shift).
export const day = (iso) => {
  if (!iso) return "";
  const [y, m, d] = String(iso).slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
};
export const pct = (bps) => (Number(bps || 0) / 100).toFixed(2) + "%";
