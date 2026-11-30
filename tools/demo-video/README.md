# Demo video

The pitch video is generated with code ([Remotion](https://www.remotion.dev/)), so changing it is quick.

| File | What it is |
| --- | --- |
| `src/story.ts` | The video in order: which screen, the caption, how long to look, where to zoom. Edit this. |
| `src/Demo.tsx` | How it is drawn: the phone on the teal background, the story on the left, a finger that taps, zoom, cards. |
| `capture.mjs` | Runs the demo once on the phone app (390x844) and saves every screen and the box of each thing tapped. |
| `public/shots/`, `public/shots.json` | What `capture.mjs` saved. |

## Change captions or timing

```sh
npm ci
npm run studio                 # live preview in the browser
npm run render                 # out/payoto-demo.mp4, about a minute
```

## The app's screens changed

Start a server in sandbox mode on a spare port with a neutral sticker address, then capture again:

```sh
cd backend
PAYOTO_PUBLIC_URL=https://payoto.example JINIUS_MODE=sandbox BOC_MODE=sandbox \
  PAYOTO_STATE_FILE=/tmp/payoto-capture.sqlite python -m uvicorn app.main:app --port 8099
cd ../tools/demo-video && BASE=http://localhost:8099 npm run capture
```

`PAYOTO_PUBLIC_URL` keeps the computer's network address out of the sticker QR code. Capturing makes real
sandbox invoices and payments. If a shot id changes, update `src/story.ts`.

Capture the Nexus dashboard shots (a mock-mode server is enough):

```sh
BASE=http://localhost:8099 npm run capture-nexus
```

Setup once: `npm ci && npx playwright-core install chromium`. The capture scripts use the Chromium that
Playwright installs; set `CHROME` to the path of another Chrome or Chromium to use that instead. Remotion
downloads its own headless browser on the first render; pass `--browser-executable=<path>` to
`npx remotion render` to use another.
