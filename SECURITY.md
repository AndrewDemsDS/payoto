# Security

PAYOTO is a student hackathon prototype. Do not use it in production, with real customers, real
money or real personal data. It is built for the Jinius and Bank of Cyprus sandboxes only, and all
data in it is synthetic.

## Reporting a problem

Email hello@andreasincode.com with what you found and how to reproduce it. Please do not open a
public issue for a vulnerability. This is a volunteer project with no service level, but reports
are read.

## What the demo defaults are

- Mock mode (`BOC_MODE=mock`, `JINIUS_MODE=mock`) is the default for local runs. It makes no outside calls.
- In mock mode with `PAYOTO_OPEN_DEMO=1`, anyone can log in with no key and act as any company,
  the bank included (`X-Acting-As`). This is for local development only. Never set it on a hosted copy.
- In sandbox mode, demo login needs `PAYOTO_DEMO_ACCESS_KEY`, and tokens need `PAYOTO_SECRET_KEY`.
  Both come from environment variables and are never committed.
- `PAYOTO_DEMO_BANK=1` (default) lets demo login sign in as bank staff. Set it to `0` on any shared copy.
- `ENV=prod` turns demo login off.
- State is kept in memory, or in a local SQLite file if `PAYOTO_STATE_FILE` is set. There is no
  encryption at rest and no rate limiting beyond what the host gives you.
- No credentials are stored in this repository. If you find one, report it.
