"""Paceline module: leveling runs, leaderboards per RestedXP guide, ghosts for the game.

Upload: { "src", "account", "format": 1, "locale", "addonVersion", "share"?, "runs": {id: run} }
(format: Paceline docs/data-format.md). The app sends only own, non-private, non-imported runs and
an empty set when sharing is off – runs of this account that are missing are removed.

Boards compare finished guide sections (done) by `gid`; without gid by `rxp` + language. Numbers
are checked for plausibility (the file can be edited); suspicious runs are hidden, not deleted.
"""
from __future__ import annotations

import json
import re
import sqlite3

from .craftline import ACCOUNT_RE, UploadError, _int, _text
from .db import now

MAX_RUNS = 300
MAX_SEGS = 400
MAX_XP_PER_HOUR = 400_000
ID_RE = re.compile(r"^[^\x00-\x1f]{1,80}$")


def _f(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def parse_upload(data) -> dict:
    if not isinstance(data, dict):
        raise UploadError("upload must be a JSON object")
    account = data.get("account")
    if not isinstance(account, str) or not ACCOUNT_RE.match(account):
        raise UploadError("missing or invalid 'account'")
    if (_int(data.get("format"), 0, 1000) or 1) > 1:
        raise UploadError("Paceline format is newer than this site understands")
    raw = data.get("runs") or {}
    if isinstance(raw, list):
        raw = {r.get("id"): r for r in raw if isinstance(r, dict)}
    if not isinstance(raw, dict) or len(raw) > MAX_RUNS:
        raise UploadError("bad or too many runs")
    if data.get("share") is False:
        raw = {}
    locale = data.get("locale") if isinstance(data.get("locale"), str) and len(data["locale"]) == 4 else None
    runs = {}
    for rid, r in raw.items():
        if not isinstance(r, dict) or not isinstance(rid, str) or not ID_RE.match(rid):
            continue
        if r.get("account") not in (None, account) or r.get("imported") or r.get("private"):
            continue
        char = _text(r.get("char"), 24)
        if not char:
            continue
        levels = {}
        for lv, sec in (r.get("levels") or {}).items() if isinstance(r.get("levels"), dict) else []:
            L, s = _int(lv, 1, 200), _int(sec, 0, 10**8)
            if L and s is not None:
                levels[L] = s
        if isinstance(r.get("levels"), list):  # {[2]=..} saved as a list starting at 1
            for i, sec in enumerate(r["levels"], 1):
                s = _int(sec, 0, 10**8)
                if s is not None:
                    levels[i] = s
        segs = []
        for s in (r.get("segs") or [])[:MAX_SEGS]:
            if not isinstance(s, dict):
                continue
            key = _text(s.get("key") or s.get("gid") or s.get("rxp"), 200)
            if not key:
                continue
            marks = {}
            for st, sec in (s.get("marks") or {}).items() if isinstance(s.get("marks"), dict) else []:
                a, b = _int(st, 0, 10**5), _int(sec, 0, 10**8)
                if a is not None and b is not None:
                    marks[a] = b
            segs.append({"key": key, "gid": _text(s.get("gid"), 200), "rxp": _text(s.get("rxp"), 200),
                         "label": _text(s.get("label"), 120), "total": _int(s.get("total"), 0, 10**5),
                         "step": _int(s.get("step"), 0, 10**5), "time": _int(s.get("time"), 0, 10**8) or 0,
                         "xp": _int(s.get("xp"), 0, 10**9) or 0, "done": bool(s.get("done")),
                         "at": _int(s.get("at"), 0, 2**40), "done_at": _int(s.get("doneAt"), 0, 2**40),
                         "marks": marks})
        runs[rid] = {
            "char": char, "realm": _text(r.get("realm"), 40), "class": _text(r.get("class"), 20),
            "race": _text(r.get("race"), 20), "faction": _text(r.get("faction"), 10),
            "start_level": _int(r.get("startLevel"), 1, 200), "level": _int(r.get("level"), 1, 200),
            "time": _int(r.get("time"), 0, 10**8) or 0, "xp": _int(r.get("xp"), 0, 10**10) or 0,
            "started": _text(r.get("started"), 20), "started_at": _int(r.get("startedAt"), 0, 2**40),
            "finished_at": _int(r.get("finishedAt"), 0, 2**40), "finished": bool(r.get("finished")),
            "game": _text(r.get("game"), 20), "addon": _text(r.get("addon"), 20),
            "levels": levels, "segs": segs,
        }
    return {"account": account, "locale": locale, "runs": runs}


def suspicious(run: dict) -> str | None:
    """Why the numbers do not add up – or None."""
    seg_sum = 0
    for s in run["segs"]:
        seg_sum += s["time"]
        if s["done"] and s["time"] <= 0:
            return "finished guide without time"
        if s["done"] and s["at"] and s["done_at"] and s["time"] > (s["done_at"] - s["at"]) + 120:
            return "guide time longer than wall-clock time"
        if s["time"] >= 60 and s["xp"] / (s["time"] / 3600) > MAX_XP_PER_HOUR:
            return "unrealistic XP per hour"
    if run["time"] and seg_sum > run["time"] * 1.02 + 120:
        return "guide times add up to more than the run"
    secs = [run["levels"][k] for k in sorted(run["levels"])]
    if any(b < a for a, b in zip(secs, secs[1:])):
        return "level times not increasing"
    return None


def import_upload(con: sqlite3.Connection, discord_id: str, up: dict) -> dict:
    t = now()
    hidden = 0
    con.execute("BEGIN IMMEDIATE")
    try:
        owner = con.execute("SELECT discord_id FROM pl_accounts WHERE account = ?", (up["account"],)).fetchone()
        if owner and owner["discord_id"] != discord_id:
            raise UploadError("this Paceline account is already linked to someone else")
        if not owner:
            con.execute("INSERT INTO pl_accounts VALUES (?, ?)", (up["account"], discord_id))
        con.execute("DELETE FROM pl_runs WHERE account = ?", (up["account"],))  # segs go with them
        for rid, r in up["runs"].items():
            why = suspicious(r)
            hidden += bool(why)
            con.execute(
                "INSERT INTO pl_runs (account, id, char, realm, class, race, faction, start_level, level, time, xp, "
                "started, started_at, finished_at, finished, game, addon, locale, levels, suspicious, uploaded) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (up["account"], rid, r["char"], r["realm"], r["class"], r["race"], r["faction"], r["start_level"],
                 r["level"], r["time"], r["xp"], r["started"], r["started_at"], r["finished_at"], int(r["finished"]),
                 r["game"], r["addon"], up["locale"], json.dumps(r["levels"]), why, t))
            for i, s in enumerate(r["segs"]):
                con.execute(
                    "INSERT INTO pl_segs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (up["account"], rid, i, s["key"], s["gid"], s["rxp"], s["label"], s["total"], s["step"],
                     s["time"], s["xp"], int(s["done"]), s["at"], s["done_at"], json.dumps(s["marks"])))
        con.execute("UPDATE users SET last_upload = ? WHERE discord_id = ?", (t, discord_id))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return {"runs": len(up["runs"]), "hidden": hidden}


# ------------------------------------------------------------------ queries
def board_key(seg) -> str:
    return seg["gid"] if seg["gid"] else f"rxp:{seg['locale'] or '?'}:{seg['rxp'] or seg['key']}"


def _done_segs(con):
    return con.execute("""
        SELECT s.*, r.char, r.class, r.faction, r.locale, r.uploaded, a.discord_id, u.name AS player
          FROM pl_segs s
          JOIN pl_runs r ON r.account = s.account AND r.id = s.run_id
          JOIN pl_accounts a ON a.account = s.account
          JOIN users u ON u.discord_id = a.discord_id
         WHERE s.done = 1 AND s.time > 0 AND r.suspicious IS NULL""")


def boards(con) -> list[dict]:
    """One entry per guide: label, number of people, best time."""
    best: dict[str, dict] = {}
    people: dict[str, set] = {}
    for s in _done_segs(con):
        k = board_key(s)
        people.setdefault(k, set()).add(s["discord_id"])
        if k not in best or s["time"] < best[k]["time"]:
            best[k] = {"key": k, "label": s["label"] or s["rxp"] or s["key"], "time": s["time"],
                       "char": s["char"], "player": s["player"]}
    out = [dict(b, people=len(people[b["key"]])) for b in best.values()]
    out.sort(key=lambda b: b["label"].lower())
    return out


def board(con, key: str, limit: int = 50) -> dict | None:
    """Best time per person (Discord account) for one guide."""
    per: dict[str, dict] = {}
    label = None
    for s in _done_segs(con):
        if board_key(s) != key:
            continue
        label = label or s["label"] or s["rxp"]
        cur = per.get(s["discord_id"])
        if cur is None or s["time"] < cur["time"]:
            per[s["discord_id"]] = {"time": s["time"], "xp": s["xp"], "char": s["char"], "class": s["class"],
                                    "faction": s["faction"], "player": s["player"], "account": s["account"],
                                    "run_id": s["run_id"], "done_at": s["done_at"]}
    if not per:
        return None
    rows = sorted(per.values(), key=lambda r: r["time"])[:limit]
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return {"key": key, "label": label, "rows": rows}


def my_runs(con, discord_id: str) -> list[dict]:
    return [dict(r) for r in con.execute("""
        SELECT r.* FROM pl_runs r JOIN pl_accounts a USING (account) WHERE a.discord_id = ?
         ORDER BY COALESCE(r.started_at, 0) DESC""", (discord_id,))]


# ------------------------------------------------------------- PCL1 export
def _enc(v) -> str:
    s = "" if v is None else str(v)
    out = []
    for ch in s:
        if ch in "%^;~,:|\n\r":
            out.append("%%%02X" % ord(ch))
        else:
            out.append(ch)
    return "".join(out)


def export(con, account: str, run_id: str) -> str | None:
    r = con.execute("SELECT * FROM pl_runs WHERE account = ? AND id = ?", (account, run_id)).fetchone()
    if not r:
        return None
    levels = json.loads(r["levels"])
    lv = ",".join(f"{int(k)}:{int(v)}" for k, v in sorted(levels.items(), key=lambda kv: int(kv[0])))
    segs = []
    for s in con.execute("SELECT * FROM pl_segs WHERE account = ? AND run_id = ? ORDER BY idx", (account, run_id)):
        marks = sorted((int(k), int(v)) for k, v in json.loads(s["marks"]).items())
        if len(marks) > 30:  # at most 30, evenly picked
            step = len(marks) / 30
            marks = [marks[int(i * step)] for i in range(30)]
        m = ",".join(f"{a}:{b}" for a, b in marks)
        segs.append("~".join(_enc(x) for x in (s["key"], s["label"] or "", s["total"] or 0, s["time"] or 0,
                                               s["xp"] or 0, 1 if s["done"] else 0)) + "~" + m)
    fields = ["PCL1", _enc(r["char"]), _enc(r["realm"] or ""), _enc(r["class"] or ""), r["start_level"] or 1,
              r["level"] or 1, r["time"] or 0, r["xp"] or 0, _enc(r["started"] or ""), lv, ";".join(segs),
              _enc(r["faction"] or ""), _enc(r["race"] or ""), 1 if r["finished"] else 0, _enc(r["locale"] or "")]
    return "^".join(str(f) for f in fields)


def ghosts(con, limit_boards: int = 150) -> list[dict]:
    """Rank 1 of every guide board, as Paceline ghosts for ForeverlineData."""
    out, seen = [], set()
    for b in boards(con)[:limit_boards]:
        top = board(con, b["key"], limit=1)
        if not top:
            continue
        r = top["rows"][0]
        ident = (r["account"], r["run_id"])
        if ident in seen:
            continue
        seen.add(ident)
        txt = export(con, r["account"], r["run_id"])
        if txt:
            out.append({"run": txt, "board": top["label"], "rank": 1, "player": r["char"]})
    return out
