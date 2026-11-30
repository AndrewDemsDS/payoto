# Warm Ping

A loud, friendly money app. One saturated brand colour floods the page, a deep ink surface holds the working content, and every amount is set huge in a heavy rounded sans. It should feel like getting a message from a friend, not a statement from a bank.

Captured from a consumer payment-request app (mobile product screens, public website, stats board), then remapped to a teal brand colour (#00989B). Surfaces: **product** (dashboards, lists, request detail, success) and **presentation** (stage/demo tiles). Desktop product layout is a proposed translation of the mobile evidence.

## Defining decisions

1. **Flood, then frame.** The canvas is the brand colour edge to edge. Working content sits on a deep ink panel or on solid colour cards placed on it. Never a pale grey admin page.
2. **The amount is the headline.** Money is the largest thing on any card: heavy weight, tight leading, sign prefix (`+ €5,00`). Titles come second, metadata third.
3. **Colour cards, one idea each.** Each item is a solid, saturated rounded card (coral, sunflower, pink, violet; never a hue close to the teal canvas) with date top-left, amount top-right, title, one-line subtitle, and an outlined status pill at the bottom.
4. **Pills everywhere, one round action.** Buttons and status chips are full pills. The single primary "create" action is a round floating button bottom-right.

## Composition and hierarchy

- Reading order on a card: date / amount → title → subtitle → status pill → actions. Amount sits right-aligned on the date row in list cards, or as a stand-alone hero number in detail views.
- A detail view stacks: back arrow, date, giant amount, title, subtitle, then a centred receipt/QR block, then a muted status line in uppercase letter-spaced caps.
- Success states are full-bleed brand colour, centred: avatar/illustration in a circle, "Done, thanks!"-style headline, one warm sentence.
- Lists: 12 to 16px gap between cards, no dividers. Group by day with a small muted label ("Yesterday").
- Desktop (proposed): left column holds the deep-ink app panel (max ~560px) with the card list; right column holds stat tiles and the active step. Stage tiles use the stats-board pattern: label, giant number, short caption.

## Visual vocabulary

| Role | Value | Usage | Basis |
|---|---|---|---|
| `--brand` | #00989B | Page canvas, hero, success screens | user-specified |
| `--brand-deep` | #007274 | Pressed brand, brand text on cream | proposed |
| `--ink` | #0E2A2D | Deep app panel, text on light | proposed (source deep navy, shifted to teal) |
| `--ink-2` | #1A3D41 | Cards on the ink panel | proposed |
| `--cream` | #FDF9EC | Light sections, receipt chips | measured |
| `--on-brand` | #FFFFFF | Text and outlines on colour | measured |
| `--card-sun` | #F6C21C | Card variant | estimated |
| `--card-pink` | #EE4F86 | Card variant | estimated |
| `--card-coral` | #E85D51 | Card variant (replaces cyan, which clashes with teal) | proposed |
| `--card-violet` | #5A55B0 | Card variant | estimated |
| `--ok` | #1E9E6A | Paid check, success | proposed |
| `--black` | #111111 | Primary pill on brand, logo | user-specified (logo black) |

Type: one rounded geometric sans (soft terminals, open counters), substitute **Nunito**. Display 64 to 130px / 900 / 0.95. Amount on card 28 to 32px / 800. Card title 22 to 26px / 800. Body 16 to 17px / 500 / 1.45. Labels 12 to 13px / 700, uppercase letter-spaced 0.06em for meta lines. Numbers use tabular figures.

Shape: cards 20 to 24px radius; large hero frames 48 to 64px; pills 999px. Shadow minimal: cards are flat colour; floating button gets `0 8px 24px rgba(0,0,0,.25)`.

Spacing: 8px base; card padding 20 to 24px; section gaps 32 to 48px.

## Components

- **Request card**: solid colour fill, white text. Row 1: date (13px, 600, 85% white) left, amount right. Title, subtitle. Bottom: outlined pill (1.5px white border, 13px) such as "1x paid", "Not paid yet", "Approved".
- **List row (ink mode)**: `--ink-2` fill, round 44px icon/emoji well on the left, title, status chip with a check, amount bottom-right.
- **Status chip**: pill, translucent dark fill (`rgba(0,0,0,.25)`) with a coloured dot or check; yellow clock for pending, green check for paid, red for overdue.
- **Primary button**: on brand canvas, black or white solid pill, 48 to 56px tall, 18px/800. On ink: brand-coloured pill. Secondary: transparent with 2px white outline.
- **Floating action**: 64px circle, `--ok` or `--black`, white plus, bottom-right.
- **Stat tile** (presentation): ink-violet or ink panel, label 15px, giant number 48 to 64px/900, caption; optional ring gauge in brand colour.
- **Segmented toggle**: pill track on ink, active segment filled with brand.

## Extension rules

- Keep: brand flood, giant amounts, solid colour cards, pills. Change freely: navigation labels, number of panes, card content.
- Rotate card colours by item, not by status; status lives in the pill.
- Failure mode: grey tables on white. Fix by putting rows inside the ink panel as cards.
- Failure mode: too many colours on one screen. Max three card hues visible together, plus brand.
- Accessibility: white on #00989B is about 3.5:1, so it's fine for large and bold text only. Body text on brand must be ≥18px bold or switch to `--ink`. Keep visible focus rings (3px white outline, 2px offset).

## Unknowns

Real motion, the desktop business dashboard, and exact source card hues are estimated. The teal flood is a user decision, not part of the source.

## Revision: white working surfaces (after detail review)

The first pass put dark panels and translucent chips on the teal and used four card hues. That looked muddy and loud. The rules that replace it:

- The teal is the **frame** only: page background, the hero, the "offer" box in a sheet and the success tick. Text set directly on teal is white and at least 18px/800.
- **White** carries all working content: the top bar (1px `#E3EEEE` line), stat chips, list panels, action cards ("Needs you"), sheets, the account menu and the phone tab bar.
- Quiet fills on white use mist `#EEF5F5` (tab track, quick picks, decision box, neutral avatars). Hover is `#F4F9F9`.
- Only **two card hues**, violet `#5A55B0` and sun `#F6C21C`, alternating by position. Coral and pink were dropped because they fight the teal.
- Lists are rows on white separated by 1px lines, not stacked dark tiles. Money in is `#13704A` and money out is ink. Format amounts as `+€2,400.00`.
- Status chips are tinted on white (ok `#E3F5EC`/`#13704A`, wait `#FFF3C4`/`#7A5A00`, bad `#FFE3E1`/`#B4231A`). On a colour card the chip is white with ink text.
- Primary buttons are black (`#111`). On a violet card the primary is white. Disabled is `#DCE8E8` with `#7F9799` text, not reduced opacity.
- Three radii: 28px (panels, sheets), 20px (cards, chips, menu), 14px (inputs, quick picks).
- Avatars use identity colours only in the account pill, the menu and the greeting. On lists and cards they go neutral.

## Revision: phone-first app (structure)

- The app always runs at phone width. On desktop the page shows it inside a phone frame (an iframe of `?frame=1`), next to a short pitch line, a QR code to open it on a phone, and a button to the supply-chain dashboard (`#network`, full width, desktop only).
- Demo flow: a "This is a demo" splash, then a "Who are you?" picker with three main accounts (small business, big buyer, bank) and the rest under "More accounts". Tapping your name in the top bar returns to the picker. `?mode=real` replaces this with Sign in with Jinius or bank staff.
- Every screen: one label, one big number, one line on the teal; then cards. Every card reads the same: who, a big amount, one sentence, one button.
- Top bar: teal (never white), black logo on the left; the bell (businesses) and the account pill on the right.
- Bottom tab bar: white pill, icon over label, active tab ink. Businesses: Home, OTO, Invoices, Activity. Bank: Home, OTO, Buyers, Accounts.
- OTO, the advisor: one chat column on a white card, user bubbles ink, OTO bubbles mist. Each answer shows its evidence cards first, then the text (frontend/src/oto/: score ring, monthly days-late bars with the 7-day line, option bars split into what you get and the fee, customer ranking). Cards draw themselves when they appear (numbers count up, bars grow) and respect reduced motion. The newest answer's cards are open, older ones fold to one line. The empty chat shows the customer ranking; tapping a customer asks about it.

## Revision: Jinius palette (supersedes the teal-page colours above)

Matches Jinius Business: a white page, Jinius teal as the accent, a coral primary button, plum and yellow as decoration.

| Role | Value | Usage |
|---|---|---|
| Page, top bar, sheets, panels | #FFFFFF, hairline #E3ECEE | All working surfaces; white cards get a 1px line and a soft shadow |
| Text | #2F3337, muted #5F6A73 | Body and numbers on white |
| Teal | #1BA2AF | Splash band, active tab, offer box, bars, large fills |
| Teal for small text | #0C707A | Hero label, links, secondary outline buttons |
| Teal card | #13838F | First card colour, white text |
| Plum | #9E4C7C | Second card colour, accent dot |
| Coral | #E85D51 (hover #D14A3E) | The one primary button per area: Get paid, Approve, New invoice, Supply-chain dashboard |
| Yellow | #F2D35B | Decorative dot and the bakery avatar only |

On a teal or plum card the primary button is white with dark text. The desktop stage carries three decorative dots (coral, yellow, plum) around the phone, like the Jinius hero.
