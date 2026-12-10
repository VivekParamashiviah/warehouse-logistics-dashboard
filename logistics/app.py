"""FastAPI app: sign-in pages, the board page, and the JSON API it calls.

Every route except /login, /auth/* and /healthz needs a signed-in @greenhouse.ca session.
"""
import logging
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from . import auth
from .config import load_settings
from .rights import can_read, can_write, role_for, valid_doc_id
from .store import Store, StoreError
from .transform import merge_runs

log = logging.getLogger("logistics")
STATIC = Path(__file__).resolve().parent.parent / "static"
settings = load_settings()

app = FastAPI(title="Warehouse & Logistics", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=settings.session_secret or secrets.token_hex(32),
                   session_cookie="ghlog", same_site="lax", https_only=True, max_age=12 * 3600)

_store: Store | None = None


def store() -> Store:
    global _store
    if _store is None:
        _store = Store(settings.supabase_url, settings.supabase_service_role_key)
    return _store


def _log_error(where: str, err: Exception) -> None:
    """Errors go to the Supabase sync_log table (and the server log)."""
    log.exception("%s failed", where)
    try:
        store().add_sync_log(ok=False, source="web", error=f"{where}: {type(err).__name__}: {err}"[:500])
    except Exception:  # never let logging break the request
        log.exception("could not write sync_log")


# ---------------------------------------------------------------- auth helpers
def current_user(request: Request) -> dict:
    u = request.session.get("user")
    if not u:
        raise HTTPException(status_code=401, detail="Sign in first")
    return u


def user_role(u: dict) -> str:
    try:
        editors = (store().get_doc("access", "editors") or {}).get("people") or {}
    except StoreError as e:
        _log_error("read editors", e)
        editors = {}
    return role_for(u["email"], settings.owner_emails, editors)


# ---------------------------------------------------------------- pages
@app.get("/healthz")
def healthz():
    return {"ok": True, "configured": not settings.missing()}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str = ""):
    html = (STATIC / "login.html").read_text(encoding="utf-8")
    msg = ""
    if error:
        from html import escape
        msg = f'<p class="err" role="alert">{escape(error[:300])}</p>'
    return HTMLResponse(html.replace("<!--ERROR-->", msg))


@app.get("/auth/start")
def auth_start(request: Request):
    if settings.missing():
        return RedirectResponse("/login?error=The+dashboard+is+not+set+up+yet.+Ask+IT.", status_code=302)
    flow = auth.start_flow(settings)
    request.session["flow"] = flow
    return RedirectResponse(flow["auth_uri"], status_code=302)


@app.get("/auth/callback")
def auth_callback(request: Request):
    flow = request.session.pop("flow", None)
    if not flow:
        return RedirectResponse("/login?error=Sign-in+expired.+Please+try+again.", status_code=302)
    try:
        u = auth.finish_flow(settings, flow, dict(request.query_params))
    except PermissionError as e:
        return RedirectResponse("/login?error=" + str(e).replace(" ", "+")[:200], status_code=302)
    except Exception as e:
        _log_error("sign-in", e)
        return RedirectResponse("/login?error=Sign-in+failed.+Please+try+again.", status_code=302)
    request.session.clear()
    request.session["user"] = u
    try:
        store().upsert_user(u["email"], u["name"], u["oid"])
    except StoreError as e:
        _log_error("save user", e)
    return RedirectResponse("/", status_code=302)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=302)


@app.get("/")
def board(request: Request):
    if not request.session.get("user"):
        return RedirectResponse("/login", status_code=302)
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/gh-runtime.js")
def runtime_js(u: dict = Depends(current_user)):
    return FileResponse(STATIC / "gh-runtime.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- API
@app.get("/api/me")
def me(u: dict = Depends(current_user)):
    return {"email": u["email"], "name": u["name"], "role": user_role(u)}


@app.get("/data/loads.json")
@app.get("/api/loads")
def loads(u: dict = Depends(current_user)):
    try:
        return JSONResponse(store().get_loads(), headers={"Cache-Control": "no-store"})
    except StoreError as e:
        _log_error("read trucks", e)
        raise HTTPException(status_code=503, detail="Could not load trucks")


@app.get("/api/docs/{collection}")
def list_docs(collection: str, u: dict = Depends(current_user)):
    if not can_read(collection, user_role(u)):
        raise HTTPException(status_code=403, detail="Not allowed")
    try:
        return store().list_docs(collection)
    except StoreError as e:
        _log_error(f"read {collection}", e)
        raise HTTPException(status_code=503, detail="Could not read")


@app.get("/api/docs/{collection}/{doc_id}")
def get_doc(collection: str, doc_id: str, u: dict = Depends(current_user)):
    if not valid_doc_id(doc_id) or not can_read(collection, user_role(u)):
        raise HTTPException(status_code=403, detail="Not allowed")
    try:
        data = store().get_doc(collection, doc_id)
        if collection == "meta" and doc_id == "sync":
            data = merge_runs(data, store().recent_sync_log(5))
    except StoreError as e:
        _log_error(f"read {collection}/{doc_id}", e)
        raise HTTPException(status_code=503, detail="Could not read")
    return {"exists": data is not None, "data": data}


@app.put("/api/docs/{collection}/{doc_id}")
async def put_doc(collection: str, doc_id: str, request: Request, u: dict = Depends(current_user)):
    if not valid_doc_id(doc_id) or not can_write(collection, user_role(u)):
        raise HTTPException(status_code=403, detail="Not allowed")
    if int(request.headers.get("content-length") or 0) > 200_000:
        raise HTTPException(status_code=413, detail="Too large")
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Bad document")
    try:
        store().put_doc(collection, doc_id, body, u["email"])
    except StoreError as e:
        _log_error(f"write {collection}/{doc_id}", e)
        raise HTTPException(status_code=503, detail="Could not save")
    return {"ok": True}


@app.delete("/api/docs/{collection}/{doc_id}")
def delete_doc(collection: str, doc_id: str, u: dict = Depends(current_user)):
    if not valid_doc_id(doc_id) or not can_write(collection, user_role(u)):
        raise HTTPException(status_code=403, detail="Not allowed")
    try:
        store().delete_doc(collection, doc_id)
    except StoreError as e:
        _log_error(f"delete {collection}/{doc_id}", e)
        raise HTTPException(status_code=503, detail="Could not delete")
    return {"ok": True}


@app.get("/api/sync_log")
def sync_log(u: dict = Depends(current_user)):
    try:
        return store().recent_sync_log(5)
    except StoreError as e:
        _log_error("read sync log", e)
        raise HTTPException(status_code=503, detail="Could not read the sync log")


@app.get("/api/profiles")
def profiles(ids: str = "", u: dict = Depends(current_user)):
    emails = [i for i in ids.split(",") if i][:200]
    try:
        return store().profiles(emails)
    except StoreError as e:
        _log_error("read profiles", e)
        return {}


@app.get("/api/people")
def people(q: str = "", u: dict = Depends(current_user)):
    if user_role(u) != "owner":
        raise HTTPException(status_code=403, detail="Not allowed")
    try:
        return store().search_users(q)
    except StoreError as e:
        _log_error("search people", e)
        return []
