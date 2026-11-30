# Running PAYOTO

## On your own machine (recommended)

Once, build the screens (the backend then serves them at `http://localhost:8000/ui/`):

```powershell
cd frontend; npm install; npm run build; cd ..
```

```powershell
.\tools\run-demo.ps1          # live: Bank of Cyprus + Jinius sandboxes, keys from the repo-root .env
.\tools\run-demo.ps1 -Mock    # same story, no outside calls
```

It opens the app. Check `GET /api/v1/demo/preflight` says `"ok": true` (in live mode it needs the bank
operator login). `--host 0.0.0.0` lets a phone on the same Wi-Fi reach this machine at `http://<machine-ip>:8000`
(for the NFC tap). If the Wi-Fi blocks that, use the phone's hotspot. The hosted copy below is
**not** a full demo: it has no screens and no tap page.

State is saved so a restart keeps the demo where it was: live in `backend/payoto-state.sqlite`, mock in
`backend/payoto-state-mock.sqlite`. The script puts the window's settings back when it stops.

## Before a demo, in this order

1. `GET  /api/v1/demo/preflight`: bank and jinius both `ok`.
2. Press **Start again** in the app: it starts the 7-step story with the €8,000 invoice already approved
   (`POST /api/v1/demo/scenario/approved`). `funded` jumps ahead; `fresh` / `start` are older start points.
3. Run the story once, then Start again.
4. If a sandbox is down: stop, start with `-Mock`, say so openly, and carry on.

Scenarios use the real rules. In live mode they create real Jinius invoices and real BoC sandbox
payments, with a time-stamped invoice number each run.

## Hosted copy (optional): Render, API only

`render.yaml` at the repo root describes one Docker web service built from `backend/`. It serves the
**API only**: the screens (`frontend/`) and the NFC tap page are not built into it, so it is not a full demo. Use it for API checks (Swagger at `/docs`). It runs in sandbox mode, so logins need
`PAYOTO_DEMO_ACCESS_KEY` set in the dashboard and sent as `access_key` to `/api/v1/auth/demo-login`.
Create it from the Render dashboard (New, Blueprint, this repo) and type the secrets into the
dashboard. They are marked `sync: false`, so they are never stored in the repo.
The free plan sleeps after inactivity: open `/health` a minute before you need it.

## Docker, anywhere

```bash
docker build -t payoto-backend backend
docker run -p 8000:8000 --env-file .env payoto-backend
```

## Azure (and any hosted copy): settings to check

Set these in the app's configuration. Values are never committed.

| Setting | Required value |
|---|---|
| `BOC_MODE` and `JINIUS_MODE` | `sandbox`. In mock mode the host is not protected. |
| `PAYOTO_OPEN_DEMO` | Unset (or not `1`). `1` lets anyone log in with no key and use the `X-Acting-As` header, which acts as any company, bank included. It only works in mock mode and is for local development. |
| `PAYOTO_SECRET_KEY` | A long random value. Without it the server refuses to sign tokens in sandbox mode. In local mock mode it makes a random key at start and logs one warning, so tokens stop working after a restart. Set it for any shared deployment. |
| `PAYOTO_DEMO_ACCESS_KEY` | A random value, shared only with the person running the demo. Needed for demo login in sandbox mode. |
| `PAYOTO_DEMO_BANK` | `1` (default) lets the demo login sign in as the bank operator and analyst, so the person running the demo can show the bank. Set `0` to refuse demo login as bank staff; the bank then signs in with staff accounts (`PAYOTO_STAFF_FILE`). |
| `PAYOTO_DEMO_LOGIN` | `off` turns demo login off for everyone. |
| `ENV` | `prod` turns demo login off and protects the host. |

`X-Acting-As` is refused unless `PAYOTO_OPEN_DEMO=1` is set and both modes are mock.
