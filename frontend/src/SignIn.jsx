import React, { useEffect, useState } from "react";
import { setSession, signIn } from "./api.js";
import { href, switchMode } from "./mode.js";
import logo from "./assets/logo-dark.png";

// The real app's sign-in. Businesses sign in with their Jinius account: PAYOTO checks the password
// with Jinius (and keeps neither), Jinius says which companies this person can act for, and they pick
// one. Bank staff have their own accounts. The session lasts this browser tab.

const ROLE = {
  u_bakery_owner: "Supplier", u_mill_owner: "Supplier", u_farmer: "Supplier",
  u_market_approver: "Invoice approver", u_city_approver: "Invoice approver", u_hotel_approver: "Invoice approver",
  u_bank_operator: "Bank operator", u_bank_analyst: "Bank analyst, read-only",
};
const KEY = "payoto.realSession";

// The signed-in account for this tab: { user, name, role, login, via }, or null.
export function signedIn() {
  try {
    const s = JSON.parse(sessionStorage.getItem(KEY) || "null");
    if (!s?.user || !s?.token) return null;
    setSession(s.user, s.token);
    return s;
  } catch {
    return null;
  }
}

export function signOut() {
  const s = signedIn();
  if (s) setSession(s.user, null);
  try { sessionStorage.removeItem(KEY); } catch { /* fine */ }
}

function keep(d) {
  const s = { user: d.user.user_id, token: d.token, name: d.org_name, role: ROLE[d.user.user_id] || "", login: d.login, via: d.via };
  try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch { /* private mode: lasts this page */ }
  setSession(s.user, s.token);
  return s;
}

export default function SignIn({ onSignIn, demoOff = false }) {
  const [who, setWho] = useState("jinius"); // jinius | staff
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [picking, setPicking] = useState(null); // { ticket, email, companies }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [staffOn, setStaffOn] = useState(false);

  useEffect(() => {
    fetch("/api/v1/auth/staff/enabled").then((r) => r.json()).then((d) => setStaffOn(!!d.enabled)).catch(() => {});
  }, []);

  const go = async (fn) => {
    setBusy(true);
    setError(null);
    try { await fn(); } catch (e) { setError(e?.message || "Could not sign in. Try again."); }
    setBusy(false);
  };

  const submit = (e) => {
    e.preventDefault();
    if (who === "staff") {
      go(async () => {
        const d = await signIn("/staff", { username: email, password });
        setPassword("");
        onSignIn(keep(d));
      });
    } else {
      go(async () => {
        const d = await signIn("/jinius", { email, password });
        setPassword("");
        const usable = d.companies.filter((c) => c.org_id);
        if (usable.length === 1) {
          onSignIn(keep(await signIn("/jinius/select", { ticket: d.ticket, org_id: usable[0].org_id })));
        } else {
          setPicking(d);
        }
      });
    }
  };

  const pick = (c) => go(async () => onSignIn(keep(await signIn("/jinius/select", { ticket: picking.ticket, org_id: c.org_id }))));

  return (
    <div className="signin">
      <div className="signin-head">
        <img className="signin-logo" src={logo} alt="payoto" />
        <p>Get paid early on invoices your customers approved in Jinius.</p>
      </div>

      {picking ? (
        <section className="signin-box" aria-label="Choose a company">
          <h1 className="signin-title">Choose a company</h1>
          <p className="signin-help">Jinius lists these companies for <b>{picking.email}</b>.</p>
          <div className="signin-cards">
            {picking.companies.map((c) => (
              <button key={c.name} className="signin-card" disabled={busy || !c.org_id} onClick={() => pick(c)}>
                <span className="signin-name">{c.name}</span>
                <span className="signin-role">{c.org_id ? ROLE[c.user_id] : "Not on PAYOTO yet"}</span>
              </button>
            ))}
          </div>
          {!picking.companies.some((c) => c.org_id) && (
            <p className="signin-help">None of your Jinius companies uses PAYOTO yet.</p>
          )}
          <button className="link" onClick={() => { setPicking(null); setError(null); }}>Use another account</button>
        </section>
      ) : (
        <form className="signin-box" onSubmit={submit} aria-label={who === "staff" ? "Bank staff sign-in" : "Sign in with Jinius"}>
          <h1 className="signin-title">{who === "staff" ? "Bank of Cyprus staff" : "Sign in with your Jinius account"}</h1>
          <label>
            {who === "staff" ? "Username" : "Jinius email"}
            <input type={who === "staff" ? "text" : "email"} autoComplete="username" required value={email}
              onChange={(e) => setEmail(e.target.value)} disabled={busy} />
          </label>
          <label>
            Password
            <input type="password" autoComplete="current-password" required value={password}
              onChange={(e) => setPassword(e.target.value)} disabled={busy} />
          </label>
          <button className="primary" type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
          {who === "jinius" && (
            <p className="signin-help">PAYOTO checks your password with Jinius and never stores it.</p>
          )}
        </form>
      )}

      {error && <div className="signin-error" role="alert">{error}</div>}

      {!picking && (
        <p className="signin-note">
          {who === "jinius"
            ? staffOn && <a href="#staff" onClick={(e) => { e.preventDefault(); setWho("staff"); setError(null); }}>Bank of Cyprus staff sign-in</a>
            : <a href="#jinius" onClick={(e) => { e.preventDefault(); setWho("jinius"); setError(null); }}>Sign in with Jinius instead</a>}
        </p>
      )}
      {demoOff
        ? <p className="signin-note muted">The practice accounts are turned off on this server. Sign in with a real account.</p>
        : <p className="signin-note"><a href={href("demo")} onClick={(e) => { e.preventDefault(); switchMode("demo"); }}>Open the demo</a></p>}
    </div>
  );
}
