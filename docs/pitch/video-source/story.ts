// The whole video, in order. Edit this file and re-render (npm run render): no need to run the
// demo again unless the app's screens change (then npm run capture).
//
// A beat is a text card or one captured phone screen (shot id from public/shots.json). If the shot
// has a tap target, the finger moves there and taps once `read` seconds have passed, and the next
// beat shows what came after. Shots you leave out (for example switching accounts) are not shown.
//   title, sub: the words on the left (kept until a later beat sets a new title)
//   who:        whose phone this is (the label above the title)
//   read:       seconds to look before the finger moves (default 0.5)
//   zoom:       { x, y, s } grow the phone toward a point of the screen (780x1688) at scale s

export type Card = { kind: "title" | "text" | "end" | "cheque" | "split" | "risk" | "options" | "circles"; kicker?: string; lines: string[]; note?: string;
  stats?: { big: string; small: string }[];
  bills?: { from: string; to: string; before: number; after: number }[] };   // circles: euros, who owes whom
export type Beat = {
  shot?: string;
  card?: Card;
  title?: string;
  sub?: string;
  who?: string;
  read?: number;
  fixed?: boolean;     // keep `read` as given (no minimum reading time)
  zoom?: { x: number; y: number; s: number };
};

const BAKERY = "Eleni's Bakery · small supplier";
const MARKET = "Magics Fresh Market · big buyer";
const MILL = "Stonegrind Flour · Eleni's flour mill";
const BANK = "Bank of Cyprus";

const RAW: Beat[] = [
  // About 1:45. Small businesses on a phone, the big buyer and the bank on a desktop.
  { card: { kind: "title", lines: ["payoto", "Get paid today, not in 60 days."] }, read: 1.4, fixed: true },

  { shot: "invoice", who: BAKERY, title: "Eleni sends an €8,000 e‑invoice.", sub: "Through Jinius." },
  { shot: "approve", who: MARKET, title: "The supermarket approves it." },
  { shot: "approved", title: "Now it has a promise date.", sub: "€8,000 on 28 Jan 2027." },
  { card: { kind: "cheque", lines: ["An invoice with a promise date"] }, read: 2.4 },
  { card: { kind: "options", kicker: "Whoever holds it has 3 options", lines: ["What can Eleni do with it?"],
    stats: [
      { big: "Wait", small: "Paid €8,000 in full on the promise date" },
      { big: "Pass it on", small: "Pay her own suppliers with it" },
      { big: "Paid today", small: "Bank of Cyprus pays now, for a small fee" },
    ] }, read: 4.2 },

  { shot: "otoAnswer", who: BAKERY, title: "She asks OTO, the AI advisor.", sub: "Its advice: Fresh Market pays on time." },
  { shot: "amount", title: "She splits it: €5,000 now.", sub: "€3,000 kept to pay her flour mill.", zoom: { x: 390, y: 1300, s: 1.15 } },
  { card: { kind: "split", kicker: "Splitting the promise", lines: ["One €8,000 promise, two pieces"] }, read: 3.4 },
  { shot: "offer", title: "€4,958.90 today. Fee: €41.10.", sub: "5% a year, priced on the supermarket." },
  { shot: "bankPay", who: BANK, title: "The bank sees why it's safe.", sub: "It pays Eleni today." },

  { shot: "pass", who: BAKERY, title: "She pays her mill with a €3,000 piece." },
  { shot: "accept", who: MILL, title: "The mill accepts it.", sub: "Same 3 options. It can get paid early too." },

  { card: { kind: "text", lines: ["60 days later"] }, read: 1.0 },
  { shot: "payNow", who: MARKET, title: "The supermarket pays €8,000 once.", sub: "Each holder gets its share." },
  { shot: "paid", title: "Everyone is settled.", sub: "Jinius marks the invoice paid." },

  // the app's debt-circle animation, with the demo's four bills (backend/app/core/demo_ops.py CIRCLE, live names)
  { card: { kind: "circles", kicker: "Also built in", lines: ["Debts in a loop clear by themselves"],
    bills: [
      { from: "Eleni", to: "Stonegrind", before: 2840, after: 760 },
      { from: "Stonegrind", to: "City", before: 1460, after: 0 },
      { from: "City", to: "Eleni", before: 1975, after: 515 },
      { from: "Stonegrind", to: "Eleni", before: 620, after: 0 },
    ] }, read: 5.6 },

  { card: { kind: "text", kicker: "And if", lines: ["the buyer does not pay?"] }, read: 1.3 },
  { shot: "notPaid", who: BANK, title: "The bank carries the loss.", sub: "On what it paid early. Eleni keeps her money." },
  { card: { kind: "risk", kicker: "Why the risk is low", lines: ["The bank lends on the big buyer"],
    stats: [
      { big: "Grade A", small: "trusted big buyers only" },
      { big: "€8,000", small: "used of a €500,000 buyer limit" },
      { big: "1.1%", small: "AI: chance of paying 30+ days late" },
      { big: "Lowest risk", small: "trade finance product (ICC)" },
    ],
    note: "A buyer that does not pay is suspended." }, read: 5.4 },

  { shot: "nexusAtlas", who: BANK, title: "Nexus: the bank's dashboard.", sub: "Who trades with whom.", read: 3.0, zoom: { x: 1100, y: 608, s: 1.08 } },
  { shot: "nexusNames", title: "Every company by name.", sub: "Who pays on time, who pays late.", read: 3.0, zoom: { x: 1100, y: 608, s: 1.08 } },

  { card: { kind: "end", lines: ["Wait, pass it on, or get paid today.", "One payment from the buyer."] }, read: 2.4 },
];

// Reading time: about 1.5 s plus about 3 words a second for what is on the left, so a first-time
// viewer can read every caption and still glance at the phone. Short tap-through beats keep a pause too.
const words = (t?: string) => (t ? t.split(/\s+/).filter(Boolean).length : 0);
export const STORY: Beat[] = RAW.map((b) => {
  if (b.card) {
    const w = b.card.lines.reduce((n, l) => n + words(l), 0) + words(b.card.note) + words(b.card.kicker);
    return { ...b, read: b.fixed ? b.read : Math.max(b.read ?? 0, 1.0 + w / 3.3) };
  }
  const w = words(b.title) + words(b.sub);
  return { ...b, read: w ? Math.max(b.read ?? 0, 1.0 + w / 3.6) : Math.max(b.read ?? 0, 0.6) };
});