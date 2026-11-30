"""OTO's help knowledge base: faq.md, one "## " heading per question. A small keyword search picks the
entries that match a question, for the how_payoto_works tool and the rule-based fallback."""
import re
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).with_name("faq.md")
STOP = set("a an and are as at be by can do does for from get how i if in is it me my of on or so the this "
           "to what when where which who why will with you your oto payoto".split())


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower().replace("e-cheque", "echeque"))
            if w not in STOP}


@lru_cache(maxsize=1)
def entries() -> list[dict]:
    out = []
    for block in FILE.read_text(encoding="utf-8").split("\n## ")[1:]:
        q, _, a = block.partition("\n")
        out.append({"question": q.strip(), "answer": " ".join(a.split())})
    return out


def search(query: str, k: int = 3) -> list[dict]:
    """Best-matching entries; words in the question heading count double."""
    want = _words(query)
    if not want:
        return entries()[:k]
    scored = []
    for i, e in enumerate(entries()):
        s = 2 * len(want & _words(e["question"])) + len(want & _words(e["answer"]))
        if s:
            scored.append((-s, i, e))
    return [e for _, _, e in sorted(scored)[:k]]


HELP_WORDS = re.compile(
    r"\b(how (does|do|is)|what (is|are|does)|explain|faq|help|who (are|built|made)|why)\b.*"
    r"|\b(payoto|oto|e-?cheque|debt circle|circle|jinius|programme|bank-approved|synthetic|due date)\b", re.I)


def is_help(text: str) -> bool:
    """A question about how PAYOTO or OTO works rather than about a customer or an invoice."""
    return bool(HELP_WORDS.search(text))
