"""GearShare module: where items drop (no names) and the group's wish lists.

Upload = GearShareDB.foreverline (format 1) plus "src":
{ "src", "format": 1, "version", "locale",
  "drops": { itemID: { iid, eid, instance, boss, n, t } },
  "wishlists": { "Name-Realm": { name, realm, class, faction, updated,
                                 items: { itemID: { slot, from, iid, eid, instance, boss, profession, added, have } } } } }
Optional per item (newer GearShare): name (item name), i (icon file id), q (quality).

Drops are counted per Discord account (a whole group at the same drop counts once each).
Wish lists of this (person, src) that are missing from an upload are removed.
"""
from __future__ import annotations

import re
import sqlite3

from .craftline import UploadError, _int, _text
from . import tooltips
from .db import now

MAX_DROPS = 20000
MAX_CHARS = 60
MAX_ITEMS = 300
SRC_RE = re.compile(r"^[0-9a-f]{6,64}$")
SLOTS = {1: "Head", 2: "Neck", 3: "Shoulder", 4: "Shirt", 5: "Chest", 6: "Waist", 7: "Legs", 8: "Feet",
         9: "Wrist", 10: "Hands", 11: "Finger", 12: "Finger", 13: "Trinket", 14: "Trinket", 15: "Back",
         16: "Main hand", 17: "Off hand", 18: "Ranged"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS gs_drops (
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE,
    item         INTEGER NOT NULL,
    iid          INTEGER NOT NULL,
    eid          INTEGER NOT NULL DEFAULT 0,      -- 0 = no boss known (trash)
    n            INTEGER NOT NULL,
    t            INTEGER,
    PRIMARY KEY (discord_id, item, iid, eid)
);
CREATE TABLE IF NOT EXISTS gs_names (             -- game names per language, no personal data
    kind         TEXT NOT NULL,                   -- 'i' instance, 'e' boss, 'item'
    id           INTEGER NOT NULL,
    locale       TEXT NOT NULL,
    name         TEXT NOT NULL,
    PRIMARY KEY (kind, id, locale)
);
CREATE TABLE IF NOT EXISTS gs_items (             -- item name/icon/quality if GearShare sends them
    id           INTEGER PRIMARY KEY,
    icon         INTEGER,
    q            INTEGER
);
CREATE TABLE IF NOT EXISTS gs_journal (           -- where the game's dungeon journal says an item drops
    item         INTEGER PRIMARY KEY,             -- (game data, no observation, no personal data)
    iid          INTEGER NOT NULL,
    eid          INTEGER NOT NULL DEFAULT 0,
    seen         INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS gs_chars (
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE,
    src          TEXT NOT NULL,
    key          TEXT NOT NULL,
    name         TEXT NOT NULL,
    realm        TEXT,
    class        TEXT,
    faction      TEXT,
    updated      INTEGER,
    PRIMARY KEY (discord_id, src, key)
);
CREATE TABLE IF NOT EXISTS gs_wishes (
    discord_id   TEXT NOT NULL,
    src          TEXT NOT NULL,
    key          TEXT NOT NULL,
    item         INTEGER NOT NULL,
    slot         INTEGER,
    source       TEXT,
    iid          INTEGER,
    eid          INTEGER,
    profession   TEXT,
    added        INTEGER,
    have         INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (discord_id, src, key, item),
    FOREIGN KEY (discord_id, src, key) REFERENCES gs_chars(discord_id, src, key) ON DELETE CASCADE
);
"""


def _id_map(v) -> dict:
    if isinstance(v, list):
        v = {str(i + 1): x for i, x in enumerate(v)}
    out = {}
    for k, x in (v or {}).items() if isinstance(v, dict) else []:
        n = _int(k, 1, 10**8)
        if n and isinstance(x, dict):
            out[n] = x
    return out


def parse_upload(data) -> dict:
    if not isinstance(data, dict):
        raise UploadError("upload must be a JSON object")
    src = data.get("src")
    if not isinstance(src, str) or not SRC_RE.match(src):
        raise UploadError("missing 'src'")
    if (_int(data.get("format"), 0, 1000) or 1) > 1:
        raise UploadError("GearShare format is newer than this site understands")
    locale = data.get("locale") if isinstance(data.get("locale"), str) and len(data["locale"]) == 4 else "enUS"
    drops = {}
    for item, d in list(_id_map(data.get("drops")).items())[:MAX_DROPS]:
        iid = _int(d.get("iid"), 1, 10**7)
        if not iid:
            continue
        drops[item] = {"iid": iid, "eid": _int(d.get("eid"), 1, 10**7) or 0, "n": _int(d.get("n"), 1, 10**6) or 1,
                       "t": _int(d.get("t"), 0, 2**40), "instance": _text(d.get("instance"), 80),
                       "boss": _text(d.get("boss"), 80), "name": _text(d.get("name"), 120),
                       "icon": _int(d.get("i"), 1, 99_999_999), "q": _int(d.get("q"), 0, 8),
                       "tt": tooltips.parse(d.get("tt"))}
    journal = {}
    jt = data.get("journal") if isinstance(data.get("journal"), dict) else {}
    jloc = jt.get("locale") if isinstance(jt.get("locale"), str) and len(jt["locale"]) == 4 else locale
    for item, d in list(_id_map(jt.get("items")).items())[:MAX_DROPS]:
        iid = _int(d.get("iid"), 1, 10**7)
        if iid:
            journal[item] = {"iid": iid, "eid": _int(d.get("eid"), 1, 10**7) or 0,
                             "instance": _text(d.get("instance"), 80), "boss": _text(d.get("boss"), 80)}
    wl = data.get("wishlists") or {}
    if not isinstance(wl, dict) or len(wl) > MAX_CHARS:
        raise UploadError("bad or too many wish lists")
    chars = {}
    for key, c in wl.items():
        if not isinstance(c, dict) or not isinstance(key, str) or len(key) > 60:
            continue
        name = _text(c.get("name"), 40)
        if not name:
            continue
        items = {}
        for item, it in list(_id_map(c.get("items")).items())[:MAX_ITEMS]:
            src_ = it.get("from") if it.get("from") in ("gs", "naowh") else None
            items[item] = {"slot": _int(it.get("slot"), 1, 30), "source": src_,
                           "rank": _int(it.get("rank"), 1, 20) if src_ == "naowh" else None,
                           "iid": _int(it.get("iid"), 1, 10**7), "eid": _int(it.get("eid"), 1, 10**7),
                           "instance": _text(it.get("instance"), 80), "boss": _text(it.get("boss"), 80),
                           "profession": _text(it.get("profession"), 40), "added": _int(it.get("added"), 0, 2**40),
                           "have": bool(it.get("have")), "name": _text(it.get("name"), 120),
                           "icon": _int(it.get("i"), 1, 99_999_999), "q": _int(it.get("q"), 0, 8),
                           "ah": _int(it.get("ah"), 1, 10**10), "tt": tooltips.parse(it.get("tt"))}
        chars[key] = {"name": name, "realm": _text(c.get("realm"), 40), "class": _text(c.get("class"), 20),
                      "faction": _text(c.get("faction"), 10), "updated": _int(c.get("updated"), 0, 2**40),
                      "items": items}
    return {"src": src, "locale": locale, "drops": drops, "chars": chars, "journal": journal, "jlocale": jloc}


def migrate(con) -> None:
    if "rank" not in {r["name"] for r in con.execute("PRAGMA table_info(gs_wishes)")}:
        con.execute("ALTER TABLE gs_wishes ADD COLUMN rank INTEGER")   # Naowh BiS list: 1 = BiS, 2 = 2nd choice
    cols = {r["name"] for r in con.execute("PRAGMA table_info(gs_items)")}
    if "ah" not in cols:
        con.execute("ALTER TABLE gs_items ADD COLUMN ah INTEGER")      # auction price in copper (GearShare 0.6)
        con.execute("ALTER TABLE gs_items ADD COLUMN ah_t INTEGER")


def _name(con, kind, id_, locale, name):
    if id_ and name:
        con.execute("INSERT INTO gs_names VALUES (?, ?, ?, ?) ON CONFLICT DO UPDATE SET name = excluded.name",
                    (kind, id_, locale, name))


def _item_meta(con, item, d, locale):
    _name(con, "item", item, locale, d.get("name"))
    tooltips.store(con, item, locale, d.get("tt"))
    if d.get("icon") or d.get("q") is not None or d.get("ah"):
        con.execute("INSERT INTO gs_items (id, icon, q, ah, ah_t) VALUES (?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                    "icon = COALESCE(excluded.icon, gs_items.icon), q = COALESCE(excluded.q, gs_items.q), "
                    "ah = COALESCE(excluded.ah, gs_items.ah), ah_t = CASE WHEN excluded.ah IS NULL THEN gs_items.ah_t "
                    "ELSE excluded.ah_t END",
                    (item, d.get("icon"), d.get("q"), d.get("ah"), now() if d.get("ah") else None))


def import_upload(con: sqlite3.Connection, discord_id: str, up: dict) -> dict:
    t = now()
    loc = up["locale"]
    con.execute("BEGIN IMMEDIATE")
    try:
        for item, d in up["drops"].items():
            con.execute("INSERT INTO gs_drops VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET "
                        "n = MAX(gs_drops.n, excluded.n), t = MAX(COALESCE(gs_drops.t, 0), COALESCE(excluded.t, 0))",
                        (discord_id, item, d["iid"], d["eid"], d["n"], d["t"]))
            _name(con, "i", d["iid"], loc, d["instance"])
            _name(con, "e", d["eid"], loc, d["boss"])
            _item_meta(con, item, d, loc)
        for item, j in up.get("journal", {}).items():   # game data: newest scan wins
            con.execute("INSERT INTO gs_journal VALUES (?, ?, ?, ?) ON CONFLICT(item) DO UPDATE SET "
                        "iid = excluded.iid, eid = excluded.eid, seen = excluded.seen", (item, j["iid"], j["eid"], t))
            _name(con, "i", j["iid"], up.get("jlocale", loc), j["instance"])
            _name(con, "e", j["eid"], up.get("jlocale", loc), j["boss"])
        con.execute("DELETE FROM gs_chars WHERE discord_id = ? AND src = ?", (discord_id, up["src"]))
        n_items = 0
        for key, c in up["chars"].items():
            con.execute("INSERT INTO gs_chars VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (discord_id, up["src"], key, c["name"], c["realm"], c["class"], c["faction"], c["updated"]))
            for item, it in c["items"].items():
                con.execute("INSERT INTO gs_wishes (discord_id, src, key, item, slot, source, iid, eid, profession, "
                            "added, have, rank) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (discord_id, up["src"], key, item, it["slot"], it["source"], it["iid"], it["eid"],
                             it["profession"], it["added"], int(it["have"]), it["rank"]))
                _name(con, "i", it["iid"], loc, it["instance"])
                _name(con, "e", it["eid"], loc, it["boss"])
                _item_meta(con, item, it, loc)
                n_items += 1
        con.execute("UPDATE users SET last_upload = ? WHERE discord_id = ?", (t, discord_id))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return {"drops": len(up["drops"]), "chars": len(up["chars"]), "items": n_items,
            "journal": len(up.get("journal", {}))}


# ------------------------------------------------------------------ queries
def names(con, kind) -> dict[int, dict[str, str]]:
    out: dict[int, dict[str, str]] = {}
    for r in con.execute("SELECT id, locale, name FROM gs_names WHERE kind = ?", (kind,)):
        out.setdefault(r["id"], {})[r["locale"]] = r["name"]
    return out


def pick(by_locale: dict | None, prefer=("enUS", "deDE")) -> str | None:
    if not by_locale:
        return None
    for loc in prefer:
        if loc in by_locale:
            return by_locale[loc]
    return next(iter(by_locale.values()))


def _known(con) -> dict:
    """Where items drop: the drop database first (seen by most people), then the game's journal."""
    known = {}
    for r in con.execute("SELECT item, iid, eid, SUM(1) AS people FROM gs_drops GROUP BY item, iid, eid ORDER BY people DESC"):
        known.setdefault(r["item"], (r["iid"], r["eid"]))
    for r in con.execute("SELECT item, iid, eid FROM gs_journal"):
        known.setdefault(r["item"], (r["iid"], r["eid"] or None))
    return known


def _price(con, item: int, meta: dict) -> int | None:
    """Auction price: GearShare's, otherwise Craftline's (cheaper of auction and vendor)."""
    if (meta.get(item) or {}).get("ah"):
        return meta[item]["ah"]
    r = con.execute("SELECT ah, vendor FROM items WHERE id = ?", (item,)).fetchone()
    vals = [v for v in (r["ah"], r["vendor"]) if v] if r else []
    return min(vals) if vals else None


def planner(con, instance: int | None = None) -> dict:
    """Wishes grouped by instance -> boss -> item, with who wants it, price and who can craft it."""
    from . import craftlists
    from .craftline import PROF_NAMES
    inst_n, boss_n, item_n = names(con, "i"), names(con, "e"), names(con, "item")
    meta = {r["id"]: dict(r) for r in con.execute("SELECT * FROM gs_items")}
    from . import foreverdb, i18n
    known = _known(con)
    crafts: dict[int, dict | None] = {}
    groups: dict[tuple, dict] = {}
    wishes = list(con.execute("""SELECT w.*, c.name AS char, c.class, u.name AS player FROM gs_wishes w
                                  JOIN gs_chars c USING (discord_id, src, key) JOIN users u USING (discord_id)"""))
    fdb = foreverdb.origins(con, {w["item"] for w in wishes if not w["iid"] and w["item"] not in known})
    de = i18n.current.get() == "de"
    all_inst: dict[int, str] = {}
    for w in wishes:
        iid, eid = (w["iid"], w["eid"]) if w["iid"] else known.get(w["item"], (None, None))
        f = fdb.get(w["item"]) if not iid else None
        if f and f["kind"] in INSTANCE_KINDS and f["area"]:
            iid = -f["area"]       # ForeverDB instance (negative: not a GearShare instance id)
        if iid and iid not in all_inst:   # dropdown always lists every instance, also while one is picked
            all_inst[iid] = (((f["place_de"] if de else None) or f["place_en"]) if f
                             else pick(inst_n.get(iid))) or f"Instance {iid}"
        if instance and iid != instance:
            continue
        if w["item"] not in crafts:
            crafts[w["item"]] = craftlists._craft(con, w["item"])  # noqa: SLF001
        craft = crafts[w["item"]]
        if f:
            place = (f["place_de"] if de else None) or f["place_en"] or ""
            boss = (f["boss_de"] if de else None) or f["boss_en"]
            src = (f["boss_de"] if de else None) or f["boss_en"] or ""
            if f["kind"] == "world":
                gkey = ("fdb-world", place)
                head = {"instance": "World drop", "boss": place, "fdb": True}
            elif f["kind"] in ("quest", "vendor", "npc") or not f["area"]:
                label = {"quest": "Quest", "vendor": "Vendor"}.get(f["kind"], "Drop")
                gkey = ("fdb-" + f["kind"], f["npc"])
                head = {"instance": label, "boss": src + (f" · {place}" if place else ""), "fdb": True}
            else:
                gkey = (iid, "fdb:" + (f"{f['kind']}:{f['npc']}" if f["kind"] in ("boss", "chest") else "trash"))
                head = {"instance": place, "boss": boss or "Trash", "fdb": True}
        elif iid:
            gkey = (iid, eid or 0)
            head = {"instance": pick(inst_n.get(iid)) or f"Instance {iid}", "boss": pick(boss_n.get(eid)) or ""}
        elif craft:
            gkey = (0, "craft:" + craft["prof"])
            head = {"instance": "Craftable", "boss": PROF_NAMES.get(craft["prof"], craft["prof"]), "craft": True}
        elif w["profession"]:
            gkey = (0, "prof:" + w["profession"])
            head = {"instance": "Crafted", "boss": w["profession"]}
        else:
            gkey = (0, 0)
            head = {"instance": "Unknown origin", "boss": ""}
        g = groups.setdefault(gkey, {"iid": iid, "eid": eid, **head, "items": {}})
        if w["item"] not in g["items"]:
            buy = _price(con, w["item"], meta)
            each = craft["each"] if craft else None
            g["items"][w["item"]] = {
                "item": w["item"], "name": pick(item_n.get(w["item"])) or f"Item {w['item']}",
                "icon": (meta.get(w["item"]) or {}).get("icon"), "q": (meta.get(w["item"]) or {}).get("q"),
                "slot": SLOTS.get(w["slot"]), "who": [], "buy": buy, "craft": craft,
                "crafters": sorted({c["char"] for c in craft["crafters"]}) if craft else [],
                "chance": (f["chance"] / 100) if f and f["chance"] else None,
                "few": bool(f and f["corpses"] is not None and f["corpses"] < 10),
                "cheaper": ("craft" if each is not None and (buy is None or each < buy) else "buy" if buy else None)}
        it = g["items"][w["item"]]
        it["who"].append({"char": w["char"], "class": w["class"], "player": w["player"], "have": bool(w["have"]),
                          "rank": w["rank"] if w["source"] == "naowh" else None})
    order = {"Vendor": 1, "Quest": 2, "Drop": 3, "World drop": 4, "Craftable": 5, "Crafted": 6, "Unknown origin": 7}
    out = sorted(groups.values(), key=lambda g: (order.get(g["instance"], 0) if not g["iid"] else 0,
                                                  g["instance"].lower(), (g["boss"] or "").lower()))
    for g in out:
        g["entries"] = sorted(g.pop("items").values(), key=lambda i: (-sum(not x["have"] for x in i["who"]), i["name"].lower()))
    instances = sorted(all_inst.items(), key=lambda x: x[1].lower())
    return {"groups": out, "instances": instances, "fdb": any(g.get("fdb") for g in out)}


INSTANCE_KINDS = ("boss", "trash", "chest")   # ForeverDB origins inside an instance


def drops(con, q: str = "") -> list[dict]:
    inst_n, boss_n, item_n = names(con, "i"), names(con, "e"), names(con, "item")
    rows = []
    for r in con.execute("""SELECT item, iid, eid, COUNT(DISTINCT discord_id) AS people, SUM(n) AS seen, MAX(t) AS last
                              FROM gs_drops GROUP BY item, iid, eid"""):
        name = pick(item_n.get(r["item"])) or f"Item {r['item']}"
        inst = pick(inst_n.get(r["iid"])) or f"Instance {r['iid']}"
        boss = pick(boss_n.get(r["eid"])) if r["eid"] else "Trash"
        if q and q.lower() not in f"{name} {inst} {boss}".lower():
            continue
        rows.append({**dict(r), "name": name, "instance": inst, "boss": boss or f"Boss {r['eid']}"})
    rows.sort(key=lambda x: (x["instance"].lower(), (x["boss"] or "").lower(), x["name"].lower()))
    return rows[:500]


def ingame(con, discord_id: str) -> dict:
    """ForeverlineData.gearshare for one person: drop places with names per language, and who in the
    group wants an item (without the person's own characters)."""
    inst_n, boss_n = names(con, "i"), names(con, "e")
    best = {}
    for r in con.execute("""SELECT item, iid, eid, COUNT(DISTINCT discord_id) AS people
                              FROM gs_drops GROUP BY item, iid, eid ORDER BY people DESC, eid DESC"""):
        best.setdefault(r["item"], r)
    out_drops = {}
    for item, r in best.items():
        d = {"iid": r["iid"]}
        if inst_n.get(r["iid"]):
            d["instance"] = inst_n[r["iid"]]
        if r["eid"]:
            d["eid"] = r["eid"]
            if boss_n.get(r["eid"]):
                d["boss"] = boss_n[r["eid"]]
        out_drops[str(item)] = d
    from . import foreverdb   # where nobody saw it drop: ForeverDB for the group's wished items
    wished = {r[0] for r in con.execute("SELECT DISTINCT item FROM gs_wishes")}
    for item, f in foreverdb.origins(con, [i for i in wished if str(i) not in out_drops]).items():
        if f["kind"] not in INSTANCE_KINDS + ("world",) or not (f["place_en"] or f["place_de"]):
            continue   # vendors, quests: GearShare has no group for them (format 1)
        d = {"instance": {k: v for k, v in (("enUS", f["place_en"]), ("deDE", f["place_de"])) if v}}
        if f["kind"] in ("boss", "chest") and (f["boss_en"] or f["boss_de"]):
            d["boss"] = {k: v for k, v in (("enUS", f["boss_en"]), ("deDE", f["boss_de"])) if v}
        if f["kind"] == "world":
            d["world"] = True
        out_drops[str(item)] = d
    for r in con.execute("SELECT item, iid, eid FROM gs_journal"):   # where nobody saw it drop yet
        if str(r["item"]) in out_drops:
            continue
        d = {"iid": r["iid"]}
        if inst_n.get(r["iid"]):
            d["instance"] = inst_n[r["iid"]]
        if r["eid"]:
            d["eid"] = r["eid"]
            if boss_n.get(r["eid"]):
                d["boss"] = boss_n[r["eid"]]
        out_drops[str(r["item"])] = d
    wishes: dict[str, list] = {}
    for w in con.execute("""SELECT w.item, c.name FROM gs_wishes w JOIN gs_chars c USING (discord_id, src, key)
                             WHERE w.discord_id != ? AND w.have = 0 ORDER BY c.name""", (discord_id,)):
        wishes.setdefault(str(w["item"]), []).append(w["name"])
    return {"drops": out_drops, "wishes": wishes}
