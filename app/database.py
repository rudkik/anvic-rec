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
})

PRESET_FIELDS = ALLOWED_FIELDS - {"amount", "is_active"}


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
                header_logo TEXT DEFAULT '',
                header_left TEXT DEFAULT '',
                header_right TEXT DEFAULT '',
                button_text TEXT DEFAULT '',
                button_link TEXT DEFAULT '',
                footer_logo TEXT DEFAULT '',
                footer_text TEXT DEFAULT '',
                footer_logo2 TEXT DEFAULT ''
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_admins (
                user_id INTEGER PRIMARY KEY,
                username TEXT DEFAULT '',
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS access_codes (
                code TEXT PRIMARY KEY,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                used_by INTEGER,
                used_at TIMESTAMP
            )
        """)
        await conn.commit()


async def add_admin(user_id: int, username: str = "") -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO bot_admins (user_id, username) VALUES (?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET username = excluded.username",
            (user_id, username),
        )
        await conn.commit()


async def remove_admin(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("DELETE FROM bot_admins WHERE user_id = ?", (user_id,))
        await conn.commit()


async def is_admin(user_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute("SELECT 1 FROM bot_admins WHERE user_id = ?", (user_id,)) as cur:
            return await cur.fetchone() is not None


async def list_admins() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM bot_admins ORDER BY added_at") as cur:
            return [dict(r) for r in await cur.fetchall()]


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


async def create_page(data: dict) -> dict:
    data = {k: v for k, v in data.items() if k in ALLOWED_FIELDS | {"slug"}}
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
