"""Where items drop – from ForeverDB (github.com/foreverfraddons/forever-db).

The server fetches the release file ``forever.json.gz`` (at most once a day, imported again only when
``meta.build`` changes), reads it as data with a streaming JSON parser (never executes anything) and keeps
one origin per item: instance + boss (or "Trash"), or "World drop" + zone, with the drop chance and how many
looted corpses the chance rests on.

Licence: ForeverDB is GPL-3.0, its Drop Tables part CC BY-SA 4.0 – pages that show this data name the
source (see ATTRIBUTION). Game data only, no personal data.
"""
from __future__ import annotations

import gzip
import json
import logging
import os
import sqlite3
import time
from pathlib import Path

import httpx

log = logging.getLogger("foreverline.foreverdb")

URL = "https://github.com/foreverfraddons/forever-db/releases/download/latest/forever.json.gz"
CHECK_EVERY = 20 * 3600
MAX_BYTES = 200 << 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS fdb_meta (
    key          TEXT PRIMARY KEY,
    value        TEXT
);
CREATE TABLE IF NOT EXISTS fdb_origin (
    item         INTEGER PRIMARY KEY,
    kind         TEXT NOT NULL,              -- boss / trash / world
    area         INTEGER,                    -- instance (dng area id) or zone area id
    npc          INTEGER,                    -- the boss (kind = boss) or the best source
    chance       INTEGER,                    -- per 10000, 0 = unknown
    corpses      INTEGER,                    -- looted corpses behind the chance (Drop Tables), NULL = unknown
    place_en     TEXT, place_de TEXT,        -- instance or zone name
    boss_en      TEXT, boss_de TEXT          -- boss name (kind = boss)
);
"""

# Classic instance map id -> ForeverDB dungeon area id (dng); names come from the area tables.
INSTANCES = {33: 209, 34: 717, 36: 1581, 43: 718, 47: 491, 48: 719, 70: 1337, 90: 721, 109: 1417, 129: 722,
             189: 796, 209: 1176, 229: 1583, 230: 1584, 249: 2159, 289: 2057, 309: 1977, 329: 2017, 349: 2100,
             389: 2437, 409: 2717, 429: 2557, 469: 2677, 509: 3429, 531: 3428, 533: 3456}
CONTINENTS = {0, 1}
GM_AREAS = {22}   # Programmer Isle

ATTRIBUTION = {
    "text": "Drop data: ForeverDB (GPL-3.0) · includes Drop Tables contributors (CC BY-SA 4.0)",
    "links": [("ForeverDB", "https://github.com/foreverfraddons/forever-db"),
              ("Drop Tables", "https://github.com/valcheffnet/DropTables")],
}


def get(con, key):
    r = con.execute("SELECT value FROM fdb_meta WHERE key = ?", (key,)).fetchone()
    return r["value"] if r else None


def put(con, key, value):
    con.execute("INSERT OR REPLACE INTO fdb_meta (key, value) VALUES (?, ?)", (key, str(value)))


# ------------------------------------------------------------------ reading the file
def _items(path: str, prefix: str):
    import ijson   # streaming: only the parts we need are built in memory
    with gzip.open(path, "rb") as f:
        for v in ijson.items(f, prefix, use_float=True):
            return v
    return None


def _kv(path: str, prefix: str) -> dict:
    import ijson
    out = {}
    with gzip.open(path, "rb") as f:
        for k, v in ijson.kvitems(f, prefix, use_float=True):
            out[k] = v
    return out


def build_of(path: str) -> str | None:
    meta = _items(path, "meta")
    return str(meta.get("build")) if isinstance(meta, dict) and meta.get("build") else None


def compute(path: str) -> list[tuple]:
    """One origin per item from the drop table, the spawns and the names."""
    drop = _kv(path, "drop")
    npc = _kv(path, "npc")
    spwz = _kv(path, "spwz")
    spw = _kv(path, "spw")
    seen = _kv(path, "seen")
    area = _kv(path, "area")
    de_npc = _kv(path, "loc.deDE.npc")
    de_area = _kv(path, "loc.deDE.area")

    def where(c: int):
        """(instance area id | None, zone area id | None, single spawn?)"""
        sp = spwz.get(f"c{c}") or []
        if not sp or not isinstance(sp, list):
            return None, None, False
        maps = {s[0] for s in sp if isinstance(s, list) and s}
        # spawn points: spw = per map [map, x, y, x, y, …]
        spawns = sum(max((len(s) - 1) // 2, 0) for s in (spw.get(f"c{c}") or []) if isinstance(s, list))
        if len(maps) == 1:
            m = next(iter(maps))
            if m in INSTANCES:
                return INSTANCES[m], None, spawns == 1
            if m in CONTINENTS:
                zone = sp[0][3] if len(sp[0]) > 3 else None
                a = area.get(str(zone)) if zone is not None else None
                if a and len(a) > 2 and a[2]:
                    zone = a[2]       # sub area -> its zone
                if zone in GM_AREAS:
                    return None, None, False
                return None, zone, spawns == 1
        return None, None, False

    def name_en(kind, i):
        if kind == "npc":
            v = npc.get(str(i))
            return v[0] if isinstance(v, list) and v and isinstance(v[0], str) else None
        v = area.get(str(i))
        return v[0] if isinstance(v, list) and v and isinstance(v[0], str) else None

    def name_de(kind, i):
        v = (de_npc if kind == "npc" else de_area).get(str(i))
        return v if isinstance(v, str) else None

    rows = []
    for item, sources in drop.items():
        if not str(item).isdigit() or not isinstance(sources, list):
            continue
        best = None   # (score, row)
        for src in sources:
            if not (isinstance(src, list) and len(src) >= 2 and isinstance(src[0], (int, float))):
                continue
            c, chance = int(src[0]), int(src[1] or 0)
            inst, zone, single = where(c)
            info = npc.get(str(c)) or []
            rank = info[4] if len(info) > 4 and isinstance(info[4], (int, float)) else 0
            s = (seen.get(f"c{c}") or {}).get(str(item))
            corpses = int(s[1]) if isinstance(s, list) and len(s) > 1 else None
            sub = info[1] if len(info) > 1 and isinstance(info[1], str) else None
            if inst and (rank == 3 or (single and (rank in (1, 2) or sub))):
                kind, score = "boss", 3
            elif inst:
                kind, score = "trash", 2
            elif zone:
                kind, score = "world", 1
            else:
                continue
            key = (score, chance)
            if best is None or key > best[0]:
                place = inst or zone
                rows_boss = (name_en("npc", c), name_de("npc", c)) if kind == "boss" else (None, None)
                best = (key, (int(item), kind, place, c, chance, corpses,
                              name_en("area", place), name_de("area", place), *rows_boss))
        if best:
            row = best[1]
            many = len({int(x[0]) for x in sources if isinstance(x, list) and x and isinstance(x[0], (int, float))})
            if many > 8 and row[1] != "world":   # drops from lots of creatures: not one boss' loot
                row = (row[0], "trash" if row[1] == "boss" else row[1], *row[2:8], None, None)
            rows.append(row)
    return rows


def import_file(con: sqlite3.Connection, path: str, build: str) -> int:
    return store(con, compute(path), build)


def store(con: sqlite3.Connection, rows: list[tuple], build: str) -> int:
    con.execute("BEGIN")
    try:
        con.execute("DELETE FROM fdb_origin")
        con.executemany("INSERT INTO fdb_origin VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        put(con, "build", build)
        put(con, "items", len(rows))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return len(rows)


async def refresh(con: sqlite3.Connection, folder: str, transport=None, force: bool = False) -> str:
    """Fetches the file when due and imports it when the build changed. Returns what happened."""
    import asyncio
    last = float(get(con, "checked") or 0)
    if not force and time.time() - last < CHECK_EVERY:
        return "not due"
    put(con, "checked", int(time.time()))
    Path(folder).mkdir(parents=True, exist_ok=True)
    tmp = os.path.join(folder, "forever.json.gz.tmp")
    async with httpx.AsyncClient(timeout=120, follow_redirects=True, transport=transport) as h:
        async with h.stream("GET", URL) as r:
            if r.status_code != 200:
                return f"HTTP {r.status_code}"
            size = 0
            with open(tmp, "wb") as f:
                async for chunk in r.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        return "too big"
                    f.write(chunk)
    try:
        build = await asyncio.to_thread(build_of, tmp)
        if not build:
            return "no build in file"
        if build == get(con, "build") and not force:
            return f"build {build} already imported"
        rows = await asyncio.to_thread(compute, tmp)     # the slow part, without the database
        n = store(con, rows, build)                         # quick, on the app's own thread
        log.info("ForeverDB build %s: %d item origins", build, n)
        return f"imported build {build}: {n} items"
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def origin(con: sqlite3.Connection, item: int) -> dict | None:
    r = con.execute("SELECT * FROM fdb_origin WHERE item = ?", (item,)).fetchone()
    return dict(r) if r else None


def origins(con: sqlite3.Connection, items) -> dict[int, dict]:
    items = list(items)
    out = {}
    for i in range(0, len(items), 500):
        part = items[i:i + 500]
        for r in con.execute(f"SELECT * FROM fdb_origin WHERE item IN ({','.join('?' * len(part))})", part):
            out[r["item"]] = dict(r)
    return out
