"""Craftline profession cooldowns (Transmute, Mooncloth, Salt Shaker …) – Craftline 0.3.8, ``CraftlineDB.cds``.

The app uploads the own characters' entries only (``acc == CraftlineDB.account``). Each upload replaces the
account's earlier state. The times are absolute (server time), so an upload at logout is enough: the bot sends
a DM when ``r`` comes, the site shows "ready / in 1d 3h" per crafter.
"""
from __future__ import annotations

import re
import sqlite3
import time

from .craftline import KEY_RE, PROFS, _int, _text

SCHEMA = """
CREATE TABLE IF NOT EXISTS cl_cds (
    account_id   TEXT NOT NULL REFERENCES wow_accounts(account_id) ON DELETE CASCADE,
    char         TEXT NOT NULL,                       -- "Name-Realm" as in Craftline
    key          TEXT NOT NULL,                       -- "s<spellID>" recipe / "i<itemID>" item with a cooldown
    r            INTEGER NOT NULL,                    -- ready at (unix seconds), 0 = ready, never seen on cooldown
    d            INTEGER,                             -- full cooldown in seconds
    prof         TEXT,
    n            TEXT,                                -- name in the uploader's game language
    rk           TEXT,                                -- shop key of what it makes
    told         INTEGER,                             -- the r a DM went out for
    PRIMARY KEY (account_id, char, key)
);
"""
CHAR_RE = re.compile(r"^[^\s\-|]{2,24}(-[^\s|]{1,40})?$")
ENTRY_RE = re.compile(r"^[si]\d{1,9}$")
MIN_CD = 3600
MAX_CHARS, MAX_ENTRIES = 60, 80
RECENT = 12 * 3600      # a cooldown that got ready longer ago than this gets no DM any more
LIVE = [False]          # set by the app


def parse(data: dict) -> dict | None:
    """{char: {key: {r, d, prof, n, rk}}} from an upload, None when nothing usable came."""
    raw = data.get("cds")
    if not LIVE[0] or not isinstance(raw, dict):
        return None
    out = {}
    for char, c in list(raw.items())[:MAX_CHARS]:
        if not (isinstance(char, str) and CHAR_RE.match(char)) or not isinstance(c, dict):
            continue
        e = {}
        for key, v in list((c.get("e") or {}).items())[:MAX_ENTRIES]:
            if not (isinstance(key, str) and ENTRY_RE.match(key)) or not isinstance(v, dict):
                continue
            d = _int(v.get("d"), 0, 90 * 86400)
            if d and d < MIN_CD:
                continue
            r = _int(v.get("r"), 0, 2**40) or 0
            if d and r > time.time() + d:
                # Craftline 0.3.8 after a PC restart: the game reported long cooldowns 2^32 ms too late
                r = int(round(r - 4294967.296))
                if r > time.time() + d:
                    continue                    # still impossible: drop it
            rk = v.get("rk") if isinstance(v.get("rk"), str) and KEY_RE.match(v["rk"]) else None
            e[key] = {"r": r, "d": d,
                      "prof": v.get("prof") if v.get("prof") in PROFS else None,
                      "n": _text(v.get("n"), 80), "rk": rk}
        out[char] = e
    return out


def store(con: sqlite3.Connection, account: str, cds: dict | None) -> None:
    """Replaces the account's cooldowns (inside the upload's transaction). A DM already sent stays sent."""
    if cds is None:
        return
    told = {(r["char"], r["key"]): (r["r"], r["told"])
            for r in con.execute("SELECT char, key, r, told FROM cl_cds WHERE account_id = ?", (account,))}
    con.execute("DELETE FROM cl_cds WHERE account_id = ?", (account,))
    now = int(time.time())
    for char, entries in cds.items():
        for key, e in entries.items():
            old_r, old_told = told.get((char, key), (None, None))
            t = old_told if old_r == e["r"] else None
            if t is None and e["r"] and e["r"] < now - RECENT:
                t = e["r"]                          # long ready already: nothing to tell any more
            con.execute("INSERT INTO cl_cds VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (account, char, key, e["r"], e["d"], e["prof"], e["n"], e["rk"], t))


def label(n: str | None, many: bool) -> str:
    """Shared cooldowns (all transmutes) read as one: the text before the ':'."""
    n = n or "?"
    return n.split(":")[0].strip() if many and ":" in n else n


def group(rows: list) -> list[dict]:
    """Same character, profession and full cooldown, ready within 120 s → one entry."""
    # Shared cooldowns (all transmutes): same character and profession and the same name before the ':' share
    # one timer – the newest time is the real one (older ones are from before the last use). The length can be
    # missing on some of them (never seen on cooldown), so it is not part of the key.
    def prefix(r):
        n = r["n"] or ""
        return n.split(":")[0].strip() if ":" in n else None
    newest: dict = {}
    for r in rows:
        if prefix(r):
            k = (r["char"], r["prof"], prefix(r))
            r0, d0 = newest.get(k, (0, None))
            newest[k] = (max(r0, r["r"] or 0), max(d0 or 0, r["d"] or 0) or None)
    def shared(r):
        if not prefix(r):
            return dict(r, r0=r["r"])
        rr, dd = newest[(r["char"], r["prof"], prefix(r))]
        return dict(r, r0=r["r"], r=rr, d=dd)
    rows = [shared(r) for r in rows]
    out: list[dict] = []
    for r in sorted(rows, key=lambda r: (r["char"], r["prof"] or "", r["d"] or 0, r["r"])):
        g = out[-1] if out else None
        if (g and g["char"] == r["char"] and g["prof"] == r["prof"] and g["d"] == r["d"]
                and abs(r["r"] - g["r"]) <= 120):
            g["rows"].append(r)
            continue
        out.append({"char": r["char"], "prof": r["prof"], "d": r["d"], "r": r["r"], "rows": [r],
                    "discord_id": r["discord_id"], "player": r["player"]})
    for g in out:
        g["name"] = label(g["rows"][0]["n"], len(g["rows"]) > 1)
        g["short"] = g["char"].split("-")[0]
        g["rk"] = g["rows"][0]["rk"] if len(g["rows"]) == 1 else None
    return out


SELECT = """SELECT c.*, a.discord_id, u.name AS player FROM cl_cds c
              JOIN wow_accounts a ON a.account_id = c.account_id JOIN users u ON u.discord_id = a.discord_id"""


def of_user(con, discord_id: str) -> list[dict]:
    return group(list(con.execute(SELECT + " WHERE a.discord_id = ?", (discord_id,))))


def everyone(con) -> list[dict]:
    return group(list(con.execute(SELECT)))


def due(con, now: int | None = None) -> list[dict]:
    """Groups that got ready and were not told yet (only recent ones). Shared timers count as one (see group)."""
    now = now or int(time.time())
    out = []
    for g in group(list(con.execute(SELECT))):
        if not (now - RECENT < g["r"] <= now):
            continue
        if any(r["told"] is None or r["told"] < g["r"] for r in g["rows"]):
            out.append(g)
    return out


def mark_told(con, g: dict) -> None:
    for r in g["rows"]:
        con.execute("UPDATE cl_cds SET told = ? WHERE account_id = ? AND char = ? AND key = ?",
                    (g["r"], r["account_id"], r["char"], r["key"]))


def wait_text(sec: int, de: bool) -> str:
    """'1d 3h' / '1T 3h', '2h 5m', '12m'."""
    sec = max(int(sec), 0)
    d, rest = divmod(sec, 86400)
    h, rest = divmod(rest, 3600)
    m = rest // 60
    if d:
        return f"{d}{'T' if de else 'd'} {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{max(m, 1)}m"


def by_recipe(con, now: int | None = None) -> dict[str, dict[str, int]]:
    """{shop key: {character name (without realm): ready at}} – for the product page."""
    out: dict[str, dict[str, int]] = {}
    for r in con.execute("SELECT char, rk, r FROM cl_cds WHERE rk IS NOT NULL"):
        out.setdefault(r["rk"], {})[r["char"].split("-")[0]] = r["r"]
    return out


def notify_on(con, discord_id: str) -> bool:
    r = con.execute("SELECT cd_dm FROM users WHERE discord_id = ?", (discord_id,)).fetchone()
    return bool(r is None or r["cd_dm"] is None or r["cd_dm"])


def set_notify(con, discord_id: str, on: bool) -> None:
    con.execute("UPDATE users SET cd_dm = ? WHERE discord_id = ?", (1 if on else 0, discord_id))


def migrate(con) -> None:
    # stored before the 0.3.8 fix (see parse): shift back by 2^32 ms, drop what is still impossible
    now = int(time.time())
    con.execute("UPDATE cl_cds SET r = r - 4294967 WHERE d > 0 AND r > ? + d", (now,))
    con.execute("DELETE FROM cl_cds WHERE d > 0 AND r > ? + d", (now,))
    if "cd_dm" not in {r["name"] for r in con.execute("PRAGMA table_info(users)")}:
        con.execute("ALTER TABLE users ADD COLUMN cd_dm INTEGER")   # DM when a cooldown is ready (NULL = on)
