# Night Ledger

A dark, quiet canvas where a whole economy is drawn as light. The graph is the page: it fills the screen edge to edge, and everything else (title, search, numbers, a detail card) floats above it in small dark glass panels. It should feel like looking at a city from a plane at night, then leaning in until you can read the street names.

Captured surfaces: three full-screen network maps (orbit, name scatter, cluster atlas) and the floating chrome around them. Applies to the Nexus analytics site only; the Business app keeps its own bright guide (`frontend/design.md`). Shared with Business: the brand colours and the logo.

## Defining decisions

1. **The graph is the canvas.** No page background shows except behind the graph. Chrome never pushes the graph aside; it floats over it with 16px margins.
2. **Light, not ink.** Nodes are glowing points (additive blend), edges are hairlines at 4 to 10% opacity. Brightness carries size and importance; colour carries the group.
3. **Names only where they earn it.** Labels appear on hubs first and on everyone else only as you zoom in. Hub labels are bold white with a dark halo.
4. **One small card answers "who is this?".** Hover or click shows one dark card: group label with a dot, the name in bold, then two or three label/value rows. Nothing else pops up.

## Composition

- Top-left: wordmark and the view switcher (pills). Top-centre: search pill. Top-right: the data badge ("Sample data") and a link back to Business.
- Bottom-left: the detail card when something is selected. Bottom-right: legend (group colours) and zoom buttons.
- A thin row of headline numbers sits under the top bar: label in small caps, value in heavy tabular figures. At most five.
- Phone: the top bar keeps wordmark and switcher; search folds into an icon; the number row scrolls sideways; the card becomes a bottom sheet.

## Visual vocabulary

| Role | Value | Usage | Basis |
|---|---|---|---|
| `--nx-canvas` | #05090b | Page and graph background | estimated (measured sources: #03080a, #090b10) |
| `--nx-panel` | rgba(14, 20, 23, 0.82) + 12px backdrop blur | Floating chrome, cards | estimated |
| `--nx-panel-solid` | #0e1417 | Panels where blur is unavailable | proposed |
| `--nx-line` | rgba(255,255,255,0.08) | Panel borders, orbit lines | estimated |
| `--nx-text` | #f4f7f8 | Primary text, hub labels | measured (near white) |
| `--nx-muted` | #8a979d | Labels, secondary rows | estimated |
| `--nx-accent` | #1ba2af (brand teal) | Active pill, focus, selected ring | brand |
| `--nx-accent-2` | #e85d51 (brand coral) | Overdue, debt-circle highlight | brand |
| `--nx-ring` | #c9f04f at 70% | Highlight rings around notable nodes | estimated (source lime), kept as a highlight only |
| Group colours | 10 saturated hues: teal #1ba2af, coral #e85d51, plum #b7558f, sun #f2d35b, sky #4aa8ff, mint #3ad6a0, violet #8b6cff, orange #ff9a3c, rose #ff5fa2, lime #a6e05a | One per sector cluster | proposed (sources use 20+ saturated hues) |

Type: one geometric sans with open counters, tabular figures for numbers. UI body 14px / 500; card name 18px / 800; headline values 22px / 800; labels 11px / 700 uppercase, tracked 0.08em. The serious wordmark ("NEXUS") is the same sans at 800, uppercase, tracked 0.32em.

Shape: panels radius 14px, pills fully round, hairline 1px borders, no drop shadows (glow only on graph nodes).

## Components

- **Hub tile (orbit view):** 34 to 44px round dark tile with a 1px light border and a white line icon; 12 to 40 satellite dots radiate on hairlines around it. A selected hub gets a lime or teal ring.
- **Orbit lines:** 4 to 6 concentric ellipses (width ≈ 1.9× height), hairline, slowly rotating hubs along them (one full turn in minutes, not seconds).
- **Name scatter:** each item is only its name, 10 to 15px by size, coloured by group; no dots. Hover lifts it to white.
- **Cluster atlas:** dots 1.5 to 6px with additive glow; group hubs labelled; faint edges coloured by the source node.
- **Pills:** 32px tall, 14px horizontal padding, panel fill, active = accent fill with dark text.

## Motion

- Idle drift on the orbit view only. Zoom and pan follow the pointer with easing ~200ms.
- Respect reduced motion: stop orbit drift, keep zoom instant.

## Limits

- Never a white page in Nexus. Never more than one card open.
- Sample data must stay visibly labelled (badge plus hollow nodes for sample companies, solid rings for live ones).
- Uncertain: exact source timings and label thresholds; values above are proposed defaults.
