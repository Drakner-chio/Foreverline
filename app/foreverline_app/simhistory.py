"""Simline history: every finished sim, one entry per spec, to look things up later.

An entry belongs to the person whose character it was. Others in the group see it only while that person shares
their sims (users.sim_share, off by default). Entries stay until they are deleted, or go with the account.
Talent trees come from WoWSims (MIT licence) and the game's own tables: tools/talents.py writes talents.json.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import zlib
from pathlib import Path

from .craftline import QUALITY

SCHEMA = """
CREATE TABLE IF NOT EXISTS sl_history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE,
    char         TEXT NOT NULL,
    class        TEXT NOT NULL,
    level        INTEGER NOT NULL,
    at           INTEGER NOT NULL,
    hash         TEXT NOT NULL,                       -- the job it is from
    spec         TEXT NOT NULL,
    title        TEXT NOT NULL,                       -- the spec's German name
    fights       TEXT NOT NULL,                       -- "raid,boss,pack"; empty for an estimate
    dps          REAL NOT NULL DEFAULT 0,             -- of the first fight
    threat       REAL NOT NULL DEFAULT 0,
    words        TEXT NOT NULL,                       -- names of the items in the sets, for the search
    data         BLOB NOT NULL,                       -- the spec's result with buffs and talents, compressed JSON
    UNIQUE (discord_id, char, hash, spec)
);
CREATE INDEX IF NOT EXISTS sl_history_at ON sl_history(at);
CREATE TABLE IF NOT EXISTS sl_icons (                 -- icon of an item as the game tells it, no personal data
    item         INTEGER PRIMARY KEY,
    icon         INTEGER NOT NULL,
    q            INTEGER
);
"""

ON = [True]              # switch "sim_history"
PER_PAGE = 24
FIGHTS = (("raid", "Raid boss"), ("boss", "Dungeon boss"), ("pack", "Dungeon cleave"))
SORTS = (("new", "Newest first"), ("old", "Oldest first"), ("best", "Highest value"))
TREES = json.loads((Path(__file__).parent / "talents.json").read_text())
# The keys are those of the addon (Buffs.lua) and the worker.
BUFFS = {
    "fort": "Fortitude", "spirit": "Divine Spirit", "ai": "Arcane Intellect", "motw": "Mark of the Wild",
    "lotp": "Leader of the Pack", "moonkin": "Moonkin Aura", "faerie": "Faerie Fire", "kings": "Blessing of Kings",
    "might": "Blessing of Might", "wisdom": "Blessing of Wisdom", "jow": "Judgement of Wisdom",
    "soe": "Strength of Earth", "wf": "Windfury", "goa": "Grace of Air", "mana": "Mana Spring", "shout": "Battle Shout",
    "sunder": "Sunder Armor", "demo": "Demoralizing Shout", "expose": "Expose Armor", "trueshot": "Trueshot Aura",
    "mark": "Hunter's Mark", "coe": "Curse of Elements", "cor": "Curse of Recklessness", "pact": "Blood Pact",
    "food": "Food", "oil": "Weapon oil or stone", "flask": "Flask", "elixir": "Elixirs and scrolls",
    "potion": "Potions and bombs",
}


def migrate(con) -> None:
    if "sim_share" not in {r["name"] for r in con.execute("PRAGMA table_info(users)")}:
        con.execute("ALTER TABLE users ADD COLUMN sim_share INTEGER")   # the group sees this person's sims (NULL = no)


# ------------------------------------------------------------------ writing
def _field(export: str, key: str) -> str:
    for part in export.split(";"):
        if part.startswith(key + "="):
            return part[len(key) + 1:]
    return ""


def record(con: sqlite3.Connection, job: str, only: tuple | None = None) -> int:
    """Files a finished job for every character it was simmed for, or only for (person, character).
    Called inside a transaction."""
    if not ON[0]:
        return 0
    j = con.execute("SELECT export, result, finished FROM sl_jobs WHERE hash = ? AND state = 2", (job,)).fetchone()
    if not j or not j["result"]:
        return 0
    res, n = json.loads(j["result"]), 0
    chars = con.execute("SELECT DISTINCT discord_id, char, class, level FROM sl_chars WHERE hash = ?", (job,)).fetchall()
    if only:
        chars = [c for c in chars if (c["discord_id"], c["char"]) == only]
    for p in res["profiles"]:
        if p.get("err") or not p.get("set"):
            continue
        fights = {} if p.get("est") else {p.get("fight") or "raid": p, **{k: d for k, d in (p.get("scenes") or {}).items()
                                                                          if isinstance(d, dict) and not d.get("err")}}
        words = sorted({str(i.get("name") or "") for d in (fights.values() or [p]) for i in d.get("set") or []})
        entry = {"p": p, "sim": res.get("sim"), "race": _field(j["export"], "race"), "prof": _field(j["export"], "prof"),
                 "rb": _field(j["export"], "rb"), "db": _field(j["export"], "db")}
        blob = zlib.compress(json.dumps(entry, ensure_ascii=False, separators=(",", ":")).encode())
        for c in chars:
            n += con.execute(
                """INSERT INTO sl_history (discord_id, char, class, level, at, hash, spec, title, fights, dps, threat, words, data)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(discord_id, char, hash, spec) DO NOTHING""",
                (c["discord_id"], c["char"], c["class"], c["level"], j["finished"] or int(time.time()), job, p["key"],
                 str(p.get("name") or p["key"]),
                 ",".join(k for k, _ in FIGHTS if k in fights), float(p.get("dps") or 0), float(p.get("threat") or 0),
                 "\n".join(words).lower(), blob)).rowcount
    return n


def store_icons(con: sqlite3.Connection, text) -> None:
    """"item:icon:quality,…" as the addon reads it from the game. The first answer for an item stays."""
    if not ON[0]:
        return
    found = re.findall(r"(?:^|,)([1-9][0-9]{0,8}):([1-9][0-9]{0,7}):([0-7]?)(?=,|$)", str(text or "")[:20_000], re.ASCII)
    con.executemany("""INSERT INTO sl_icons (item, icon, q) VALUES (?, ?, ?)
                       ON CONFLICT(item) DO UPDATE SET q = COALESCE(q, excluded.q)""",
                    [(int(a), int(b), int(q) if q else None) for a, b, q in found[:600]])


def look(con: sqlite3.Connection, item) -> dict:
    """Icon and quality of an item, as far as any addon told."""
    r = con.execute("""SELECT COALESCE((SELECT icon FROM sl_icons WHERE item = ?1), (SELECT icon FROM items WHERE id = ?1),
                                       (SELECT icon FROM gs_items WHERE id = ?1)) AS icon,
                              COALESCE((SELECT q FROM sl_icons WHERE item = ?1), (SELECT q FROM gs_items WHERE id = ?1)) AS q""",
                    (item,)).fetchone()
    q = r["q"]
    return {"icon": r["icon"], "q": q, "quality": QUALITY[q] if q is not None and 0 <= q < len(QUALITY) else "none"}


# ------------------------------------------------------------------ sharing and deleting
def shares(con, uid: str) -> bool:
    r = con.execute("SELECT sim_share FROM users WHERE discord_id = ?", (uid,)).fetchone()
    return bool(r and r["sim_share"])


def set_share(con, uid: str, on: bool) -> None:
    con.execute("UPDATE users SET sim_share = ? WHERE discord_id = ?", (1 if on else 0, uid))


def delete(con, uid: str, entry: int | None = None) -> int:
    """One entry, or all of them – only ever one's own."""
    if entry is None:
        return con.execute("DELETE FROM sl_history WHERE discord_id = ?", (uid,)).rowcount
    return con.execute("DELETE FROM sl_history WHERE discord_id = ? AND id = ?", (uid, entry)).rowcount


# ------------------------------------------------------------------ reading
VISIBLE = "(h.discord_id = :me OR u.sim_share = 1)"      # the one rule about who sees what


def _card(con, r) -> dict:
    d = {k: r[k] for k in ("id", "discord_id", "char", "class", "level", "at", "spec", "dps", "threat", "player")}
    e = json.loads(zlib.decompress(r["data"]))
    d["name"], d["entry"], d["p"] = r["char"].rsplit("-", 1)[0], e, e["p"]
    d["est"] = bool(e["p"].get("est"))
    d["fights"] = [] if d["est"] else fights_of(e["p"])
    weapon = next((i for s in (16, 18, 5) for i in e["p"].get("set") or [] if i.get("slot") == s), None)
    d["item"] = weapon
    d["look"] = look(con, weapon["id"]) if weapon else {"icon": None, "q": None, "quality": "none"}
    return d


def fights_of(p: dict) -> list[dict]:
    """The simmed fights in their usual order, each with its own set."""
    all_ = {p.get("fight") or "raid": p, **(p.get("scenes") or {})}
    return [{**all_[k], "key": k, "title": title} for k, title in FIGHTS
            if isinstance(all_.get(k), dict) and not all_[k].get("err")]


def search(con, uid: str, cls: str = "", specs=(), fights=(), who=(), mine: bool = False, q: str = "",
           sort: str = "new", page: int = 1) -> dict:
    base, args = f"FROM sl_history h JOIN users u USING (discord_id) WHERE {VISIBLE}", {"me": uid}
    classes = {r[0]: r[1] for r in con.execute(f"SELECT h.class, COUNT(*) {base} GROUP BY h.class", args)}
    if cls:
        base += " AND h.class = :cls"
        args["cls"] = cls
    spec_counts = [{"cls": r[0], "key": r[1], "name": r[2], "n": r[3]} for r in con.execute(
        f"SELECT h.class, h.spec, MAX(h.title), COUNT(*) {base} GROUP BY h.class, h.spec ORDER BY h.class, h.spec", args)]
    people = [(r[0], r[1], r[2]) for r in con.execute(
        f"SELECT h.discord_id, u.name, COUNT(*) {base} GROUP BY h.discord_id ORDER BY u.name COLLATE NOCASE", args)]

    def any_of(column, values, name):
        nonlocal base
        if values:
            base += f" AND {column} IN ({','.join(f':{name}{n}' for n in range(len(values)))})"
            args.update({f"{name}{n}": v for n, v in enumerate(values)})
    any_of("h.spec", list(specs), "s")
    any_of("h.discord_id", list(who), "w")
    for n, f in enumerate(fights):       # each ticked fight has to be there
        base += f" AND ',' || h.fights || ',' LIKE :f{n}"
        args[f"f{n}"] = f"%,{f},%"
    if mine:
        base += " AND h.discord_id = :me"
    for n, word in enumerate(q.lower().split()[:6]):
        esc = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        base += f" AND (h.words LIKE :q{n} ESCAPE '\\' OR LOWER(h.char) LIKE :q{n} ESCAPE '\\' OR LOWER(u.name) LIKE :q{n} ESCAPE '\\')"
        args[f"q{n}"] = f"%{esc}%"
    total = con.execute(f"SELECT COUNT(*) {base}", args).fetchone()[0]
    pages = max(1, -(-total // PER_PAGE))
    page = min(max(page, 1), pages)
    order = {"old": "h.at, h.id", "best": "h.dps DESC, h.threat DESC, h.at DESC"}.get(sort, "h.at DESC, h.id DESC")
    rows = con.execute(f"SELECT h.*, u.name AS player {base} ORDER BY {order} LIMIT {PER_PAGE} OFFSET {(page - 1) * PER_PAGE}",
                       args).fetchall()
    return {"rows": [_card(con, r) for r in rows], "total": total, "page": page, "pages": pages, "classes": classes,
            "all": sum(classes.values()), "specs": spec_counts, "people": people,
            "first": (page - 1) * PER_PAGE + 1, "last": (page - 1) * PER_PAGE + len(rows)}


CELL = 62       # pixels per talent; app.css draws the grid with the same


def _arrow(a, b) -> str:
    """The way from a talent to the one that needs it, as an SVG path ending in an arrowhead."""
    half, icon = CELL // 2, 22
    (r1, c1), (r2, c2) = a, b
    x1, y1, x2, y2 = c1 * CELL + half, r1 * CELL + half, c2 * CELL + half, r2 * CELL + half
    if r1 == r2:
        d = 1 if x2 > x1 else -1
        tip = x2 - d * icon
        return f"M{x1 + d * icon} {y1}H{tip - d * 5}M{tip - d * 7} {y1 - 5}L{tip} {y1}L{tip - d * 7} {y1 + 5}"
    tip = y2 - icon
    side = f"M{x1} {y1 + icon}V{tip - 5}" if c1 == c2 else f"M{x1 + (icon if x2 > x1 else -icon)} {y1}H{x2}V{tip - 5}"
    return side + f"M{x2 - 5} {tip - 7}L{x2} {tip}L{x2 + 5} {tip - 7}"


def trees(cls: str, talents: str | None) -> list[dict] | None:
    """The talent trees with the points spent, as rows of cells with icon and texts, and the arrows between them.
    None when the text does not fit the class."""
    if not talents or cls not in TREES or not re.fullmatch(r"[0-9-]+", str(talents)):
        return None
    parts, out = talents.split("-"), []
    if len(parts) > 3:
        return None
    for n, tree in enumerate(TREES[cls]):
        pts = parts[n] if n < len(parts) else ""
        if len(pts) > len(tree["t"]):
            return None
        rows = [[None] * 4 for _ in range(max(t["at"][0] for t in tree["t"]) + 1)]
        spent = 0
        for i, t in enumerate(tree["t"]):
            have = min(int(pts[i]) if i < len(pts) else 0, t["max"])
            spent += have
            rows[t["at"][0]][t["at"][1]] = {**t, "have": have}
        arrows = []
        for t in tree["t"]:
            if t["need"]:
                first = rows[t["need"][0]][t["need"][1]]
                arrows.append({"d": _arrow(t["need"], t["at"]), "on": bool(first) and first["have"] == first["max"]})
        out.append({"name": tree["name"], "spent": spent, "rows": rows, "arrows": sorted(arrows, key=lambda a: a["on"]),
                    "w": 4 * CELL, "h": len(rows) * CELL})
    return out


def talent_icons(con: sqlite3.Connection) -> list[int]:
    """Icons of the classes that are in the history."""
    return [t["icon"] for r in con.execute("SELECT class FROM sl_history GROUP BY class ORDER BY MAX(at) DESC")
            for tree in TREES.get(r[0], []) for t in tree["t"]]


def buffs(entry: dict, fight: str) -> list[str] | None:
    """Names of the buffs a fight was simmed with; None = nothing was chosen, so the usual ones."""
    text = entry.get("rb" if fight == "raid" else "db") or ""
    if not text:
        return None
    return [BUFFS[k] for k in text.split(",") if k in BUFFS]


def detail(con, uid: str, entry: int, fight: str = "") -> dict | None:
    r = con.execute(f"SELECT h.*, u.name AS player FROM sl_history h JOIN users u USING (discord_id) WHERE h.id = :id AND {VISIBLE}",
                    {"id": entry, "me": uid}).fetchone()
    if not r:
        return None
    d = _card(con, r)
    d["f"] = next((f for f in d["fights"] if f["key"] == fight), None) or (d["fights"][0] if d["fights"] else {**d["p"], "key": ""})
    d["looks"] = {i["id"]: look(con, i["id"]) for k in ("set", "upgrades") for i in d["f"].get(k) or []}
    for s in d["f"].get("setups") or []:
        d["looks"].update({i["id"]: look(con, i["id"]) for i in s.get("items") or []})
    d["trees"] = trees(d["class"], d["p"].get("talents"))
    d["buffs"] = [] if d["est"] else buffs(d["entry"], d["f"]["key"])
    d["mine"] = r["discord_id"] == uid
    d["others"] = [dict(o) for o in con.execute(
        f"""SELECT h.id, h.at, h.dps, h.threat FROM sl_history h JOIN users u USING (discord_id)
             WHERE h.discord_id = :who AND h.char = :char AND h.spec = :spec AND h.id <> :id AND {VISIBLE}
             ORDER BY h.at DESC LIMIT 10""",
        {"who": r["discord_id"], "char": r["char"], "spec": r["spec"], "id": entry, "me": uid})]
    return d
