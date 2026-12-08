"""Gatherline module: routes players marked "Share on Foreverline".

Upload: { "src", "format": 1, "version", "locale", "routes": {uid: {uid, code, name, map, zone,
kinds[], nodes, length, walked, own, updated}} }. Routes of this (person, src) that are not in the
upload are removed. No character names are involved.
"""
from __future__ import annotations

import io
import json
import math
import re
import sqlite3

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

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


# ------------------------------------------------------------------ route picture
# The share line (Gatherline Share.lua): "GL1^<check>^<map>^<name>^<r,g,b>^<sight>^<nodes>^<length>^
# <walked>^<factor>^<kinds>^<points>^<drawn>[^<own>]". Points and the line along the ground are map
# positions (0..1 of the zone map, like Heatline's), three characters each.
DIGITS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
VALUE = {c: i for i, c in enumerate(DIGITS)}
JADE = (63, 208, 160)


def _decode_points(s: str) -> list[tuple[float, float]] | None:
    if not s or len(s) % 3:
        return None
    vals = []
    for i in range(0, len(s), 3):
        a, b, c = VALUE.get(s[i]), VALUE.get(s[i + 1]), VALUE.get(s[i + 2])
        if a is None or b is None or c is None:
            return None
        vals.append((a * 4096 + b * 64 + c) / 10000 - 0.5)
    if len(vals) % 2:
        return None
    return list(zip(vals[0::2], vals[1::2]))


def decode_code(code: str) -> dict | None:
    """The stops and the line of a share line, or None if it isn't one."""
    parts = re.sub(r"\s+", "", code or "").split("^")
    if len(parts) < 13 or not parts[0].startswith("GL"):
        return None
    f = parts[2:]
    stops = _decode_points(f[9])
    if not stops or len(stops) < 2:
        return None
    line = _decode_points(f[10]) if f[10] else None
    return {"map": _int(f[0], 0, 10**6), "stops": stops, "line": line if line and len(line) >= 2 else None}


def render_route(code: str, bg: Image.Image | None = None, size=(1000, 667)) -> bytes | None:
    """The route on its zone map: the loop along the ground (or straight between stops), the stops as dots."""
    d = decode_code(code)
    if not d:
        return None
    MW, MH = 1002, 668                          # the zone map in pixels, like the game's
    stops = [(x * MW, y * MH) for x, y in d["stops"]]
    path = [(x * MW, y * MH) for x, y in (d["line"] or d["stops"])]
    path = path + [path[0]]                     # a loop
    W, H = size
    S = 2
    xs, ys = [x for x, _ in path], [y for _, y in path]
    crop_w = max(max(xs) - min(xs), (max(ys) - min(ys)) * W / H, 120) * 1.15 + 30
    crop_w = min(crop_w, MW, MH * W / H) if bg is not None else crop_w
    crop_h = crop_w * H / W
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    left, top = cx - crop_w / 2, cy - crop_h / 2
    if bg is not None:
        left = min(max(left, 0), MW - crop_w)
        top = min(max(top, 0), MH - crop_h)
        img = bg.crop((int(left), int(top), int(left + crop_w), int(top + crop_h))).resize((W * S, H * S), Image.LANCZOS)
        img = ImageEnhance.Brightness(ImageEnhance.Color(img).enhance(0.75)).enhance(0.62)
    else:
        img = Image.new("RGB", (W * S, H * S), (11, 13, 16))
    scale = W / crop_w * S

    def P(p):
        return ((p[0] - left) * scale, (p[1] - top) * scale)

    pts = [P(p) for p in path]
    k = max(0.7, min(1.3, 900 / max(W, 1) * 1.0))
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).line(pts, fill=JADE + (140,), width=round(12 * S * k), joint="curve")
    glow = glow.filter(ImageFilter.GaussianBlur(7 * S * k))
    img.paste(glow, (0, 0), glow)
    dr = ImageDraw.Draw(img, "RGBA")
    dr.line(pts, fill=(8, 10, 12, 230), width=round(7 * S * k), joint="curve")
    dr.line(pts, fill=JADE + (255,), width=round(4 * S * k), joint="curve")
    # which way round: a small arrow every so often
    step, run = 140 * S, 70 * S
    for p, q in zip(pts, pts[1:]):
        seg = math.dist(p, q)
        while seg > 0 and run <= seg:
            t = run / seg
            x, y = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
            a = math.atan2(q[1] - p[1], q[0] - p[0])
            r = 9 * S * k
            tri = [(x + math.cos(a) * r, y + math.sin(a) * r),
                   (x + math.cos(a + 2.5) * r, y + math.sin(a + 2.5) * r),
                   (x + math.cos(a - 2.5) * r, y + math.sin(a - 2.5) * r)]
            dr.polygon(tri, fill=(240, 255, 250, 255), outline=(8, 10, 12, 255))
            run += step
        run -= seg
    for p in stops:
        x, y = P(p)
        r1, r2 = 5.5 * S * k, 4 * S * k
        dr.ellipse([x - r1, y - r1, x + r1, y + r1], fill=(10, 10, 12, 255))
        dr.ellipse([x - r2, y - r2, x + r2, y + r2], fill=(255, 209, 0, 255))
    img = img.resize((W, H), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()
