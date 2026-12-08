"""Gatherline module: routes players marked "Share on Foreverline".

Upload: { "src", "format": 1, "version", "locale", "routes": {uid: {uid, code, name, map, zone,
kinds[], nodes, length, walked, own, updated}} }. Routes of this (person, src) that are not in the
upload are removed. No character names are involved.
"""
from __future__ import annotations

import json
import re
import sqlite3

from .craftline import UploadError, _int, _text
from .db import now

UID_RE = re.compile(r"^[0-9a-f]{12}$")
SRC_RE = re.compile(r"^[0-9a-f]{6,64}$")
MAX_ROUTES = 200
MAX_CODE = 64 * 1024


def parse_upload(data) -> dict:
    if not isinstance(data, dict):
        raise UploadError("upload must be a JSON object")
    src = data.get("src")
    if not isinstance(src, str) or not SRC_RE.match(src):
        raise UploadError("missing 'src'")
    fmt = _int(data.get("format"), 0, 1000) or 1
    if fmt > 1:
        raise UploadError("route format %d is newer than this site understands" % fmt)
    raw = data.get("routes") or {}
    if isinstance(raw, list):
        raw = {r.get("uid"): r for r in raw if isinstance(r, dict)}
    if not isinstance(raw, dict):
        raise UploadError("bad 'routes'")
    if len(raw) > MAX_ROUTES:
        raise UploadError("too many routes")
    routes = {}
    for uid, r in raw.items():
        if not isinstance(r, dict) or not isinstance(uid, str) or not UID_RE.match(uid):
            continue
        code = r.get("code")
        if not isinstance(code, str) or not code.startswith("GL") or len(code) > MAX_CODE or "\n" in code:
            continue
        kinds = sorted({_text(k, 60) for k in (r.get("kinds") or []) if _text(k, 60)})[:20]
        routes[uid] = {
            "code": code, "name": _text(r.get("name"), 120), "map": _int(r.get("map"), 0, 10**6),
            "zone": _text(r.get("zone"), 80), "kinds": kinds, "nodes": _int(r.get("nodes"), 0, 10**5),
            "length": _int(r.get("length"), 0, 10**8), "walked": bool(r.get("walked")),
            "own": bool(r.get("own")), "updated": _int(r.get("updated"), 0, 2**40),
        }
    locale = data.get("locale") if isinstance(data.get("locale"), str) and len(data["locale"]) == 4 else None
    return {"src": src, "locale": locale, "routes": routes}


def import_upload(con: sqlite3.Connection, discord_id: str, up: dict) -> dict:
    t = now()
    con.execute("BEGIN IMMEDIATE")
    try:
        uids = list(up["routes"])
        if uids:
            con.execute(f"DELETE FROM gl_routes WHERE discord_id = ? AND src = ? AND uid NOT IN ({','.join('?' * len(uids))})",
                        (discord_id, up["src"], *uids))
        else:
            con.execute("DELETE FROM gl_routes WHERE discord_id = ? AND src = ?", (discord_id, up["src"]))
        for uid, r in up["routes"].items():
            con.execute(
                "INSERT INTO gl_routes (discord_id, src, uid, code, name, map, zone, kinds, nodes, length, walked, own, "
                "updated, locale, uploaded) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(discord_id, src, uid) DO UPDATE SET code = excluded.code, name = excluded.name, "
                "map = excluded.map, zone = excluded.zone, kinds = excluded.kinds, nodes = excluded.nodes, "
                "length = excluded.length, walked = excluded.walked, own = excluded.own, updated = excluded.updated, "
                "locale = excluded.locale, uploaded = excluded.uploaded",
                (discord_id, up["src"], uid, r["code"], r["name"], r["map"], r["zone"], json.dumps(r["kinds"]),
                 r["nodes"], r["length"], int(r["walked"]), int(r["own"]), r["updated"], up["locale"], t))
        con.execute("UPDATE users SET last_upload = ? WHERE discord_id = ?", (t, discord_id))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return {"routes": len(up["routes"])}


def _row(r) -> dict:
    d = dict(r)
    d["kinds"] = json.loads(d["kinds"])
    d["ref"] = f"{d['discord_id']}-{d['src']}-{d['uid']}"
    return d


def routes(con, zone: str = "", kind: str = "") -> list[dict]:
    rows = con.execute("""SELECT r.*, u.name AS player FROM gl_routes r JOIN users u USING (discord_id)
                           ORDER BY r.zone COLLATE NOCASE, r.name COLLATE NOCASE""")
    out = [_row(r) for r in rows]
    if zone:
        out = [r for r in out if (r["zone"] or "") == zone]
    if kind:
        out = [r for r in out if kind in r["kinds"]]
    return out


def filters(con) -> tuple[list[str], list[str]]:
    zones, kinds = set(), set()
    for r in con.execute("SELECT zone, kinds FROM gl_routes"):
        if r["zone"]:
            zones.add(r["zone"])
        kinds.update(json.loads(r["kinds"]))
    return sorted(zones, key=str.lower), sorted(kinds, key=str.lower)


def route(con, ref: str) -> dict | None:
    m = re.match(r"^(\d+)-([0-9a-f]+)-([0-9a-f]{12})$", ref or "")
    if not m:
        return None
    r = con.execute("""SELECT r.*, u.name AS player FROM gl_routes r JOIN users u USING (discord_id)
                        WHERE r.discord_id = ? AND r.src = ? AND r.uid = ?""", m.groups()).fetchone()
    return _row(r) if r else None
