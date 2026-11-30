# PAYOTO Nexus

Nexus is PAYOTO's analytics dashboard for supply chains, businesses and sectors: who trades with whom,
who owes what and what is overdue, drawn two ways from one data model. It lives at `/nexus`.

The start page at `/` asks "Where would you like to go?" and offers two cards. Each card says what the
part is in one line, lists what you can do there, and has one button:
- **PAYOTO Business** (`/ui/`): "The app companies use" (send invoices, get paid early, pay
  suppliers with an e-cheque).
- **PAYOTO Nexus**: "The dashboard for the data in PAYOTO Business" (who trades with whom, who owes
  what and what is late, unpaid bills that cancel each other out). The card says it opens with
  sample companies and that Live shows the companies from the app.

## What you can do

The page has three parts:
- a solid top bar: view switch, search ("Find a company by name"), Sample / Live, and a link back to Business
- the numbers panel on the left
- the map in its own framed box on the right

One line at the top of the map says what you are looking at and what to do first, for example "Each dot
is a company. Colour is its sector, size is how much it trades. Click a dot to see who it trades with."
It goes away while a card is open.

Two views of the same data. Each view has at most three things to do.

| View | Looks like | What you can do |
|---|---|---|
| **Atlas** (opens first) | The network as glowing sector clusters with faint links, sector names on top. The biggest companies are named at the start (up to 20, as many as fit); the rest get names as you zoom in. | Click a company to see its links · **Find debt circles** (steps through the loops and shows how much each could cancel) · switch Sample / Live |
| **Names** | Every company is only its name, fading in one by one. Left to right: mostly buys → mostly sells. Top to bottom: pays its bills on time → pays late. Opens on the whole page. | Search · click a name to light up its trading partners · colour by sector or by how it pays |

**The card.** Clicking a company opens one card at the top right of the map (a sheet over the numbers on a
phone, so the map stays in view). If the card would cover the company you clicked, the map slides over.
The card names the line colours: green "sells to", yellow "buys from", coral "has an overdue bill". The
debt circle card uses the same spot. Escape closes either.

**On a phone** the search folds behind a magnifier button, the map takes the top 60% of the screen and
the hint shortens to "Tap a dot to see who it trades with."

**Empty states.** A search with no match says so. Hiding every sector says so and points at "Show all
sectors". Live with no e-cheques says "Nothing to show in Live yet" with a way back to the sample and a
link to the Business app. If the live read fails, the page says so and offers the sample.

**Side panel** (left, or the bottom half on a phone):
- the headline numbers
- what debt circles could clear
- billed per month (columns)
- owed to each sector now, with the overdue part (bars that double as the legend: click one to hide that
  sector, "Show all sectors" brings them back). The note under it says sectors are PAYOTO's own labels,
  not read from Jinius.
- overdue by how many days
- the share (by value) of bills paid over a week late, per month (line). The last two months are left out:
  many of their bills are not paid yet, so the line would dip for no real reason.

The panel head carries the "Sample data" badge at every screen size.

In Live mode it shows today's demo figures and what is owed to each company.

An Orbit view (sectors turning round a centre) was tried and removed to keep Nexus simple. The sample
economy started at 2,400 companies, then 389, and is now 69. Small enough that the whole supply chain
can be read at a glance.

**Small screens.** Nexus is made for a laptop or desktop. Under 900px wide, a short notice says
"Best on a bigger screen". It says Nexus works here, just a bit cramped, and has one button,
**Continue anyway**. That choice is kept on the device (`localStorage`, key
`payoto.nexus.smallScreenOk`), so the notice shows only once. Widening the window past 900px hides it
too. Escape closes it. Code: `frontend/src/nexus/SmallScreen.jsx`.

## How each map is laid out, and which names show

The rules are the same every time: positions come from the data file, and the names that show depend
only on zoom and size. Nothing is random in the browser.

**Size of a company** = what it sold plus what it bought in the 12 months. This ranks every company,
biggest first, and sets its dot size (area grows with money) and its name size.

**Atlas**
- *Where a sector sits:* the 12 sectors are placed by a small force layout. Sectors that trade a lot
  with each other pull together, and every sector pushes the others away in proportion to how many
  companies it has (`atlas_layout` in the generator).
- *Where a company sits:* round its sector's centre:
  - offset towards its district (so a sector's Nicosia companies sit together)
  - nudged towards the sector it trades with most
  - spread a little more when it is small
- *Sector names* show while you are zoomed out (fading out by 2.4× zoom) and take their space first.
  A sector name stays inside the box, and steps down or up a line if another sector name is in its way.
  In a phone-sized box they are a little smaller. They are hidden while a company or a circle is selected.
- *Company names:* the biggest first. At the starting zoom the 20 biggest are tried. The number grows
  with the square of the zoom: 80 at 2×, which is everyone in the sample. A name goes just above its dot;
  if that spot is taken (by a sector name or a bigger company) it goes just below; if that is taken too it
  waits until you zoom in enough for it to fit. On a 1366 px screen about 13 show at the start. The
  selected company and its partners always show. While a debt circle is open, only its own companies
  are named.
- *Hover:* the hover card only appears once you zoom in to 2.5x or more, for the same reason as
  in Names. Clicking always works. Touch has no hover: a tap selects. Only the selected company gets a ring.
- *Search* flies to the company at 2.6x, close enough for hover and wide enough to keep partners in view.
- *Live:* the six companies sit on an even ring, neighbours by sector, with a minimum dot size.

**Names**
- *Where a name sits:* two measures from its invoices:
  - x = share of its trade that is sales (left: mostly buys, right: mostly sells)
  - y = how late it pays its own bills, by value (top: on time, bottom: late)

  Each measure is spread by rank, so the page fills evenly and the order stays the same. Then the
  generator places names biggest first, and each moves along a spiral to the nearest spot where it
  covers no other name (`names_layout`).
- *Size of a name:* the top 20 companies big, the next 60 medium, the rest small, in page units, so names
  grow as you zoom.
- *Which names show:* on screen no name is smaller than 9.5 px. Names are drawn biggest first, and one
  that would cover a name already drawn waits until you zoom in enough for it to fit. With 69 companies
  that is nearly all of them at the start. The selected company and its trading partners always show.
- *Hover:* the hover card only appears once you zoom in to 2x or more; zoomed out, names sit close
  together and a card would flicker between them. Clicking always works.
- *Fade-in:* the 20 biggest appear first, then the rest in a scattered order, over 2.4 seconds (off if
  the device asks for reduced motion).

## Real vs sample

| | Sample economy (default) | Live |
|---|---|---|
| Source | `frontend/public/nexus/economy.json`, made by `backend/fixtures/generate_economy.py` (seed 7) | The running app: `GET /network`, `/bank/impact`, `/bank/overview`, `/bank/clearing`, read as the read-only bank analyst |
| Companies | 69: 60 invented, plus the 9 companies of `fixtures/history.json` (the six that are also in the live demo have cards that say "Demo company") | The 6 demo companies |
| Numbers | Sums of about 4,400 sample invoices over 12 months | Today's e-cheques in the demo |
| Label | "Sample data" badge in the top bar and in the panel head; each company card and each debt circle card says "Sample" or "Demo company" | "Live" badge |

Nothing in the sample economy is real: invented names, `HE99…` registration and `CY99…` VAT numbers
(the same 99 prefix rule as `generate_history.py`), and no real payments. **Sectors are assigned by the
generator, not read from Jinius.** The Jinius ERP API has no sector field. The portal API has
`industryOption`, which could fill it for real companies later. Towns map to districts by postcode prefix.

## How the sample economy is made

`backend/fixtures/generate_economy.py` is deterministic, takes a few seconds and needs numpy (only
for the layouts; nothing at runtime needs it).

1. **Companies.** Each gets a sector (12 sectors, weighted towards retail, restaurants, professional
   services and construction), a town, a size and a payment habit. Size follows a Pareto curve, so most
   companies are small and a few are hubs. Payment habits are reliable, slow, drifting (later as the
   year goes on) or erratic. Big buyers are more often slow.
2. **Who trades with whom.** A small input-output template:
   - farms → food producers → wholesalers → shops, hotels and tavernas
   - building materials → builders
   - transport and professional services → nearly everyone

   Companies within a sector pair are picked by size (Chung-Lu style), and trade is mostly local. The
   loops in the template (tavernas cater for builders and firms, firms advise farms) are what let debts
   form circles. The result is 180 trading pairs.
3. **Invoices.** For each pair, invoices are issued at the selling sector's usual rhythm (weekly for
   food, monthly for services), sized by sector and season (tourism, harvest, Christmas, Easter).
   - Every invoice is built in the **Jinius ERP v3 invoice shape**: `documentNumber`, issuer and recipient
     VAT and registration numbers, `lineItems` with the ERP unit enum and Jinius VAT rates (`FivePercent`,
     `NinePercent`, `NineteenPercent`, …), `net`, `vatAmount`, `totalAmount`, and `payments[]` with
     `invoicePaymentDate`.
   - Payment is decided by the buyer's habit. Statuses are `Paid`, `Approved` (open) or
     `WaitingApproval`, as at 26 Nov 2026.
   - `backend/fixtures/economy-sample-invoices.json` holds 40 full invoices so the shape can be checked.
     `--invoices <file>` writes every invoice as JSON lines.
4. **Sums.** Nexus only needs totals, so invoices are summed per pair. Each pair gets: invoice count,
   amount billed, open, overdue, average days late (weighted by value), and payment terms.
5. **Debt circles.** The same idea as `app/core/clearing.py`: find a loop of unpaid invoices where each
   company owes the next, cancel the smallest amount round it, and repeat. Loops are 3 to 6 companies
   long. This found 3 circles that could cancel €45k (the headline adds up the circle cards: €45,279) with no cash moving. In the sample nothing has been
   cancelled: the page says "could clear" and "comes off each bill", never "cleared".
6. **Layouts.**
   See "How each map is laid out" above. The name sizes in the generator (`NAME_FONT`) and the page
   (`FONT` in `Names.jsx`) must stay the same.
7. **Chart data.** Billed per month, the share (by value) of the bills due each month that were paid over
   a week late, and what is overdue now by age (1 to 30, 31 to 60, 61 to 90, 90+ days).

**Known gap.** Fifteen of the 180 trading pairs tie the demo companies to sample companies. Their
totals (145 invoices, about €545k billed, €64k open, €2,822 overdue) are drawn directly by the generator
instead of being summed from dated invoices. So the "Overdue, by how many days" bars add up to €2,822
less than the Overdue figure, and the monthly columns add up to less than the billed total (those pairs,
plus the first four days of the period, which fall in a thirteenth month that is not drawn). Building
those pairs through the same invoice loop would close the gap; it changes the data file, so it was left
for a separate change.

## Side panel numbers

| Sample | Live |
|---|---|
| Companies and trading links | Companies and e-cheques |
| Invoices in 12 months, amount billed | Owed now (open e-cheques) |
| Owed now (open invoices) | Overdue |
| Overdue, as a share of what is owed | Paid early, and the bank's fees (`/bank/impact`) |
| What debt circles could clear | Cleared in circles, and how much more is ready (`/bank/clearing`) |
| | Buyer limit used (`/bank/overview`) |

The company card shows what the company sold and bought, what is owed to it and what it owes, overdue
amounts, how late it pays, and money in debt circles. It shows nothing we can't add up from invoices.
"Pays its bills" only shows for a company that has suppliers, and says "on time" only when none of its
bills is overdue now. In Live, "Owed to it, overdue" counts the part of an overdue e-cheque the company
still holds itself, and "Its debt cleared in circles" counts its own bills only.

Money is shown in whole euros up to €99,999, then in thousands and millions, so the rows of one card can
be checked against each other. The bar lists in the side panel round to thousands from €10,000, because one
column there mixes small and large sums.

## What we left out on purpose

These were in the first plan and were cut as LARP or scope creep:

- **Contagion simulation.** It needs every company's bank balance; we have Bank of Cyprus balances
  only for the demo companies.
- **"Systemic importance" (PageRank).** On sample data it just finds the hubs the generator planted.
- **Approval time.** Jinius has no approval timestamp.
- **Cash-gap forecasts.**
- **Sector chord diagrams and seasonality heatmaps.** They would only show the generator's own template
  back to us.

## Files

| File | What |
|---|---|
| `frontend/nexus.html`, `frontend/src/nexus/` | The Nexus page: `NexusApp.jsx` (shell, cards), `Side.jsx` (numbers and charts), `Names.jsx`, `Atlas.jsx`, `Stage.jsx` (canvas pan and zoom), `data.js` (the model), `nexus.css` |
| `frontend/start.html`, `frontend/src/nexus/start.jsx` | The start page at `/` |
| `frontend/nexus-design/design.md` | The dark look, written down from three public network-map sites (the reference screenshots are not included; see `references/sources.md`) |
| `backend/fixtures/generate_economy.py` | The sample economy generator |
| `backend/app/main.py` | Serves `/` (start page) and `/nexus` from the built `frontend/dist` |

Regenerate after changing the generator:

```sh
cd backend && python fixtures/generate_economy.py
cd ../frontend && npm run build
```
