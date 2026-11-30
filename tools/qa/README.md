# QA scripts

Browser regression checks that drive the built frontend with Playwright.

- `home-bugs.mjs`: home-screen checks against a mock backend (start it first, see the header).
- `offers-and-owed.mjs`: starts its own small mock API and serves `frontend/dist`.

Build the frontend first: `cd frontend && npm ci && npm run build`.
Install the runner once: `npm i playwright-core && npx playwright-core install chromium`.

Environment variables:

- `PLAYWRIGHT`: path or module specifier for `playwright-core`. Default: `import("playwright-core")`.
- `CHROME`: path to a Chrome or Chromium binary. Default: the browser Playwright installed.

Run: `node tools/qa/home-bugs.mjs` (set `BASE` to the backend URL) or `node tools/qa/offers-and-owed.mjs` (set `PORT`).
