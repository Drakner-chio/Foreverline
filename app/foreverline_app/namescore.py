"""NameScore module: the player's own characters, the votes they cast, their
judge counts and opt-out. Rules as in the addon and the NameScore bot:

- newest vote per (key, voter) wins by ts, s = 0 deletes it (kept as a marker)
- votes older than 180 days do not count
- a score needs 2 votes; per Discord account only the newest vote counts (twinks)
- opted-out characters and their companions are shown nowhere
- judge counts never go down
- never shown: who rated whom, how, or a flop list

Upload (JSON from the app):
{ "src", "chars": {name: {"f": "H"|"A"}}, "votes": [{key, voter, s, tags[], ts}],
  "judges": {name: count}, "optOut": bool, "optOutTs": int, "showInJudges": bool }
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field

from .craftline import UploadError, _int, _text
from .db import now

MAX_AGE = 180 * 86400
MAX_CHARS = 60
MAX_VOTES = 20000
TAGS = ["lustig", "episch", "kreativ", "wortspiel", "lore", "klassiker", "cute", "cringe"]
TAG_NAMES = {"lustig": "Funny", "episch": "Epic", "kreativ": "Creative", "wortspiel": "Wordplay",
             "lore": "Lore", "klassiker": "Classic", "cute": "Cute", "cringe": "Cringe"}
CHAR_RE = re.compile(r"^[^\s<>&\"'/\\:]{1,24}(-[^\s<>&\"'/\\:]{1,24})?$")

STEPS = [1, 5, 10, 20, 30, 40, 50, 75, 100, 150, 200, 250, 500, 1000]
RANKS = {  # same names as the addon (English)
    "H": ["Scout of Names", "Grunt of Grammar", "Sergeant of Syllables", "Senior Sergeant of Spelling",
          "First Sergeant of Surnames", "Stone Guard of Nicknames", "Blood Guard of Puns", "Legionnaire of Callsigns",
          "Centurion of Consonants", "Champion of Names", "Lieutenant General of Lore", "General of Naming",
          "Warlord of Wordplay", "High Warlord of Names"],
    "A": ["Private of Pseudonyms", "Corporal of the Alphabet", "Sergeant of Syllables", "Master Sergeant of Spelling",
          "Sergeant Major of Surnames", "Knight of Nicknames", "Knight-Lieutenant of Puns", "Knight-Captain of Callsigns",
          "Knight-Champion of Consonants", "Lieutenant Commander of Names", "Commander of Lore", "Marshal of Naming",
          "Field Marshal of Wordplay", "Grand Marshal of Names"],
}
QUALITY = [(9.5, "legendary", "Legendary"), (8.5, "epic", "Epic"), (7, "rare", "Rare"),
           (5, "uncommon", "Uncommon"), (3, "common", "Common"), (0, "poor", "Junk")]


@dataclass
class Result:
    chars: int = 0
    votes: int = 0
    skipped: list[str] = field(default_factory=list)

    def as_dict(self):
        return {"chars": self.chars, "votes": self.votes, "skipped": self.skipped}


def valid_key(key) -> bool:
    if not isinstance(key, str) or not 1 <= len(key) <= 100 or any(not c.isprintable() for c in key):
        return False
    if key.startswith("G:"):
        return len(key) > 2
    if key.startswith("P:"):
        parts = key.split(":", 2)
        return len(parts) == 3 and bool(CHAR_RE.match(parts[1])) and bool(parts[2])
    return bool(CHAR_RE.match(key))


def parse_upload(data) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("chars"), dict):
        raise UploadError("missing 'chars'")
    chars = {}
    for name, c in data["chars"].items():
        if not (isinstance(name, str) and CHAR_RE.match(name)):
            continue
        f = (c or {}).get("f") if isinstance(c, dict) else None
        chars[name] = f if f in ("H", "A") else None
    if not chars:
        raise UploadError("no characters")
    if len(chars) > MAX_CHARS:
        raise UploadError("too many characters")
    votes = []
    for v in data.get("votes") or []:
        if not isinstance(v, dict) or v.get("voter") not in chars or not valid_key(v.get("key")):
            continue
        s, ts = _int(v.get("s"), 0, 10), _int(v.get("ts"), 0, 2**40)
        if s is None or ts is None:
            continue
        tags = sorted({t for t in (v.get("tags") or []) if t in TAGS})
        votes.append({"key": v["key"], "voter": v["voter"], "s": s, "tags": tags, "ts": ts})
    if len(votes) > MAX_VOTES:
        raise UploadError("too many votes")
    judges = {n: _int(c, 0, 10**6) or 0 for n, c in (data.get("judges") or {}).items() if n in chars}
    show = data.get("showInJudges")
    return {"chars": chars, "votes": votes, "judges": judges, "opt_out": bool(data.get("optOut")),
            "opt_out_ts": _int(data.get("optOutTs"), 0, 2**40) or 0,
            "show_in_judges": show is not False}


def import_upload(con: sqlite3.Connection, discord_id: str, up: dict) -> Result:
    res = Result()
    t = now()
    con.execute("BEGIN IMMEDIATE")
    try:
        for name, faction in up["chars"].items():
            row = con.execute("SELECT discord_id FROM ns_chars WHERE name = ?", (name,)).fetchone()
            if row and row["discord_id"] != discord_id:
                # not silently moved – an admin decides
                con.execute("INSERT OR IGNORE INTO ns_conflicts VALUES (?, ?, ?)", (name, discord_id, t))
                res.skipped.append(name)
                continue
            jc = up["judges"].get(name, 0)
            con.execute(
                "INSERT INTO ns_chars (name, discord_id, faction, judge_count, updated) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET faction = COALESCE(excluded.faction, ns_chars.faction), "
                "judge_count = MAX(ns_chars.judge_count, excluded.judge_count), updated = excluded.updated",
                (name, discord_id, faction, jc, t))
            res.chars += 1
        mine = {r["name"] for r in con.execute("SELECT name FROM ns_chars WHERE discord_id = ?", (discord_id,))}
        cutoff = t - MAX_AGE
        for v in up["votes"]:
            if v["voter"] not in mine or v["ts"] < cutoff:
                continue
            con.execute(
                "INSERT INTO ns_votes (key, voter, discord_id, s, tags, ts) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(key, voter) DO UPDATE SET s = excluded.s, tags = excluded.tags, ts = excluded.ts, "
                "discord_id = excluded.discord_id WHERE excluded.ts > ns_votes.ts",
                (v["key"], v["voter"], discord_id, v["s"], json.dumps(v["tags"]), v["ts"]))
            res.votes += 1
        con.execute(
            "INSERT INTO ns_profile (discord_id, opt_out, opt_out_ts, show_in_judges) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(discord_id) DO UPDATE SET "
            "opt_out = CASE WHEN excluded.opt_out_ts >= COALESCE(ns_profile.opt_out_ts, 0) THEN excluded.opt_out ELSE ns_profile.opt_out END, "
            "opt_out_ts = MAX(COALESCE(ns_profile.opt_out_ts, 0), excluded.opt_out_ts), "
            "show_in_judges = excluded.show_in_judges",
            (discord_id, int(up["opt_out"]), up["opt_out_ts"], int(up["show_in_judges"])))
        con.execute("UPDATE users SET last_upload = ? WHERE discord_id = ?", (t, discord_id))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return res


# ------------------------------------------------------------------ queries
def display(key: str) -> dict:
    if key.startswith("G:"):
        return {"kind": "guild", "label": key[2:], "sub": "Guild"}
    if key.startswith("P:"):
        _, owner, pet = key.split(":", 2)
        return {"kind": "pet", "label": pet, "sub": "Companion of " + owner.replace("-", " ")}
    return {"kind": "player", "label": key.replace("-", " "), "sub": "Player"}


def quality(score: float) -> tuple[str, str]:
    for lim, css, name in QUALITY:
        if score >= lim:
            return css, name
    return QUALITY[-1][1], QUALITY[-1][2]


def hidden_names(con) -> set[str]:
    """Characters whose owner opted out."""
    return {r["name"] for r in con.execute(
        "SELECT c.name FROM ns_chars c JOIN ns_profile p USING (discord_id) WHERE p.opt_out = 1")}


def is_hidden(key: str, hidden: set[str]) -> bool:
    if key.startswith("G:"):
        return False
    if key.startswith("P:"):
        return key.split(":", 2)[1] in hidden
    return key in hidden


def _effective_votes(con, since: int | None = None):
    """Newest real vote per (key, Discord account), only from the last 180 days."""
    cutoff = now() - MAX_AGE
    rows = con.execute("SELECT key, discord_id, s, tags, ts FROM ns_votes WHERE ts >= ? ORDER BY ts", (cutoff,))
    best: dict[tuple, dict] = {}
    for r in rows:
        best[(r["key"], r["discord_id"])] = dict(r)  # later ts overwrite earlier ones
    out = [v for v in best.values() if v["s"] > 0]
    if since:
        out = [v for v in out if v["ts"] >= since]
    return out


def scores(con, min_votes: int = 2, since: int | None = None) -> list[dict]:
    hidden = hidden_names(con)
    agg: dict[str, dict] = {}
    for v in _effective_votes(con, since):
        if is_hidden(v["key"], hidden):
            continue
        a = agg.setdefault(v["key"], {"key": v["key"], "sum": 0, "n": 0, "tags": {}, "first2": None, "ts": []})
        a["sum"] += v["s"]
        a["n"] += 1
        a["ts"].append(v["ts"])
        for t in json.loads(v["tags"]):
            a["tags"][t] = a["tags"].get(t, 0) + 1
    out = []
    for a in agg.values():
        if a["n"] < min_votes:
            continue
        score = a["sum"] / a["n"] / 2  # 1..10 half stars -> 0.5..5 stars
        raw = a["sum"] / a["n"]
        css, qname = quality(raw)
        tags = sorted(a["tags"].items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        out.append({**display(a["key"]), "key": a["key"], "score": round(raw, 1), "stars": round(score, 1),
                    "votes": a["n"], "quality": css, "quality_name": qname,
                    "tags": [TAG_NAMES[t] for t, _ in tags],
                    "since": sorted(a["ts"])[min_votes - 1]})
    out.sort(key=lambda x: (-x["score"], -x["votes"], x["label"].lower()))
    return out


def lookup(con, q: str) -> list[dict]:
    q = q.strip().lower()
    if not q:
        return []
    return [s for s in scores(con, min_votes=2) if q in s["label"].lower()][:50]


def rank_of(count: int) -> int:
    r = 0
    for i, step in enumerate(STEPS, 1):
        if count >= step:
            r = i
    return r


def rank_name(rank: int, faction: str | None) -> str | None:
    return RANKS["A" if faction == "A" else "H"][rank - 1] if rank >= 1 else None


def judges(con) -> list[dict]:
    rows = con.execute("""
        SELECT c.name, c.faction, c.judge_count FROM ns_chars c
          LEFT JOIN ns_profile p USING (discord_id)
         WHERE COALESCE(p.show_in_judges, 1) = 1 AND COALESCE(p.opt_out, 0) = 0 AND c.judge_count > 0
         ORDER BY c.judge_count DESC, c.name""")
    out = []
    for r in rows:
        rank = rank_of(r["judge_count"])
        out.append({"name": r["name"].replace("-", " "), "faction": r["faction"], "count": r["judge_count"],
                    "rank": rank, "rank_name": rank_name(rank, r["faction"])})
    return out


def week(con) -> dict:
    since = now() - 7 * 86400
    votes = _effective_votes(con, since)
    hidden = hidden_names(con)
    tags: dict[str, int] = {}
    for v in votes:
        for t in json.loads(v["tags"]):
            tags[t] = tags.get(t, 0) + 1
    top = [s for s in scores(con, 2, since)][:1]
    new_fame = [s for s in scores(con) if s["since"] >= since][:10]
    busiest = con.execute("""
        SELECT v.voter, COUNT(*) AS n FROM ns_votes v
          JOIN ns_chars c ON c.name = v.voter LEFT JOIN ns_profile p ON p.discord_id = c.discord_id
         WHERE v.ts >= ? AND v.s > 0 AND COALESCE(p.show_in_judges, 1) = 1 AND COALESCE(p.opt_out, 0) = 0
         GROUP BY v.voter ORDER BY n DESC LIMIT 1""", (since,)).fetchone()
    return {"votes": len([v for v in votes if not is_hidden(v["key"], hidden)]),
            "name_of_week": top[0] if top else None, "new_in_fame": new_fame,
            "busiest": {"name": busiest["voter"].replace("-", " "), "n": busiest["n"]} if busiest else None,
            "tag": TAG_NAMES[max(tags, key=tags.get)] if tags else None}


def mine(con, discord_id: str) -> dict:
    all_scores = {s["key"]: s for s in scores(con)}
    prof = con.execute("SELECT * FROM ns_profile WHERE discord_id = ?", (discord_id,)).fetchone()
    chars = []
    for c in con.execute("SELECT * FROM ns_chars WHERE discord_id = ? ORDER BY name", (discord_id,)):
        rank = rank_of(c["judge_count"])
        nxt = next((s for s in STEPS if s > c["judge_count"]), None)
        chars.append({"name": c["name"].replace("-", " "), "faction": c["faction"], "count": c["judge_count"],
                      "rank_name": rank_name(rank, c["faction"]), "next": nxt,
                      "score": all_scores.get(c["name"])})
    conflicts = [r["name"] for r in con.execute("SELECT name FROM ns_conflicts WHERE discord_id = ?", (discord_id,))]
    return {"chars": chars, "opt_out": bool(prof and prof["opt_out"]),
            "show_in_judges": not prof or bool(prof["show_in_judges"]), "conflicts": conflicts}
