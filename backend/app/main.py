from app.shared.env import load_env

load_env()

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from app.core import persist  # noqa: E402
from app.bank.api import router as bank_router  # noqa: E402
from app.core.api import router  # noqa: E402
from app.core.state_api import router as state_router, save_after_mutation  # noqa: E402
from app.core.store import store  # noqa: E402
from app.shared.auth_api import router as auth_router  # noqa: E402
from app.integrations.api import router as integrations_router  # noqa: E402
from app.receipt.api import router as receipt_router  # noqa: E402
from app.shared.errors import AppError  # noqa: E402

DESCRIPTION = """
Supplier financing on Jinius. One approved invoice, several businesses funded, one settlement.

**Try it:** log in with `POST /api/v1/auth/demo-login` and paste the token into Authorize, or
pick a company in the `X-Acting-As` header. Then follow the hero story:
issue (bakery) → approve (market) → quote, confirm (bakery) → fund (bank) →
offer a piece to the mill → accept (mill) → settle (market).

Money is always whole cents. Errors look like `{"error": {"code", "message", "details"}}`.
"""

TAGS = [
    {"name": "Auth", "description": "Demo login. Get a token, then press Authorize."},
    {"name": "Companies", "description": "Who is who in the demo"},
    {"name": "Invoices", "description": "Issue and approve. Goes to Jinius in sandbox mode."},
    {"name": "Pieces", "description": "Who holds what, and passing pieces on"},
    {"name": "Financing", "description": "Quote, reserve and fund. Calls the decision model."},
    {"name": "Settlement", "description": "The buyer pays once"},
    {"name": "Receipt", "description": "Deliveries, NFC tag tap and receipt. A clean receipt issues the invoice."},
    {"name": "Events", "description": "Feed for live screens"},
    {"name": "Demo", "description": "Reset and demo clock"},
    {"name": "Bank", "description": "Bank (Nexus) screens. Only the bank company."},
    {"name": "Advisor", "description": "Assistant that explains, from past payments and the decision model, "
                                       "whether early payment looks worth it. Read-only, not a bank decision."},
]

app = FastAPI(title="PAYOTO API", version="0.1.0", description=DESCRIPTION, openapi_tags=TAGS)
app.include_router(router)
from app.core.demo_ops import router as demo_ops_router  # noqa: E402
app.include_router(demo_ops_router)
from app.programme.api import router as programme_router  # noqa: E402
app.include_router(programme_router)
app.include_router(state_router)
app.middleware("http")(save_after_mutation)
persist.load(store)  # restore saved demo state when PAYOTO_STATE_FILE is set
app.include_router(auth_router)
app.include_router(bank_router)
app.include_router(integrations_router)
app.include_router(receipt_router)
from app.advisor.api import router as advisor_router  # noqa: E402
app.include_router(advisor_router)
from app.core.credit_api import router as credit_router  # noqa: E402
app.include_router(credit_router)


@app.exception_handler(AppError)
async def app_error(_: Request, exc: AppError):
    return JSONResponse(status_code=exc.status,
                        content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}})


@app.get("/health", tags=["Demo"], summary="Up, and which Jinius mode")
def health():
    from app.adapters import boc, jinius
    from app.core.store import store
    import os
    demo_login = not (os.environ.get("ENV", "").lower() == "prod"
                      or os.environ.get("PAYOTO_DEMO_LOGIN", "").lower() == "off")
    return {"ok": True, "jinius_mode": jinius.mode(), "boc_mode": boc.mode(),
            "today": store.today().isoformat(), "demo_clock": store.clock is not None,
            "demo_login": demo_login}


# Serve the built frontend (npm run build in frontend/) at /ui, so the demo needs one process.
from pathlib import Path as _Path  # noqa: E402

from fastapi.responses import RedirectResponse as _Redirect  # noqa: E402
from fastapi.staticfiles import StaticFiles as _Static  # noqa: E402

import os as _os  # noqa: E402

# PAYOTO_UI_DIR lets a host (Azure App Service, Docker) put the built UI somewhere else.
_ui = _Path(_os.environ.get("PAYOTO_UI_DIR") or _Path(__file__).resolve().parents[2] / "frontend" / "dist")
if _ui.is_dir():
    app.mount("/ui", _Static(directory=_ui, html=True), name="ui")

    from fastapi.responses import FileResponse as _File  # noqa: E402

    @app.get("/", include_in_schema=False)
    def _root():
        """The start page: choose PAYOTO Business (/ui/) or PAYOTO Nexus (/nexus). Old builds without it
        go straight to the app."""
        page = _ui / "start.html"
        return _File(page) if page.is_file() else _Redirect("/ui/")

    @app.get("/nexus", include_in_schema=False)
    @app.get("/nexus/", include_in_schema=False)
    def _nexus():
        """PAYOTO Nexus: the network behind the app, drawn three ways (frontend/src/nexus)."""
        page = _ui / "nexus.html"
        return _File(page) if page.is_file() else _Redirect("/ui/")

    @app.get("/business/tap/{tag_ref}", include_in_schema=False)
    def _tap(tag_ref: str):
        """The URL written on the NFC tag. Opens the buyer's receiving page."""
        return _Redirect(f"/ui/?tap={tag_ref}")


# Extra UI builds side by side, for comparing designs on the same server and data: each
# frontend/dist-variants/<name>/ (a Vite build made with --base=/<name>/) is served at /<name>/.
# CI builds them from other branches (see .github/workflows/deploy-azure.yml, UI_VARIANTS).
import re as _re  # noqa: E402

_RESERVED = {"api", "ui", "docs", "redoc", "openapi.json", "health", "t", "business", "nexus"}
_variants = _ui.parent / "dist-variants"
if _variants.is_dir():
    for _v in sorted(_variants.iterdir()):
        if (_v / "index.html").is_file() and _re.fullmatch(r"[a-z0-9-]{1,30}", _v.name) and _v.name not in _RESERVED:
            app.mount(f"/{_v.name}", _Static(directory=_v, html=True), name=f"ui-{_v.name}")


@app.get("/teal", include_in_schema=False)
@app.get("/teal/{rest:path}", include_in_schema=False)
def _teal(request: Request, rest: str = ""):
    """The retired /teal/ build (it matched /ui/): old links and bookmarks land on /ui/, query kept."""
    q = request.url.query
    return _Redirect(f"/ui/{rest}" + (f"?{q}" if q else ""))


@app.get("/t/{sticker_id}", include_in_schema=False)
def _sticker(sticker_id: str):
    """The URL on a bank-issued sticker, written once: <base>/t/<id>. Sticker ids (8 letters/digits) are case-insensitive; other refs keep their case.
    Defined even without a built UI, so the link on a physical sticker never 404s here."""
    import re
    from urllib.parse import quote
    ref = sticker_id.strip()
    if re.fullmatch(r"[A-Za-z0-9]{8}", ref):  # sticker ids are case-insensitive; random tag refs are not
        ref = ref.upper()
    return _Redirect(f"/ui/?tap={quote(ref, safe='')}")


@app.get("/demo", include_in_schema=False)
def _demo():
    """The guided pitch demo: story guide, company switcher, presenter extras."""
    return _Redirect("/ui/?mode=demo")


@app.get("/app", include_in_schema=False)
def _real_app():
    """The real app: sign in as one company and see only its screens."""
    return _Redirect("/ui/?mode=real")
