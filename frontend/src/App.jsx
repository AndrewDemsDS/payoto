import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, demoLoginOn, health, saveAccessKey } from "./api.js";
import Home from "./Home.jsx";
import Bank from "./Bank.jsx";
import Network from "./Network.jsx";
import Tap from "./Tap.jsx";
import Advisor from "./Advisor.jsx";
import Scan from "./Scan.jsx";
import Bell from "./Bell.jsx";
import SignIn, { signOut, signedIn } from "./SignIn.jsx";
import { ConnectPhone, Connected, QR } from "./Phone.jsx";
import { ACCOUNTS, Avatar, Lockup, Sheet } from "./ui.jsx";
import { MODE, isReal } from "./mode.js";
import { Building2, History, Home as HomeIcon, Landmark, Layers, Network as NetworkIcon, ReceiptText, RefreshCcw, ScanLine, SlidersHorizontal, Sparkles } from "lucide-react";
import Activity, { Viewer } from "./Activity.jsx";
import logo from "./assets/logo-dark.png";

const OPERATOR = "u_bank_operator";

export default function App() {
  const params = new URLSearchParams(window.location.search);
  // Scanned the laptop's "Connect a phone" QR: /ui/#unlock=<key>&as=<user>. A fragment never reaches
  // the server. "as" is the account open on the laptop, so the phone opens that same account.
  const hashParams = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const unlock = hashParams.get("unlock") || params.get("unlock");
  const as = hashParams.get("as");
  if (unlock || as) {
    if (unlock) saveAccessKey(unlock);
    if (as && ACCOUNTS.some((a) => a.user === as)) write("payoto.user", as);
    for (const k of ["unlock", "as"]) { params.delete(k); hashParams.delete(k); }
    const query = params.toString() ? `?${params}` : "";
    const frag = hashParams.toString() ? `#${hashParams}` : "";
    window.history.replaceState(null, "", window.location.pathname + query + frag);
    if (!as && !params.get("tap")) return <Connected />;
  }
  const tagRef = params.get("tap");
  if (tagRef) return <Tap tagRef={tagRef} />;
  return <Router framed={params.get("frame") === "1"} web={params.get("view") === "web"} />;
}

// A computer gets the web app; a phone gets the phone app.

function Router({ framed, web }) {
  const [hash, setHash] = useState(window.location.hash);
  const [narrow, setNarrow] = useState(() => window.matchMedia("(max-width: 720px)").matches);
  useEffect(() => {
    const h = () => setHash(window.location.hash);
    const mq = window.matchMedia("(max-width: 720px)");
    const m = () => setNarrow(mq.matches);
    window.addEventListener("hashchange", h);
    mq.addEventListener("change", m);
    return () => { window.removeEventListener("hashchange", h); mq.removeEventListener("change", m); };
  }, []);
  // Inside the desktop phone frame there is a drawn notch but no real safe area: pad for it.
  document.body.classList.toggle("framed", framed);
  const asWeb = !framed && !narrow; // a computer gets the web app straight away
  document.body.classList.toggle("web", asWeb);
  const demoOn = useDemoLogin();
  if (!isReal && demoOn === null) return <div className="splash"><img className="splash-logo" src={logo} alt="payoto" /><div className="splash-body"><div className="loader" aria-label="Loading"><i /></div></div></div>;
  return isReal || !demoOn ? <RealPhoneApp demoOff={!isReal} /> : <PhoneApp />;
}

// Is demo login on for this server? A host can turn it off (PAYOTO_DEMO_LOGIN=off, or ENV=prod):
// then the demo accounts cannot open, so the app shows the real sign-in instead.
const DEMO_OFF = /demo login is off/i;
function useDemoLogin() {
  const [on, setOn] = useState(isReal ? false : null);
  useEffect(() => {
    if (isReal) return undefined;
    let alive = true;
    // The server's own flag when it has one, else a login as the account this device opens anyway.
    demoLoginOn(lastUser() || "u_bakery_owner").then((v) => alive && setOn(v)).catch(() => alive && setOn(true));
    const off = () => alive && setOn(false);
    window.addEventListener("payoto:demo-off", off);
    return () => { alive = false; window.removeEventListener("payoto:demo-off", off); };
  }, []);
  return on;
}

/* ------------------------------------------------------------------ the app on a phone */

// The company last used on this device: a reload (or "Open my dashboard" after a tap) goes back to it.
function lastUser() { try { const u = localStorage.getItem("payoto.user"); return ACCOUNTS.some((a) => a.user === u) ? u : null; } catch { return null; } }

// Presenter controls: each sets the demo up on the server, then opens the account that acts next.
// The due date of the open, bank-backed invoice the story is about. After a scenario without one
// (for example "Debt circles") play "Jump ahead" first, so there is an invoice to be late on.
const DUE = async () => {
  const open = async () => (await api(OPERATOR, "GET", "/invoices"))
    .filter((i) => i.bank_backed && i.receivable_id && i.due_date && !["PAID", "DEFAULTED"].includes(i.status) && i.receivable_status !== "DEFAULTED")
    .map((i) => i.due_date).sort().pop();
  let d = await open();
  if (!d) { await api(OPERATOR, "POST", "/demo/scenario/funded"); d = await open(); }
  if (!d) throw new Error("No approved invoice yet");
  return d;
};
const scenario = (name) => () => api(OPERATOR, "POST", `/demo/scenario/${name}`);
// Use the server's own scenario when it has one (a newer backend), else set the clock here.
const serverOr = (name, fallback) => async () => {
  try { return await api(OPERATOR, "POST", `/demo/scenario/${name}`); }
  catch (e) { if (e.status === 404 && /Unknown scenario/i.test(e.message)) return fallback(); throw e; }
};
const DEMO = {
  start: { label: "Start from the delivery", hint: "Eleni owes her flour mill €3,000. Next she ships the bread", user: "u_bakery_owner",
    run: scenario("start") },
  approved: { label: "Skip to the approved invoice", hint: "The supermarket has approved Eleni's €8,000 invoice", user: "u_bakery_owner",
    run: scenario("approved") },
  held: { label: "Suspicious delivery", hint: "A sticker tapped too soon is held. The bank releases or rejects it", user: "u_bank_operator",
    run: scenario("held") },
  funded: { label: "Jump ahead", hint: "Eleni and Stonegrind are both paid early", user: "u_market_approver",
    run: scenario("funded") },
  circle: { label: "Debt circles", hint: "Four bills owed in a circle clear by themselves, no cash moved", user: "u_bank_operator",
    run: scenario("circle") },
  circleAuto: { label: "Debt circles, live", hint: "One approval closes the loop and the circles clear by themselves", user: "u_farmer",
    run: async () => { await api(OPERATOR, "POST", "/bank/clearing/auto", { enabled: true }); return api(OPERATOR, "POST", "/demo/scenario/circle-auto"); } },
  due: { label: "Go to the due date", hint: "60 days later: the supermarket can pay", user: "u_market_approver",
    run: serverOr("due", async () => api(OPERATOR, "POST", "/demo/clock", { today: await DUE() })) },
  credit: { label: "Buyer needs more time", hint: "2 days before the due date, the supermarket asks the bank for time or a loan", user: "u_market_approver",
    run: async () => { await api(OPERATOR, "POST", "/demo/scenario/approved"); const d = await DUE(); const t = new Date(d); t.setDate(t.getDate() - 2);
      return api(OPERATOR, "POST", "/demo/clock", { today: t.toISOString().slice(0, 10) }); } },
  late: { label: "Buyer does not pay", hint: "5 days after the due date, still unpaid", user: "u_bank_operator",
    run: serverOr("late", async () => { const [y, m, d] = (await DUE()).split("-").map(Number); const t = new Date(Date.UTC(y, m - 1, d + 5));
      return api(OPERATOR, "POST", "/demo/clock", { today: t.toISOString().slice(0, 10) }); }) },
};

function PhoneApp() {
  const remembered = lastUser();
  const [stage, setStage] = useState(remembered ? "app" : "splash"); // splash -> pick -> app
  const [user, setUser] = useState(remembered);
  const [busy, setBusy] = useState(null);
  const [note, setNote] = useState(null);
  const pick = (u) => { setUser(u); write("payoto.user", u); setStage("app"); };
  const onDemo = async (key) => {
    setBusy(key); setNote(null);
    try {
      const out = await DEMO[key].run();
      // A scenario may name who acts next (the live circle: the farm, or City Services on the sandbox).
      const next = { biz_farmer: "u_farmer", biz_city: "u_city_approver" }[out?.approver] || DEMO[key].user;
      setNote({ text: out?.next && out?.approver ? out.next : DEMO[key].hint, info: true }); pick(next);
      window.dispatchEvent(new Event("payoto:refresh")); // the clock or the data just changed: read it now
      return true;
    }
    catch (e) { setNote({ text: e.message, bad: true }); return false; }
    finally { setBusy(null); }
  };

  if (stage === "splash") return <Splash onStart={() => setStage("pick")} />;
  if (stage === "pick" || !user) return <Picker current={user} busy={busy} note={note} onPick={pick} onDemo={onDemo} />;
  return <Shell user={user} onSwitch={() => setStage("pick")} note={note} clearNote={() => setNote(null)}
    demo={{ busy, onDemo, pick }} />;
}

// The real app: sign in as one company (Jinius or bank staff), then the same screens. No switching.
function RealPhoneApp({ demoOff = false }) {
  const [acct, setAcct] = useState(signedIn);
  useEffect(() => {
    const ended = () => { signOut(); setAcct(null); };
    window.addEventListener("payoto:session-ended", ended);
    return () => window.removeEventListener("payoto:session-ended", ended);
  }, []);
  if (!acct) return <SignIn onSignIn={setAcct} demoOff={demoOff} />;
  return <Shell key={acct.user} user={acct.user} account={acct} onSwitch={() => { signOut(); setAcct(null); }} />;
}

function Splash({ onStart }) {
  const [ready, setReady] = useState(false);
  useEffect(() => { const t = setTimeout(() => setReady(true), 1400); return () => clearTimeout(t); }, []);
  return (
    <div className="splash">
      <img className="splash-logo" src={logo} alt="payoto" />
      <div className="splash-body">
        {!ready ? (
          <div className="loader" aria-label="Loading"><i /></div>
        ) : (
          <>
            <span className="demo-pill dark">Demo version</span>
            <h1>This is a demo</h1>
            <p>Practice data only. No real money moves.</p>
            <button className="lg block" onClick={onStart}>Start the demo</button>
          </>
        )}
      </div>
      <div className="splash-foot">Supplier finance on Jinius · Bank of Cyprus sandbox</div>
      <div className="splash-disc">Student hackathon prototype. Not affiliated with or endorsed by Bank of Cyprus or Jinius. Sandbox and synthetic data only.</div>
    </div>
  );
}

const MAIN = [
  { user: "u_bakery_owner", what: "I sell to big shops and want my money sooner" },
  { user: "u_mill_owner", what: "Eleni's flour mill, gets paid with her e-cheque" },
  { user: "u_market_approver", what: "I approve invoices and pay on the due date" },
  { user: "u_bank_operator", what: "I pay small businesses early" },
];

function Picker({ current, onPick, onDemo, busy, note }) {
  const [phone, setPhone] = useState(false);
  const acct = (u) => ACCOUNTS.find((a) => a.user === u);
  const others = ACCOUNTS.filter((a) => !MAIN.some((m) => m.user === a.user));
  return (
    <div className="picker">
      <div className="picker-head">
        <Lockup />
        <h1>Who are you?</h1>
        <p>Pick an account. You can switch any time.</p>
      </div>
      <div className="picker-main">
        {MAIN.map((m) => {
          const a = acct(m.user);
          return (
            <button key={m.user} className={`pick ${current === m.user ? "on" : ""}`} onClick={() => onPick(m.user)}>
              <Avatar org={a.org} name={a.label} lg />
              <span className="pick-text"><b>{a.label}</b><small>{m.what}</small></span>
              <span className="pick-go">›</span>
            </button>
          );
        })}
      </div>
      <div className="picker-more">
        <div className="picker-more-title">More accounts</div>
        {others.map((a) => (
          <button key={a.user} className="pick-sm" onClick={() => onPick(a.user)}>
            <Avatar org={a.org} name={a.label} /><span>{a.label}</span><small>{a.role}</small>
          </button>
        ))}
      </div>
      <div className="picker-more presenter">
        <div className="picker-more-title">Demo controls</div>
        <DemoGrid busy={busy} onDemo={onDemo} onPhone={() => setPhone(true)} />
        {note && <div className={`demo-note ${note.bad ? "bad" : ""}`} role="status">{note.text}</div>}
      </div>
      {phone && <ConnectPhone user={current} onClose={() => setPhone(false)} />}
    </div>
  );
}

function DemoGrid({ busy, onDemo, onPhone }) {
  return (
    <div className="demo-grid">
      {Object.entries(DEMO).map(([key, d]) => (
        <button key={key} className="demo-btn" disabled={!!busy} onClick={() => onDemo(key)} title={d.hint}>
          <b>{busy === key ? "Working…" : d.label}</b><small>{d.hint}</small>
        </button>
      ))}
      <button className="demo-btn" onClick={onPhone}><b>Connect a phone</b><small>QR code for a phone to open sticker links</small></button>
    </div>
  );
}

// The demo controls inside the app, so the presenter never leaves it.
function Presenter({ demo, user, onClose }) {
  const [phone, setPhone] = useState(false);
  if (phone) return <ConnectPhone user={user} onClose={() => { setPhone(false); onClose(); }} />;
  return (
    <Sheet title="Presenter" onClose={onClose}>
      <DemoGrid busy={demo.busy} onDemo={async (k) => { if (await demo.onDemo(k)) onClose(); }} onPhone={() => setPhone(true)} />
    </Sheet>
  );
}

// The account name on a phone's top bar: "Eleni's Bakery" -> "Eleni's", "Magics Fresh Market" -> "Fresh Market".
function shortName(n = "") {
  const s = String(n).replace(/^Magics\s+/, "").replace(/\s+Ltd\.?$/, "");
  return s.length > 11 ? s.split(/\s+/)[0] : s;
}

function Shell({ user, onSwitch, account, note, clearNote, demo }) {
  const [page, setPage] = useState("home");
  const phone = usePhone();
  const [me, setMe] = useState(null);
  const [orgs, setOrgs] = useState({});
  const [today, setToday] = useState(null);
  const [data, setData] = useState({ invoices: [], positions: [], events: [], deliveries: [] });
  const [toast, setToast] = useState(null);
  const [busy, setBusy] = useState(false);
  const [needKey, setNeedKey] = useState(false);
  const [ask, setAsk] = useState(null);
  const [presenter, setPresenter] = useState(false);
  const current = useRef(user);
  const ready = me && me._user === user;
  const isBank = ready && me.kind === "bank";
  const acct = account ? { org: me?.org_id, label: account.name } : ACCOUNTS.find((a) => a.user === user);

  const refresh = useCallback(async () => {
    const asked = user;
    try {
      const [m, invoices, positions, events, deliveries] = await Promise.all([
        // Every list as the account itself: the server gives a company only its own part.
        api(user, "GET", "/me"), api(user, "GET", "/invoices"), api(user, "GET", "/positions"), api(user, "GET", "/events?after=0"),
        api(user, "GET", "/deliveries").catch(() => []),
      ]);
      if (current.current !== asked) return;
      setMe({ ...m, _user: asked });
      setData({ invoices, positions, events, deliveries });
    } catch (e) {
      // A hosted app on the live sandboxes needs the demo access key: ask once, stop polling.
      if (e.code === "ACCESS_KEY") { setNeedKey(true); return; }
      // Demo login turned off on the server, or a real session ended: stop asking, show the sign-in.
      if (DEMO_OFF.test(e.message || "")) { stopped.current = true; window.dispatchEvent(new Event("payoto:demo-off")); return; }
      if (e.code === "SESSION_ENDED") { stopped.current = true; return; }
      if (current.current === asked) setToast({ bad: true, text: e.message });
    }
  }, [user]);

  // As the account itself: the server says how a buyer stands with the bank only to those allowed to know
  // (the bank, the buyer, and a company about its own customers).
  const loadOrgs = useCallback(() => {
    const asked = user;
    api(user, "GET", "/orgs").then((l) => { if (current.current === asked) setOrgs(Object.fromEntries(l.map((o) => [o.org_id, o]))); }).catch(() => {});
    health().then((h) => { setToday(h.today); }).catch(() => {});
  }, [user]);

  useEffect(() => { loadOrgs(); const t = setInterval(loadOrgs, 10000); return () => clearInterval(t); }, [loadOrgs]);
  // A demo control ran (or the account changed): read the clock and the data straight away.
  useEffect(() => {
    const now = () => { loadOrgs(); refresh(); };
    window.addEventListener("payoto:refresh", now);
    return () => window.removeEventListener("payoto:refresh", now);
  }, [loadOrgs, refresh]);
  useEffect(() => { loadOrgs(); }, [user, loadOrgs]);
  useEffect(() => {
    current.current = user;
    setMe(null);
    refresh();
    const t = setInterval(() => { if (!needKeyRef.current && !stopped.current) refresh(); }, 2500);
    return () => clearInterval(t);
  }, [user, refresh]);
  const stopped = useRef(false);
  const needKeyRef = useRef(false);
  needKeyRef.current = needKey;
  // A demo control just ran: say what it set up.
  useEffect(() => { if (note) { setToast(note); clearNote?.(); } }, [note]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), toast.bad ? 9000 : 5000);
    return () => clearTimeout(t);
  }, [toast]);

  // "Ask OTO" from anywhere (the Get paid sheet fires it): open OTO and send the question once.
  useEffect(() => {
    const h = (e) => {
      const question = e.detail?.question;
      if (!question) return;
      setAsk({ id: Date.now(), question });
      setPage("advisor");
      window.scrollTo(0, 0);
    };
    window.addEventListener("payoto:ask-oto", h);
    return () => window.removeEventListener("payoto:ask-oto", h);
  }, []);

  const run = useCallback(async (fn, ok) => {
    setBusy(true);
    try {
      const out = await fn();
      if (ok) setToast({ text: typeof ok === "function" ? ok(out) : ok });
      await refresh();
      loadOrgs();
      return out;
    } catch (e) {
      setToast({ bad: true, text: e?.message || "Something went wrong. Try again." });
    } finally {
      setBusy(false);
    }
  }, [refresh, loadOrgs]);

  const name = (id) => orgs[id]?.name || id;
  const T = { size: 20, strokeWidth: 2, "aria-hidden": true };
  const pages = isBank
    ? [["home", <HomeIcon {...T} />, "Home"], ["buyers", <Building2 {...T} />, "Buyers"], ["map", <NetworkIcon {...T} />, "Supply chain"], ["holders", <Layers {...T} />, "Holders"], ["activity", <History {...T} />, "Activity"], ["accounts", <Landmark {...T} />, "Accounts"], ["advisor", <Sparkles {...T} />, "OTO"]]
    : [["home", <HomeIcon {...T} />, "Home"], ["advisor", <Sparkles {...T} />, "OTO"], ["invoices", <ReceiptText {...T} />, "Invoices"], ["circles", <RefreshCcw {...T} />, "Debt circles"], ["activity", <History {...T} />, "Activity"],
      ...(phone ? [["scan", <ScanLine {...T} />, "Scan"]] : [])];
  const shownPage = pages.some(([id]) => id === page) ? page : "home";
  const go = (id) => { setPage(id); window.scrollTo(0, 0); };

  if (needKey) return <AccessKey />;

  return (
    <div className="app">
      <header className="topbar">
        <button className="logo-btn" onClick={() => go("home")} aria-label="PAYOTO home, powered by Jinius"><Lockup /></button>
        <div className="top-right">
          {demo && <button className="presenter-btn" onClick={() => setPresenter(true)} aria-label="Presenter controls" title="Demo controls for the presenter"><SlidersHorizontal size={16} aria-hidden /><span className="pb-l">Presenter</span></button>}
          {ready && !isBank && <Bell user={user} />}
          <button className="acct-btn" onClick={onSwitch} aria-label={account ? `Signed in as ${isBank ? "Nexus, " : ""}${acct?.label}. Sign out` : `Signed in as ${isBank ? "Nexus, " : ""}${acct?.label}. Switch account`}>
            <Avatar org={acct?.org} name={acct?.label} /><span className="nm">{isBank ? <><b className="nexus">Nexus</b><span className="nm-org"> · {acct?.label}</span></> : <><span className="nm-long">{acct?.label}</span><span className="nm-short">{shortName(acct?.label)}</span></>}</span><span className="sw">{account ? "Sign out" : "⇄"}</span>
          </button>
        </div>
      </header>

      <Viewer.Provider value={{ org: me?.org_id || null, isBank: !!isBank }}>
      <main className="content">
        {!ready ? <div className="hero"><div className="hero-label">Loading…</div></div>
          : shownPage === "scan" ? <Scan />
          : shownPage === "advisor" ? <Advisor user={user} isBank={isBank} me={me} initialQuestion={ask} onAsked={() => setAsk(null)} />
          : shownPage === "map" ? <div className="panel map-panel"><Network user={user} isBank={isBank} orgs={orgs} name={name} events={isBank ? data.events : []} /></div>
          : isBank && shownPage === "activity" ? <><div className="hero title-only"><div className="hero-label">Activity</div></div><div className="panel"><Activity events={data.events} name={name} /></div></>
          : isBank ? <Bank user={user} page={shownPage} setPage={go} orgs={orgs} run={run} busy={busy} name={name} events={data.events} deliveries={data.deliveries} invoices={data.invoices} />
          : <Home user={user} page={shownPage} me={me} orgs={orgs} data={data} run={run} busy={busy} name={name} today={today} />}
      </main>
      </Viewer.Provider>

      <nav className={`tabs-top ${pages.length > 4 ? "many" : ""}`} aria-label="Sections">
        {pages.map(([id, icon, label]) => (
          <button key={id} className={shownPage === id ? "on" : ""} aria-current={shownPage === id ? "page" : undefined} onClick={() => go(id)}>{icon}<span>{label}</span></button>
        ))}
      </nav>

      {presenter && demo && <Presenter demo={demo} user={user} onClose={() => setPresenter(false)} />}
      {toast && <div className={`toast ${toast.bad ? "bad" : toast.info ? "info" : ""}`} role="status"><i>{toast.bad ? "!" : toast.info ? "i" : "✓"}</i>{toast.text}</div>}
    </div>
  );
}

// The hosted app on the live sandboxes needs the team's demo access key, kept in this browser only.
function AccessKey() {
  const [key, setKey] = useState("");
  return (
    <div className="splash">
      <img className="splash-logo" src={logo} alt="payoto" />
      <form className="splash-body" onSubmit={(e) => { e.preventDefault(); if (key.trim()) { saveAccessKey(key.trim()); window.location.reload(); } }}>
        <h1>Access key</h1>
        <p>This demo runs on the live sandboxes. Paste the team's access key, or open the unlock link you were given.</p>
        <input value={key} onChange={(e) => setKey(e.target.value)} type="password" autoComplete="off" aria-label="Access key" placeholder="Access key" />
        <button className="lg block" type="submit" disabled={!key.trim()}>Continue</button>
      </form>
      <div className="splash-foot">Kept in this browser only.</div>
    </div>
  );
}

function write(k, v) { try { localStorage.setItem(k, v); } catch { /* private window */ } }

// A phone-sized screen with a touch screen: shows the Scan tab (the camera reads a sticker's QR code).
function usePhone() {
  const q = "(max-width: 767px) and (pointer: coarse)";
  const [on, setOn] = useState(() => typeof window !== "undefined" && !!window.matchMedia?.(q).matches);
  useEffect(() => {
    const m = window.matchMedia?.(q);
    if (!m) return undefined;
    const f = () => setOn(m.matches);
    m.addEventListener?.("change", f);
    return () => m.removeEventListener?.("change", f);
  }, []);
  return on;
}
