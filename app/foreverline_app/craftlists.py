"""Craftline collection lists ("Sammellisten") on app.foreverline.de.

Craftline shares the lists in the game; here everyone uploads only their own part:

* list headers they changed last (name, note, removed) and the lines they changed last,
* how many of the listed items their own characters have together (bags + bank).

The server merges like the addon: per header and per line the newest change (``u``) wins.
Everything a person uploaded goes with their account (ON DELETE CASCADE).
"""
from __future__ import annotations

import json
import re
import sqlite3

from . import craftline

SCHEMA = """
CREATE TABLE IF NOT EXISTS cl_lists (
    id           TEXT PRIMARY KEY,
    name         TEXT,
    note         TEXT,
    created      INTEGER,
    u            INTEGER NOT NULL,
    del          INTEGER NOT NULL DEFAULT 0,
    by_account   TEXT NOT NULL REFERENCES wow_accounts(account_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS cl_entries (
    list_id      TEXT NOT NULL,
    item         INTEGER NOT NULL,
    qty          INTEGER NOT NULL,
    note         TEXT,
    u            INTEGER NOT NULL,
    del          INTEGER NOT NULL DEFAULT 0,
    by_account   TEXT NOT NULL REFERENCES wow_accounts(account_id) ON DELETE CASCADE,
    PRIMARY KEY (list_id, item)
);
CREATE TABLE IF NOT EXISTS cl_members (            -- "takes part" ticks of per-player lists
    list_id      TEXT NOT NULL,
    account_id   TEXT NOT NULL REFERENCES wow_accounts(account_id) ON DELETE CASCADE,
    is_on        INTEGER NOT NULL,
    u            INTEGER NOT NULL,
    PRIMARY KEY (list_id, account_id)
);
CREATE TABLE IF NOT EXISTS cl_imports (            -- lists read in with /list import, sent into the game
    key          TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    text         TEXT NOT NULL,
    v            INTEGER NOT NULL,
    items        INTEGER NOT NULL,
    updated      INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS cl_haves (
    account_id   TEXT PRIMARY KEY REFERENCES wow_accounts(account_id) ON DELETE CASCADE,
    u            INTEGER NOT NULL,
    counts       TEXT NOT NULL                       -- {"itemID": count}
);
"""

ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,60}$")
MAX_LISTS, MAX_LINES, MAX_QTY = 100, 2000, 9999
KEEP = 60 * 86400


def _int(v, lo=0, hi=2**40):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f < lo or f > hi:
        return None
    return int(f)


def _text(v, n):
    return re.sub(r"[\x00-\x1f]", " ", v)[:n] if isinstance(v, str) else ""


def migrate(con: sqlite3.Connection) -> None:
    if "per" not in {r["name"] for r in con.execute("PRAGMA table_info(cl_lists)")}:
        con.execute("ALTER TABLE cl_lists ADD COLUMN per TEXT")      # "player": quantities per player


def parse(data: dict, account: str, members: bool = True) -> dict:
    """Only what this account changed last; anything else in the file is dropped."""
    lists, lines, ticks = {}, [], []
    for lid, l in list((data.get("lists") or {}).items())[:MAX_LISTS]:
        if not (isinstance(lid, str) and ID_RE.match(lid) and isinstance(l, dict)):
            continue
        if l.get("by") == account and _int(l.get("u")) is not None:
            lists[lid] = {"name": _text(l.get("name"), 60), "note": _text(l.get("note"), 120),
                          "created": _int(l.get("created")), "u": _int(l.get("u")), "del": bool(l.get("del")),
                          "per": "player" if l.get("per") == "player" else None}
        mine = (l.get("members") or {}).get(account) if members and isinstance(l.get("members"), dict) else None
        if isinstance(mine, dict) and _int(mine.get("u")) is not None:
            ticks.append({"list": lid, "on": bool(mine.get("on")), "u": _int(mine.get("u"))})
        for item, e in (l.get("entries") or {}).items():
            iid, qty = _int(item, 1, 10**9), _int((e or {}).get("qty"), 0, MAX_QTY) if isinstance(e, dict) else None
            if iid and isinstance(e, dict) and e.get("by") == account and _int(e.get("u")) is not None:
                lines.append({"list": lid, "item": iid, "qty": qty or 0, "note": _text(e.get("note"), 80),
                              "u": _int(e.get("u")), "del": bool(e.get("del"))})
                if len(lines) > MAX_LINES:
                    break
    have = (data.get("haves") or {}).get(account)
    counts = {}
    if isinstance(have, dict):
        for item, n in list((have.get("n") or {}).items())[:MAX_LINES]:
            iid, cnt = _int(item, 1, 10**9), _int(n, 1, 10**6)
            if iid and cnt:
                counts[str(iid)] = cnt
    return {"lists": lists, "lines": lines, "members": ticks,
            "have": {"u": _int(have.get("u")) or 0, "n": counts} if isinstance(have, dict) else None}


def item_ids(parsed: dict) -> set[int]:
    return {ln["item"] for ln in parsed["lines"]} | {int(i) for i in (parsed["have"] or {}).get("n", {})}


def store(con: sqlite3.Connection, account: str, p: dict) -> None:
    """Newest change wins per header and per line (called inside the Craftline import)."""
    for lid, l in p["lists"].items():
        old = con.execute("SELECT u FROM cl_lists WHERE id = ?", (lid,)).fetchone()
        if old and old["u"] >= l["u"]:
            continue
        con.execute("""INSERT INTO cl_lists (id, name, note, created, u, del, by_account, per)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET name = excluded.name, note = excluded.note,
                       created = COALESCE(cl_lists.created, excluded.created), u = excluded.u,
                       del = excluded.del, by_account = excluded.by_account, per = excluded.per""",
                    (lid, l["name"], l["note"], l["created"], l["u"], int(l["del"]), account, l.get("per")))
    for m in p.get("members", []):
        con.execute("""INSERT INTO cl_members (list_id, account_id, is_on, u) VALUES (?, ?, ?, ?)
                       ON CONFLICT(list_id, account_id) DO UPDATE SET is_on = excluded.is_on, u = excluded.u
                       WHERE excluded.u >= cl_members.u""", (m["list"], account, int(m["on"]), m["u"]))
    for ln in p["lines"]:
        old = con.execute("SELECT u FROM cl_entries WHERE list_id = ? AND item = ?", (ln["list"], ln["item"])).fetchone()
        if old and old["u"] >= ln["u"]:
            continue
        con.execute("""INSERT INTO cl_entries (list_id, item, qty, note, u, del, by_account) VALUES (?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(list_id, item) DO UPDATE SET qty = excluded.qty, note = excluded.note,
                       u = excluded.u, del = excluded.del, by_account = excluded.by_account""",
                    (ln["list"], ln["item"], ln["qty"], ln["note"], ln["u"], int(ln["del"]), account))
    if p["have"] is not None:
        con.execute("""INSERT INTO cl_haves (account_id, u, counts) VALUES (?, ?, ?)
                       ON CONFLICT(account_id) DO UPDATE SET u = excluded.u, counts = excluded.counts""",
                    (account, p["have"]["u"], json.dumps(p["have"]["n"])))
    prune(con)


def prune(con: sqlite3.Connection) -> None:
    """Removed lists and lines are forgotten after 60 days, like in the addon."""
    limit = craftline.now() - KEEP
    con.execute("DELETE FROM cl_lists WHERE del = 1 AND u < ?", (limit,))
    con.execute("DELETE FROM cl_entries WHERE del = 1 AND u < ?", (limit,))


# ------------------------------------------------------------------ reading
def _owners(con) -> dict[str, dict]:
    """Craftline account -> person, and what each person has (summed over their WoW accounts)."""
    out: dict[str, dict] = {}
    for r in con.execute("""SELECT h.counts, u.discord_id, u.name FROM cl_haves h
                              JOIN wow_accounts a ON a.account_id = h.account_id
                              JOIN users u ON u.discord_id = a.discord_id"""):
        p = out.setdefault(r["discord_id"], {"name": r["name"], "discord_id": r["discord_id"], "n": {}})
        for item, n in json.loads(r["counts"]).items():
            p["n"][int(item)] = p["n"].get(int(item), 0) + n
    return out


def _craft(con, item: int) -> dict | None:
    """Cheapest way the group can craft an item: recipe key, mat cost per piece, crafters."""
    best = None
    for r in con.execute("""SELECT DISTINCT r.key FROM recipes r JOIN char_recipes cr ON cr.recipe_key = r.key
                             WHERE r.item = ?""", (item,)):
        rec = craftline.recipe(con, r["key"])
        if not rec or not rec["complete"]:
            if rec and best is None:
                best = {"key": rec["key"], "each": None, "crafters": rec["crafters"], "prof": rec["prof"]}
            continue
        each = -(-rec["cost"] // max(rec["made"] or 1, 1))
        if best is None or best["each"] is None or each < best["each"]:
            best = {"key": rec["key"], "each": each, "crafters": rec["crafters"], "prof": rec["prof"]}
    return best


def lists(con: sqlite3.Connection) -> list[dict]:
    """All live lists with their progress, newest change first."""
    ids = ({r[0] for r in con.execute("SELECT id FROM cl_lists WHERE del = 0")}
           | {r[0] for r in con.execute("SELECT DISTINCT list_id FROM cl_entries WHERE del = 0")}) \
        - {r[0] for r in con.execute("SELECT id FROM cl_lists WHERE del = 1")}
    out = [l for l in (detail(con, i, light=True) for i in ids) if l and l["lines"]]
    out.sort(key=lambda l: (l["done"], -(l["changed"] or 0)))
    return out


def detail(con: sqlite3.Connection, lid: str, light: bool = False) -> dict | None:
    head = con.execute("""SELECT l.*, u.name AS by_name, u.discord_id AS by_id FROM cl_lists l
                           LEFT JOIN wow_accounts a ON a.account_id = l.by_account
                           LEFT JOIN users u ON u.discord_id = a.discord_id WHERE l.id = ?""", (lid,)).fetchone()
    if head and head["del"]:
        return None
    owners = _owners(con)
    per_player = bool(head and head["per"] == "player")
    takers = [dict(r) for r in con.execute("""
        SELECT DISTINCT u.name, u.discord_id FROM cl_members m JOIN wow_accounts a ON a.account_id = m.account_id
          JOIN users u ON u.discord_id = a.discord_id WHERE m.list_id = ? AND m.is_on = 1
         ORDER BY u.name COLLATE NOCASE""", (lid,))] if per_player else []
    mult = len(takers) if per_player else 1
    lines, have_sum, want_sum, missing, cost, cost_known = [], 0, 0, 0, 0, True
    changed = head["u"] if head else 0
    for e in con.execute("""SELECT e.*, i.name AS item_name, i.icon, i.ah, i.vendor, i.q, u.name AS by_name
                              FROM cl_entries e LEFT JOIN items i ON i.id = e.item
                              LEFT JOIN wow_accounts a ON a.account_id = e.by_account
                              LEFT JOIN users u ON u.discord_id = a.discord_id
                             WHERE e.list_id = ? AND e.del = 0""", (lid,)):
        changed = max(changed or 0, e["u"])
        who = sorted(({"name": p["name"], "discord_id": p["discord_id"], "n": p["n"][e["item"]]}
                      for p in owners.values() if p["n"].get(e["item"])), key=lambda w: -w["n"])
        have = sum(w["n"] for w in who)
        want = e["qty"] * mult
        need = max(want - have, 0)
        buy = e["ah"] or e["vendor"]
        q = e["q"]
        line = {"item": e["item"], "name": e["item_name"] or f"Item {e['item']}", "icon": e["icon"], "q": q,
                "quality": craftline.QUALITY[q] if q is not None and q < len(craftline.QUALITY) else None,
                "qty": want, "each_player": e["qty"] if per_player else None, "note": e["note"], "by": e["by_name"], "have": have, "need": need, "who": who,
                "buy": buy}
        if not light:
            line["craft"] = _craft(con, e["item"])
        else:
            line["craft"] = None
        each = None
        if line["craft"] and line["craft"]["each"] is not None and (buy is None or line["craft"]["each"] < buy):
            each, line["crafted"] = line["craft"]["each"], True
        else:
            each, line["crafted"] = buy, False
        line["rest"] = each * need if each is not None else None
        if need and each is None:
            cost_known = False
        cost += line["rest"] or 0
        have_sum += min(have, want)
        want_sum += want
        missing += 1 if need else 0
        lines.append(line)
    lines.sort(key=lambda ln: (ln["need"] == 0, ln["name"].lower()))
    if not head and not lines:
        return None
    return {"id": lid, "name": (head["name"] if head else None) or "List", "note": head["note"] if head else "",
            "by": head["by_name"] if head else None, "by_id": head["by_id"] if head else None,
            "created": head["created"] if head else None, "changed": changed,
            "lines": lines, "have": have_sum, "want": want_sum, "missing": missing,
            "per_player": per_player, "takers": takers,
            "done": bool(lines) and want_sum > 0 and missing == 0, "pct": int(100 * have_sum / want_sum) if want_sum else 0,
            "cost": cost, "cost_known": cost_known}


def find(con: sqlite3.Connection, q: str) -> list[dict]:
    q = (q or "").strip().lower()
    return [l for l in lists(con) if not q or q in l["name"].lower() or q == l["id"].lower()]


def who_has(con: sqlite3.Connection, q: str) -> tuple[dict | None, list[dict]]:
    """Who owns an item that is on a list (only listed items are counted in the game)."""
    q = (q or "").strip()
    row = None
    if q.isdigit():
        row = con.execute("SELECT id, name FROM items WHERE id = ?", (int(q),)).fetchone()
    if not row and q:
        row = con.execute("""SELECT i.id, i.name FROM items i JOIN cl_entries e ON e.item = i.id AND e.del = 0
                              WHERE i.name LIKE ? ORDER BY LENGTH(i.name) LIMIT 1""", (f"%{q}%",)).fetchone()
    if not row:
        return None, []
    owners = _owners(con)
    who = sorted(({"name": p["name"], "discord_id": p["discord_id"], "n": p["n"][row["id"]]}
                  for p in owners.values() if p["n"].get(row["id"])), key=lambda w: -w["n"])
    return {"id": row["id"], "name": row["name"] or f"Item {row['id']}"}, who


# ------------------------------------------------------------------ /list import
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
ITEM_LINE = re.compile(r"^(\d{1,9})\s+(\d{1,4})(?:\s+(.*))?$")


class ImportError_(ValueError):
    pass


def parse_import(raw: str) -> dict:
    """The Craftline list text: head lines (key/name/note/per), then "<itemID> <qty> <reason>" per line.
    Lines may also be separated by ";" (one-liner)."""
    if not isinstance(raw, str) or not raw.strip():
        raise ImportError_("empty")
    if "|" in raw:
        raise ImportError_("the text must not contain |")
    raw = raw[:8000].replace("\r", "")
    parts = [p.strip() for chunk in raw.split("\n") for p in chunk.split(";")]
    head = {"key": None, "name": None, "note": None, "per": None}
    items, comments = [], []
    for p in parts:
        if not p or p.lower() == "craftline list":
            continue
        if p.startswith("#"):
            comments.append(p[:120])
            continue
        m = re.match(r"^(key|name|note|per)\s*:\s*(.*)$", p, re.I)
        if m:
            head[m.group(1).lower()] = re.sub(r"[\x00-\x1f]", " ", m.group(2)).strip()[:120]
            continue
        m = ITEM_LINE.match(p)
        if m and int(m.group(1)) > 0 and int(m.group(2)) > 0:
            items.append((int(m.group(1)), min(int(m.group(2)), MAX_QTY), (m.group(3) or "").strip()[:80]))
            continue
        raise ImportError_(f"cannot read this line: {p[:60]}")
    if not items:
        raise ImportError_("no item line (\"<itemID> <quantity> <reason>\")")
    if len(items) > 200:
        raise ImportError_("too many lines (max 200)")
    name = head["name"] or "List"
    key = head["key"] if head["key"] and KEY_RE.match(head["key"]) else None
    if not key:
        key = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()[:24] or "list"
    per = "player" if (head["per"] or "").lower() == "player" else None
    out = ["Craftline list", f"key: {key}", f"name: {name}"]
    if head["note"]:
        out.append(f"note: {head['note']}")
    if per:
        out.append("per: player")
    out += [c.replace(";", ",") for c in comments]
    out += [f"{i} {q} {r}".strip() for i, q, r in items]
    return {"key": key, "name": name, "items": len(items), "text": "\n".join(out)}


def store_import(con: sqlite3.Connection, imp: dict) -> int:
    """Saves the text; a changed text gets the next version. Returns the version."""
    old = con.execute("SELECT text, v FROM cl_imports WHERE key = ?", (imp["key"],)).fetchone()
    if old and old["text"] == imp["text"]:
        return old["v"]
    v = (old["v"] + 1) if old else 1
    con.execute("""INSERT INTO cl_imports (key, name, text, v, items, updated) VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET name = excluded.name, text = excluded.text, v = excluded.v,
                   items = excluded.items, updated = excluded.updated""",
                (imp["key"], imp["name"], imp["text"], v, imp["items"], craftline.now()))
    return v


def one_liner(text: str) -> str:
    return "; ".join(text.split("\n"))


def ingame(con: sqlite3.Connection) -> list[dict]:
    return [{"key": r["key"], "v": r["v"], "text": r["text"]}
            for r in con.execute("SELECT key, v, text FROM cl_imports ORDER BY key")]


def mine(con: sqlite3.Connection, discord_id: str) -> dict:
    """For "My data": how many list lines and headers this person's uploads hold."""
    args = (discord_id,)
    q = "SELECT COUNT(*) FROM {t} x JOIN wow_accounts a ON a.account_id = x.by_account WHERE a.discord_id = ?"
    return {"lists": con.execute(q.format(t="cl_lists"), args).fetchone()[0],
            "lines": con.execute(q.format(t="cl_entries"), args).fetchone()[0],
            "counted": con.execute("""SELECT COUNT(*) FROM cl_haves h JOIN wow_accounts a ON a.account_id = h.account_id
                                       WHERE a.discord_id = ?""", args).fetchone()[0]}
