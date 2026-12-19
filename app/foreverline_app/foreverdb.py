"""Where items drop – from ForeverDB (github.com/foreverfraddons/forever-db).

The server fetches the release file ``forever.json.gz`` (at most once a day, imported again only when
``meta.build`` changes), reads it as data with a streaming JSON parser (never executes anything) and keeps
one origin per item: instance + boss (or "Trash"), or "World drop" + zone, with the drop chance and how many
looted corpses the chance rests on. Items nobody drops come from a chest, a quest reward or a vendor.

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
LOGIC = 2   # raise when compute() changes: the next housekeeping run imports the file again
MAX_BYTES = 200 << 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS fdb_meta (
    key          TEXT PRIMARY KEY,
    value        TEXT
);
CREATE TABLE IF NOT EXISTS fdb_origin (
    item         INTEGER PRIMARY KEY,
    kind         TEXT NOT NULL,              -- boss / trash / chest / world / quest / vendor / npc
    area         INTEGER,                    -- instance (dng area id) or zone area id
    npc          INTEGER,                    -- the source: creature, object (chest) or quest id
    chance       INTEGER,                    -- per 10000, 0 = unknown
    corpses      INTEGER,                    -- looted corpses behind the chance (Drop Tables), NULL = unknown
    place_en     TEXT, place_de TEXT,        -- instance or zone name
    boss_en      TEXT, boss_de TEXT          -- source name (boss, chest, quest, vendor, creature)
);
"""

# Classic instance map id -> ForeverDB dungeon area id (dng); names come from the area tables.
INSTANCES = {33: 209, 34: 717, 36: 1581, 43: 718, 47: 491, 48: 719, 70: 1337, 90: 721, 109: 1417, 129: 722,
             189: 796, 209: 1176, 229: 1583, 230: 1584, 249: 2159, 289: 2057, 309: 1977, 329: 2017, 349: 2100,
             389: 2437, 409: 2717, 429: 2557, 469: 2677, 509: 3429, 531: 3428, 533: 3456}
CONTINENTS = {0, 1}
GM_AREAS = {22}   # Programmer Isle

ATTRIBUTION = {
    "text": "Item origins: ForeverDB (GPL-3.0) · includes Drop Tables contributors (CC BY-SA 4.0)",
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


def _tables(path: str, keys: set, sub: str, subkeys: set) -> dict:
    """Top-level tables in one pass, plus some tables under one sub key (e.g. loc.deDE) in a second."""
    import ijson
    out = {}
    with gzip.open(path, "rb") as f:
        for k, v in ijson.kvitems(f, "", use_float=True):
            if k in keys:
                out[k] = v
    with gzip.open(path, "rb") as f:
        for k, v in ijson.kvitems(f, sub, use_float=True):
            if k in subkeys:
                out[f"{sub}.{k}"] = v
    return out


def build_of(path: str) -> str | None:
    meta = _items(path, "meta")
    return str(meta.get("build")) if isinstance(meta, dict) and meta.get("build") else None


FACTION = "H"   # the group plays Horde: their vendors and quest givers win over the Alliance ones


def compute(path: str) -> list[tuple]:
    """One origin per item: creature drops, chests, quest rewards and vendors, with spawns and names."""
    t = _tables(path, {"drop", "npc", "spwz", "spw", "spz", "seen", "area", "umap", "obj", "odrop", "qrw", "qg",
                       "quest", "vend", "vp", "nfac"},
                "loc.deDE", {"npc", "area", "obj", "quest", "uimap"})
    g = lambda k: t.get(k) or {}   # noqa: E731
    drop, npc, spwz, spw, spz, seen = g("drop"), g("npc"), g("spwz"), g("spw"), g("spz"), g("seen")
    area, umap, obj, odrop, qrw, qg = g("area"), g("umap"), g("obj"), g("odrop"), g("qrw"), g("qg")
    quest, vend, vp, nfac = g("quest"), g("vend"), g("vp"), g("nfac")
    de_npc, de_area, de_obj = g("loc.deDE.npc"), g("loc.deDE.area"), g("loc.deDE.obj")
    de_quest, de_umap = g("loc.deDE.quest"), g("loc.deDE.uimap")
    del t

    def where(key: str):
        """(instance area id | None, zone area id | None, single spawn?) for "c<npc>" / "o<object>"."""
        sp = spwz.get(key) or []
        if not sp or not isinstance(sp, list):
            return None, None, False
        maps = {s[0] for s in sp if isinstance(s, list) and s}
        # spawn points: spw = per map [map, x, y, x, y, …]
        spawns = sum(max((len(s) - 1) // 2, 0) for s in (spw.get(key) or []) if isinstance(s, list))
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
                if not first(area.get(str(zone))):
                    zone = -1         # open world, but an area without a name: the map decides (place_of)
                return None, zone, spawns == 1
        return None, None, False

    def first(v):
        return v[0] if isinstance(v, list) and v and isinstance(v[0], str) else (v if isinstance(v, str) else None)

    def area_names(a):
        return first(area.get(str(a))), first(de_area.get(str(a)))

    def place_of(key: str):
        """(area id | None, name en, name de) – instance or zone, else the map the NPC is shown on."""
        inst, zone, _ = where(key)
        if inst or (zone and zone > 0):
            return (inst or zone, *area_names(inst or zone))
        for m in (spz.get(key) or {}):
            return None, first(umap.get(str(m))), first(de_umap.get(str(m)))
        return None, None, None

    def side_ok(c) -> int:
        f = nfac.get(str(c))
        return 2 if f in (None, "AH") or (isinstance(f, str) and FACTION in f) else 0

    best: dict[int, tuple] = {}   # item -> (key, row)

    def offer(item, key, row):
        if item not in best or key > best[item][0]:
            best[item] = (key, row)

    # 1. creatures
    for item, sources in drop.items():
        if not str(item).isdigit() or not isinstance(sources, list):
            continue
        item = int(item)
        srcs = [x for x in sources if isinstance(x, list) and len(x) >= 2 and isinstance(x[0], (int, float))]
        many = len({int(x[0]) for x in srcs}) > 8   # drops from lots of creatures: not one boss' loot
        for src in srcs:
            c, chance = int(src[0]), int(src[1] or 0)
            inst, zone, single = where(f"c{c}")
            info = npc.get(str(c)) or []
            rank = info[4] if len(info) > 4 and isinstance(info[4], (int, float)) else 0
            s = (seen.get(f"c{c}") or {}).get(str(item))
            corpses = int(s[1]) if isinstance(s, list) and len(s) > 1 else None
            sub = info[1] if len(info) > 1 and isinstance(info[1], str) else None
            if inst and not many and (rank == 3 or (single and (rank in (1, 2) or sub))):
                kind, score = "boss", 6
            elif inst:
                kind, score = "trash", 5
            elif zone:
                kind, score = "world", 1
            elif chance > 0 and not many and not spwz.get(f"c{c}"):
                # no spawn known (summoned, event): the creature alone, where it is shown if we know
                kind, score = "npc", 0
            else:
                continue
            place, pen, pde = place_of(f"c{c}")
            if kind == "world" and not pen:
                continue
            who = (first(info), first(de_npc.get(str(c)))) if kind in ("boss", "npc") else (None, None)
            offer(item, (score, chance), (item, kind, place, c, chance, corpses, pen, pde, *who))

    # 2. chests and other objects (only in instances or the open world)
    for item, sources in odrop.items():
        if not str(item).isdigit() or not isinstance(sources, list):
            continue
        for src in sources:
            if not (isinstance(src, list) and len(src) >= 2 and isinstance(src[0], (int, float))):
                continue
            o, chance = int(src[0]), int(src[1] or 0)
            inst, zone, _ = where(f"o{o}")
            if inst:
                kind, score = "chest", 4
            elif zone:
                kind, score = "world", 1
            else:
                continue
            place, pen, pde = place_of(f"o{o}")
            if not pen:
                continue
            who = (first(obj.get(str(o))), first(de_obj.get(str(o)))) if inst else (None, None)
            offer(int(item), (score, chance), (int(item), kind, place, o, chance, None, pen, pde, *who))

    # 3. quest rewards ([money, xp, choice items, fixed items]); place = quest giver
    for q, r in qrw.items():
        if not str(q).isdigit() or not isinstance(r, list):
            continue
        items = [i for part in r[2:4] if isinstance(part, list) for i in part if isinstance(i, int)]
        if not items:
            continue
        givers = [g[1:] for g in (qg.get(str(q)) or []) if isinstance(g, str) and g.startswith("c") and g[1:].isdigit()]
        giver = max(givers, key=side_ok, default=None)
        a, pen, pde = place_of(f"c{giver}") if giver else (None, None, None)
        ok = side_ok(giver) if giver else 1
        for i in items:
            offer(i, (3, ok), (i, "quest", a, int(q), 0, None, pen, pde,
                               first(quest.get(str(q))), first(de_quest.get(str(q)))))

    # 4. vendors (vend: npc -> items, vp: npc -> {item: price})
    sells: dict[int, set] = {}
    for c, items in vend.items():
        if str(c).isdigit() and isinstance(items, list):
            for i in items:
                if isinstance(i, int):
                    sells.setdefault(i, set()).add(int(c))
    for c, items in vp.items():
        if str(c).isdigit() and isinstance(items, dict):
            for i in items:
                if str(i).isdigit():
                    sells.setdefault(int(i), set()).add(int(c))
    for i, vendors in sells.items():
        known = [(side_ok(c), place_of(f"c{c}")[1] is not None, -c, c) for c in vendors]
        ok, has_place, _, c = max(known)
        a, pen, pde = place_of(f"c{c}")
        info = npc.get(str(c)) or []
        offer(i, (2, ok), (i, "vendor", a, c, 0, None, pen, pde, first(info), first(de_npc.get(str(c)))))

    # order: boss > trash > chest > quest > vendor > world drop > creature without a known place
    return [row for _, row in best.values()]


def import_file(con: sqlite3.Connection, path: str, build: str) -> int:
    return store(con, compute(path), build)


def store(con: sqlite3.Connection, rows: list[tuple], build: str) -> int:
    con.execute("BEGIN")
    try:
        con.execute("DELETE FROM fdb_origin")
        con.executemany("INSERT INTO fdb_origin VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        put(con, "build", build)
        put(con, "items", len(rows))
        put(con, "logic", LOGIC)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return len(rows)


async def refresh(con: sqlite3.Connection, folder: str, transport=None, force: bool = False) -> str:
    """Fetches the file when due and imports it when the build changed. Returns what happened."""
    import asyncio
    last = float(get(con, "checked") or 0)
    stale = get(con, "logic") != str(LOGIC)
    if not force and not stale and time.time() - last < CHECK_EVERY:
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
        if build == get(con, "build") and not force and not stale:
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
