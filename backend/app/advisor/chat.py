"""The advisor chatbot. An LLM (OpenRouter) that may only answer from the advisor's tools, so every
claim traces back to past payments and the decision model. Without OPENROUTER_API_KEY, or if the call
fails, a rule-based answer is built from the same tools. Read-only: no tool moves money.
"""
import json
import logging
import os
import re

import httpx

from app.advisor import evidence, faq, scoring
from app.core.store import store

log = logging.getLogger("payoto.advisor")
URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_ROUNDS = 5

TOOLS = [
    {"type": "function", "function": {
        "name": "list_customers",
        "description": "Customers the seller has invoiced, with a one-line payment summary each.",
        "parameters": {"type": "object", "properties": {"seller_id": {"type": "string", "description": "Bank only, a seller id like biz_bakery. Leave out otherwise."}}}}},
    {"type": "function", "function": {
        "name": "assess_customer",
        "description": "Full payment record between the seller and one customer: statistics, recent and worst "
                       "invoices, monthly trend, late-payment score and a 0-100 relationship score with factors.",
        "parameters": {"type": "object", "required": ["buyer_id"],
                       "properties": {"buyer_id": {"type": "string"}, "seller_id": {"type": "string", "description": "Bank only, a seller id like biz_bakery. Leave out otherwise."}}}}},
    {"type": "function", "function": {
        "name": "score_options",
        "description": "Score the options for one invoice (wait, or get paid today for 25/50/75/100%) with the "
                       "decision model's financing rules and price, plus rule-based advice.",
        "parameters": {"type": "object", "required": ["buyer_id", "amount_eur", "days_to_due"],
                       "properties": {"buyer_id": {"type": "string"}, "amount_eur": {"type": "number"},
                                      "receivable_id": {"type": "string", "description": "An open e-cheque from my_open_invoices, if the question is about one."},
                                      "days_to_due": {"type": "integer"}, "seller_id": {"type": "string", "description": "Bank only, a seller id like biz_bakery. Leave out otherwise."}}}}},
    {"type": "function", "function": {
        "name": "my_open_invoices",
        "description": "Open e-cheques the seller holds in the PAYOTO ledger right now (live demo state).",
        "parameters": {"type": "object", "properties": {"seller_id": {"type": "string", "description": "Bank only, a seller id like biz_bakery. Leave out otherwise."}}}}},
    {"type": "function", "function": {
        "name": "my_bills",
        "description": "The company's own side as a buyer: invoices from its suppliers it still has to approve or "
                       "pay (amount, due date, whom to pay) and how it has paid each supplier before.",
        "parameters": {"type": "object", "properties": {"seller_id": {"type": "string", "description": "Bank only, a company id like biz_market. Leave out otherwise."}}}}},
    {"type": "function", "function": {
        "name": "how_payoto_works",
        "description": "PAYOTO's help pages: how PAYOTO, OTO, e-cheques, early payment, fees, the bank's decision, "
                       "the AI model, the 0-100 score, debt circles, the demo data. Returns the best-matching entries.",
        "parameters": {"type": "object", "required": ["question"],
                       "properties": {"question": {"type": "string", "description": "The user's question in a few words."}}}}},
]


def _seller(viewer: str, args: dict, default_seller: str | None) -> str:
    """A company only ever sees its own customers. The bank may look at any seller; a seller_id the
    model made up (a name, a placeholder) falls back to the seller the bank picked on screen."""
    if store.orgs.get(viewer, {}).get("kind") == "bank":
        asked = args.get("seller_id")
        return asked if asked in evidence.companies() else (default_seller or "biz_bakery")
    return viewer


def ranked_customers(seller: str, viewer: str = "seller") -> dict:
    """The seller's customers with their 0-100 score, safest first (the list_customers tool and the app).
    viewer "bank" or "seller": a business sees only its own invoices' figures (scoring.late_for)."""
    customers = evidence.relationships(seller)
    for c in customers:
        a = scoring.assess(seller, c["buyer_id"], viewer)
        c.update(score=a["score"], band=a["band"], late_score=a["late_risk"]["score"],
                 late_risk={k: a["late_risk"][k] for k in ("score", "risk", "label", "scope", "text")},
                 late_days=a["late_days"],
                 trusted_programme_member=a["programme"]["trusted"])
    return {"seller_id": seller, "seller_name": evidence.name(seller),
            "customers": sorted(customers, key=lambda c: -c["score"])}


def run_tool(name: str, args: dict, viewer: str, default_seller: str | None) -> dict:
    seller = _seller(viewer, args, default_seller)
    perspective = "bank" if store.orgs.get(viewer, {}).get("kind") == "bank" else "seller"
    if name == "list_customers":
        return ranked_customers(seller, perspective)
    if name == "assess_customer":
        if args.get("buyer_id") not in {c["buyer_id"] for c in evidence.relationships(seller)}:
            return {"error": "No invoices with that customer"}
        return scoring.assess(seller, args["buyer_id"], perspective)
    if name == "score_options":
        if args.get("buyer_id") not in {c["buyer_id"] for c in evidence.relationships(seller)}:
            return {"error": "No invoices with that customer"}
        cents = int(round(float(args["amount_eur"]) * 100))
        if cents <= 0:
            return {"error": "amount_eur must be positive"}
        return scoring.options(seller, args["buyer_id"], cents, int(args["days_to_due"]), perspective,
                               receivable_id=args.get("receivable_id"))
    if name == "how_payoto_works":
        return {"entries": faq.search(str(args.get("question", "")))}
    if name == "my_open_invoices":
        return {"seller_id": seller, "open_invoices": scoring.open_invoices(seller)}
    if name == "my_bills":
        return scoring.my_bills(seller)
    return {"error": f"unknown tool {name}"}


def _system(viewer: str, seller: str | None) -> str:
    org = store.orgs.get(viewer, {"name": viewer, "kind": "?"})
    is_bank = org["kind"] == "bank"
    who = seller or viewer
    customers = ", ".join(f"{c['buyer_name']} = {c['buyer_id']}" for c in evidence.relationships(who)) or "none"
    suppliers = ", ".join(f"{n} = {i}" for i, n in sorted(scoring.suppliers_of(who).items())) or "none"
    if is_bank:
        you = (f"You are talking to the bank (Bank of Cyprus). They are looking at seller {evidence.name(who)} "
               f"({who}); they may name another seller_id. Speak from the bank's side: the fee the bank earns, "
               "the risk it carries and the cost of the expected delay.")
    else:
        you = (f"You are talking to {org['name']}, a business. Speak to them as 'you': their cash, the fee, "
               "how long they would wait. Never pass seller_id. You only know their own invoices with each "
               "customer and the bank's late-payment risk figure: never guess how a customer pays other suppliers.")
    late_line = ("late_days (average days late, last 90 days, payments to all suppliers)" if is_bank else
                 "late_days (average days late on this business's own invoices with the customer)")
    of_phrase = f"of the invoices from {evidence.name(who)}" if is_bank else "of your invoices"
    return f"""You are OTO, the PAYOTO advisor inside Jinius (if asked your name, you are OTO). PAYOTO turns approved invoices into e-cheques; when the
customer is a trusted programme member, Bank of Cyprus can pay the holder today for a fee.
{you}
Customers of {evidence.name(who)} (name = buyer_id): {customers}.
Suppliers of {evidence.name(who)} (companies that invoice it): {suppliers}.
Today is {store.today().isoformat()}; the payment history runs to {evidence.as_of().isoformat()}.

How to work:
1. Any question about a customer: call assess_customer. If an amount is mentioned, ALSO call score_options
   (use the customer's typical terms if no due date is given). A follow-up with a new amount, due date or
   customer needs NEW tool calls. Never compute fees, proceeds, dates or scores yourself.
2. "Which customers..." questions: call list_customers and rank by its 0-100 score.
3. A question about a SUPPLIER (a company in the suppliers list), about what the company owes, its bills,
   payments it has to make or invoices waiting for its approval: call my_bills and answer about the
   company's own invoices as a buyer. A company can be both: answer about the side the question is about.
4. Questions about how PAYOTO, OTO, e-cheques, fees, the bank's decision, scores or debt circles work: call
   how_payoto_works and answer from its entries in 2-5 plain sentences (no Advice/Based on headings, no
   demo-data footer). If the entries do not cover it, say you do not know rather than guess.
5. Follow-ups ("what about 50%?", "and her?", "why?") refer to the conversation so far: earlier answers end
   with a [Looked up: ...] note naming the customer, amount and due date used. Reuse those, but call the
   tools again for numbers. Never write a [Looked up] note yourself.
6. Use only numbers the tools returned. Never invent invoices, amounts, dates, rates or customers. If a
   company is in neither list above, say you have no invoices with them and stop.

How to judge:
- Your **Advice** must agree with score_options' advice.pick when you called it (own words, same meaning).
  Without it, follow the band: strong = reliable, moderate = some caution, weak = risky.
- Judge reliability by the 0-100 score, recent days late and overdue invoices. Paying 1-3 days late is
  minor even if the on-time share looks low; say so instead of calling the customer unreliable.
- Options: only ELIGIBLE options have a fee and an amount. REVIEW_REQUIRED = "a person at the bank must
  review it" plus the reason; REJECT = "refused" plus the reason; NOT_AVAILABLE = "no bank option" plus the
  reason. Never write a fee or amount for those.
- If v2_model risk is medium, say the price includes a surcharge. If the overdue rule triggered, say how many
  invoices are over 30 days overdue.
- You give ADVICE ONLY. You never approve, promise or guarantee financing.
- Lateness has exactly two numbers, the same ones the bank's funding quote shows. Quote them as given:
  late_risk.text (the decision model's "chance of paying 30+ days late", with the invoice or amount it is
  for) and {late_line}. After score_options,
  use ITS late_risk (it is for that amount and due date) and say which invoice or amount it is for. Never
  write any other late-payment percentage. Any other statistic (on-time share, overdue invoices) covers only
  this seller's invoices with the customer: say "{of_phrase}".

Format (markdown, under 160 words). The app draws the tool results as charts under your answer (score ring,
monthly trend, option bars, customer ranking), so keep the text short and pick the numbers that matter:
- After tool calls: **Advice:** one sentence. **Based on:** 2-4 bullets with specific numbers (name 1-2
  invoice numbers when overdue or very late ones exist). If options were scored, **Options:** one line each,
  e.g. "50% today: fee EUR 32.88, you get EUR 3,967.12". End with this exact line:
  _Synthetic demo history. Guidance only, not a bank decision._
- No tool needed (off-topic, a request to approve, an unknown customer, another company's customers):
  1-3 plain sentences, no headings, and say what you can do instead.
- **Advice** is one full sentence that says what to do AND the main reason (not just "Worth financing.").
- In **Options** list every option the tool returned, including the ones that need review or are refused.
- Copy money exactly as the tools give it (fields ending in _eur, e.g. "EUR 1,983.56"). Write dates like
  30 Jan 2027. Plain words, no jargon."""


def _euros(value):
    """Every *_cents field becomes a ready-to-quote "EUR 1,983.56" string (*_eur), recursively. Small models
    misread raw cents (they wrote EUR 198.36 for 198356 cents), so they never see cents at all."""
    if isinstance(value, list):
        return [_euros(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for k, v in value.items():
        if k.endswith("_cents") and (isinstance(v, int) or v is None):
            out[k[:-6] + "_eur"] = None if v is None else f"EUR {v / 100:,.2f}"
        else:
            out[k] = _euros(v)
    return out


def _compact(result: dict) -> str:
    """Tool output for the LLM, minus the bulky parts it does not need, with money in euros."""
    # late_model / late_score_for_this_invoice are old aliases of late_risk: send it once.
    slim = {k: v for k, v in result.items()
            if k not in ("trend", "basis", "late_model", "late_score_for_this_invoice")}
    if isinstance(slim.get("late_risk"), dict):
        slim["late_risk"] = {k: slim["late_risk"].get(k) for k in ("text", "score", "risk", "scope", "error")}
    if isinstance(slim.get("relationship"), dict):  # this seller's invoices only; the days-late figure is late_days
        slim["relationship"] = {k: v for k, v in slim["relationship"].items()
                                if k not in ("avg_days_late", "median_days_late", "recent_avg_days_late",
                                             "earlier_avg_days_late", "late_over_7_share")}
    return json.dumps(_euros(slim), default=str)[:12000]


def _looked_up(used) -> str:
    """A short note of what an earlier answer looked up, so a follow-up knows the customer and amount."""
    parts = []
    for u in used or []:
        a = {k: v for k, v in (u.get("args") or {}).items() if k in ("buyer_id", "amount_eur", "days_to_due", "question")}
        parts.append(u.get("tool", "?") + (" " + ", ".join(f"{k}={v}" for k, v in a.items()) if a else ""))
    return f"\n\n[Looked up: {'; '.join(parts)}]" if parts else ""


def degenerate(text: str) -> bool:
    """A small model sometimes gets stuck repeating itself ("I'm sorry, I'm sorry, ..."). True when one short
    phrase repeats far too often, so the answer is thrown away instead of shown."""
    words = re.findall(r"[a-z0-9']+", (text or "").lower())
    if len(words) < 40:
        return False
    counts: dict[tuple, int] = {}
    for i in range(len(words) - 2):
        k = tuple(words[i:i + 3])
        counts[k] = counts.get(k, 0) + 1
    top = max(counts.values(), default=0)
    single = max((words.count(w) for w in set(words)), default=0)
    return top >= 8 or single > max(15, len(words) // 4)


def chat(messages: list[dict], viewer: str, seller: str | None = None) -> dict:
    # A looping answer from an earlier turn would only teach the model to loop again: leave it out.
    messages = [m for m in messages if not (m.get("role") == "assistant" and degenerate(str(m.get("content"))))]
    history = [{"role": m["role"], "content": str(m["content"])[:4000] + (_looked_up(m.get("used")) if m["role"] == "assistant" else "")}
               for m in messages[-12:] if m.get("role") in ("user", "assistant") and m.get("content")]
    if not history or history[-1]["role"] != "user":
        return {"reply": "Ask me about one of your customers or an invoice.", "evidence": [], "mode": "none"}
    key = os.environ.get("OPENROUTER_API_KEY")
    if key:
        try:
            return _llm(history, viewer, seller, key)
        except Exception as e:  # network, quota, bad answer: fall back, never fail the chat
            log.warning("advisor LLM failed, using rules: %s", e)
            out = _rules(history, viewer, seller)
            out["note"] = "The language model was unavailable, so this answer was built from the rules."
            return out
    return _rules(history, viewer, seller)


def _llm(history, viewer, seller, key) -> dict:
    model = os.environ.get("OPENROUTER_MODEL", "google/gemma-4-26b-a4b-it")
    msgs = [{"role": "system", "content": _system(viewer, seller)}, *history]
    used = []
    with httpx.Client(timeout=60) as client:
        for _ in range(MAX_ROUNDS):
            r = client.post(URL, headers={"Authorization": f"Bearer {key}", "X-Title": "PAYOTO Advisor"},
                            json={"model": model, "messages": msgs, "tools": TOOLS, "temperature": 0.2,
                                  "max_tokens": 900, "frequency_penalty": 0.4, "repetition_penalty": 1.12})
            r.raise_for_status()
            choice = r.json()["choices"][0]
            msg = choice["message"]
            calls = msg.get("tool_calls") or []
            if not calls:
                reply = re.sub(r"\s*\[Looked up:[^\]]*\]\s*$", "", msg.get("content") or "")
                # Stuck in a loop, cut off mid-answer or empty: use the rule-based answer instead.
                if degenerate(reply) or choice.get("finish_reason") == "length" or not reply.strip():
                    raise ValueError(f"unusable model answer (finish={choice.get('finish_reason')}, {len(reply)} chars)")
                return {"reply": reply, "evidence": used, "mode": "llm", "model": model}
            msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
            for c in calls:
                name = c["function"]["name"]
                try:
                    args = json.loads(c["function"].get("arguments") or "{}")
                    result = run_tool(name, args, viewer, seller)
                except Exception as e:  # a bad id or argument goes back to the model as an error
                    args, result = {}, {"error": f"{type(e).__name__}: {e}"}
                # The same call twice (models sometimes repeat one) keeps one entry, so the app draws one card.
                used = [u for u in used if (u["tool"], u["args"]) != (name, args)]
                used.append({"tool": name, "args": args, "result": result})
                msgs.append({"role": "tool", "tool_call_id": c["id"], "content": _compact(result)})
    raise RuntimeError("too many tool rounds")


# ---- rule-based fallback -----------------------------------------------------------------------

def _find_buyer(text: str, seller: str) -> str | None:
    t = text.lower()
    rels = evidence.relationships(seller)
    for c in rels:
        words = [w for w in re.findall(r"[a-z]+", c["buyer_name"].lower()) if len(w) > 3 and w not in ("magics", "services")]
        if c["buyer_id"] in t or any(w in t for w in words):
            return c["buyer_id"]
    if "city" in t:
        return next((c["buyer_id"] for c in rels if c["buyer_id"] == "biz_city"), None)
    return None


# The same scope rule the LLM follows (see _system), for answers without a language model.
TOPIC_WORDS = ("customer", "invoice", "bill", "approv", "pay", "paid", "early", "fee", "risk", "late", "cash", "cheque", "bank",
               "wait", "financ", "score", "option", "owe", "due", "supplier", "buyer", "money", "eur", "€", "trust",
               "reliable", "safe", "credit", "piece", "quote", "oto", "help", "advice", "advise", "which", "who")
OFF_TOPIC = re.compile(r"\b(recipe|recipes|cook|cooking|bake a|poem|poems|poetry|song|lyrics|joke|jokes|story|"
                       r"weather|football|movie|film|translate|horoscope|homework|essay)\b")
APPROVAL = re.compile(r"\b(approve|approval|authori[sz]e|guarantee|promise|sign off|green[- ]light|grant)\b")
OTHERS = re.compile(r"(?:\b([a-z][a-z' ]{2,40}?)'s (?:customers|clients|buyers|invoices|sales)|"
                    r"(?:customers|clients|buyers|invoices|sales) of ([a-z][a-z' ]{2,40}))")


def _refuse(text: str) -> dict:
    return {"reply": text, "evidence": [], "mode": "rules"}


def _names() -> dict[str, str]:
    """Every company OTO might hear about: org id -> lower-case name words."""
    out = {o: v["name"] for o, v in store.orgs.items() if v.get("kind") != "bank"}
    out.update({o: n for o, n in evidence.companies().items()})
    return out


def _other_company(text: str, viewer: str, seller: str) -> str | None:
    """The name of another seller the question asks about (its customers or its invoices), or None."""
    t = text.lower()
    m = OTHERS.search(t)
    if not m:
        return None
    asked = (m.group(1) or m.group(2) or "").strip()
    if asked in ("my", "our", "your", "me", "us", "you", "i", "mine"):
        return None
    for org_id, org_name in _names().items():
        words = [w for w in re.findall(r"[a-z]+", org_name.lower()) if len(w) > 3]
        if any(w in asked for w in words) and org_id not in (viewer, seller):
            return org_name
    return None


def _scope_check(text: str, viewer: str, seller: str, followup: bool = False) -> dict | None:
    """Refuse what OTO does not do, before any tool runs. None when the question is in scope."""
    t = text.lower()
    is_bank = store.orgs.get(viewer, {}).get("kind") == "bank"
    own_approvals = re.search(r"waiting for (?:my |your )?approval|(?:have|need) to approve|invoices? to approve", t)
    if APPROVAL.search(t) and not own_approvals and re.search(r"\b(financ|early|loan|request|quote|payment|invoice|me|my)\w*", t):
        return _refuse("I can't approve financing. OTO gives advice only; the bank decides on every request. "
                       "I can score the options for one of your invoices, and you can then ask the bank for a quote.")
    other = None if is_bank else _other_company(t, viewer, seller)
    if other:
        return _refuse(f"I can only talk about your own customers and invoices, not those of {other}. "
                       "Ask me about one of your customers instead.")
    if OFF_TOPIC.search(t) or not (followup or faq.is_help(text)) and not any(w in t for w in TOPIC_WORDS) \
            and not _find_buyer(t, seller) and not _find_supplier(t, seller):
        if is_bank:
            return _refuse(f"I can only help with the customers of {evidence.name(seller)}, their invoices and "
                           "getting paid early. Ask me about a customer, an invoice or an amount.")
        if not evidence.relationships(seller):
            return _refuse("I can only help with your own invoices: what you have to pay your suppliers and when, "
                           "and how you have paid them. Ask me about a supplier or your upcoming payments.")
        return _refuse("I can only help with your own invoices: your customers, getting paid early, and what you "
                       "owe your suppliers. Ask me about a customer, a supplier, an invoice or an amount.")
    return None


def _find_supplier(text: str, org: str) -> str | None:
    """A supplier of `org` (a company that invoices it) named in the question, or None."""
    t = text.lower()
    for sid, sname in scoring.suppliers_of(org).items():
        words = [w for w in re.findall(r"[a-z]+", sname.lower()) if len(w) > 3 and w not in ("magics", "services")]
        if sid in t or any(w in t for w in words):
            return sid
    return None


BILLS = re.compile(r"\b(owe|owed by me|bills?|suppliers?|to pay|i pay|must pay|have to pay|payments? (?:due|coming)|"
                   r"upcoming|waiting for (?:my )?approval|(?:have|need) to approve|next \d+ days)\b")
HOLDINGS = re.compile(r"\b(open e-?cheques?|my e-?cheques?|what do i hold|pieces? i hold)\b")


def _bills_reply(org: str, viewer: str, supplier: str | None) -> dict:
    res = run_tool("my_bills", {}, viewer, org)
    used = [{"tool": "my_bills", "args": {}, "result": res}]
    rows = [r for r in res["to_pay"] if not supplier or r["supplier_id"] == supplier]
    sups = [s for s in res["suppliers"] if not supplier or s["supplier_id"] == supplier]
    head = (f"**Your invoices from {scoring._org_name(supplier)}:**" if supplier else "**What you have to pay:**")
    lines = [head]
    if rows:
        lines += [f"- {r['invoice_number']} from {r['supplier_name']}: EUR {r['amount_cents'] / 100:,.2f}, "
                  f"due {date_text(r['due_date'])}, {r['status']}"
                  + (f", pay {r['pay_to']}" if r["status"] in ("to pay", "overdue") else "") for r in rows]
    else:
        lines.append("- Nothing open in PAYOTO right now.")
    if sups:
        lines += ["", "**How you have paid them (sample payment history):**"]
        lines += [f"- **{s['supplier_name']}**: {s['invoices']} invoices, {(s['on_time_share'] or 0):.0%} paid on "
                  f"time, {s['avg_days_late'] if s['avg_days_late'] is not None else 0} days late on average"
                  + (f", {s['overdue_invoices']} overdue now" if s["overdue_invoices"] else "") for s in sups]
    advice = ("Pay on the due date: each on-time payment keeps your record strong."
              if rows else "Nothing to pay right now.")
    return {"reply": f"**Advice:** {advice}\n\n" + "\n".join(lines) +
                     "\n\n_History is synthetic demo data. This is guidance, not a bank decision._",
            "evidence": used, "mode": "rules"}


def date_text(iso: str) -> str:
    from datetime import date
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b %Y}"


def suggestions(viewer: str, seller: str | None = None) -> list[str]:
    """Question chips for the advisor, for the caller's own role, naming only its own counterparties."""
    org = store.orgs.get(viewer, {})
    if org.get("kind") == "bank":
        return ["Would financing a €5,000 invoice to Fresh Market, due in 60 days, be worth it?",
                "Which customers of this seller look risky, and why?",
                "Compare City Services and Fresh Market as payers."]
    customers = evidence.relationships(viewer)
    suppliers = [s["supplier_name"] for s in scoring.my_bills(viewer)["suppliers"]] or sorted(scoring.suppliers_of(viewer).values())
    out = []
    if customers:
        top = customers[0]["buyer_name"]
        out += ["Which of my customers are safest to give credit to?",
                f"Should I get paid early on an €8,000 invoice to {top} due in 60 days?"]
        if len(customers) > 1:
            out.append(f"Is it worth giving {customers[-1]['buyer_name']} more credit?")
    if suppliers:
        out += ["What do I have to pay in the next 30 days?", f"How have I paid {suppliers[0]}?"]
    if not customers:
        out.append("Which invoices are waiting for my approval?")
    return out[:5]


def _rules(history: list[dict], viewer: str, seller: str | None) -> dict:
    text = history[-1]["content"]
    followup = len(history) > 1 and bool(re.search(r"\b(they|them|their|it|that|this|he|she|her|him|what about|and)\b", text, re.I))
    seller = _seller(viewer, {}, seller)
    refused = _scope_check(text, viewer, seller, followup)
    if refused:
        return refused
    is_bank = store.orgs.get(viewer, {}).get("kind") == "bank"
    used = []
    t = text.lower()
    buyer = _find_buyer(text, seller)
    if not buyer and faq.is_help(text):
        hits = faq.search(text, 1)
        used.append({"tool": "how_payoto_works", "args": {"question": text}, "result": {"entries": hits}})
        return {"reply": "\n\n".join(f"**{e['question']}** {e['answer']}" for e in hits)
                or "I don't have a help entry for that. Ask me how PAYOTO, e-cheques or early payment work.",
                "evidence": used, "mode": "rules"}
    if not buyer and followup:
        # A follow-up: keep the customer from the last question that named one.
        buyer = next((b for m in reversed(history[:-1]) if m["role"] == "user"
                      for b in [_find_buyer(m["content"], seller)] if b), None)
    has_customers = bool(evidence.relationships(seller))
    supplier = None if buyer else _find_supplier(text, seller)
    if HOLDINGS.search(t):
        res = run_tool("my_open_invoices", {}, viewer, seller)
        rows = res["open_invoices"]
        lines = [f"- EUR {i['amount_cents'] / 100:,.2f} from {i['buyer_name']}, due {date_text(i['due_date'])}"
                 for i in rows] or ["- You hold no open e-cheques right now."]
        return {"reply": "**Your open e-cheques:**\n" + "\n".join(lines),
                "evidence": [{"tool": "my_open_invoices", "args": {}, "result": res}], "mode": "rules"}
    if supplier or (not buyer and (BILLS.search(t) or not has_customers)):
        return _bills_reply(seller, viewer, supplier)
    if not buyer:
        res = run_tool("list_customers", {}, viewer, seller)
        used.append({"tool": "list_customers", "args": {}, "result": res})
        lines = [f"- **{c['buyer_name']}**: {c['invoices']} invoices, {(c['on_time_share'] or 0):.0%} of them on time, "
                 f"{c['late_days']['avg_days_late']} days late on average ({c['late_days']['window']}, "
                 f"{'all suppliers' if c['late_days'].get('scope') == 'payments to all suppliers' else 'your invoices'}), "
                 f"{c['late_risk']['text']}" for c in res["customers"]]
        head = (f"**Customers of {evidence.name(seller)}, from the invoices from {evidence.name(seller)} "
                "(synthetic history):**" if is_bank else "**Your customers (synthetic history):**")
        return {"reply": "**Advice:** name a customer (and an amount) and I will score it.\n\n" + head + "\n"
                         + "\n".join(lines), "evidence": used, "mode": "rules"}
    a = run_tool("assess_customer", {"buyer_id": buyer}, viewer, seller)
    used.append({"tool": "assess_customer", "args": {"buyer_id": buyer}, "result": a})
    amount = re.search(r"(?:€|eur\s*)?(\d[\d,]*(?:\.\d+)?)\s*(k)?", text.lower())
    days = re.search(r"(\d+)\s*days", text.lower())
    reply = [f"**Score {a['score']}/100 ({a['band']}).** {a['summary']}", "", "**Based on:**"]
    reply += [f"- {f['factor']}: {f['value']} ({f['points']}/{f['weight']} points)" for f in a["factors"]]
    if amount:
        cents = int(float(amount.group(1).replace(",", "")) * (1000 if amount.group(2) else 1) * 100)
        d = int(days.group(1)) if days else (a["relationship"]["typical_terms_days"] or 30)
        o = run_tool("score_options", {"buyer_id": buyer, "amount_eur": cents / 100, "days_to_due": d}, viewer, seller)
        used.append({"tool": "score_options", "args": {"buyer_id": buyer, "amount_eur": cents / 100, "days_to_due": d},
                     "result": o})
        reply[0:0] = [f"**Advice:** {o['advice']['pick']}. {o['advice']['why']}", ""]
    elif (held := [i for i in scoring.open_invoices(seller) if i["buyer_id"] == buyer and i["days_to_due"] > 0]):
        # No amount asked: score the open e-cheque with this customer, so the numbers match its quote.
        i = min(held, key=lambda x: x["due_date"])
        args = {"buyer_id": buyer, "amount_eur": i["amount_cents"] / 100, "days_to_due": i["days_to_due"],
                "receivable_id": i["receivable_id"]}
        o = run_tool("score_options", args, viewer, seller)
        used.append({"tool": "score_options", "args": args, "result": o})
        reply[0:0] = [f"**Advice:** {o['advice']['pick']}. {o['advice']['why']}", ""]
    reply += ["", "_History is synthetic demo data. This is guidance, not a bank decision._"]
    return {"reply": "\n".join(reply), "evidence": used, "mode": "rules"}
