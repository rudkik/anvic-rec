from __future__ import annotations

import os
import aiosqlite

DB_PATH = os.getenv("DB_PATH", "data/app.db")

ALLOWED_FIELDS = frozenset({
    "bank", "holder_name", "account_type", "account_number",
    "id_number", "amount", "currency", "description", "is_active",
    "header_logo", "header_left", "header_right",
    "button_text", "button_link",
    "footer_logo", "footer_text", "footer_logo2",
    "geo", "alias", "cvu",
})

PRESET_FIELDS = ALLOWED_FIELDS - {"amount", "is_active"}

GEO_LIST = [
    ("ZA", "🇿🇦", "ЮАР"),
    ("AR", "🇦🇷", "Argentina"),
    ("EC", "🇪🇨", "Ecuador"),
]

GEO_MAP = {code: (flag, name) for code, flag, name in GEO_LIST}


def geo_display(code: str) -> str:
    if code and code in GEO_MAP:
        flag, name = GEO_MAP[code]
        return f"{flag} {name}"
    return code or ""


async def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS pages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT UNIQUE NOT NULL,
                bank TEXT NOT NULL,
                holder_name TEXT NOT NULL,
                account_type TEXT NOT NULL DEFAULT 'ahorros',
                account_number TEXT NOT NULL,
                id_number TEXT DEFAULT '',
                amount REAL NOT NULL,
                currency TEXT NOT NULL DEFAULT 'USD',
                description TEXT NOT NULL DEFAULT 'Pago',
                is_active INTEGER NOT NULL DEFAULT 1,
                geo TEXT DEFAULT '',
                created_by INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        for col in [
            "header_logo TEXT DEFAULT ''",
            "header_left TEXT DEFAULT ''",
            "header_right TEXT DEFAULT ''",
            "button_text TEXT DEFAULT ''",
            "button_link TEXT DEFAULT ''",
            "footer_logo TEXT DEFAULT ''",
            "footer_text TEXT DEFAULT ''",
            "footer_logo2 TEXT DEFAULT ''",
            "geo TEXT DEFAULT ''",
            "created_by INTEGER",
            "alias TEXT DEFAULT ''",
            "cvu TEXT DEFAULT ''",
        ]:
            try:
                await conn.execute(f"ALTER TABLE pages ADD COLUMN {col}")
            except Exception:
                pass
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS presets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                bank TEXT NOT NULL DEFAULT '',
                holder_name TEXT NOT NULL DEFAULT '',
                account_type TEXT NOT NULL DEFAULT 'ahorros',
                account_number TEXT NOT NULL DEFAULT '',
                id_number TEXT DEFAULT '',
                currency TEXT NOT NULL DEFAULT 'USD',
                description TEXT NOT NULL DEFAULT 'Pago',
                geo TEXT DEFAULT '',
                header_logo TEXT DEFAULT '',
                header_left TEXT DEFAULT '',
                header_right TEXT DEFAULT '',
                button_text TEXT DEFAULT '',
                button_link TEXT DEFAULT '',
                footer_logo TEXT DEFAULT '',
                footer_text TEXT DEFAULT '',
                footer_logo2 TEXT DEFAULT '',
                alias TEXT DEFAULT '',
                cvu TEXT DEFAULT ''
            )
        """)
        for pcol in [
            "geo TEXT DEFAULT ''",
            "alias TEXT DEFAULT ''",
            "cvu TEXT DEFAULT ''",
        ]:
            try:
                await conn.execute(f"ALTER TABLE presets ADD COLUMN {pcol}")
            except Exception:
                pass

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_admins (
                user_id INTEGER PRIMARY KEY,
                username TEXT DEFAULT '',
                role TEXT NOT NULL DEFAULT 'handler',
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        try:
            await conn.execute("ALTER TABLE bot_admins ADD COLUMN role TEXT NOT NULL DEFAULT 'handler'")
        except Exception:
            pass

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS access_codes (
                code TEXT PRIMARY KEY,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                used_by INTEGER,
                used_at TIMESTAMP
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS geo_access (
                user_id INTEGER NOT NULL,
                geo TEXT NOT NULL,
                PRIMARY KEY (user_id, geo)
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS requisite_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                page_id INTEGER,
                user_id INTEGER,
                username TEXT DEFAULT '',
                full_name TEXT DEFAULT '',
                action TEXT NOT NULL DEFAULT 'create',
                old_data TEXT DEFAULT '',
                new_data TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        await conn.commit()


# ── Admins ──

async def add_admin(user_id: int, username: str = "", role: str = "handler") -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO bot_admins (user_id, username, role) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET username = excluded.username, role = excluded.role",
            (user_id, username, role),
        )
        await conn.commit()


async def remove_admin(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("DELETE FROM bot_admins WHERE user_id = ?", (user_id,))
        await conn.execute("DELETE FROM geo_access WHERE user_id = ?", (user_id,))
        await conn.commit()


async def is_admin(user_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute("SELECT 1 FROM bot_admins WHERE user_id = ?", (user_id,)) as cur:
            return await cur.fetchone() is not None


async def get_role(user_id: int) -> str | None:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute("SELECT role FROM bot_admins WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            return row[0] if row else None


async def set_role(user_id: int, role: str) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("UPDATE bot_admins SET role = ? WHERE user_id = ?", (role, user_id))
        await conn.commit()


async def list_admins() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM bot_admins ORDER BY role, added_at") as cur:
            return [dict(r) for r in await cur.fetchall()]


async def list_admins_by_role(role: str) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM bot_admins WHERE role = ? ORDER BY added_at", (role,)) as cur:
            return [dict(r) for r in await cur.fetchall()]


# ── GEO Access ──

async def set_geo_access(user_id: int, geos: list[str]) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("DELETE FROM geo_access WHERE user_id = ?", (user_id,))
        for geo in geos:
            await conn.execute(
                "INSERT OR IGNORE INTO geo_access (user_id, geo) VALUES (?, ?)",
                (user_id, geo),
            )
        await conn.commit()


async def add_geo_access(user_id: int, geo: str) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT OR IGNORE INTO geo_access (user_id, geo) VALUES (?, ?)",
            (user_id, geo),
        )
        await conn.commit()


async def remove_geo_access(user_id: int, geo: str) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "DELETE FROM geo_access WHERE user_id = ? AND geo = ?",
            (user_id, geo),
        )
        await conn.commit()


async def get_geo_access(user_id: int) -> list[str]:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute("SELECT geo FROM geo_access WHERE user_id = ?", (user_id,)) as cur:
            return [r[0] for r in await cur.fetchall()]


# ── Access Codes ──

async def create_code(code: str) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("INSERT INTO access_codes (code) VALUES (?)", (code,))
        await conn.commit()


async def redeem_code(code: str, user_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute(
            "UPDATE access_codes SET used_by = ?, used_at = CURRENT_TIMESTAMP "
            "WHERE code = ? AND used_by IS NULL",
            (user_id, code),
        )
        await conn.commit()
        return cur.rowcount > 0


# ── Requisite Log ──

async def log_requisite_change(
    page_id: int, user_id: int, username: str, full_name: str,
    action: str, old_data: str = "", new_data: str = "",
) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO requisite_log (page_id, user_id, username, full_name, action, old_data, new_data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (page_id, user_id, username, full_name, action, old_data, new_data),
        )
        await conn.commit()


# ── Presets ──

async def create_preset(data: dict) -> dict:
    data = {k: v for k, v in data.items() if k in PRESET_FIELDS | {"name"}}
    cols = list(data.keys())
    vals = ", ".join(f":{c}" for c in cols)
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        await conn.execute(f"INSERT INTO presets ({', '.join(cols)}) VALUES ({vals})", data)
        await conn.commit()
        async with conn.execute("SELECT * FROM presets WHERE name = ?", (data["name"],)) as cur:
            return dict(await cur.fetchone())


async def get_preset(preset_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM presets WHERE id = ?", (preset_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def list_presets() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM presets ORDER BY name") as cur:
            return [dict(r) for r in await cur.fetchall()]


async def list_presets_by_geo(geo: str) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM presets WHERE geo = ? ORDER BY name", (geo,)) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def update_preset(preset_id: int, data: dict) -> dict | None:
    data = {k: v for k, v in data.items() if k in PRESET_FIELDS | {"name"}}
    if not data:
        return await get_preset(preset_id)
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        sets = ", ".join(f"{k} = :{k}" for k in data)
        data["id"] = preset_id
        await conn.execute(f"UPDATE presets SET {sets} WHERE id = :id", data)
        await conn.commit()
        async with conn.execute("SELECT * FROM presets WHERE id = ?", (preset_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def delete_preset(preset_id: int):
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("DELETE FROM presets WHERE id = ?", (preset_id,))
        await conn.commit()


# ── Pages ──

async def create_page(data: dict) -> dict:
    data = {k: v for k, v in data.items() if k in ALLOWED_FIELDS | {"slug", "created_by"}}
    cols = list(data.keys())
    vals = ", ".join(f":{c}" for c in cols)
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        await conn.execute(f"INSERT INTO pages ({', '.join(cols)}) VALUES ({vals})", data)
        await conn.commit()
        async with conn.execute("SELECT * FROM pages WHERE slug = ?", (data["slug"],)) as cur:
            return dict(await cur.fetchone())


async def get_page(slug: str) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM pages WHERE slug = ? AND is_active = 1", (slug,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def get_page_by_id(page_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM pages WHERE id = ?", (page_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def list_pages() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM pages ORDER BY created_at DESC") as cur:
            return [dict(r) for r in await cur.fetchall()]


async def list_pages_by_geo(geo: str) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM pages WHERE geo = ? ORDER BY created_at DESC", (geo,)) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def update_page(page_id: int, data: dict) -> dict | None:
    data = {k: v for k, v in data.items() if k in ALLOWED_FIELDS}
    if not data:
        return await get_page_by_id(page_id)
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        sets = ", ".join(f"{k} = :{k}" for k in data)
        data["id"] = page_id
        await conn.execute(f"UPDATE pages SET {sets} WHERE id = :id", data)
        await conn.commit()
        async with conn.execute("SELECT * FROM pages WHERE id = ?", (page_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def delete_page(page_id: int):
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("DELETE FROM pages WHERE id = ?", (page_id,))
        await conn.commit()
