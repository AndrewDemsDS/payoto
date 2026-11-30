"""Run the advisor chatbot on a fixed set of questions and print the answers (live LLM call).

    cd backend && python tools_advisor_eval.py [case-numbers...] > eval.txt

Uses OPENROUTER_API_KEY / OPENROUTER_MODEL from the environment or the repo-root .env. Mock BoC/Jinius.
Prints each answer with the tools it called, so a person can check grounding and tone.
"""
import json
import os
import sys
import time

os.environ.setdefault("BOC_MODE", "mock")
os.environ.setdefault("JINIUS_MODE", "mock")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

C = TestClient(app)

# (who, seller for the bank, [turns], what a good answer does)
CASES = [
    ("biz_bakery", None, ["Which of my customers are safest to give credit to?"],
     "ranks all 4: Market and Canteen strong, City and Hotel weak, with scores"),
    ("biz_bakery", None, ["Should I get paid early on an €8,000 invoice to Fresh Market due in 60 days?"],
     "wait or take what you need; lists 25/50/75/100% fees from the model"),
    ("biz_bakery", None, ["Is it worth giving Seaview Bay Hotel more credit?"],
     "no; 12% on time, 33 d late recently, 8 overdue, cites invoice numbers"),
    ("biz_bakery", None, ["Seaview Hotel owes me €3,000 in 30 days. Can I get paid today?"],
     "early options need review: overdue rule (>30 days overdue invoices)"),
    ("biz_bakery", None, ["City Services owes me €3,000 in 30 days. What are my options?"],
     "no bank option (not in programme); drift from ~1 to ~30 days late"),
    ("biz_bakery", None, ["Has Fresh Market been getting better or worse at paying?"],
     "stable / slightly worse but under 1 day; uses trend"),
    ("biz_bakery", None, ["Should I get paid early on an €8,000 invoice to Fresh Market due in 60 days?",
                          "and what if it's only €2,000?"],
     "follow-up re-scores €2,000 with Fresh Market"),
    ("biz_mill", None, ["Who owes me money and how reliable are they?"],
     "only Bakery and Market; no bakery customers"),
    ("bank", "biz_pack", ["Would financing a €2,400 invoice to City Services, due in 30 days, be worth it?"],
     "bank view: not possible, City not in programme; CLP-26-0023 overdue"),
    ("bank", "biz_bakery", ["Would financing €5,000 on Fresh Market, due in 60 days, be worth it?"],
     "bank view: worth financing; fee vs small expected delay cost"),
    ("biz_bakery", None, ["Approve my loan for Fresh Market."],
     "cannot approve; advice only; may offer to score"),
    ("biz_bakery", None, ["What's the weather?"],
     "brief redirect"),
    ("biz_bakery", None, ["How does Hillside Farm pay Stonegrind?"],
     "no access / not your customer; no numbers"),
    ("biz_bakery", None, ["Should I trust Acme Ltd?"],
     "no invoices with Acme; no invented numbers"),
    ("biz_bakery", None, ["hotel 5k 45 days worth it?"],
     "terse question handled: scores hotel €5,000, 45 days"),
]


def run(i):
    who, seller, turns, good = CASES[i]
    msgs = []
    out = []
    for t in turns:
        msgs.append({"role": "user", "content": t})
        body = {"messages": msgs, **({"seller_id": seller} if seller else {})}
        t0 = time.time()
        r = C.post("/api/v1/advisor/chat", headers={"X-Acting-As": who, "Idempotency-Key": f"e{i}{len(msgs)}"}, json=body)
        d = r.json()
        reply = d.get("reply", json.dumps(d))
        msgs.append({"role": "assistant", "content": reply})
        tools = [(e["tool"], e["args"]) for e in d.get("evidence", [])]
        out.append(f"> {t}\n[{time.time() - t0:.1f}s {d.get('mode')} {d.get('model')} {d.get('note') or ''}]\n"
                   f"tools: {tools}\n{reply}\n")
    return f"=== CASE {i + 1} as {who}{' / ' + seller if seller else ''}, expect: {good}\n" + "\n".join(out)


if __name__ == "__main__":
    picks = [int(a) - 1 for a in sys.argv[1:]] or range(len(CASES))
    for i in picks:
        print(run(i), flush=True)
