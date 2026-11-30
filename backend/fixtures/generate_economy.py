"""Generate the SYNTHETIC sample economy that PAYOTO Nexus draws.

About 60 invented Cypriot companies trading with each other for a year, plus the companies of
the demo history (fixtures/history.json). Every invoice is built in the Jinius ERP v3 invoice shape
(same fields as generate_history.py), then summed into one edge per (seller, buyer) pair. Nexus only
needs the sums, so the full invoices are not written; `--invoices` writes them all if you want them,
and a small sample is always written next to this file so the shape can be checked.

Deterministic: seed 7. Needs numpy for the layouts (pip install numpy); nothing at runtime needs it.

    cd backend && py -3 fixtures/generate_economy.py
      -> frontend/public/nexus/economy.json     (what the site loads)
      -> backend/fixtures/economy-sample-invoices.json  (40 full Jinius-shaped invoices)

None of it is real: invented names, 99-prefix registration and VAT numbers, no real payments.
Sectors are assigned by this script, not read from Jinius. See docs/nexus.md.
"""
import argparse
import json
import math
import random
import uuid
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

SEED = 7
AS_OF = date(2026, 11, 26)
START = date(2025, 11, 27)
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "frontend" / "public" / "nexus" / "economy.json"
SAMPLE_OUT = HERE / "economy-sample-invoices.json"
HISTORY = HERE / "history.json"
N_COMPANIES = 60
N_LINKS = 150
EASTER = date(2026, 4, 12)

# The six companies of the live demo (backend/app/core/store.py ORGS). history.json also has three
# invented counterparties (dairy, packaging, canteen); they are sample companies like the rest.
LIVE = {"biz_bakery", "biz_mill", "biz_farmer", "biz_market", "biz_city", "biz_hotel"}

# key: (label, share of companies, name words, kind)
SECTORS = {
    "agriculture": ("Agriculture", 0.08, ["Farms", "Groves", "Orchards", "Vineyards", "Greenhouses", "Livestock"]),
    "food": ("Food & drink production", 0.09, ["Dairy", "Bakery", "Flour Mill", "Winery", "Olive Press", "Meats", "Halloumi", "Beverages"]),
    "manufacturing": ("Manufacturing", 0.07, ["Packaging", "Plastics", "Printing", "Furniture", "Metalworks", "Textiles"]),
    "materials": ("Building materials", 0.05, ["Building Supplies", "Quarries", "Timber", "Steel", "Ceramics", "Cement"]),
    "wholesale": ("Wholesale", 0.09, ["Wholesale", "Distributors", "Trading", "Imports", "Cash & Carry"]),
    "logistics": ("Logistics & shipping", 0.06, ["Logistics", "Freight", "Shipping", "Couriers", "Cold Chain", "Haulage"]),
    "retail": ("Retail", 0.13, ["Supermarket", "Mini Market", "Pharmacy", "Hardware", "Kiosk", "Butchers", "Greengrocer"]),
    "hospitality": ("Hotels & tourism", 0.08, ["Hotel", "Resort", "Holiday Apartments", "Boutique Hotel", "Tours"]),
    "foodservice": ("Restaurants & catering", 0.12, ["Taverna", "Restaurant", "Café", "Catering", "Meze House", "Bistro"]),
    "construction": ("Construction", 0.10, ["Builders", "Contractors", "Developers", "Electrical", "Plumbing", "Engineering"]),
    "professional": ("Professional services", 0.11, ["Accountants", "Consulting", "Legal", "IT Services", "Marketing", "Architects"]),
    "public": ("Public sector & utilities", 0.02, ["Municipality", "Water Board", "Community Council", "School Board", "Port Services"]),
}

# Who sells to whom: (seller sector, buyer sector) -> weight. A simple input-output picture of a small
# island economy: farms feed producers, producers and wholesalers feed shops, hotels and tavernas;
# materials feed builders; everyone buys services and transport. The loops (hotels and tavernas cater
# for builders and firms, firms advise farms) are what lets debts form circles.
FLOWS = {
    ("agriculture", "food"): 6, ("agriculture", "wholesale"): 3, ("agriculture", "foodservice"): 1.5,
    ("agriculture", "retail"): 1,
    ("food", "wholesale"): 4, ("food", "retail"): 5, ("food", "hospitality"): 3, ("food", "foodservice"): 4,
    ("wholesale", "retail"): 6, ("wholesale", "foodservice"): 4, ("wholesale", "hospitality"): 3,
    ("wholesale", "public"): 0.6,
    ("manufacturing", "food"): 3, ("manufacturing", "retail"): 2, ("manufacturing", "wholesale"): 2,
    ("manufacturing", "construction"): 1.5, ("manufacturing", "hospitality"): 1, ("manufacturing", "public"): 0.5,
    ("materials", "construction"): 7, ("materials", "manufacturing"): 1, ("materials", "agriculture"): 0.5,
    ("construction", "hospitality"): 2, ("construction", "public"): 2, ("construction", "retail"): 1,
    ("construction", "agriculture"): 0.6,
    ("logistics", "wholesale"): 3, ("logistics", "food"): 2, ("logistics", "retail"): 2,
    ("logistics", "manufacturing"): 2, ("logistics", "agriculture"): 1.2, ("logistics", "materials"): 1.2,
    ("logistics", "construction"): 1,
    ("hospitality", "professional"): 0.8, ("hospitality", "public"): 0.4,
    ("foodservice", "professional"): 1, ("foodservice", "construction"): 0.8, ("foodservice", "public"): 0.5,
    ("foodservice", "hospitality"): 0.6,
    ("retail", "foodservice"): 0.8, ("retail", "hospitality"): 0.5,
    ("public", "hospitality"): 0.3, ("public", "foodservice"): 0.3, ("public", "retail"): 0.3,
    ("public", "construction"): 0.3,
}
for b in SECTORS:
    if b != "professional":
        FLOWS[("professional", b)] = FLOWS.get(("professional", b), 0) + 1.4

# Typical invoice size in euros (median) by selling sector, and how often it invoices (days).
INVOICE_EUR = {"agriculture": 2600, "food": 1900, "manufacturing": 3200, "materials": 7800, "wholesale": 2900,
               "logistics": 1400, "retail": 600, "hospitality": 2200, "foodservice": 700, "construction": 14000,
               "professional": 1800, "public": 900}
EVERY_DAYS = {"agriculture": 14, "food": 7, "manufacturing": 30, "materials": 30, "wholesale": 7,
              "logistics": 14, "retail": 14, "hospitality": 30, "foodservice": 30, "construction": 30,
              "professional": 30, "public": 30}

# One line per sector: (code, description, unit (Jinius ERP enum), price, VAT)
ITEMS = {
    "agriculture": [("AGR-WHT", "Durum wheat, bulk", "Kilos", 0.31, "None"), ("AGR-POT", "Potatoes, 25 kg sacks", "Pieces", 11.5, "FivePercent"),
                    ("AGR-OLV", "Olives, bulk", "Kilos", 1.9, "None"), ("AGR-GRP", "Wine grapes", "Kilos", 0.85, "None")],
    "food": [("FD-HLM", "Halloumi, vacuum packed", "Kilos", 9.4, "FivePercent"), ("FD-BRD", "Village loaf, crate of 20", "Boxes", 17.6, "FivePercent"),
             ("FD-OIL", "Extra virgin olive oil 5 L", "Pieces", 38.0, "FivePercent"), ("FD-WIN", "House wine, case of 6", "Boxes", 42.0, "NineteenPercent")],
    "manufacturing": [("MF-PCK", "Food containers, case of 500", "Boxes", 54.0, "NineteenPercent"), ("MF-PRT", "Printed labels, roll", "Pieces", 26.0, "NineteenPercent"),
                      ("MF-FRN", "Outdoor chairs", "Pieces", 64.0, "NineteenPercent")],
    "materials": [("MT-CEM", "Cement, 25 kg bags", "Pieces", 6.9, "NineteenPercent"), ("MT-STL", "Rebar steel", "Kilos", 0.98, "NineteenPercent"),
                  ("MT-TIM", "Pine timber", "Metres", 4.4, "NineteenPercent"), ("MT-TIL", "Ceramic tiles", "Metres", 18.5, "NineteenPercent")],
    "wholesale": [("WH-DRY", "Dry goods, mixed pallet", "Pieces", 420.0, "FivePercent"), ("WH-CLN", "Cleaning supplies, case", "Boxes", 36.0, "NineteenPercent"),
                  ("WH-BEV", "Soft drinks, case of 24", "Boxes", 14.4, "NineteenPercent")],
    "logistics": [("LG-PAL", "Pallet delivery", "Pieces", 48.0, "NineteenPercent"), ("LG-CLD", "Cold-chain transport", "Hours", 62.0, "NineteenPercent"),
                  ("LG-CNT", "Container haulage, Limassol port", "Pieces", 380.0, "NineteenPercent")],
    "retail": [("RT-SUP", "Supplies on account", "Pieces", 22.0, "NineteenPercent"), ("RT-FRS", "Fresh produce on account", "Kilos", 2.1, "FivePercent")],
    "hospitality": [("HS-RMS", "Room nights, corporate rate", "Days", 95.0, "NinePercent"), ("HS-EVT", "Conference room and coffee", "Days", 640.0, "NinePercent")],
    "foodservice": [("FS-CAT", "Catering, per person", "Pieces", 18.0, "NinePercent"), ("FS-LNC", "Staff lunches", "Pieces", 9.5, "NinePercent")],
    "construction": [("CN-WRK", "Building works, stage payment", "Pieces", 4800.0, "NineteenPercent"), ("CN-ELC", "Electrical installation", "Hours", 38.0, "NineteenPercent"),
                     ("CN-RPR", "Repairs and maintenance", "Hours", 32.0, "NineteenPercent")],
    "professional": [("PS-ACC", "Accounting services, monthly", "Pieces", 450.0, "NineteenPercent"), ("PS-CNS", "Consulting", "Hours", 85.0, "NineteenPercent"),
                     ("PS-IT", "IT support", "Hours", 55.0, "NineteenPercent")],
    "public": [("PB-WTR", "Water and sewerage", "Pieces", 180.0, "NineteenPercent"), ("PB-REF", "Refuse collection fee", "Pieces", 95.0, "NineteenPercent")],
}
TAX = {"None": 0.0, "ThreePercent": 0.03, "FivePercent": 0.05, "NinePercent": 0.09, "NineteenPercent": 0.19}

# Town -> (district, postcode prefix, weight). Postcodes: 1-2 Nicosia, 3-4 Limassol, 5 Famagusta,
# 6-7 Larnaca, 8 Paphos.
TOWNS = {
    "Nicosia": ("Nicosia", "1", 30), "Strovolos": ("Nicosia", "2", 10), "Lakatamia": ("Nicosia", "2", 5),
    "Limassol": ("Limassol", "3", 24), "Germasogeia": ("Limassol", "4", 5), "Platres": ("Limassol", "4", 1),
    "Larnaca": ("Larnaca", "6", 13), "Aradippou": ("Larnaca", "7", 3), "Lefkara": ("Larnaca", "7", 1),
    "Paphos": ("Paphos", "8", 10), "Polis": ("Paphos", "8", 2),
    "Ayia Napa": ("Famagusta", "5", 3), "Paralimni": ("Famagusta", "5", 3),
}
PLACES = ["Troodos", "Akamas", "Kourion", "Lefkara", "Omodos", "Platres", "Pissouri", "Kyrenia Gate", "Mesaoria",
          "Salamis", "Amathus", "Kition", "Tamassos", "Marathasa", "Pitsilia", "Solea", "Tilliria", "Larnaca Bay",
          "Limassol Marina", "Paphos Harbour", "Coral Bay", "Cape Greco", "Konnos", "Fig Tree", "Golden Sands",
          "Old Town", "Seafront", "Olive Hill", "Carob Grove", "Cedar Valley", "Blue Lagoon", "Aphrodite",
          "Zenon", "Evagoras", "Onisilos", "Kinyras", "Halloumi Road", "Commandaria", "Lemon Tree", "Saltlake",
          "Kantara", "Stavrovouni", "Machairas", "Kykkos", "Prodromos", "Agros", "Kakopetria", "Tala", "Peyia"]
SURNAMES = ["Georgiou", "Christodoulou", "Ioannou", "Charalambous", "Constantinou", "Nicolaou", "Andreou",
            "Michael", "Pavlou", "Savva", "Demetriou", "Kyriacou", "Antoniou", "Panayiotou", "Hadjigeorgiou",
            "Stylianou", "Christou", "Theodorou", "Loizou", "Neophytou", "Petrou", "Sophocleous", "Evangelou",
            "Iacovou", "Kypriano", "Polycarpou", "Philippou", "Zacharia", "Mavrommatis", "Efthymiou",
            "Hadjipavlou", "Kallis", "Markou", "Onoufriou", "Vassiliou", "Achilleos", "Agathocleous", "Solomou"]

# How a buyer pays: (name, share, days late sampler)
PAYERS = [
    ("reliable", 0.52, lambda r, t: r.choices([-2, -1, 0, 0, 0, 1, 2, 3], k=1)[0]),
    ("slow", 0.26, lambda r, t: r.randint(4, 18)),
    ("drifting", 0.10, lambda r, t: round(2 + 40 * t) + r.randint(-3, 5)),   # later as the year goes on
    ("erratic", 0.12, lambda r, t: r.choices([r.randint(-1, 3), r.randint(10, 30), r.randint(40, 80)], [5, 3, 2])[0]),
]


def iso(d: date) -> str:
    return d.isoformat() + "T00:00:00Z"


def season(sector: str, d: date) -> float:
    if sector in ("hospitality", "foodservice"):
        return {5: 1.3, 6: 1.6, 7: 2.0, 8: 2.1, 9: 1.6, 10: 1.2}.get(d.month, 0.65)
    if sector == "agriculture":
        return {6: 1.7, 7: 1.5, 8: 1.3, 9: 1.2, 10: 1.1}.get(d.month, 0.8)
    if sector == "retail":
        return 1.45 if d.month == 12 or timedelta(days=-14) <= d - EASTER <= timedelta(days=1) else 1.0
    if sector == "construction":
        return 0.6 if d.month == 8 else 1.0
    return 1.0


class Rng(random.Random):
    def uuid(self) -> str:
        return str(uuid.UUID(int=self.getrandbits(128), version=4))


def make_companies(rng: Rng) -> list[dict]:
    """Invented companies: a sector, a town, a size (Pareto) and a payment habit each."""
    keys = list(SECTORS)
    weights = [SECTORS[k][1] for k in keys]
    towns = list(TOWNS)
    tw = [TOWNS[t][2] for t in towns]
    used, out = set(), []
    for i in range(N_COMPANIES):
        sector = rng.choices(keys, weights)[0]
        word = rng.choice(SECTORS[sector][2])
        for _ in range(40):
            style = rng.random()
            if style < 0.45:
                name = f"{rng.choice(PLACES)} {word}"
            elif style < 0.8:
                name = f"{rng.choice(SURNAMES)} {word}"
            elif style < 0.92:
                name = f"{rng.choice(SURNAMES)} & {rng.choice(SURNAMES)} {word}"
            else:
                name = f"{rng.choice(SURNAMES)} Bros {word}"
            if name not in used:
                break
        used.add(name)
        town = rng.choices(towns, tw)[0]
        district, pc, _ = TOWNS[town]
        size = (1 - rng.random()) ** (-1 / 1.25)  # Pareto: most small, a few very large
        if sector == "public":
            size *= 4
        payer = rng.choices([p[0] for p in PAYERS], [p[1] for p in PAYERS])[0]
        if size > 12 and payer == "reliable" and rng.random() < 0.45:
            payer = "slow"  # big buyers stretch their suppliers
        out.append({
            "id": f"s{i:04d}", "name": name + " Ltd", "sector": sector, "town": town, "district": district,
            "postcode": pc + f"{rng.randint(0, 999):03d}",
            "companyRegistrationNumber": f"HE99{i:05d}", "vatNumber": f"CY99{i:06d}X",
            "size": size, "payer": payer, "live": False,
        })
    return out


def make_links(rng: Rng, companies: list[dict]) -> list[tuple[int, int]]:
    """Trading pairs: sector pair by FLOWS, then companies by size (Chung-Lu), same town preferred."""
    by_sector = defaultdict(list)
    for i, c in enumerate(companies):
        by_sector[c["sector"]].append(i)
    cum = {}
    for s, idx in by_sector.items():
        w = np.array([companies[i]["size"] for i in idx])
        cum[s] = (np.array(idx), np.cumsum(w) / w.sum())
    pairs = list(FLOWS)
    pw = [FLOWS[p] * len(by_sector[p[0]]) ** 0.5 * len(by_sector[p[1]]) ** 0.5 for p in pairs]

    def pick(sector):
        idx, c = cum[sector]
        return int(idx[min(len(idx) - 1, int(np.searchsorted(c, rng.random())))])

    links, seen = [], set()
    while len(links) < N_LINKS:
        s_sec, b_sec = rng.choices(pairs, pw)[0]
        s = pick(s_sec)
        b = pick(b_sec)
        if rng.random() < 0.55:  # most trade is local: retry once for a buyer in the same district
            b2 = pick(b_sec)
            if companies[b2]["district"] == companies[s]["district"]:
                b = b2
        if s == b or (s, b) in seen:
            continue
        seen.add((s, b))
        links.append((s, b))
    # nobody left alone: every company gets at least one customer or supplier
    touched = {i for p in links for i in p}
    for i, c in enumerate(companies):
        if i in touched:
            continue
        outs = [p for p in pairs if p[0] == c["sector"]]
        s_sec, b_sec = rng.choices(outs, [FLOWS[p] for p in outs])[0]
        b = pick(b_sec)
        if b != i and (i, b) not in seen:
            seen.add((i, b))
            links.append((i, b))
    return links


def invoice(rng: Rng, seller: dict, buyer: dict, issue: date, number: str, amount: float, terms: int) -> dict:
    """One invoice in the Jinius ERP v3 shape (GET /v3/invoices/{id}), payments not yet decided."""
    items = rng.sample(ITEMS[seller["sector"]], k=min(len(ITEMS[seller["sector"]]), rng.choice([1, 1, 2, 3])))
    lines, net, vat = [], 0.0, 0.0
    for n, (code, desc, unit, price, tax) in enumerate(items):
        part = amount * (0.6 if n == 0 and len(items) > 1 else 1 / len(items))
        qty = max(1, round(part / price))
        total = round(qty * price, 2)
        t = round(total * TAX[tax], 2)
        net, vat = net + total, vat + t
        lines.append({"code": code, "description": desc, "quantity": qty, "unit": unit, "price": price,
                      "discountPercentage": 0, "discount": 0, "taxPercentage": tax, "taxAmount": t,
                      "lineTotal": total})
    due = issue + timedelta(days=terms)
    return {
        "id": rng.uuid(), "documentNumber": number, "currency": "EUR", "status": None,
        "issueDate": iso(issue), "dueDate": iso(due), "description": f"{SECTORS[seller['sector']][0]} supply",
        "issuerVatNumber": seller["vatNumber"], "issuerCompanyRegistrationNumber": seller["companyRegistrationNumber"],
        "recipientVatNumber": buyer["vatNumber"], "recipientCompanyRegistrationNumber": buyer["companyRegistrationNumber"],
        "issuerOrgId": seller["id"], "recipientOrgId": buyer["id"],
        "lineItems": lines, "net": round(net, 2), "vatAmount": round(vat, 2), "totalAmount": round(net + vat, 2),
        "discount": 0, "initial": round(net + vat, 2), "payments": [], "supportingFilesIds": [],
    }


def settle(rng: Rng, inv: dict, payer: str) -> None:
    issue = date.fromisoformat(inv["issueDate"][:10])
    due = date.fromisoformat(inv["dueDate"][:10])
    t = (due - START).days / (AS_OF - START).days
    late = dict((p[0], p[2]) for p in PAYERS)[payer](rng, max(0.0, min(1.0, t)))
    paid = due + timedelta(days=late)
    total = inv["totalAmount"]
    if paid <= AS_OF:
        inv["payments"] = [{"kind": "Manual", "id": rng.uuid(), "amount": total, "currency": "EUR",
                            "status": "Completed", "invoicePaymentDate": iso(max(paid, issue)), "comments": ""}]
        inv["status"] = "Paid"
    else:
        inv["status"] = "WaitingApproval" if (AS_OF - issue).days < 4 else "Approved"


# Economy-wide sums for the side panel's charts, filled by edge_from_invoices.
ACC = {"billed": defaultdict(float), "late": defaultdict(float), "paid": defaultdict(float),
       "ageing": {"1-30": 0.0, "31-60": 0.0, "61-90": 0.0, "90+": 0.0}}


def edge_from_invoices(invs: list[dict]) -> dict:
    vol = open_ = overdue = 0.0
    late_w = late_sum = 0.0
    for inv in invs:
        total = inv["totalAmount"]
        vol += total
        due = date.fromisoformat(inv["dueDate"][:10])
        ACC["billed"][inv["issueDate"][:7]] += total
        if inv["status"] == "Paid":
            paid = date.fromisoformat(inv["payments"][-1]["invoicePaymentDate"][:10])
            late_sum += max(0, (paid - due).days) * total
            late_w += total
            ACC["paid"][inv["dueDate"][:7]] += total
            if (paid - due).days > 7:  # over a week late
                ACC["late"][inv["dueDate"][:7]] += total
        elif inv["status"] == "Approved":
            open_ += total
            if due < AS_OF:
                overdue += total
                days = (AS_OF - due).days
                ACC["ageing"]["1-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"] += total
    return {"n": len(invs), "vol": vol, "open": open_, "overdue": overdue,
            "late": (late_sum / late_w) if late_w else 0.0}


def history_edges() -> tuple[list[dict], dict]:
    """The demo history (fixtures/history.json) as companies and summed edges."""
    h = json.loads(HISTORY.read_text(encoding="utf-8"))
    sector = {"biz_market": "retail", "biz_city": "public", "biz_bakery": "food", "biz_mill": "food",
              "biz_farmer": "agriculture", "biz_dairy": "food", "biz_pack": "manufacturing",
              "biz_hotel": "hospitality", "biz_canteen": "foodservice"}
    town = {"biz_market": "Nicosia", "biz_city": "Nicosia", "biz_bakery": "Nicosia", "biz_mill": "Strovolos",
            "biz_farmer": "Lakatamia", "biz_dairy": "Platres", "biz_pack": "Aradippou", "biz_hotel": "Limassol",
            "biz_canteen": "Strovolos"}
    comps = []
    for c in h["companies"]:
        oid = c["orgId"]
        comps.append({"id": oid, "name": c["name"], "sector": sector[oid], "town": town[oid],
                      "district": TOWNS[town[oid]][0], "postcode": TOWNS[town[oid]][1] + "000",
                      "companyRegistrationNumber": c["companyRegistrationNumber"], "vatNumber": c["vatNumber"],
                      "size": 30.0 if oid in ("biz_market", "biz_city", "biz_hotel") else 8.0,
                      "payer": "history", "live": oid in LIVE})
    groups = defaultdict(list)
    for inv in h["invoices"]:
        groups[(inv["issuerOrgId"], inv["recipientOrgId"])].append(inv)
    return comps, {k: edge_from_invoices(v) for k, v in groups.items()}


def find_circles(nodes: int, edges: list[dict], max_len: int = 6) -> tuple[list[dict], float]:
    """Greedy netting of open debts in loops, the same idea as app/core/clearing.py: find a loop of
    unpaid invoices (each company owes the next), cancel the smallest amount round it, repeat."""
    owed = defaultdict(dict)  # debtor -> creditor -> euros open
    for e in edges:
        if e["open"] > 0:
            owed[e["t"]][e["s"]] = owed[e["t"]].get(e["s"], 0) + e["open"]
    circles, total = [], 0.0

    def loop_from(start):
        stack = [(start, [start])]
        while stack:
            node, path = stack.pop()
            for nxt, amt in sorted(owed[node].items(), key=lambda kv: -kv[1]):
                if amt < 1:
                    continue
                if nxt == start and len(path) >= 3:
                    return path
                if nxt not in path and len(path) < max_len and nxt > start:
                    stack.append((nxt, path + [nxt]))
        return None

    for start in range(nodes):
        tries = 0
        while tries < 6:
            tries += 1
            path = loop_from(start)
            if not path:
                break
            pairs = list(zip(path, path[1:] + path[:1]))
            amount = min(owed[a][b] for a, b in pairs)
            for a, b in pairs:
                owed[a][b] -= amount
            total += amount * len(pairs)
            circles.append({"members": path, "amount": round(amount, 2)})
    circles.sort(key=lambda c: -c["amount"] * len(c["members"]))
    return circles, total


def atlas_layout(rng: Rng, companies: list[dict], edges: list[dict], order: list[str]) -> np.ndarray:
    """Clusters: each sector is a cloud, placed where its trade pulls it (a small force layout of the 12
    sectors by money between them). Inside a sector, companies group by district, lean towards the
    sector they trade with most, and spread more the smaller they are."""
    nprng = np.random.default_rng(SEED)
    k = len(order)
    si = {s: i for i, s in enumerate(order)}
    flow = np.zeros((k, k))
    for e in edges:
        a, b = si[companies[e["s"]]["sector"]], si[companies[e["t"]]["sector"]]
        if a != b:
            flow[a, b] += e["vol"]
            flow[b, a] += e["vol"]
    flow /= flow.max()
    count = np.array([sum(1 for c in companies if c["sector"] == s) for s in order], dtype=float)
    rad = 0.16 * np.sqrt(count / count.max()) + 0.05
    ang = np.linspace(0, 2 * np.pi, k, endpoint=False)
    cen = np.stack([np.cos(ang), np.sin(ang)], 1) * 0.9
    for _ in range(600):  # sectors: pulled together by trade, pushed apart by size
        d = cen[:, None, :] - cen[None, :, :]
        dist = np.sqrt((d ** 2).sum(-1)) + np.eye(k)
        need = (rad[:, None] + rad[None, :]) * 1.9
        push = np.clip(need - dist, 0, None) / dist
        f = (d * push[:, :, None]).sum(1) * 0.5
        f -= (d * (flow * 0.004)[:, :, None]).sum(1)
        f -= cen * 0.003
        cen += f
    cen -= cen.mean(0)
    # where each company leans: the sectors it trades with, by volume
    lean = np.zeros((len(companies), 2))
    wsum = np.zeros(len(companies))
    for e in edges:
        a, b = e["s"], e["t"]
        ca, cb = cen[si[companies[a]["sector"]]], cen[si[companies[b]["sector"]]]
        w = math.log1p(e["vol"])
        lean[a] += (cb - ca) * w; wsum[a] += w
        lean[b] += (ca - cb) * w; wsum[b] += w
    lean /= np.maximum(wsum, 1)[:, None]
    districts = sorted({c["district"] for c in companies})
    pos = np.zeros((len(companies), 2))
    for i, c in enumerate(companies):
        s = si[c["sector"]]
        da = 2 * np.pi * districts.index(c["district"]) / len(districts) + s
        sub = np.array([np.cos(da), np.sin(da)]) * rad[s] * 0.55
        spread = rad[s] * (0.32 + 0.25 / (1 + c["size"] / 4))
        pos[i] = cen[s] + sub + lean[i] * 0.14 + nprng.normal(0, spread, 2)
    pos -= pos.mean(0)
    pos /= np.abs(pos).max()
    return pos


NAME_FONT = (16, 13, 11)  # world units on the 1000-wide name page: top 20, top 80, the rest


def names_layout(rng: Rng, companies: list[dict], stats: list[dict]) -> np.ndarray:
    """Every name placed by two measures from its invoices: x = where it sits in the chain (mostly buys,
    0, or mostly sells, 1), y = how late it pays its own bills. Both spread by rank (order kept), then
    each name, biggest first, moves to the nearest free spot so all of them can be shown at once."""
    n = len(companies)
    xs = np.zeros(n)
    ys = np.zeros(n)
    for i, s in enumerate(stats):
        tot = s["sales"] + s["purchases"]
        xs[i] = s["sales"] / tot if tot else 0.5
        ys[i] = math.sqrt(min(60.0, s["pays_late"]) / 60.0)
    nprng = np.random.default_rng(SEED + 1)
    xs = (np.argsort(np.argsort(xs + nprng.normal(0, 0.01, n))) + 0.5) / n
    ys = (np.argsort(np.argsort(ys + nprng.normal(0, 0.01, n))) + 0.5) / n
    W, H = 1000.0, 640.0
    order = sorted(range(n), key=lambda i: -(stats[i]["sales"] + stats[i]["purchases"]))
    placed: list[tuple] = []
    out = np.zeros((n, 2))
    for rank, i in enumerate(order):
        fs = NAME_FONT[0] if rank < 20 else NAME_FONT[1] if rank < 80 else NAME_FONT[2]
        w = (len(companies[i]["name"]) - 4) * fs * 0.6 + 10
        h = fs * 1.5
        x0, y0 = xs[i] * W, ys[i] * H
        best = (x0, y0)
        for step in range(400):  # spiral outwards until the box is free
            a = step * 0.7
            r = 2.2 * math.sqrt(step) * h
            x, y = x0 + math.cos(a) * r * 1.6, y0 + math.sin(a) * r
            if not any(abs(x - px) * 2 < w + pw and abs(y - py) * 2 < h + ph for px, py, pw, ph in placed):
                best = (x, y)
                break
        placed.append((best[0], best[1], w, h))
        out[i] = (best[0] / W, best[1] / H)
    return out


def build(write_invoices: Path | None = None) -> tuple[dict, list[dict]]:
    rng = Rng(SEED)
    companies = make_companies(rng)
    links = make_links(rng, companies)
    seq = defaultdict(int)
    edges, sample = [], []
    inv_file = write_invoices.open("w", encoding="utf-8") if write_invoices else None
    for s, b in links:
        seller, buyer = companies[s], companies[b]
        every = EVERY_DAYS[seller["sector"]]
        if rng.random() < 0.35:
            every *= 2  # occasional customer
        terms = 90 if buyer["sector"] == "public" else 60 if buyer["size"] > 10 else rng.choice([30, 30, 30, 45, 60])
        base = INVOICE_EUR[seller["sector"]] * math.exp(rng.gauss(0, 0.55))
        base *= min(4.0, (seller["size"] * buyer["size"]) ** 0.25)
        d = START + timedelta(days=rng.randint(0, every - 1))
        invs = []
        while d <= AS_OF:
            seq[s] += 1
            prefix = "".join(w[0] for w in seller["name"].split()[:3] if w[0].isalpha()).upper()
            amount = base * season(buyer["sector"], d) * rng.uniform(0.8, 1.2)
            inv = invoice(rng, seller, buyer, d, f"{prefix}-{d.year % 100}-{seq[s]:04d}", amount, terms)
            settle(rng, inv, buyer["payer"])
            invs.append(inv)
            if inv_file:
                inv_file.write(json.dumps(inv, ensure_ascii=False) + "\n")
            d += timedelta(days=every + rng.randint(-1, 1))
        if len(sample) < 40 and invs and rng.random() < 0.3:  # keep a few full invoices to check the shape
            sample.extend(invs[-1:])
        e = edge_from_invoices(invs)
        e.update(s=s, t=b, terms=terms)
        edges.append(e)
    if inv_file:
        inv_file.close()

    # the demo history's companies join the sample economy, with their own summed history
    hist_comps, hist_edges = history_edges()
    base_i = len(companies)
    index = {c["id"]: base_i + j for j, c in enumerate(hist_comps)}
    companies.extend(hist_comps)
    for (sid, bid), e in hist_edges.items():
        e.update(s=index[sid], t=index[bid], terms=60 if bid == "biz_market" else 30)
        edges.append(e)
    # and trade with a few sample companies, so they sit inside the network rather than beside it
    by_sector = defaultdict(list)
    for i, c in enumerate(companies[:base_i]):
        by_sector[c["sector"]].append(i)
    extra = [("biz_market", "food", "sell_to"), ("biz_market", "wholesale", "sell_to"), ("biz_market", "logistics", "sell_to"),
             ("biz_hotel", "food", "sell_to"), ("biz_hotel", "wholesale", "sell_to"), ("biz_hotel", "professional", "sell_to"),
             ("biz_city", "construction", "sell_to"), ("biz_city", "professional", "sell_to"),
             ("biz_bakery", "foodservice", "buy_from"), ("biz_bakery", "retail", "buy_from"), ("biz_bakery", "logistics", "sell_to"),
             ("biz_mill", "wholesale", "buy_from"), ("biz_mill", "logistics", "sell_to"),
             ("biz_farmer", "food", "buy_from"), ("biz_farmer", "materials", "sell_to")]
    for oid, sec, how in extra:
        for _ in range(1):
            other = rng.choice(by_sector[sec])
            # sell_to: the sample company sells to the demo company; buy_from: it buys from it
            s, t = (other, index[oid]) if how == "sell_to" else (index[oid], other)
            vol = INVOICE_EUR[companies[s]["sector"]] * rng.uniform(6, 14)
            open_ = vol * rng.uniform(0.05, 0.2)
            edges.append({"s": s, "t": t, "n": rng.randint(6, 14), "vol": vol, "open": open_,
                          "overdue": open_ * rng.choice([0, 0, 0.3]), "late": rng.uniform(0, 8), "terms": 30})

    n = len(companies)
    stats = [{"sales": 0.0, "purchases": 0.0, "receivable": 0.0, "payable": 0.0, "overdue_in": 0.0,
              "overdue_out": 0.0, "lw": 0.0, "ls": 0.0, "customers": 0, "suppliers": 0} for _ in range(n)]
    for e in edges:
        a, b = stats[e["s"]], stats[e["t"]]
        a["sales"] += e["vol"]; a["receivable"] += e["open"]; a["overdue_in"] += e["overdue"]; a["customers"] += 1
        b["purchases"] += e["vol"]; b["payable"] += e["open"]; b["overdue_out"] += e["overdue"]; b["suppliers"] += 1
        b["ls"] += e["late"] * e["vol"]; b["lw"] += e["vol"]
    for s in stats:
        s["pays_late"] = s["ls"] / s["lw"] if s["lw"] else 0.0

    circles, cleared = find_circles(n, edges)
    in_circle = defaultdict(float)
    for c in circles:
        for m in c["members"]:
            in_circle[m] += c["amount"]

    # sectors, in chain order (upstream first), for the orbit and the atlas
    order = ["agriculture", "materials", "manufacturing", "food", "logistics", "wholesale", "construction",
             "professional", "retail", "foodservice", "hospitality", "public"]
    atlas = atlas_layout(rng, companies, edges, order)
    names = names_layout(rng, companies, stats)

    r = lambda x: round(float(x))  # noqa: E731  euros, whole
    nodes = []
    for i, c in enumerate(companies):
        s = stats[i]
        nodes.append({
            "id": c["id"], "name": c["name"], "sector": c["sector"], "town": c["town"], "district": c["district"],
            "live": c["live"], "payer": c["payer"],
            "sales": r(s["sales"]), "purchases": r(s["purchases"]), "receivable": r(s["receivable"]),
            "payable": r(s["payable"]), "overdue_in": r(s["overdue_in"]), "overdue_out": r(s["overdue_out"]),
            "pays_late": round(s["pays_late"], 1), "customers": s["customers"], "suppliers": s["suppliers"],
            "circle": r(in_circle.get(i, 0)),
            "ax": round(float(atlas[i, 0]), 4), "ay": round(float(atlas[i, 1]), 4),
            "nx": round(float(names[i, 0]), 4), "ny": round(float(names[i, 1]), 4),
        })
    open_total = sum(e["open"] for e in edges)
    data = {
        "synthetic": True,
        "generated_by": "backend/fixtures/generate_economy.py",
        "seed": SEED, "as_of": AS_OF.isoformat(), "from": START.isoformat(),
        "note": "SAMPLE data: invented companies and invoices in the Jinius ERP v3 shape. Sectors are assigned, not from Jinius.",
        "sectors": [{"key": k, "label": SECTORS[k][0]} for k in order],
        "nodes": nodes,
        # edges: [seller index, buyer index, invoices, volume €, open €, overdue €, avg days late, terms]
        "edges": [[e["s"], e["t"], e["n"], r(e["vol"]), r(e["open"]), r(e["overdue"]), round(e["late"], 1), e["terms"]]
                  for e in edges],
        "circles": [{"members": c["members"], "amount": r(c["amount"])} for c in circles[:300]],
        # for the side panel: billed per month (by issue date), share paid over a week late per month (by due date),
        # and what is overdue now by how long
        "monthly": [{"month": m, "billed": r(ACC["billed"][m]),
                     "late_share": round(ACC["late"][m] / ACC["paid"][m], 3) if ACC["paid"][m] else None}
                    for m in sorted(ACC["billed"]) if m > START.isoformat()[:7]],  # first month is only 4 days
        "ageing": {k: r(v) for k, v in ACC["ageing"].items()},
        "totals": {
            "companies": n, "links": len(edges), "invoices": sum(e["n"] for e in edges),
            "volume": r(sum(e["vol"] for e in edges)), "open": r(open_total),
            "overdue": r(sum(e["overdue"] for e in edges)), "cleared": r(cleared), "circles": len(circles),
        },
    }
    return data, sample


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--invoices", type=Path, help="also write every invoice, one JSON per line (large)")
    args = ap.parse_args()
    data, sample = build(args.invoices)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    SAMPLE_OUT.write_text(json.dumps({"synthetic": True, "generated_by": data["generated_by"], "seed": SEED,
                                      "note": data["note"], "invoices": sample}, indent=1, ensure_ascii=False) + "\n",
                          encoding="utf-8")
    t = data["totals"]
    print(f"{t['companies']} companies, {t['links']} links, {t['invoices']} invoices, "
          f"volume EUR {t['volume']:,}, open EUR {t['open']:,}, cleared in {t['circles']} circles EUR {t['cleared']:,}")
    print(f"wrote {args.out} ({args.out.stat().st_size // 1024} KB) and {SAMPLE_OUT.name}")


if __name__ == "__main__":
    main()
