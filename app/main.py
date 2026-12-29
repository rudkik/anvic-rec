import os
import secrets
import string
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import database as db

ADMIN_KEY = os.getenv("ADMIN_KEY", "change-me")
BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "data/uploads")
REQUIRED = {"bank", "holder_name", "account_number", "amount"}
ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
os.makedirs(UPLOAD_DIR, exist_ok=True)


def _slug(n=6):
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


def _check(key: str):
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


@app.get("/p/{slug}", response_class=HTMLResponse)
async def payment_page(request: Request, slug: str):
    page = await db.get_page(slug)
    if not page:
        raise HTTPException(404)
    return templates.TemplateResponse("payment.html", {"request": request, "p": page})


@app.get("/admin/{key}", response_class=HTMLResponse)
async def admin_panel(request: Request, key: str):
    _check(key)
    pages = await db.list_pages()
    presets = await db.list_presets()
    return templates.TemplateResponse("admin.html", {
        "request": request, "pages": pages, "presets": presets,
        "key": key, "base_url": BASE_URL,
    })


@app.post("/admin/{key}/create")
async def admin_create(key: str, request: Request):
    _check(key)
    data = await _form(request)
    for r in REQUIRED:
        if r not in data:
            raise HTTPException(400, f"Missing: {r}")
    data["slug"] = _slug()
    await db.create_page(data)
    return RedirectResponse(f"/admin/{key}", 303)


@app.post("/admin/{key}/update/{page_id}")
async def admin_update(key: str, page_id: int, request: Request):
    _check(key)
    data = await _form(request, skip_empty=False)
    await db.update_page(page_id, data)
    return RedirectResponse(f"/admin/{key}", 303)


@app.post("/admin/{key}/delete/{page_id}")
async def admin_delete(key: str, page_id: int):
    _check(key)
    await db.delete_page(page_id)
    return RedirectResponse(f"/admin/{key}", 303)


@app.post("/admin/{key}/toggle/{page_id}")
async def admin_toggle(key: str, page_id: int):
    _check(key)
    page = await db.get_page_by_id(page_id)
    if page:
        await db.update_page(page_id, {"is_active": 0 if page["is_active"] else 1})
    return RedirectResponse(f"/admin/{key}", 303)


@app.post("/admin/{key}/preset/create")
async def admin_preset_create(key: str, request: Request):
    _check(key)
    raw = await request.form()
    data = {}
    for k in db.PRESET_FIELDS | {"name"}:
        v = raw.get(k)
        if v is not None and v != "":
            data[k] = v
    if "name" not in data:
        raise HTTPException(400, "Missing: name")
    await db.create_preset(data)
    return RedirectResponse(f"/admin/{key}", 303)


@app.post("/admin/{key}/preset/update/{preset_id}")
async def admin_preset_update(key: str, preset_id: int, request: Request):
    _check(key)
    raw = await request.form()
    data = {}
    for k in db.PRESET_FIELDS | {"name"}:
        v = raw.get(k)
        if v is not None:
            data[k] = v
    await db.update_preset(preset_id, data)
    return RedirectResponse(f"/admin/{key}", 303)


@app.post("/admin/{key}/preset/delete/{preset_id}")
async def admin_preset_delete(key: str, preset_id: int):
    _check(key)
    await db.delete_preset(preset_id)
    return RedirectResponse(f"/admin/{key}", 303)


@app.post("/admin/{key}/upload")
async def admin_upload(key: str, file: UploadFile):
    _check(key)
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
    _check(key)
    slug = _slug()
    result = await db.create_page({"slug": slug, **page.model_dump()})
    return {"url": f"{BASE_URL}/p/{slug}", **result}


@app.get("/api/pages")
async def api_list(key: str):
    _check(key)
    return await db.list_pages()


@app.delete("/api/pages/{page_id}")
async def api_delete(page_id: int, key: str):
    _check(key)
    await db.delete_page(page_id)
    return {"ok": True}
