import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, eur, newKey } from "./api.js";
import { OPERATOR } from "./Guide.jsx";
import { isReal } from "./mode.js";
import { ACCOUNTS, Lockup } from "./ui.jsx";
import { BUYERS, ShipForm, bindSticker, minTransit, nextOrderRef } from "./Ship.jsx";

// What opens when the buyer taps the NFC tag on the crates (phone-friendly).
// The tag holds /business/tap/<ref>; the backend redirects it here as /ui/?tap=<ref>.
// The page acts only as the company signed in on this device (the one last used here), never as
// another company: a delivery is shown to its buyer, a free sticker's sign-up form to its owner.
const COMPANIES = ACCOUNTS.filter((a) => a.group !== "Bank");
function deviceUser() {
  try { const u = localStorage.getItem("payoto.user"); return COMPANIES.some((a) => a.user === u) ? u : null; } catch { return null; }
}
function rememberUser(u) { try { if (u) localStorage.setItem("payoto.user", u); else localStorage.removeItem("payoto.user"); } catch { /* private window */ } }
const same = (a, b) => String(a || "").toUpperCase() === String(b || "").toUpperCase();

export default function Tap({ tagRef }) {
  const [user, setUser] = useState(deviceUser);
  const [d, setD] = useState(null);
  const [accepted, setAccepted] = useState([]);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [empty, setEmpty] = useState(null); // nothing on the tag (404): the message to show
  const [round, setRound] = useState(0);    // bumped by "Check again": restarts the auto re-check
  const [gaveUp, setGaveUp] = useState(false);
  const [owner, setOwner] = useState(null);        // { user, sticker } when this company owns the free sticker
  const [mineOnWay, setMineOnWay] = useState(null); // my own sticker, on one of my deliveries now
  const [usedFor, setUsedFor] = useState(null);    // the delivery a used sticker was last on, when this company may know it
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);

  const load = useCallback(async () => {
    if (!user) return;
    const supplier = ACCOUNTS.find((a) => a.user === user)?.group === "Businesses";
    try {
      // A supplier first checks its own sticker list (no guessing at other companies' stickers).
      if (supplier) {
        const mine = await api(user, "GET", "/stickers").catch(() => []);
        const s = (Array.isArray(mine) ? mine : []).find((x) => same(x.sticker_id, tagRef));
        if (!alive.current) return;
        if (s?.status === "FREE") {
          setOwner({ user, sticker: await api(user, "GET", `/stickers/${s.sticker_id}`) });
          return;
        }
        if (s?.status === "BOUND") {
          const list = await api(user, "GET", "/deliveries").catch(() => []);
          if (!alive.current) return;
          setMineOnWay({ sticker: s, delivery: (Array.isArray(list) ? list : []).find((x) => x.id === s.delivery_id) || null });
          return;
        }
      }
      // Anyone else: is it a delivery to my company?
      const del = await api(user, "GET", `/tap/${tagRef}`);
      if (!alive.current) return;
      setD(del);
      setAccepted(del.lines.map((l) => l.quantity_accepted ?? l.quantity_ordered));
      setEmpty(null);
      setUsedFor(null);
      setError(null);
    } catch (e) {
      if (!alive.current) return;
      if (e.status === 404) {
        setD(null);
        setError(null);
        // Nothing on it now. The server may say which delivery it was last on (only to that delivery's buyer).
        const last = e.info?.last_order_ref || e.info?.details?.last_order_ref || null;
        setUsedFor(e.code === "TAG_NOT_ACTIVE" ? (last || "") : null);
        setEmpty(e.message);
        return;
      }
      setError(e.code === "WRONG_PARTY" || e.status === 403 ? "This tag is not for your company." : e.message);
    }
  }, [tagRef, user]);

  useEffect(() => { load(); }, [load]);

  // A tap made just before "Load the truck" finds nothing yet, or the previous, used delivery.
  // Check again every 5 seconds for up to 2 minutes, so it recovers without a reload.
  const registering = owner && !d && !result;
  const switchCompany = () => {
    rememberUser(null);
    setUser(null); setOwner(null); setMineOnWay(null); setD(null); setEmpty(null); setUsedFor(null); setError(null); setResult(null);
  };
  const pickCompany = (u) => { rememberUser(u); setUser(u); };
  const me = ACCOUNTS.find((a) => a.user === user);
  const waiting = !result && !registering && (empty !== null || d?.tag_state === "CONSUMED");
  useEffect(() => {
    if (!waiting) return;
    setGaveUp(false);
    const started = Date.now();
    const t = setInterval(() => {
      if (Date.now() - started > 120000) { clearInterval(t); setGaveUp(true); return; }
      load();
    }, 5000);
    return () => clearInterval(t);
  }, [waiting, round, load]);
  const checkAgain = () => { setRound((r) => r + 1); load(); };
  const retry = waiting && (
    <div style={{ marginTop: 12 }}>
      <button className="out" onClick={checkAgain}>Check again</button>
      <div className="muted small" style={{ marginTop: 6 }}>{gaveUp ? "Stopped checking. Press Check again once the truck is loaded." : "Checking again every 5 seconds."}</div>
    </div>
  );

  const total = d ? d.lines.reduce((s, l, i) => s + l.unit_price_cents * (accepted[i] || 0), 0) : 0;
  // The transit rule holds a receipt that comes too soon after loading. Demo mode offers a shortcut
  // that pretends the truck left earlier; the real app only says so.
  const cities = d ? [d.from_city, d.to_city].map((c) => c.toLowerCase()).sort().join("-") : "";
  const minMinutes = cities === "limassol-nicosia" ? 45 : 10;
  const minutesSince = d?.activated_at ? (Date.now() - Date.parse(d.activated_at)) / 60000 : 999;
  const tooSoon = d && d.tag_state !== "CONSUMED" && minutesSince < minMinutes;
  const arrive = async () => {
    setBusy(true);
    try {
      await api(OPERATOR, "POST", `/demo/deliveries/${d.id}/age`, { minutes: 60 });
      setD(await api(user, "GET", `/tap/${tagRef}`));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const ordered = d?.ordered_total_cents || 0;

  const confirm = async () => {
    setBusy(true);
    try {
      setResult(await api(user, "POST", `/deliveries/${d.id}/receipt`, { tag_ref: tagRef, accepted }));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="tap-page">
      <div className="tap-lockup"><Lockup /></div>
      {!user && (
        <div className="card">
          <div className="big">Which company are you?</div>
          <div className="muted small" style={{ marginBottom: 10 }}>This phone opens the sticker as your company only.</div>
          <div className="tap-pick">
            {COMPANIES.map((a) => <button key={a.user} className="out" onClick={() => pickCompany(a.user)}>{a.label}<small>{a.role}</small></button>)}
          </div>
        </div>
      )}
      {user && error && <div className="card"><div className="big">Cannot open this delivery</div><div className="muted">{error}</div></div>}
      {user && registering && !error && <Register tagRef={tagRef} owner={owner} />}
      {user && mineOnWay && !error && (
        <div className="card">
          <div className="big">Your sticker <span className="mono">{mineOnWay.sticker.sticker_id}</span> is on a delivery</div>
          <div className="muted" style={{ marginTop: 6 }}>
            {mineOnWay.delivery ? `${mineOnWay.delivery.order_ref} to ${name(mineOnWay.delivery.buyer_id)}, ${mineOnWay.delivery.from_city} → ${mineOnWay.delivery.to_city}. ` : ""}
            The buyer taps it on arrival and confirms what came.
          </div>
        </div>
      )}
      {user && empty !== null && !error && !registering && (
        <div className="card">
          {usedFor ? <>
            <div className="big">This sticker was already used for delivery {usedFor}</div>
            <div className="muted">Nothing new is on it yet. When your supplier loads the next delivery with it, it opens here.</div>
          </> : usedFor !== null ? <>
            <div className="big">This sticker is not on a delivery right now</div>
            <div className="muted">It may have been used for a delivery that already arrived. When your supplier loads the next delivery with it, it opens here.</div>
          </> : <>
            <div className="big">Nothing on this tag yet</div>
            <div className="muted">{String(empty).replace(/\.$/, "")}. If the truck is being loaded now, wait a moment.</div>
          </>}
          {retry}
        </div>
      )}
      {user && !d && !error && empty === null && !registering && !mineOnWay && <div className="card">Opening the delivery…</div>}

      {d && !result && d.tag_state === "CONSUMED" && (
        <div className="card">
          <div className="big">This tag was already used for delivery {d.order_ref}</div>
          <div className="muted">{name(d.seller_id)} delivered it{d.received_at ? ` and you confirmed it on ${new Date(d.received_at).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}` : ""}. Nothing new is on this tag.</div>
          {retry}
        </div>
      )}
      {d && !result && d.tag_state !== "CONSUMED" && (
        <div className="card">
          <div className="muted small">Delivery {d.order_ref} · {d.from_city} → {d.to_city}</div>
          <div className="big" style={{ margin: "4px 0 14px" }}>What arrived from {name(d.seller_id)}?</div>
          {d.lines.map((l, i) => (
            <div className="tap-line" key={i}>
              <div>
                <b>{l.description}</b>
                <div className="muted small">Ordered {l.quantity_ordered} × {eur(l.unit_price_cents)}</div>
              </div>
              <div className="stepper">
                <button className="out" disabled={busy || accepted[i] <= 0} onClick={() => setAccepted(accepted.map((q, j) => (j === i ? q - 1 : q)))}>−</button>
                <input value={accepted[i]} inputMode="numeric" onChange={(e) => {
                  const v = Math.max(0, Math.min(l.quantity_ordered, parseInt(e.target.value || "0", 10)));
                  setAccepted(accepted.map((q, j) => (j === i ? v : q)));
                }} />
                <button className="out" disabled={busy || accepted[i] >= l.quantity_ordered} onClick={() => setAccepted(accepted.map((q, j) => (j === i ? q + 1 : q)))}>+</button>
              </div>
            </div>
          ))}
          <div className="tap-total">
            <div><span className="muted">Ordered</span><s>{eur(ordered)}</s></div>
            <div><span className="muted">You accept</span><b className="money">{eur(total)}</b></div>
          </div>
          <div className="muted small" style={{ margin: "8px 0 14px" }}>The invoice will be for what you accept, not what was ordered.</div>
          {tooSoon && isReal && (
            <div className="warn-box">
              The delivery left {Math.max(0, Math.round(minutesSince))} minutes ago. {d.from_city} → {d.to_city} takes at least {minMinutes} minutes.
              Confirming now sends it to the bank for review.
            </div>
          )}
          {tooSoon && !isReal && (
            <div className="warn-box">
              <b>The truck left only {Math.max(0, Math.round(minutesSince))} min ago.</b> {d.from_city} → {d.to_city} takes at least {minMinutes} minutes,
              so confirming now would be held for review as suspicious.
              <div className="row" style={{ marginTop: 8 }}>
                <button disabled={busy} onClick={arrive}>Demo: the truck has arrived</button>
              </div>
            </div>
          )}
          <button style={{ width: "100%", justifyContent: "center" }} disabled={busy || d.tag_state === "CONSUMED"} onClick={confirm}>Confirm receipt</button>
        </div>
      )}

      {result && result.status === "RECEIVED" && (
        <div className="card">
          <div className="big">Received ✓</div>
          <div style={{ margin: "8px 0" }}>An invoice for <b className="money">{eur(result.accepted_total_cents)}</b> was issued through Jinius from what you accepted.</div>
          <div className="muted small">Approve it on your dashboard to make it an e-cheque: a promise to pay on the due date.</div>
          <a href={window.location.pathname} onClick={() => { try { localStorage.setItem("payoto.user", user); } catch { /* fine */ } }}><button style={{ marginTop: 14 }}>Open my dashboard</button></a>
        </div>
      )}
      {result && result.status !== "RECEIVED" && (
        <div className="card">
          <div className="big">Held for review</div>
          <ul className="reasons">{(result.flags || []).map((f) => <li key={f.code}>{f.message}</li>)}</ul>
          <div className="muted small">No invoice yet. The bank reviews this delivery first.</div>
          <a href={window.location.pathname}><button className="out" style={{ marginTop: 14 }}>Back to the dashboard</button></a>
        </div>
      )}
      {user && !result && (
        <div className="row" style={{ justifyContent: "center" }}>
          <button className="link" onClick={switchCompany}>Not {me?.label || "this company"}? Switch company</button>
        </div>
      )}
    </div>
  );
}

const NAMES = { biz_bakery: "Eleni's Bakery", biz_mill: "Stonegrind Flour", biz_farmer: "Hillside Farm" };
function name(id) { return NAMES[id] || BUYER_NAMES[id] || id; }
const BUYER_NAMES = Object.fromEntries(BUYERS);

// The owner tapped one of its free stickers: put it on a delivery that is ready, or ship a new one.
function Register({ tagRef, owner }) {
  const { user } = owner;
  const [sticker, setSticker] = useState(owner.sticker);
  const [ref, setRef] = useState(null); // fixed once known, so a retry reuses the same delivery
  const [done, setDone] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const id = sticker.sticker_id;

  const refresh = useCallback(async () => {
    try {
      const [s, list] = await Promise.all([api(user, "GET", `/stickers/${tagRef}`), api(user, "GET", "/deliveries")]);
      setSticker(s);
      setRef((cur) => cur ?? nextOrderRef(list.filter((d) => d.seller_id === s.owner_id)));
    } catch (e) {
      setError(e.message);
    }
  }, [user, tagRef]);
  useEffect(() => { refresh(); }, [refresh]);

  // Check the sticker first so a refused bind never leaves a new delivery behind. The keys make a
  // double tap one action: the same delivery comes back and is bound once.
  const act = async (work) => {
    setBusy(true);
    setError(null);
    try {
      const s = await api(user, "GET", `/stickers/${tagRef}`);
      if (s.status === "BOUND") throw new Error(`Sticker ${s.sticker_id} is already on a delivery that has not arrived yet.`);
      setDone(await work(s));
      return true;
    } catch (e) {
      setError(e.message);
      refresh();
      return false;
    } finally {
      setBusy(false);
    }
  };
  const bindKeys = useRef({}); // one key per delivery
  const putOn = (delivery) => act((s) => bindSticker(user, delivery.id, s.sticker_id,
    (bindKeys.current[delivery.id] ??= newKey())));
  const ship = (body, keys) => act(async (s) => {
    const d = await api(user, "POST", "/deliveries", body, keys.create);
    return bindSticker(user, d.id, s.sticker_id, keys.activate);
  });

  if (done)
    return (
      <div className="card">
        <div className="big">Sticker <span className="mono">{done.sticker_id}</span> is on delivery {done.order_ref}.</div>
        <div style={{ margin: "8px 0" }}>The buyer taps it on arrival.</div>
        <div className="muted small">{done.from_city} to {done.to_city}: at least {minTransit(done.from_city, done.to_city)} min</div>
      </div>
    );

  return (
    <>
      {error && <div className="card"><div className="big">Could not register the sticker</div><div className="muted">{error}</div></div>}
      <div className="card">
        <div className="big">Register sticker <span className="mono">{id}</span></div>
        <div className="muted small" style={{ marginBottom: 12 }}>This sticker is free. Put it on a delivery, then stick it on the crates.</div>
        {sticker.shippable.length === 0 && <div className="muted small">No delivery is waiting for a sticker. Ship a new one below.</div>}
        {sticker.shippable.map((d) => (
          <div className="tap-line" key={d.id}>
            <div>
              <b>{d.order_ref}</b> · {eur(d.total_cents)}
              <div className="muted small">{d.lines} · {name(d.buyer_id)} · {d.from_city} → {d.to_city}</div>
            </div>
            <button className="out" disabled={busy} onClick={() => putOn(d)}>Put the sticker on this delivery</button>
          </div>
        ))}
      </div>
      <div className="card">
        <div className="big">New delivery</div>
        <div className="muted small" style={{ marginBottom: 10 }}>Order {ref || "…"}</div>
        <ShipForm phone orderRef={ref} busy={busy} label="Ship with this sticker" onShip={ship} />
      </div>
    </>
  );
}
