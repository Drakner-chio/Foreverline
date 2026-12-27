"""Craftline module: takes a person's upload (their own characters from
CraftlineDB), checks it, stores it, and answers the questions the pages ask.

Upload format (JSON, what the uploader sends – a filtered CraftlineDB):
{
  "account": "<CraftlineDB.account>", "locale": "deDE", "version": "0.2.0-beta7",
  "chars":   { "<Name>": { "account", "class", "stamp",
                           "profs": { "<prof>": { "rank", "max", "recipes": {"i123": true} | ["i123"] } } } },
  "recipes": { "<key>": { "item", "spell", "made", "icon", "prof", "name", "reagents": [[id, count], ...] } },
  "items":   { "<itemID>": { "n", "i", "ah", "v", "t" } }
}
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from dataclasses import dataclass, field

from . import tooltips
from .db import now, prune_game_data

PROFS = ["alchemy", "blacksmithing", "enchanting", "engineering", "leatherworking", "tailoring",
         "cooking", "firstaid", "mining", "jewelcrafting", "inscription", "poisons"]
PROF_NAMES = {
    "alchemy": "Alchemy", "blacksmithing": "Blacksmithing", "enchanting": "Enchanting",
    "engineering": "Engineering", "leatherworking": "Leatherworking", "tailoring": "Tailoring",
    "cooking": "Cooking", "firstaid": "First Aid", "mining": "Mining",
    "jewelcrafting": "Jewelcrafting", "inscription": "Inscription", "poisons": "Poisons",
}

KEY_RE = re.compile(r"^[ie]\d{1,9}$")
MEMBERS_LIVE = [False]   # set by the app: per-player ticks of collection lists
ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
LOCALE_RE = re.compile(r"^[a-z]{2}[A-Z]{2}$")
MAX_CHARS = 60
MAX_RECIPES = 6000
MAX_ITEMS = 20000
MAX_REAGENTS = 24
MAX_PRICE = 10**12


class UploadError(ValueError):
    pass


@dataclass
class ImportResult:
    chars: int = 0
    recipes: int = 0
    items: int = 0
    skipped: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"chars": self.chars, "recipes": self.recipes, "items": self.items,
                "skipped": self.skipped}


# --------------------------------------------------------------- validation
def _int(v, lo=0, hi=MAX_PRICE):
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    n = int(round(f))          # beta6 files can hold vendor prices like 4.6
    return n if lo <= n <= hi else None


def _text(v, maxlen=120):
    if not isinstance(v, str):
        return None
    v = "".join(ch for ch in v if ch.isprintable()).strip()
    return v[:maxlen] or None


def _char_name(v):
    name = _text(v, 24)
    if not name or any(ch.isspace() or ch in "<>&\"'/\\" for ch in name):
        return None
    return name


def _recipe_keys(raw):
    if isinstance(raw, dict):
        keys = [k for k, on in raw.items() if on]
    elif isinstance(raw, list):
        keys = raw
    else:
        return []
    return [k for k in keys if isinstance(k, str) and KEY_RE.match(k)]


def parse_upload(data) -> dict:
    """Checks and normalises an upload. Raises UploadError for anything that
    is not a sane Craftline upload. Characters of other accounts are dropped."""
    if not isinstance(data, dict):
        raise UploadError("upload must be a JSON object")
    account = data.get("account")
    if not isinstance(account, str) or not ACCOUNT_RE.match(account):
        raise UploadError("missing or invalid 'account'")
    locale = data.get("locale") if isinstance(data.get("locale"), str) else None
    if locale and not LOCALE_RE.match(locale):
        locale = None

    raw_chars = data.get("chars")
    if not isinstance(raw_chars, dict):
        raise UploadError("missing 'chars'")
    chars, skipped = {}, []
    for raw_name, c in raw_chars.items():
        name = _char_name(raw_name)
        if not name or not isinstance(c, dict):
            skipped.append(str(raw_name)[:24])
            continue
        if c.get("account") != account:
            skipped.append(name)          # someone else's character: never stored
            continue
        profs = {}
        for prof, p in (c.get("profs") or {}).items():
            if prof not in PROFS or not isinstance(p, dict):
                continue
            profs[prof] = {
                "rank": _int(p.get("rank"), 0, 1000),
                "max": _int(p.get("max"), 0, 1000),
                "recipes": sorted(set(_recipe_keys(p.get("recipes")))),
            }
        chars[name] = {"class": _text(c.get("class"), 20), "stamp": _int(c.get("stamp"), 0, 2**40),
                       "profs": profs}
    if len(chars) > MAX_CHARS:
        raise UploadError(f"too many characters (max {MAX_CHARS})")

    used = {k for c in chars.values() for p in c["profs"].values() for k in p["recipes"]}
    if len(used) > MAX_RECIPES:
        raise UploadError(f"too many recipes (max {MAX_RECIPES})")

    recipes = {}
    for key, r in (data.get("recipes") or {}).items():
        if key not in used or not isinstance(r, dict):
            continue
        reagents = []
        for pair in (r.get("reagents") or [])[:MAX_REAGENTS]:
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                rid, cnt = _int(pair[0], 1, 10**9), _int(pair[1], 1, 10**4)
                if rid and cnt:
                    reagents.append([rid, cnt])
        item, spell = _int(r.get("item"), 1, 10**9), _int(r.get("spell"), 1, 10**9)
        if not (item or spell):
            continue
        prof = r.get("prof") if r.get("prof") in PROFS else None
        slot = r.get("slot")   # enchants (Craftline 0.3.10): which slot they go on
        recipes[key] = {"item": item, "spell": spell, "made": _int(r.get("made"), 1, 1000) or 1,
                        "prof": prof, "name": _text(r.get("name")), "reagents": reagents,
                        "icon": _int(r.get("icon"), 1, 99_999_999),
                        "slot": slot if isinstance(slot, str) and RECIPE_SLOT_RE.match(slot) else None}

    from . import craftlists
    lists = craftlists.parse(data, account, members=MEMBERS_LIVE[0])
    wanted = {r["item"] for r in recipes.values() if r["item"]} | craftlists.item_ids(lists)
    wanted |= {rid for r in recipes.values() for rid, _ in r["reagents"]}
    items = {}
    for raw_id, it in (data.get("items") or {}).items():
        iid = _int(raw_id, 1, 10**9)
        if iid not in wanted or not isinstance(it, dict):
            continue
        slot = it.get("slot")
        items[iid] = {"n": _text(it.get("n")), "i": _int(it.get("i"), 0, 2**40),
                      "ah": _int(it.get("ah"), 1), "v": _int(it.get("v"), 1),
                      "t": _int(it.get("t"), 0, 2**40),
                      # optional (newer Craftline): quality, item level, required level, class, subclass, slot
                      "q": _int(it.get("q"), 0, 8), "ilvl": _int(it.get("lvl"), 0, 1000),
                      "req": _int(it.get("req"), 0, 200), "cls": _int(it.get("cls"), 0, 100),
                      "sub": _int(it.get("sub"), 0, 100),
                      "slot": slot if isinstance(slot, str) and re.match(r"^INVTYPE_[A-Z0-9_]{1,30}$", slot) else None,
                      "tt": tooltips.parse(it.get("tt"))}   # tooltip lines as in the game (optional)
        if len(items) > MAX_ITEMS:
            raise UploadError("too many items")

    from . import cooldowns
    return {"account": account, "locale": locale, "chars": chars, "recipes": recipes,
            "items": items, "skipped": skipped, "lists": lists, "cds": cooldowns.parse(data)}


# ------------------------------------------------------------------- import
def import_upload(con: sqlite3.Connection, discord_id: str, up: dict) -> ImportResult:
    res = ImportResult(skipped=list(up["skipped"]))
    t = now()
    con.execute("BEGIN IMMEDIATE")
    try:
        owner = con.execute("SELECT discord_id FROM wow_accounts WHERE account_id = ?",
                            (up["account"],)).fetchone()
        if owner and owner["discord_id"] != discord_id:
            raise UploadError("this Craftline account is already linked to someone else")
        if not owner:
            con.execute("INSERT INTO wow_accounts (account_id, discord_id) VALUES (?, ?)",
                        (up["account"], discord_id))

        # characters of this account that are no longer in the file go away
        names = list(up["chars"])
        if names:
            con.execute(
                f"DELETE FROM chars WHERE account_id = ? AND name NOT IN ({','.join('?' * len(names))})",
                (up["account"], *names))
        else:
            con.execute("DELETE FROM chars WHERE account_id = ?", (up["account"],))

        for name, c in up["chars"].items():
            row = con.execute(
                "SELECT c.account_id, a.discord_id FROM chars c JOIN wow_accounts a USING (account_id) "
                "WHERE c.name = ?", (name,)).fetchone()
            if row and row["discord_id"] != discord_id:
                res.skipped.append(name)      # name taken by another person's character
                continue
            con.execute(
                "INSERT INTO chars (name, account_id, class, stamp, updated) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET account_id = excluded.account_id, class = excluded.class, "
                "stamp = excluded.stamp, updated = excluded.updated",
                (name, up["account"], c["class"], c["stamp"], t))
            con.execute("DELETE FROM char_profs WHERE char_name = ?", (name,))
            con.execute("DELETE FROM char_recipes WHERE char_name = ?", (name,))
            for prof, p in c["profs"].items():
                con.execute("INSERT INTO char_profs VALUES (?, ?, ?, ?)", (name, prof, p["rank"], p["max"]))
                con.executemany("INSERT OR IGNORE INTO char_recipes VALUES (?, ?, ?)",
                                [(name, prof, k) for k in p["recipes"]])
            res.chars += 1

        for key, r in up["recipes"].items():
            con.execute(
                "INSERT INTO recipes (key, item, spell, made, prof, name, reagents, updated, icon, slot) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET item = excluded.item, "
                "spell = excluded.spell, made = excluded.made, prof = COALESCE(excluded.prof, recipes.prof), "
                "name = COALESCE(excluded.name, recipes.name), reagents = excluded.reagents, "
                "updated = excluded.updated, icon = COALESCE(excluded.icon, recipes.icon), "
                "slot = COALESCE(excluded.slot, recipes.slot)",
                (key, r["item"], r["spell"], r["made"], r["prof"], r["name"], json.dumps(r["reagents"]), t, r["icon"],
                 r.get("slot")))
            res.recipes += 1

        for iid, it in up["items"].items():
            merge_item(con, iid, it, up["locale"])
            tooltips.store(con, iid, up["locale"], it.get("tt"))
            res.items += 1

        if up.get("lists") is not None:   # collection lists (only when that part is live)
            from . import craftlists
            craftlists.store(con, up["account"], up["lists"])
        if up.get("cds") is not None:     # profession cooldowns (only when that part is live)
            from . import cooldowns
            cooldowns.store(con, up["account"], up["cds"])

        con.execute("UPDATE users SET last_upload = ? WHERE discord_id = ?", (t, discord_id))
        prune_game_data(con)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return res


def merge_item(con: sqlite3.Connection, iid: int, it: dict, locale: str | None) -> None:
    """Name/icon: newest upload wins if it has one. Prices: a price is only
    replaced by a newer reading; a missing price never deletes a known one."""
    old = con.execute("SELECT * FROM items WHERE id = ?", (iid,)).fetchone()
    if not old:
        con.execute("INSERT INTO items (id, name, icon, ah, vendor, t, locale) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (iid, it["n"], it["i"], it["ah"], it["v"], it["t"] if (it["ah"] or it["v"]) else None,
                     locale))
        old = con.execute("SELECT * FROM items WHERE id = ?", (iid,)).fetchone()
    extra = {k: it.get(k) for k in ("q", "ilvl", "req", "cls", "sub", "slot") if it.get(k) is not None}
    if extra:
        con.execute("UPDATE items SET " + ", ".join(f"{k} = ?" for k in extra) + " WHERE id = ?",
                    (*extra.values(), iid))
    name = it["n"] or old["name"]
    icon = it["i"] or old["icon"]
    ah, vendor, t = old["ah"], old["vendor"], old["t"]
    newer = it["t"] is not None and (t is None or it["t"] >= t)
    if newer and (it["ah"] or it["v"]):
        ah = it["ah"] or ah
        vendor = it["v"] or vendor
        t = it["t"]
    con.execute("UPDATE items SET name = ?, icon = ?, ah = ?, vendor = ?, t = ?, locale = ? WHERE id = ?",
                (name, icon, ah, vendor, t, locale if it["n"] else old["locale"], iid))


# ------------------------------------------------------------------ queries
def unit_price(row) -> int | None:
    vals = [v for v in (row["ah"], row["vendor"]) if v]
    return min(vals) if vals else None


def recipe_title(r) -> str:
    return r["item_name"] or r["name"] or r["key"]


def search(con: sqlite3.Connection, q: str = "", prof: str | None = None, limit: int = 300) -> list[dict]:
    sql = """
        SELECT r.key, r.name, r.prof, i.name AS item_name, COUNT(DISTINCT cr.char_name) AS crafters
          FROM recipes r
          JOIN char_recipes cr ON cr.recipe_key = r.key
          LEFT JOIN items i ON i.id = r.item
         WHERE 1 = 1"""
    args: list = []
    if q:
        sql += " AND (COALESCE(i.name, '') LIKE ? OR COALESCE(r.name, '') LIKE ?)"
        like = f"%{q.strip()}%"
        args += [like, like]
    if prof:
        sql += " AND r.prof = ?"
        args.append(prof)
    sql += " GROUP BY r.key ORDER BY COALESCE(i.name, r.name, r.key) COLLATE NOCASE LIMIT ?"
    args.append(limit)
    return [dict(row, title=recipe_title(row)) for row in con.execute(sql, args)]


def recipe(con: sqlite3.Connection, key: str) -> dict | None:
    r = con.execute("""SELECT r.*, i.name AS item_name, i.ah, i.vendor, i.t, i.icon AS icon_item
                         FROM recipes r LEFT JOIN items i ON i.id = r.item WHERE r.key = ?""",
                    (key,)).fetchone()
    if not r:
        return None
    mats, total, complete, oldest = [], 0, True, None
    for rid, count in json.loads(r["reagents"]):
        it = con.execute("SELECT * FROM items WHERE id = ?", (rid,)).fetchone()
        each = unit_price(it) if it else None
        if each is None:
            complete = False
        else:
            total += each * count
        if it and it["t"]:
            oldest = it["t"] if oldest is None else min(oldest, it["t"])
        mats.append({"id": rid, "name": (it["name"] if it else None) or f"Item {rid}", "count": count,
                     "icon": it["icon"] if it else None,
                     "each": each, "total": each * count if each is not None else None})
    crafters = [dict(row) for row in con.execute("""
        SELECT c.name AS char, c.class, u.name AS player, u.discord_id, p.rank, p.max
          FROM char_recipes cr
          JOIN chars c ON c.name = cr.char_name
          JOIN wow_accounts a ON a.account_id = c.account_id
          JOIN users u ON u.discord_id = a.discord_id
          LEFT JOIN char_profs p ON p.char_name = c.name AND p.prof = cr.prof
         WHERE cr.recipe_key = ?
         ORDER BY u.name COLLATE NOCASE, c.name COLLATE NOCASE""", (key,))]
    return {"key": key, "title": recipe_title(r), "prof": r["prof"], "made": r["made"],
            "icon": r["icon_item"] or r["icon"],
            "item": r["item"], "market": r["ah"], "mats": mats, "cost": total,
            "complete": complete, "price_time": oldest, "crafters": crafters}


def crafter(con: sqlite3.Connection, discord_id: str) -> dict | None:
    u = con.execute("SELECT discord_id, name, last_upload FROM users WHERE discord_id = ?",
                    (discord_id,)).fetchone()
    if not u:
        return None
    chars = []
    for c in con.execute("""SELECT c.* FROM chars c JOIN wow_accounts a USING (account_id)
                             WHERE a.discord_id = ? ORDER BY c.name COLLATE NOCASE""", (discord_id,)):
        profs = [dict(p, count=con.execute(
                    "SELECT COUNT(*) FROM char_recipes WHERE char_name = ? AND prof = ?",
                    (c["name"], p["prof"])).fetchone()[0])
                 for p in con.execute("SELECT * FROM char_profs WHERE char_name = ? ORDER BY prof",
                                      (c["name"],))]
        chars.append({"name": c["name"], "class": c["class"], "updated": c["updated"], "profs": profs})
    return {"user": dict(u), "chars": chars}


def professions(con: sqlite3.Connection) -> list[dict]:
    out = []
    for prof in PROFS:
        rows = [dict(r) for r in con.execute("""
            SELECT c.name AS char, c.class, u.name AS player, u.discord_id, p.rank, p.max,
                   (SELECT COUNT(*) FROM char_recipes cr WHERE cr.char_name = c.name AND cr.prof = p.prof) AS recipes
              FROM char_profs p
              JOIN chars c ON c.name = p.char_name
              JOIN wow_accounts a ON a.account_id = c.account_id
              JOIN users u ON u.discord_id = a.discord_id
             WHERE p.prof = ?
             ORDER BY p.rank DESC, c.name COLLATE NOCASE""", (prof,))]
        if rows:
            out.append({"prof": prof, "name": PROF_NAMES[prof], "rows": rows})
    return out


def money(copper: int | None) -> str:
    if copper is None:
        return "–"
    g, rest = divmod(int(copper), 10000)
    s, c = divmod(rest, 100)
    parts = []
    if g:
        parts.append(f"{g:,}g".replace(",", "."))
    if s or g:
        parts.append(f"{s}s")
    parts.append(f"{c}c")
    return " ".join(parts)


# ------------------------------------------------------------------ the shop
QUALITY = ["poor", "common", "uncommon", "rare", "epic", "legendary", "artifact", "heirloom"]
QUALITY_NAMES = ["Poor", "Common", "Uncommon", "Rare", "Epic", "Legendary", "Artifact", "Heirloom"]
CATEGORIES = [("all", "Everything"), ("weapons", "Weapons"), ("armor", "Armor"), ("consumables", "Consumables"),
              ("enchants", "Enchants"), ("bags", "Bags"), ("materials", "Materials"), ("other", "Other")]
CATEGORY_NAMES = dict(CATEGORIES)
SORTS = [("name", "Name"), ("cost", "Mat cost: low to high"), ("cost_desc", "Mat cost: high to low"),
         ("crafters", "Most crafters"), ("market", "Auction price")]
PAGE_SIZE = 24


def category(key: str, prof: str | None, cls: int | None) -> str:
    if key.startswith("e") or (prof == "enchanting" and cls is None):
        return "enchants"
    if cls is not None:  # WoW item class ids
        return {2: "weapons", 4: "armor", 1: "bags", 0: "consumables", 7: "materials", 3: "materials",
                5: "materials"}.get(cls, "other")
    # older uploads without item class: a guess by profession
    if prof in ("alchemy", "cooking", "firstaid", "poisons"):
        return "consumables"
    if prof == "mining":
        return "materials"
    return "other"


def _catalog(con) -> tuple[list[dict], dict]:
    items = {r["id"]: dict(r) for r in con.execute("SELECT * FROM items")}
    crafters: dict[str, list] = {}
    for r in con.execute("""
        SELECT cr.recipe_key, c.name AS char, c.class, u.name AS player, u.discord_id, p.rank, p.max
          FROM char_recipes cr
          JOIN chars c ON c.name = cr.char_name
          JOIN wow_accounts a ON a.account_id = c.account_id
          JOIN users u ON u.discord_id = a.discord_id
          LEFT JOIN char_profs p ON p.char_name = c.name AND p.prof = cr.prof
         ORDER BY u.name COLLATE NOCASE, c.name COLLATE NOCASE"""):
        crafters.setdefault(r["recipe_key"], []).append(dict(r))
    out = []
    for r in con.execute("SELECT * FROM recipes"):
        if r["key"] not in crafters:
            continue
        it = items.get(r["item"]) or {}
        cost, complete = 0, True
        mats = json.loads(r["reagents"])
        for rid, count in mats:
            each = unit_price(items[rid]) if rid in items else None
            if each is None:
                complete = False
            else:
                cost += each * count
        q = it.get("q")
        out.append({
            "key": r["key"], "title": it.get("name") or r["name"] or r["key"], "prof": r["prof"], "item": r["item"],
            "made": r["made"], "cost": cost if mats else None, "complete": complete,
            "market": it.get("ah"), "q": q, "quality": QUALITY[q] if q is not None and q < len(QUALITY) else None,
            "ilvl": it.get("ilvl"), "req": it.get("req"), "slot": it.get("slot"),
            "place": place_of(r["slot"] if "slot" in r.keys() else None, it.get("slot")),
            "cat": category(r["key"], r["prof"], it.get("cls")),
            "icon": it.get("icon") or r["icon"],
            "crafters": crafters[r["key"]],
        })
    return out, items


RECIPE_SLOT_RE = re.compile(r"^(INVTYPE_[A-Z0-9_]{1,30}|WEAPON|2HWEAPON)$")
# Shop filter "Slot": enchants have their own slot (recipes.slot), items theirs (items.slot); robes count as chest
# and one-hand weapons as weapon, like in the game.
PLACES = [("INVTYPE_HEAD", "Head"), ("INVTYPE_NECK", "Neck"), ("INVTYPE_SHOULDER", "Shoulder"),
          ("INVTYPE_CLOAK", "Cloak"), ("INVTYPE_CHEST", "Chest"), ("INVTYPE_BODY", "Shirt"),
          ("INVTYPE_TABARD", "Tabard"), ("INVTYPE_WRIST", "Wrist"), ("INVTYPE_HAND", "Hands"),
          ("INVTYPE_WAIST", "Waist"), ("INVTYPE_LEGS", "Legs"), ("INVTYPE_FEET", "Feet"),
          ("INVTYPE_FINGER", "Finger"), ("INVTYPE_TRINKET", "Trinket"), ("WEAPON", "Weapon"),
          ("2HWEAPON", "Two-hand weapon"), ("INVTYPE_SHIELD", "Shield"), ("INVTYPE_HOLDABLE", "Held in off hand"),
          ("INVTYPE_RANGED", "Ranged"), ("INVTYPE_THROWN", "Thrown"), ("INVTYPE_AMMO", "Ammo"),
          ("INVTYPE_BAG", "Bag")]
PLACE_NAMES = dict(PLACES)
_PLACE_ALIAS = {"INVTYPE_ROBE": "INVTYPE_CHEST", "INVTYPE_2HWEAPON": "2HWEAPON", "INVTYPE_WEAPON": "WEAPON",
                "INVTYPE_WEAPONMAINHAND": "WEAPON", "INVTYPE_WEAPONOFFHAND": "WEAPON",
                "INVTYPE_RANGEDRIGHT": "INVTYPE_RANGED", "INVTYPE_QUIVER": "INVTYPE_BAG"}


def place_of(recipe_slot: str | None, item_slot: str | None) -> str | None:
    s = recipe_slot or item_slot
    s = _PLACE_ALIAS.get(s, s)
    return s if s in PLACE_NAMES else None


def shop(con, uid: str, q: str = "", profs=(), players=(), cat: str = "all", max_cost: int | None = None,
         mine: bool = False, rarity=(), sort: str = "name", page: int = 1, places=()) -> dict:
    allrec, _ = _catalog(con)
    has_quality = any(r["q"] is not None for r in allrec)
    ql = q.strip().lower()

    def keep(r, skip=None):
        if ql and ql not in r["title"].lower():
            return False
        if skip != "cat" and cat != "all" and r["cat"] != cat:
            return False
        if skip != "prof" and profs and r["prof"] not in profs:
            return False
        if players and not any(c["discord_id"] in players for c in r["crafters"]):
            return False
        if mine and not any(c["discord_id"] == uid for c in r["crafters"]):
            return False
        if max_cost is not None and (r["cost"] is None or r["cost"] > max_cost):
            return False
        if skip != "rarity" and rarity and r["quality"] not in rarity:
            return False
        if skip != "place" and places and r["place"] not in places:
            return False
        return True

    rows = [r for r in allrec if keep(r)]
    keyf = {
        "cost": lambda r: (r["cost"] is None, r["cost"] or 0, r["title"].lower()),
        "cost_desc": lambda r: (r["cost"] is None, -(r["cost"] or 0), r["title"].lower()),
        "crafters": lambda r: (-len(r["crafters"]), r["title"].lower()),
        "market": lambda r: (r["market"] is None, -(r["market"] or 0), r["title"].lower()),
    }.get(sort, lambda r: r["title"].lower())
    rows.sort(key=keyf)
    for r in rows:
        r["mine"] = any(c["discord_id"] == uid for c in r["crafters"])
        names = []
        for c in r["crafters"]:  # one name per person
            if c["player"] not in names:
                names.append(c["player"])
        r["by"] = names
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(1, page), pages)
    prof_counts = {}
    for r in allrec:
        if keep(r, skip="prof"):
            prof_counts[r["prof"]] = prof_counts.get(r["prof"], 0) + 1
    rarity_counts = {}
    for r in allrec:
        if r["quality"] and keep(r, skip="rarity"):
            rarity_counts[r["quality"]] = rarity_counts.get(r["quality"], 0) + 1
    place_counts = {}
    for r in allrec:
        if r["place"] and keep(r, skip="place"):
            place_counts[r["place"]] = place_counts.get(r["place"], 0) + 1
    cat_counts = {}
    for r in allrec:
        if keep(r, skip="cat"):
            cat_counts[r["cat"]] = cat_counts.get(r["cat"], 0) + 1
    people = {}
    for r in allrec:
        for c in r["crafters"]:
            people[c["discord_id"]] = c["player"]
    return {"rows": rows[(page - 1) * PAGE_SIZE: page * PAGE_SIZE], "total": len(rows), "page": page,
            "pages": pages, "first": (page - 1) * PAGE_SIZE + 1 if rows else 0,
            "last": min(page * PAGE_SIZE, len(rows)), "prof_counts": prof_counts,
            "cat_counts": cat_counts, "rarity_counts": rarity_counts, "place_counts": place_counts, "people": sorted(people.items(), key=lambda kv: kv[1].lower()),
            "has_quality": has_quality, "total_all": len(allrec)}


def product(con, uid: str, key: str) -> dict | None:
    r = recipe(con, key)
    if not r:
        return None
    it = con.execute("SELECT * FROM items WHERE id = ?", (r["item"],)).fetchone() if r["item"] else None
    q = it["q"] if it else None
    r["quality"] = QUALITY[q] if q is not None and q < len(QUALITY) else None
    r["quality_name"] = QUALITY_NAMES[q] if q is not None and q < len(QUALITY_NAMES) else None
    r["ilvl"] = it["ilvl"] if it else None
    r["req"] = it["req"] if it else None
    r["cat"] = category(key, r["prof"], it["cls"] if it else None)
    r["mine"] = any(c["discord_id"] == uid for c in r["crafters"])
    names = []
    for c in r["crafters"]:
        if c["player"] not in names:
            names.append(c["player"])
    r["by"] = names
    r["saves"] = (r["market"] - r["cost"]) if (r["market"] and r["complete"] and r["cost"]) else None
    return r


def money_html(copper: int | None, unit: str = "") -> str:
    """Gold, silver and copper with WoW colours (safe HTML)."""
    from markupsafe import Markup
    if copper is None:
        return Markup('<span class="money none">–</span>')
    g, rest = divmod(int(copper), 10000)
    s, c = divmod(rest, 100)
    parts = []
    if g:
        parts.append(f'{g:,}<i class="g">g</i>'.replace(",", "."))
    if s or (g and c):
        parts.append(f'{s}<i class="s">s</i>')
    if c or not parts:
        parts.append(f'{c}<i class="c">c</i>')
    return Markup('<span class="money">' + " ".join(parts) + "</span>")
