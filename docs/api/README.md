# API docs

| File | What |
|---|---|
| `openapi.json` | The PAYOTO API. Generated from the code: `cd backend && .venv/bin/python -m app.export_openapi` |
| `index.html` | Swagger page for it |

## Ways to open it

- With the backend running: http://localhost:8000/docs (live, with Try it out against your local server).
- Without the backend: `cd docs/api && python3 -m http.server 8090`, then http://localhost:8090. Browsers will not load the spec from a plain file, so the small server is needed.

Regenerate `openapi.json` whenever you change a route.

The Jinius calls PAYOTO makes are described in `docs/integrations/jinius-api-map.md`. Jinius's own
API documents are not redistributed here: see https://www.jinius.com.cy.
