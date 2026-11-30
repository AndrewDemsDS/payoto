import React, { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { MODE } from "./mode.js";
import { EvidenceStack, plain } from "./oto/cards.jsx";
import { useRefreshEvent } from "./ui.jsx";

// OTO, the PAYOTO advisor: one chat column. Each answer shows its evidence cards first (score ring,
// monthly trend, option bars), then the text. Guidance only, never a bank decision.

// Eleni's own questions (the demo story); any other seller gets the same topics in general words.
const SUGGEST_BAKERY = [
  "Which of my customers are safest?",
  "Should I get paid early on €8,000 to Fresh Market?",
  "How does getting paid early work?",
];
const suggestSeller = (top) => [
  "Should I get paid early on what I am owed?",
  top ? `How reliable is ${top} as a payer?` : "How reliable are my customers as payers?",
  "Which of my customers are safest to give credit to?",
];
// A buyer pays: what it owes and when.
const SUGGEST_BUYER = [
  "What do I owe and when?",
  "Which invoices are due this month?",
];
const SUGGEST_BANK = [
  "Which customers of this seller look risky?",
  "How does the bank decide?",
];
const THINKING = ["Reading the payment record", "Running the late-payment model", "Scoring the options"];

// Chats are kept in this browser, one list per account (and per app version), the last 20.
// Another account on the same browser never sees them.
const MAX_CHATS = 20;
const chatKey = (user) => `payoto.oto.${MODE}.${user}`;
function loadChats(user) {
  try { const l = JSON.parse(localStorage.getItem(chatKey(user)) || "[]"); return Array.isArray(l) ? l : []; } catch { return []; }
}
function saveChats(user, list) {
  let l = list.slice(0, MAX_CHATS);
  for (;;) {
    try { localStorage.setItem(chatKey(user), JSON.stringify(l)); return l; }
    catch { if (l.length <= 1) return l; l = l.slice(0, -1); } // full: drop the oldest and try again
  }
}
const titleOf = (msgs) => (msgs.find((m) => m.role === "user")?.content || "Chat").slice(0, 70);
const when = (t) => { try { return new Date(t).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }); } catch { return ""; } };

export default function Advisor({ user, isBank, me, initialQuestion, onAsked }) {
  const [sellers, setSellers] = useState([]);
  const [seller, setSeller] = useState(null);
  const [customers, setCustomers] = useState(null);
  const [msgs, setMsgsState] = useState([]);
  const [chats, setChats] = useState(() => loadChats(user));
  const [chatId, setChatId] = useState(null);
  const [showChats, setShowChats] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState(0);
  const [err, setErr] = useState(null);
  const end = useRef(null);
  const lastQ = useRef(null);
  const chatRef = useRef({ user, id: null });

  // Every change to the open chat is saved under this account.
  const setMsgs = (next, sel = seller) => {
    setMsgsState(next);
    if (!next.length) return;
    const owner = chatRef.current.user;
    const id = chatRef.current.id || `c${Date.now().toString(36)}`;
    chatRef.current.id = id;
    setChatId(id);
    const chat = { id, at: Date.now(), title: titleOf(next), seller: sel || null, msgs: next };
    setChats(saveChats(owner, [chat, ...loadChats(owner).filter((c) => c.id !== id)]));
  };
  const newChat = () => { chatRef.current.id = null; setChatId(null); setMsgsState([]); setErr(null); setShowChats(false); };
  const openChat = (c) => {
    chatRef.current.id = c.id; setChatId(c.id); setMsgsState(c.msgs || []); setErr(null); setShowChats(false);
    if (isBank && c.seller) setSeller(c.seller);
  };

  useEffect(() => {
    chatRef.current = { user, id: null };
    setMsgsState([]); setChatId(null); setErr(null); setShowChats(false); setChats(loadChats(user));
    if (!isBank) { setSellers([]); setSeller(null); return; } // only the bank chooses a seller
    api(user, "GET", "/advisor/sellers").then((l) => {
      setSellers(l);
      setSeller((l.find((s) => s.seller_id === "biz_bakery") || l[0])?.seller_id);
    }).catch((e) => setErr(e.message));
  }, [user, isBank]);

  const loadCustomers = () => {
    if (isBank && !seller) return;
    const q = isBank ? `?seller_id=${seller}` : "";
    api(user, "GET", `/advisor/customers${q}`).then(setCustomers).catch(() => setCustomers(null));
  };
  useEffect(loadCustomers, [user, seller, isBank]); // eslint-disable-line react-hooks/exhaustive-deps
  // The server's question chips for this account's own role. null: none (older server), use the lists here.
  const [served, setServed] = useState(null);
  const loadChips = () => {
    api(user, "GET", "/advisor/suggestions")
      .then((d) => setServed(Array.isArray(d?.suggestions) && d.suggestions.length ? d.suggestions : null))
      .catch(() => setServed(null));
  };
  useEffect(() => { setServed(null); loadChips(); }, [user]); // eslint-disable-line react-hooks/exhaustive-deps
  useRefreshEvent(() => { loadCustomers(); loadChips(); }); // a presenter control changed the data: read again

  // While OTO thinks, follow the bottom. When the answer lands, bring the question to the top so the
  // answer and its cards read from the start.
  useEffect(() => {
    if (busy || msgs[msgs.length - 1]?.role !== "assistant") end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    else lastQ.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [msgs.length, busy]);

  useEffect(() => {
    if (!busy) return undefined;
    setStep(0);
    const t = setInterval(() => setStep((s) => Math.min(s + 1, THINKING.length - 1)), 1800);
    return () => clearInterval(t);
  }, [busy]);

  // A question sent from another screen ("Ask OTO"): send it once, when OTO is ready for it.
  const asked = useRef(null);
  useEffect(() => {
    if (!initialQuestion?.question || asked.current === initialQuestion.id || busy) return;
    if (isBank && !seller) return;
    asked.current = initialQuestion.id;
    onAsked?.();
    send(initialQuestion.question);
  }, [initialQuestion, seller, isBank, busy]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send(q) {
    const content = (q ?? text).trim();
    if (!content || busy) return;
    const next = [...msgs, { role: "user", content }];
    setShowChats(false);
    setMsgs(next); setText(""); setBusy(true); setErr(null);
    const { user: owner, id } = chatRef.current;
    const asked = seller;
    try {
      const d = await api(user, "POST", "/advisor/chat", {
        messages: next.map(({ role, content, evidence }) => ({
          role, content, ...(role === "assistant" && evidence?.length ? { used: evidence.map(({ tool, args }) => ({ tool, args })) } : {}),
        })), ...(isBank ? { seller_id: seller } : {}),
      });
      const done = [...next, { role: "assistant", content: d.reply, evidence: d.evidence || [], mode: d.mode, model: d.model, note: d.note }];
      if (chatRef.current.user === owner && chatRef.current.id === id) setMsgs(done, asked);
      else saveChats(owner, [{ id, at: Date.now(), title: titleOf(done), seller: asked || null, msgs: done }, ...loadChats(owner).filter((c) => c.id !== id)]);
    } catch (e) {
      if (chatRef.current.user === owner && chatRef.current.id === id) setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  const lastAnswer = msgs.map((m) => m.role).lastIndexOf("assistant");
  // Who is asking: the bank, a company that sells (it has customers on record), or a buyer that only pays.
  const custList = customers?.customers || [];
  const sells = custList.length > 0 || (me && me.kind !== "buyer");
  const role = isBank ? "bank" : sells ? "seller" : "buyer";
  const topCustomer = [...custList].sort((a, b) => (b.billed_cents || 0) - (a.billed_cents || 0))[0];
  const suggestions = served || (role === "bank" ? SUGGEST_BANK
    : role === "buyer" ? SUGGEST_BUYER
    : me?.org_id === "biz_bakery" ? SUGGEST_BAKERY : suggestSeller(topCustomer ? plain(topCustomer.buyer_name) : null));
  const greeting = role === "buyer" ? "Hi, I'm OTO. Ask me what you owe, to whom, and when it is due."
    : role === "bank" ? "Hi, I'm OTO. Ask me about a seller's customers and whether an early payment is worth it."
    : "Hi, I'm OTO. Ask me whether to get paid early, how reliable a customer is, or how PAYOTO works.";

  return (
    <div className="card oto">
      <div className="oto-bar">
        <b className="oto-title">OTO</b>
        <div className="oto-acts">
          {chats.length > 0 && (
            <button type="button" className="link oto-earlier" aria-expanded={showChats} onClick={() => setShowChats(!showChats)}>
              {showChats ? "Back to the chat" : `Earlier chats (${chats.length})`}
            </button>
          )}
          {(msgs.length > 0 || showChats) && <button type="button" className="link oto-new" onClick={newChat} disabled={busy}>New chat</button>}
        </div>
      </div>
      {isBank && sellers.length > 0 && (
        <label className="oto-seller small muted">Seller
          <select value={seller || ""} disabled={busy} onChange={(e) => { setSeller(e.target.value); newChat(); }}>
            {sellers.map((s) => <option key={s.seller_id} value={s.seller_id}>{plain(s.seller_name)}</option>)}
          </select>
        </label>
      )}

      {showChats ? (
        <div className="oto-log oto-chats" aria-label="Earlier chats">
          <ul>
            {chats.map((c) => (
              <li key={c.id}>
                <button type="button" className={`oto-chat ${c.id === chatId ? "on" : ""}`} disabled={busy} onClick={() => openChat(c)}>
                  <span className="oto-chat-t">{c.title}</span>
                  <span className="oto-chat-m">{when(c.at)} · {Math.ceil((c.msgs || []).length / 2)} question{(c.msgs || []).length > 2 ? "s" : ""}{isBank && c.seller ? ` · ${plain(sellers.find((s) => s.seller_id === c.seller)?.seller_name || c.seller)}` : ""}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : (
      <div className="oto-log" aria-live="polite">
        {msgs.length === 0 && (
          <div className="oto-empty">
            <div className="msg">
              <div className="oto-row"><OtoMark size={26} /><div className="bubble assistant">{greeting}</div></div>
            </div>
            <div className="chips" aria-label="Try asking">
              <div className="chips-label">Try asking</div>
              {suggestions.map((s) => <button key={s} type="button" className="chip" onClick={() => send(s)} disabled={busy}>{s}</button>)}
            </div>
          </div>
        )}
        {msgs.map((m, i) => m.role === "user" ? (
          <div key={i} className="msg user" ref={i === msgs.length - 2 ? lastQ : undefined}><div className="bubble user">{m.content}</div></div>
        ) : (
          <div key={i} className="msg assistant">
            <EvidenceStack bank={isBank} evidence={m.evidence} onAsk={send} open={i === lastAnswer} />
            <div className="oto-row">
              <OtoMark size={26} />
              <div className="bubble assistant"><Markdown text={m.content} /></div>
            </div>
            {m.note && <div className="bubble-meta">{m.note}</div>}
          </div>
        ))}
        {busy && (
          <div className="msg assistant">
            <div className="oto-row"><OtoMark size={26} /><div className="bubble assistant typing"><span className="dots"><i /><i /><i /></span> {THINKING[step]}…</div></div>
          </div>
        )}
        <div ref={end} />
      </div>
      )}
      {err && <div className="warn-box">{err}</div>}
      <form className="chat-input" onSubmit={(e) => { e.preventDefault(); send(); }}>
        <input value={text} onChange={(e) => setText(e.target.value)} maxLength={1000}
          placeholder="Ask OTO a question…" aria-label="Message" disabled={busy} />
        <button type="submit" disabled={busy || !text.trim()}>Ask</button>
      </form>
      <div className="oto-foot">Advice from past payments, not a bank decision.</div>
    </div>
  );
}

// Tiny, safe markdown: **bold**, _italic_, "- " bullets, paragraphs. Builds React elements, no HTML.
function inline(s) {
  return s.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|_[^_]+_)/g).map((p, i) =>
    p.startsWith("**") && p.endsWith("**") ? <b key={i}>{p.slice(2, -2)}</b>
      : p.length > 2 && /^([*_]).*\1$/.test(p) ? <i key={i}>{p.slice(1, -1)}</i> : p);
}
function Markdown({ text }) {
  const blocks = [];
  let list = null;
  for (const line of String(text || "").split("\n")) {
    const m = line.match(/^\s*[-*•]\s+(.*)/);
    if (m) { (list ||= []).push(m[1]); continue; }
    if (list) { blocks.push(<ul key={blocks.length}>{list.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>); list = null; }
    if (line.trim()) blocks.push(<p key={blocks.length}>{inline(line.replace(/^#+\s*/, ""))}</p>);
  }
  if (list) blocks.push(<ul key={blocks.length}>{list.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>);
  return <div className="md">{blocks}</div>;
}

// OTO's mark: o ⊥ o on a teal disc. Two rings for the o's, an upside-down T between them for the t,
// clipped to the circle so the T's arms run to the edge.
export function OtoMark({ size = 32 }) {
  const clip = `oto-clip-${React.useId().replace(/[^a-zA-Z0-9-]/g, "")}`;
  return (
    <svg className="oto-mark" width={size} height={size} viewBox="0 0 40 40" role="img" aria-label="OTO">
      <defs><clipPath id={clip}><circle cx="20" cy="20" r="20" /></clipPath></defs>
      <circle cx="20" cy="20" r="20" fill="var(--teal)" />
      <g clipPath={`url(#${clip})`} fill="#fff">
        <rect x="18.4" y="-1" width="3.2" height="31.6" />
        <rect x="-1" y="28.4" width="42" height="3.2" />
      </g>
      <circle cx="10.6" cy="18.4" r="5.4" fill="none" stroke="#fff" strokeWidth="2.2" />
      <circle cx="29.4" cy="18.4" r="5.4" fill="none" stroke="#fff" strokeWidth="2.2" />
    </svg>
  );
}

