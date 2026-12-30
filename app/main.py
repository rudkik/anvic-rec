import os
import secrets
import string
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, HTTPException, UploadFile, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import database as db
from .bot import notify_web_creation, notify_web_change, _page_summary

SUPERADMIN_IDS = {int(x) for x in os.getenv("ADMIN_CHAT_ID", "").split(",") if x.strip()}
ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASS = os.getenv("ADMIN_PASS", "admin")
ADMIN_KEY = os.getenv("ADMIN_KEY", "change-me")
BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "data/uploads")
REQUIRED = {"bank", "holder_name", "account_number", "amount"}
ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
os.makedirs(UPLOAD_DIR, exist_ok=True)

_sessions: set[str] = set()


def _slug(n=6):
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


def _auth(request: Request):
    token = request.cookies.get("session")
    if not token or token not in _sessions:
        raise HTTPException(302, headers={"Location": "/login"})


def _check_api(key: str):
    if not secrets.compare_digest(key, ADMIN_KEY):
        raise HTTPException(403)


async def _form(request: Request, skip_empty=True) -> dict:
    raw = await request.form()
    data = {}
    for k in db.ALLOWED_FIELDS:
        v = raw.get(k)
        if v is None:
            continue
        if k == "amount":
            if v:
                data[k] = float(v)
            continue
        if skip_empty and v == "":
            continue
        data[k] = v
    return data


@asynccontextmanager
async def lifespan(_):
    await db.init_db()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


# --- Public ---

@app.get("/p/{slug}", response_class=HTMLResponse)
async def payment_page(request: Request, slug: str):
    page = await db.get_page(slug)
    if not page:
        raise HTTPException(404)
    return templates.TemplateResponse(request, "payment.html", {"p": page})


# --- Auth ---

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", {"error": ""})


@app.post("/login")
async def login_submit(request: Request):
    form = await request.form()
    user = form.get("username", "")
    pw = form.get("password", "")
    if secrets.compare_digest(user, ADMIN_USER) and secrets.compare_digest(pw, ADMIN_PASS):
        token = secrets.token_hex(32)
        _sessions.add(token)
        resp = RedirectResponse("/admin", 303)
        resp.set_cookie("session", token, httponly=True, samesite="lax", max_age=86400)
        return resp
    return templates.TemplateResponse(request, "login.html", {"error": "Неверный логин или пароль"})


@app.get("/logout")
async def logout(request: Request):
    token = request.cookies.get("session")
    if token:
        _sessions.discard(token)
    resp = RedirectResponse("/login", 303)
    resp.delete_cookie("session")
    return resp


# --- Admin (cookie auth) ---

@app.get("/admin", response_class=HTMLResponse)
async def admin_panel(request: Request):
    _auth(request)
    pages = await db.list_pages()
    presets = await db.list_presets()
    return templates.TemplateResponse(request, "admin.html", {
        "pages": pages, "presets": presets,
        "base_url": BASE_URL, "geo_list": db.GEO_LIST,
    })


@app.post("/admin/create")
async def admin_create(request: Request):
    _auth(request)
    data = await _form(request)
    if data.get("geo") == "AR":
        required = {"holder_name", "amount"}
    else:
        required = REQUIRED
    for r in required:
        if r not in data:
            raise HTTPException(400, f"Missing: {r}")
    data["slug"] = _slug()
    page = await db.create_page(data)
    link = f"{BASE_URL}/p/{data['slug']}"
    geo = data.get("geo", "")
    await notify_web_creation(page or data, link, geo)
    return RedirectResponse("/admin", 303)


@app.post("/admin/update/{page_id}")
async def admin_update(page_id: int, request: Request):
    _auth(request)
    old_page = await db.get_page_by_id(page_id)
    data = await _form(request, skip_empty=False)
    new_page = await db.update_page(page_id, data)
    if old_page and new_page:
        old_summary = _page_summary(old_page)
        new_summary = _page_summary(new_page)
        if old_summary != new_summary:
            await notify_web_change(new_page, old_summary, new_summary)
    return RedirectResponse("/admin", 303)


@app.post("/admin/delete/{page_id}")
async def admin_delete(page_id: int, request: Request):
    _auth(request)
    await db.delete_page(page_id)
    return RedirectResponse("/admin", 303)


@app.post("/admin/toggle/{page_id}")
async def admin_toggle(page_id: int, request: Request):
    _auth(request)
    page = await db.get_page_by_id(page_id)
    if page:
        await db.update_page(page_id, {"is_active": 0 if page["is_active"] else 1})
    return RedirectResponse("/admin", 303)


@app.post("/admin/preset/create")
async def admin_preset_create(request: Request):
    _auth(request)
    raw = await request.form()
    data = {}
    for k in db.PRESET_FIELDS | {"name"}:
        v = raw.get(k)
        if v is not None and v != "":
            data[k] = v
    if "name" not in data:
        raise HTTPException(400, "Missing: name")
    await db.create_preset(data)
    return RedirectResponse("/admin", 303)


@app.post("/admin/preset/update/{preset_id}")
async def admin_preset_update(preset_id: int, request: Request):
    _auth(request)
    raw = await request.form()
    data = {}
    for k in db.PRESET_FIELDS | {"name"}:
        v = raw.get(k)
        if v is not None:
            data[k] = v
    await db.update_preset(preset_id, data)
    return RedirectResponse("/admin", 303)


@app.post("/admin/preset/delete/{preset_id}")
async def admin_preset_delete(preset_id: int, request: Request):
    _auth(request)
    await db.delete_preset(preset_id)
    return RedirectResponse("/admin", 303)


@app.post("/admin/upload")
async def admin_upload(request: Request, file: UploadFile):
    _auth(request)
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, "Только изображения: png, jpg, gif, webp, svg")
    name = f"{uuid.uuid4().hex[:12]}{ext}"
    path = os.path.join(UPLOAD_DIR, name)
    data = await file.read()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(400, "Максимум 5 МБ")
    with open(path, "wb") as f:
        f.write(data)
    return {"url": f"/uploads/{name}"}


# --- API (key auth, for bot) ---

class PageIn(BaseModel):
    bank: str
    holder_name: str
    account_type: str = "ahorros"
    account_number: str
    id_number: str = ""
    amount: float
    currency: str = "USD"
    description: str = "Pago"


@app.post("/api/pages")
async def api_create(page: PageIn, key: str):
    _check_api(key)
    slug = _slug()
    result = await db.create_page({"slug": slug, **page.model_dump()})
    return {"url": f"{BASE_URL}/p/{slug}", **result}


@app.get("/api/pages")
async def api_list(key: str):
    _check_api(key)
    return await db.list_pages()


@app.delete("/api/pages/{page_id}")
async def api_delete(page_id: int, key: str):
    _check_api(key)
    await db.delete_page(page_id)
    return {"ok": True}
