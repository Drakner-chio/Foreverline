"""Heatline module: where in the game world the group's characters have been.

Upload = HeatlineDB.foreverline (format 1, Heatline docs/data-format.md) plus "src":
{ "src", "format": 1, "account", "locale", "addonVersion", "chars": { "Name-Realm": {...} } }
Characters missing from an upload are removed (the player stopped sharing them).

Pictures (heatmaps, routes) are drawn here with Pillow on a dark ground – no game map art,
no JavaScript. Colours: Heatline's "Ember" palette.
"""
from __future__ import annotations

import io
import json
import math
import re
import sqlite3
from datetime import date, timedelta

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from .craftline import ACCOUNT_RE, UploadError, _int, _text
from .db import now

MAX_CHARS = 60
MAX_MAPS = 400
MAX_CELLS = 600_000
MAX_ACTS = 60
MAX_SPEED = 80          # yards per second – faster than any mount
MODES = ("foot", "mount", "swim", "fly", "taxi")
EMBER = [(0.00, (115, 13, 140)), (0.30, (242, 26, 38)), (0.60, (255, 115, 13)),
         (0.85, (255, 217, 64)), (1.00, (255, 255, 230))]
YARD_KM = 0.0009144

SCHEMA = """
CREATE TABLE IF NOT EXISTS hl_accounts (
    account      TEXT PRIMARY KEY,
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS hl_chars (
    account      TEXT NOT NULL REFERENCES hl_accounts(account) ON DELETE CASCADE,
    key          TEXT NOT NULL,             -- Name-Realm
    name         TEXT NOT NULL,
    realm        TEXT,
    class        TEXT,
    updated      INTEGER,
    total        TEXT NOT NULL DEFAULT '{}',
    days         TEXT NOT NULL DEFAULT '{}',
    locale       TEXT,
    suspicious   TEXT,
    uploaded     INTEGER NOT NULL,
    PRIMARY KEY (account, key)
);
CREATE TABLE IF NOT EXISTS hl_maps (
    account      TEXT NOT NULL,
    key          TEXT NOT NULL,
    map_id       INTEGER NOT NULL,
    name         TEXT,
    w            REAL, h REAL,
    cols         INTEGER NOT NULL, rows INTEGER NOT NULL,
    n            INTEGER, yards INTEGER, seconds INTEGER,
    cells        TEXT NOT NULL,
    PRIMARY KEY (account, key, map_id),
    FOREIGN KEY (account, key) REFERENCES hl_chars(account, key) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS hl_acts (
    aid          INTEGER PRIMARY KEY AUTOINCREMENT,
    account      TEXT NOT NULL,
    key          TEXT NOT NULL,
    id           INTEGER,
    start        INTEGER, stop INTEGER,
    name         TEXT, auto TEXT,
    yards        INTEGER, moving INTEGER, manual INTEGER,
    modes        TEXT NOT NULL DEFAULT '{}',
    zones        TEXT NOT NULL DEFAULT '{}',
    records      TEXT NOT NULL DEFAULT '{}',
    segs         TEXT NOT NULL DEFAULT '[]',
    FOREIGN KEY (account, key) REFERENCES hl_chars(account, key) ON DELETE CASCADE
);
"""


# ------------------------------------------------------------------- format
def decode_cells(text: str) -> dict[int, int]:
    """"5,1.3,y" -> {5: 1, 6: 3, 40: 1} (gaps in base 36, optional .count)."""
    cells, idx = {}, 0
    for part in filter(None, (text or "").split(",")):
        gap, _, count = part.partition(".")
        idx += int(gap, 36)
        cells[idx] = int(count, 36) if count else 1
    return cells


def decode_track(text: str) -> list[tuple[float, float]]:
    nums = [int(n) / 10000 for n in (text or "").split(",") if n]
    return list(zip(nums[0::2], nums[1::2]))


def by_id(v) -> dict:
    """Map-id keyed tables may arrive as lists (keys exactly 1..n)."""
    if isinstance(v, list):
        return {i + 1: x for i, x in enumerate(v)}
    out = {}
    for k, x in (v or {}).items() if isinstance(v, dict) else []:
        n = _int(k, 0, 10**7)
        if n is not None:
            out[n] = x
    return out


def _modes(v) -> dict:
    return {m: _int(y, 0, 10**10) or 0 for m, y in (v or {}).items() if m in MODES} if isinstance(v, dict) else {}


CELLS_RE = re.compile(r"^[0-9a-z.,]*$")
TRACK_RE = re.compile(r"^[0-9,]*$")


def parse_upload(data) -> dict:
    if not isinstance(data, dict):
        raise UploadError("upload must be a JSON object")
    account = data.get("account")
    if not isinstance(account, str) or not ACCOUNT_RE.match(account):
        raise UploadError("missing or invalid 'account'")
    if (_int(data.get("format"), 0, 1000) or 1) > 1:
        raise UploadError("Heatline format is newer than this site understands")
    raw = data.get("chars") or {}
    if not isinstance(raw, dict) or len(raw) > MAX_CHARS:
        raise UploadError("bad or too many characters")
    locale = data.get("locale") if isinstance(data.get("locale"), str) and len(data["locale"]) == 4 else None
    chars = {}
    for key, c in raw.items():
        name = _text((c or {}).get("name") if isinstance(c, dict) else None, 24) or _text(str(key).split("-")[0], 24)
        if not isinstance(c, dict) or not name or not isinstance(key, str) or len(key) > 60:
            continue
        total = c.get("total") if isinstance(c.get("total"), dict) else {}
        days = {}
        for d, y in (c.get("days") or {}).items() if isinstance(c.get("days"), dict) else []:
            if isinstance(d, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", d):
                v = _int(y, 0, 10**8)
                if v:
                    days[d] = v
        maps = {}
        for mid, m in list(by_id(c.get("maps")).items())[:MAX_MAPS]:
            if not isinstance(m, dict):
                continue
            cols, rows = _int(m.get("cols"), 1, 5000), _int(m.get("rows"), 1, 5000)
            cells = m.get("cells") or ""
            if not cols or not rows or not isinstance(cells, str) or not CELLS_RE.match(cells):
                continue
            try:
                dec = decode_cells(cells)
            except ValueError:
                continue
            if len(dec) > MAX_CELLS or (dec and max(dec) >= cols * rows):
                continue
            maps[mid] = {"name": _text(m.get("name"), 80), "w": _int(m.get("w"), 1, 10**6),
                         "h": _int(m.get("h"), 1, 10**6), "cols": cols, "rows": rows, "n": len(dec),
                         "yards": _int(m.get("yards"), 0, 10**9) or 0, "seconds": _int(m.get("seconds"), 0, 10**9) or 0,
                         "cells": cells}
        acts = []
        for a in (c.get("activities") or [])[:MAX_ACTS] if isinstance(c.get("activities"), list) else []:
            if not isinstance(a, dict):
                continue
            segs = []
            for s in a.get("segs") or []:
                if isinstance(s, dict) and isinstance(s.get("p"), str) and TRACK_RE.match(s["p"]) and len(s["p"]) < 400_000:
                    pts = [int(x) for x in s["p"].split(",") if x]
                    if all(0 <= x <= 10000 for x in pts):
                        segs.append({"map": _int(s.get("map"), 0, 10**7), "mode": s.get("mode") if s.get("mode") in MODES else None,
                                     "p": s["p"]})
            acts.append({"id": _int(a.get("id"), 0, 10**9), "start": _int(a.get("start"), 0, 2**40),
                         "stop": _int(a.get("stop"), 0, 2**40), "name": _text(a.get("name"), 80),
                         "auto": _text(a.get("auto"), 120), "yards": _int(a.get("yards"), 0, 10**8) or 0,
                         "moving": _int(a.get("moving"), 0, 10**7) or 0, "manual": bool(a.get("manual")),
                         "modes": _modes(a.get("modes")),
                         "zones": {k: _int(v, 0, 10**8) or 0 for k, v in by_id(a.get("zones")).items()},
                         "records": {k: True for k in ("yards", "moving") if (a.get("records") or {}).get(k)},
                         "segs": segs})
        chars[key] = {"name": name, "realm": _text(c.get("realm"), 40), "class": _text(c.get("class"), 20),
                      "updated": _int(c.get("updated"), 0, 2**40),
                      "total": {"yards": _int(total.get("yards"), 0, 10**10) or 0,
                                "moving": _int(total.get("moving"), 0, 10**9) or 0,
                                "modes": _modes(total.get("modes"))},
                      "days": days, "maps": maps, "acts": acts}
    return {"account": account, "locale": locale, "chars": chars}


def suspicious(c: dict) -> str | None:
    t = c["total"]
    moving_yards = t["yards"] - t["modes"].get("taxi", 0)
    if t["moving"] > 60 and moving_yards / t["moving"] > MAX_SPEED:
        return "faster than any mount"
    for a in c["acts"]:
        if a["moving"] > 60 and (a["yards"] - a["modes"].get("taxi", 0)) / a["moving"] > MAX_SPEED:
            return "activity faster than any mount"
    if sum(c["days"].values()) > t["yards"] * 1.05 + 1000:
        return "days add up to more than the total"
    return None


def import_upload(con: sqlite3.Connection, discord_id: str, up: dict) -> dict:
    t = now()
    hidden = 0
    con.execute("BEGIN IMMEDIATE")
    try:
        owner = con.execute("SELECT discord_id FROM hl_accounts WHERE account = ?", (up["account"],)).fetchone()
        if owner and owner["discord_id"] != discord_id:
            raise UploadError("this Heatline account is already linked to someone else")
        if not owner:
            con.execute("INSERT INTO hl_accounts VALUES (?, ?)", (up["account"], discord_id))
        con.execute("DELETE FROM hl_chars WHERE account = ?", (up["account"],))
        for key, c in up["chars"].items():
            why = suspicious(c)
            hidden += bool(why)
            con.execute("INSERT INTO hl_chars VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (up["account"], key, c["name"], c["realm"], c["class"], c["updated"], json.dumps(c["total"]),
                         json.dumps(c["days"]), up["locale"], why, t))
            for mid, m in c["maps"].items():
                con.execute("INSERT INTO hl_maps VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (up["account"], key, mid, m["name"], m["w"], m["h"], m["cols"], m["rows"], m["n"],
                             m["yards"], m["seconds"], m["cells"]))
            for a in c["acts"]:
                con.execute("INSERT INTO hl_acts (account, key, id, start, stop, name, auto, yards, moving, manual, "
                            "modes, zones, records, segs) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (up["account"], key, a["id"], a["start"], a["stop"], a["name"], a["auto"], a["yards"],
                             a["moving"], int(a["manual"]), json.dumps(a["modes"]), json.dumps(a["zones"]),
                             json.dumps(a["records"]), json.dumps(a["segs"])))
        con.execute("UPDATE users SET last_upload = ? WHERE discord_id = ?", (t, discord_id))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return {"chars": len(up["chars"]), "hidden": hidden}


# ------------------------------------------------------------------ queries
VISIBLE = """FROM hl_chars c JOIN hl_accounts a USING (account) JOIN users u ON u.discord_id = a.discord_id
             WHERE c.suspicious IS NULL"""


def km(yards) -> float:
    return round((yards or 0) * YARD_KM, 1)


def overview(con) -> dict:
    today = date.today()
    week = {(today - timedelta(days=i)).isoformat() for i in range(7)}
    people: dict[str, dict] = {}
    for r in con.execute(f"SELECT c.*, u.name AS player, a.discord_id {VISIBLE}"):
        p = people.setdefault(r["discord_id"], {"discord_id": r["discord_id"], "player": r["player"],
                                                "total": 0, "week": 0, "chars": 0})
        p["total"] += json.loads(r["total"]).get("yards", 0)
        p["week"] += sum(v for d, v in json.loads(r["days"]).items() if d in week)
        p["chars"] += 1
    zones = [dict(r) for r in con.execute(f"""
        SELECT m.map_id, MAX(m.name) AS name, COUNT(DISTINCT a.discord_id) AS people, SUM(m.yards) AS yards
          FROM hl_maps m JOIN hl_chars c ON c.account = m.account AND c.key = m.key
          JOIN hl_accounts a ON a.account = c.account
         WHERE c.suspicious IS NULL GROUP BY m.map_id ORDER BY yards DESC""")]
    rows = sorted(people.values(), key=lambda p: -p["week"])
    return {"people": rows, "zones": zones}


def player(con, discord_id: str) -> dict | None:
    u = con.execute("SELECT discord_id, name FROM users WHERE discord_id = ?", (discord_id,)).fetchone()
    if not u:
        return None
    chars = []
    for c in con.execute(f"SELECT c.* {VISIBLE} AND a.discord_id = ? ORDER BY c.name", (discord_id,)):
        total = json.loads(c["total"])
        maps = [dict(m) for m in con.execute(
            "SELECT map_id, name, yards, n FROM hl_maps WHERE account = ? AND key = ? ORDER BY yards DESC",
            (c["account"], c["key"]))]
        acts = [dict(a, modes=json.loads(a["modes"])) for a in con.execute(
            "SELECT aid, start, stop, name, auto, yards, moving, manual, modes FROM hl_acts "
            "WHERE account = ? AND key = ? ORDER BY start DESC", (c["account"], c["key"]))]
        chars.append({"name": c["name"], "class": c["class"], "updated": c["updated"], "total": total,
                      "maps": maps, "acts": acts})
    if not chars:
        return None
    return {"user": dict(u), "chars": chars}


def zone(con, map_id: int, who: str | None = None) -> dict | None:
    sql = f"""SELECT m.*, u.name AS player, a.discord_id, c.name AS char FROM hl_maps m
               JOIN hl_chars c ON c.account = m.account AND c.key = m.key
               JOIN hl_accounts a ON a.account = c.account JOIN users u ON u.discord_id = a.discord_id
              WHERE c.suspicious IS NULL AND m.map_id = ?"""
    args: list = [map_id]
    rows = [dict(r) for r in con.execute(sql, args)]
    if not rows:
        return None
    people = sorted({(r["discord_id"], r["player"]) for r in rows}, key=lambda p: p[1].lower())
    if who:
        rows = [r for r in rows if r["discord_id"] == who]
    return {"map_id": map_id, "name": next((r["name"] for r in rows if r["name"]), f"Map {map_id}"),
            "people": people, "rows": rows, "yards": sum(r["yards"] for r in rows),
            "stamp": max((r.get("n") or 0) for r in rows) if rows else 0}


# ----------------------------------------------------------------- pictures
def _heat(t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    for (a, ca), (b, cb) in zip(EMBER, EMBER[1:]):
        if t <= b:
            f = (t - a) / (b - a)
            return tuple(int(ca[i] + (cb[i] - ca[i]) * f) for i in range(3))
    return EMBER[-1][1]


def _canvas(w_yards, h_yards, width=1000, max_h=760):
    aspect = (h_yards or 1) / (w_yards or 1)
    W = width
    H = int(W * aspect)
    if H > max_h:
        H = max_h
        W = int(H / aspect)
    return max(W, 200), max(H, 120)


def _dim(bg: Image.Image, size) -> Image.Image:
    """The zone map, darker and a little greyer, so the heat stands out."""
    img = bg.resize(size, Image.LANCZOS)
    img = ImageEnhance.Color(img).enhance(0.6)
    return ImageEnhance.Brightness(img).enhance(0.5)


def render_zone(rows: list[dict], bg: Image.Image | None = None) -> bytes:
    """Heatmap of one zone from one or more characters' cells, on the zone map if there is one."""
    base = max(rows, key=lambda r: r["cols"] * r["rows"])
    W, H = (1000, 667) if bg is not None else _canvas(base["w"] or base["cols"], base["h"] or base["rows"])
    S = 2
    counts: dict[tuple[int, int], int] = {}
    for r in rows:  # bring every grid onto the finest one
        for idx, n in decode_cells(r["cells"]).items():
            cx, cy = (idx % r["cols"] + 0.5) / r["cols"], (idx // r["cols"] + 0.5) / r["rows"]
            k = (min(int(cx * base["cols"]), base["cols"] - 1), min(int(cy * base["rows"]), base["rows"] - 1))
            counts[k] = counts.get(k, 0) + n
    if bg is not None:
        img = _dim(bg, (W * S, H * S))
    else:
        img = Image.new("RGB", (W * S, H * S), (11, 13, 16))
        d0 = ImageDraw.Draw(img, "RGBA")
        for i in range(1, 10):  # faint grid for orientation
            d0.line([(W * S * i / 10, 0), (W * S * i / 10, H * S)], fill=(255, 255, 255, 8), width=S)
            d0.line([(0, H * S * i / 10), (W * S, H * S * i / 10)], fill=(255, 255, 255, 8), width=S)
    if counts:
        top = max(counts.values())
        cw, ch = W * S / base["cols"], H * S / base["rows"]
        r = max(1.8 * S, min(cw, ch) * 1.2)
        glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        dots = Image.new("RGBA", img.size, (0, 0, 0, 0))
        dd = ImageDraw.Draw(dots)
        for (cx, cy), n in sorted(counts.items(), key=lambda kv: kv[1]):
            t = 0.12 + 0.88 * (math.log1p(n) / math.log1p(top) if top > 1 else 1.0)
            col = _heat(t)
            x, y = (cx + 0.5) * cw, (cy + 0.5) * ch
            gd.ellipse([x - r * 2.2, y - r * 2.2, x + r * 2.2, y + r * 2.2], fill=col + (70,))
            dd.ellipse([x - r, y - r, x + r, y + r], fill=col + (235,))
        glow = glow.filter(ImageFilter.GaussianBlur(4 * S))
        img.paste(glow, (0, 0), glow)
        img.paste(dots, (0, 0), dots)
    img = img.resize((W, H), Image.LANCZOS)
    out = io.BytesIO()
    if bg is not None:
        img.save(out, "JPEG", quality=85)
    else:
        img.save(out, "PNG", optimize=True)
    return out.getvalue()


def activity(con, aid: int) -> dict | None:
    """One activity with what the detail page shows."""
    a, main = activity_zone(con, aid)
    if not a:
        return None
    owner = con.execute("""SELECT u.discord_id, u.name AS player, c.name AS char FROM hl_chars c
                            JOIN hl_accounts x ON x.account = c.account JOIN users u ON u.discord_id = x.discord_id
                           WHERE c.account = ? AND c.key = ?""", (a["account"], a["key"])).fetchone()
    if not owner:
        return None
    names = {r["map_id"]: r["name"] for r in con.execute(
        "SELECT map_id, name FROM hl_maps WHERE account = ? AND key = ?", (a["account"], a["key"]))}
    zones = sorted(((names.get(int(k)) or f"Map {k}", v) for k, v in json.loads(a["zones"]).items()),
                   key=lambda z: -z[1])
    return {"aid": aid, "name": a["name"] or a["auto"] or "Activity", "start": a["start"], "stop": a["stop"],
            "yards": a["yards"], "moving": a["moving"], "modes": json.loads(a["modes"] or "{}"),
            "zones": zones, "main": main, **dict(owner)}


def activity_zone(con, aid: int):
    a = con.execute("""SELECT x.* FROM hl_acts x JOIN hl_chars c ON c.account = x.account AND c.key = x.key
                        WHERE x.aid = ? AND c.suspicious IS NULL""", (aid,)).fetchone()
    if not a:
        return None, None
    zones = {int(k): v for k, v in json.loads(a["zones"]).items()}
    segs = json.loads(a["segs"])
    main = max(zones.items(), key=lambda kv: kv[1])[0] if zones else (segs[0]["map"] if segs else None)
    return a, main


def render_activity(con, aid: int, maps=None, big: bool = False) -> bytes | None:
    a, main = activity_zone(con, aid)
    if not a:
        return None
    segs = json.loads(a["segs"])
    size = con.execute("SELECT w FROM hl_maps WHERE account = ? AND key = ? AND map_id = ?",
                       (a["account"], a["key"], main)).fetchone()
    mw = (size["w"] if size and size["w"] else 1500)
    MW, MH = 1002, 668  # map space in pixels, like the game's world map
    lines = [[(x * MW, y * MH) for x, y in decode_track(s["p"])] for s in segs if s.get("map") == main]
    lines = [ln for ln in lines if len(ln) >= 2]
    if not lines:
        return None
    W, H = 900, 500
    S, k = (2, 0.6) if big else (2, 1.0)   # big: kept at full drawing size, lines a little finer
    xs = [x for ln in lines for x, _ in ln]
    ys = [y for ln in lines for _, y in ln]
    min_span = 150 / mw * MW                     # short tracks: at least 150 yards across
    crop_w = max(max(xs) - min(xs), (max(ys) - min(ys)) * W / H, min_span) * 1.25 + 24
    crop_h = crop_w * H / W
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    left, top = cx - crop_w / 2, cy - crop_h / 2
    bg = maps.image(main) if maps is not None else None
    if bg is not None and (crop_w > MW or crop_h > MH):   # never wider than the map: no empty bars
        crop_w = min(crop_w, MW, MH * W / H)
        crop_h = crop_w * H / W
        left, top = cx - crop_w / 2, cy - crop_h / 2
    if bg is not None:  # keep the view on the map where possible
        if crop_w <= MW:
            left = min(max(left, 0), MW - crop_w)
        if crop_h <= MH:
            top = min(max(top, 0), MH - crop_h)
        img = _dim(bg.crop((int(left), int(top), int(left + crop_w), int(top + crop_h))), (W * S, H * S))
    else:
        img = Image.new("RGB", (W * S, H * S), (11, 13, 16))
    scale = W / crop_w

    def P(x, y):
        return ((x - left) * scale * S, (y - top) * scale * S)

    total = sum(math.dist(p, q) for ln in lines for p, q in zip(ln, ln[1:])) or 1.0
    # the glow is soft anyway: draw and blur it at a quarter of the pixels, then scale it up
    glow = Image.new("RGBA", (img.width // 2, img.height // 2), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for ln in lines:
        gd.line([(x / 2, y / 2) for x, y in (P(*p) for p in ln)], fill=(255, 106, 43, 150),
                width=max(1, round(8 * S * k)), joint="curve")
    glow = glow.filter(ImageFilter.GaussianBlur(4.5 * S * k)).resize(img.size, Image.BILINEAR)
    img.paste(glow, (0, 0), glow)
    d = ImageDraw.Draw(img, "RGBA")
    done = 0.0
    for ln in lines:
        for p, q in zip(ln, ln[1:]):
            seg = math.dist(p, q)
            col = _heat(0.35 + 0.65 * (done + seg / 2) / total)
            d.line([P(*p), P(*q)], fill=col, width=round(5 * S * k))
            x, y = P(*q)
            r = 2.5 * S * k
            d.ellipse([x - r, y - r, x + r, y + r], fill=col)
            done += seg
    for pt, col in ((lines[0][0], (77, 255, 102)), (lines[-1][-1], (255, 51, 51))):
        x, y = P(*pt)
        r1, r2 = 11 * S * k, 9 * S * k
        d.ellipse([x - r1, y - r1, x + r1, y + r1], fill=(10, 10, 12))
        d.ellipse([x - r2, y - r2, x + r2, y + r2], fill=col)
    if not big:
        img = img.resize((W, H), Image.LANCZOS)
    out = io.BytesIO()
    if bg is not None:   # a map photo: JPEG is a fraction of the size of a PNG
        img.save(out, "JPEG", quality=85)
    else:
        img.save(out, "PNG", optimize=True)
    return out.getvalue()
