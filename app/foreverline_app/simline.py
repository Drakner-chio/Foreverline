"""Simline: the best gear sets from what a character owns, simmed with WoWSims.

The app uploads what the Simline addon wrote down (gear, bags, bank, talents, race, professions). Every different
state of a character is one job; a computer outside (the "worker") fetches jobs here, sims them and sends the
result back. It only ever gets items, talents, class, race, level and professions – no name, realm or account.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time

from . import simhistory
from .craftline import UploadError

SCHEMA = """
CREATE TABLE IF NOT EXISTS sl_chars (
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE,
    src          TEXT NOT NULL,                       -- hash of the WoW account folder
    char         TEXT NOT NULL,                       -- "Name-Realm" as in the addon
    class        TEXT NOT NULL,
    level        INTEGER NOT NULL,
    hash         TEXT NOT NULL,                       -- the job of its present state
    shown        TEXT,                                -- the newest finished job, shown until the next one is done
    told         TEXT,                                -- the job a DM went out for
    uploaded     INTEGER NOT NULL,
    PRIMARY KEY (discord_id, src, char)
);
CREATE INDEX IF NOT EXISTS sl_chars_hash ON sl_chars(hash);
CREATE INDEX IF NOT EXISTS sl_chars_shown ON sl_chars(shown);
CREATE TABLE IF NOT EXISTS sl_jobs (
    hash         TEXT PRIMARY KEY,
    export       TEXT NOT NULL,                       -- without name and realm
    state        INTEGER NOT NULL DEFAULT 0,          -- 0 waiting, 1 running, 2 done, 3 failed
    created      INTEGER NOT NULL,
    started      INTEGER,
    finished     INTEGER,
    tries        INTEGER NOT NULL DEFAULT 0,
    done         INTEGER NOT NULL DEFAULT 0,
    total        INTEGER NOT NULL DEFAULT 0,
    error        TEXT,
    result       TEXT
);
-- a job goes with the last character that refers to it, also when someone deletes their account
CREATE TRIGGER IF NOT EXISTS sl_drop AFTER DELETE ON sl_chars BEGIN
    DELETE FROM sl_jobs WHERE hash IN (OLD.hash, OLD.shown)
       AND NOT EXISTS (SELECT 1 FROM sl_chars c WHERE c.hash = sl_jobs.hash OR c.shown = sl_jobs.hash);
END;
CREATE TRIGGER IF NOT EXISTS sl_move AFTER UPDATE OF hash, shown ON sl_chars BEGIN
    DELETE FROM sl_jobs WHERE hash IN (OLD.hash, OLD.shown)
       AND NOT EXISTS (SELECT 1 FROM sl_chars c WHERE c.hash = sl_jobs.hash OR c.shown = sl_jobs.hash);
END;
"""

CLASSES = {"WARRIOR": "Warrior", "PALADIN": "Paladin", "HUNTER": "Hunter", "ROGUE": "Rogue", "PRIEST": "Priest",
           "SHAMAN": "Shaman", "MAGE": "Mage", "WARLOCK": "Warlock", "DRUID": "Druid"}
SLOTS = {1: "Head", 2: "Neck", 3: "Shoulder", 15: "Back", 5: "Chest", 9: "Wrist", 10: "Hands", 6: "Waist", 7: "Legs",
         8: "Feet", 11: "Ring 1", 12: "Ring 2", 13: "Trinket 1", 14: "Trinket 2", 16: "Main hand", 17: "Off hand",
         18: "Ranged"}
MAX_CHARS, MAX_ITEMS, MAX_EXPORT, MAX_RESULT = 60, 800, 40_000, 1_000_000
CHAR_RE = re.compile(r"^[^\x00-\x1f;|\"\\]{2,80}$")
ITEM_RE = re.compile(r"^(\d{1,9}):(\d{1,9}):(-?\d{1,9}):(e\d{1,2}|b|k)$")
TALENT_RE = re.compile(r"^[0-9]{0,30}(-[0-9]{0,30}){0,2}$")
WORD_RE = re.compile(r"^[A-Za-z]{0,30}$")
STUCK = 20 * 60          # a job the worker has had this long goes back into the queue
MAX_TRIES = 3
WANT_RE = re.compile(r"^[a-z0-9_]{1,40}(,[a-z0-9_]{1,40}){0,20}$")
FIGHTS = ("raid", "boss", "pack")
PICK = [True]            # whether the ticks for specs and fights count (switch "sim_pick")
BUFFS_RE = re.compile(r"^[a-z]{1,12}(,[a-z]{1,12}){0,40}$")
BUFFS = [True]           # whether the ticked buffs count (switch "sim_buffs")
seen = {"at": 0.0}       # when the worker last asked for something


# ------------------------------------------------------------------ upload
def parse_export(text) -> dict:
    """Checks one character's text and writes it anew, without name, realm and time."""
    if not isinstance(text, str) or len(text) > MAX_EXPORT or not text.startswith("SIMLINE1;"):
        raise UploadError("not a Simline character")
    f: dict[str, str] = {}
    for part in text.split(";")[1:]:
        k, sep, v = part.partition("=")
        if sep:
            f.setdefault(k, v)
    cls, race, level = f.get("class", ""), f.get("race", ""), f.get("level", "")
    if cls not in CLASSES or not WORD_RE.match(race) or not level.isdigit() or not 1 <= int(level) <= 60:
        raise UploadError("class, race or level not understood")
    profs = [p for p in f.get("prof", "").split(",") if p][:2]
    talents = {t: f[f"tal.{t}"] for t in "123" if f.get(f"tal.{t}")}
    if not all(WORD_RE.match(p) for p in profs) or not all(TALENT_RE.match(t) for t in talents.values()):
        raise UploadError("professions or talents not understood")
    items = [i for i in f.get("items", "").split(",") if i]
    if not 1 <= len(items) <= MAX_ITEMS or not all(ITEM_RE.match(i) for i in items):
        raise UploadError("items not understood")
    head = f"SIMLINE1;key=x;class={cls};race={race};level={int(level)};prof={','.join(profs)}"
    want, fights = f.get("want", ""), f.get("fights", "")
    if (want and not WANT_RE.match(want)) or not all(x in FIGHTS for x in fights.split(",") if x):
        raise UploadError("specs or fights not understood")
    buffs = {k: f[k] for k in ("rb", "db") if f.get(k)}
    if not all(BUFFS_RE.match(v) for v in buffs.values()):
        raise UploadError("buffs not understood")
    if re.match(r"^[0-9]{1,3}$", f.get("v", "")):      # what the addon's version expects of the sim
        head += f";v={f['v']}"
    if PICK[0]:
        head += (f";want={want}" if want else "") + (f";fights={fights}" if fights else "")
    if BUFFS[0]:
        head += "".join(f";{k}={v}" for k, v in buffs.items())
    head += "".join(f";tal.{t}={v}" for t, v in talents.items()) + f";bank={1 if f.get('bank') == '1' else 0}"
    # where an item is does not change the best set, so moving things around is no new job
    owned = sorted(i.rsplit(":", 1)[0] for i in items)
    return {"class": cls, "level": int(level), "icons": f.get("ic"), "clicked": int(f["n"]) if re.match(r"^[0-9]{1,12}$", f.get("n", "")) else 0, "export": head + ";items=" + ",".join(items),
            "hash": hashlib.sha256((head + "|" + ",".join(owned)).encode()).hexdigest()[:32]}


def parse_upload(data) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("chars"), dict):
        raise UploadError("no characters in the upload")
    src = data.get("src")
    if not isinstance(src, str) or not re.match(r"^[0-9a-f]{6,64}$", src):
        raise UploadError("src missing")
    if len(data["chars"]) > MAX_CHARS:
        raise UploadError("too many characters")
    chars = {}
    for name, text in data["chars"].items():
        if not isinstance(name, str) or not CHAR_RE.match(name):
            raise UploadError("character name not understood")
        chars[name] = parse_export(text)
    return {"src": src, "chars": chars}


def import_upload(con: sqlite3.Connection, uid: str, up: dict) -> dict:
    t, queued = int(time.time()), 0
    con.execute("BEGIN")
    try:
        for name, c in up["chars"].items():
            job = con.execute("SELECT state, finished, result FROM sl_jobs WHERE hash = ?", (c["hash"],)).fetchone()
            if not job:
                con.execute("INSERT INTO sl_jobs (hash, export, created) VALUES (?, ?, ?)", (c["hash"], c["export"], t))
                queued += 1
            elif job["state"] == 3:      # failed before: a new upload is a new try
                con.execute("UPDATE sl_jobs SET state = 0, tries = 0, error = NULL, created = ? WHERE hash = ?",
                            (t, c["hash"]))
                queued += 1
            elif simhistory.ON[0] and job["state"] == 2 and c["clicked"] > (job["finished"] or 0) and '"talents":' not in job["result"]:
                # clicked again, and the result is from before the history: sim it once more so it gets there
                con.execute("UPDATE sl_jobs SET state = 0, tries = 0, error = NULL, created = ? WHERE hash = ?", (t, c["hash"]))
                queued += 1
            had = con.execute("SELECT hash FROM sl_chars WHERE discord_id = ? AND src = ? AND char = ?",
                              (uid, up["src"], name)).fetchone()
            con.execute(
                """INSERT INTO sl_chars (discord_id, src, char, class, level, hash, shown, uploaded)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(discord_id, src, char) DO UPDATE SET class = excluded.class, level = excluded.level,
                     hash = excluded.hash, shown = COALESCE(excluded.shown, shown), uploaded = excluded.uploaded""",
                (uid, up["src"], name, c["class"], c["level"], c["hash"],
                 c["hash"] if job and job["state"] == 2 else None, t))
            simhistory.store_icons(con, c["icons"])
            if job and job["state"] == 2 and (not had or had["hash"] != c["hash"]):   # simmed before, for another character
                simhistory.record(con, c["hash"], (uid, name))
        # characters no longer in the file, or no longer shared
        marks = ",".join("?" * len(up["chars"])) or "''"
        con.execute(f"DELETE FROM sl_chars WHERE discord_id = ? AND src = ? AND char NOT IN ({marks})",
                    (uid, up["src"], *up["chars"]))
        con.execute("UPDATE users SET last_upload = ? WHERE discord_id = ?", (t, uid))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return {"chars": len(up["chars"]), "queued": queued}


# ------------------------------------------------------------------ worker
def claim(con) -> dict | None:
    """The next job for the worker."""
    t = int(time.time())
    seen["at"] = time.time()
    con.execute("UPDATE sl_jobs SET state = CASE WHEN result IS NULL THEN 3 ELSE 2 END, error = 'timeout', finished = ? WHERE state = 1 AND started < ? AND tries >= ?",
                (t, t - STUCK, MAX_TRIES))
    con.execute("UPDATE sl_jobs SET state = 0 WHERE state = 1 AND started < ?", (t - STUCK,))
    r = con.execute("SELECT hash, export FROM sl_jobs WHERE state = 0 ORDER BY created, rowid LIMIT 1").fetchone()
    if not r:
        return None
    con.execute("UPDATE sl_jobs SET state = 1, started = ?, tries = tries + 1, done = 0, total = 0 WHERE hash = ?",
                (t, r["hash"]))
    return {"id": r["hash"], "export": r["export"], "fast": False}


def progress(con, job: str, done, total) -> bool:
    seen["at"] = time.time()
    if not all(isinstance(n, int) and 0 <= n <= 1000 for n in (done, total)):
        raise UploadError("bad progress")
    return con.execute("UPDATE sl_jobs SET done = ?, total = ?, started = ? WHERE hash = ? AND state = 1",   # a sign of life
                       (done, total, int(time.time()), job)).rowcount > 0


def finish(con, job: str, data) -> bool:
    """Takes the worker's answer. False when nobody waits for it any more."""
    seen["at"] = time.time()
    if not isinstance(data, dict):
        raise UploadError("bad result")
    t = int(time.time())
    if data.get("error"):
        return con.execute("""UPDATE sl_jobs SET state = CASE WHEN result IS NULL THEN 3 ELSE 2 END, error = ?, finished = ?
                               WHERE hash = ? AND state = 1""",
                           (str(data["error"])[:300], t, job)).rowcount > 0
    res = data.get("result")
    if not isinstance(res, dict) or not isinstance(res.get("profiles"), list) \
            or not all(isinstance(p, dict) and isinstance(p.get("key"), str) for p in res["profiles"]):
        raise UploadError("bad result")
    con.execute("BEGIN")
    try:
        ok = con.execute("UPDATE sl_jobs SET state = 2, result = ?, error = NULL, finished = ? WHERE hash = ? AND state = 1",
                         (json.dumps(res, ensure_ascii=False, separators=(",", ":")), t, job)).rowcount > 0
        if ok:
            con.execute("UPDATE sl_chars SET shown = hash WHERE hash = ?", (job,))
            simhistory.record(con, job)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return ok


def online() -> bool:
    return time.time() - seen["at"] < 180


# ------------------------------------------------------------------ what people see
def of_user(con, uid: str) -> list[dict]:
    """A person's characters, newest upload first, with state and result."""
    out = []
    for r in con.execute(
            """SELECT c.*, j.state, j.done, j.total, j.error, j.created AS queued, j.rowid AS nr, s.result, s.finished
                 FROM sl_chars c JOIN sl_jobs j ON j.hash = c.hash LEFT JOIN sl_jobs s ON s.hash = c.shown
                WHERE c.discord_id = ? ORDER BY c.uploaded DESC, c.level DESC, c.char""", (uid,)):
        d = dict(r)
        d["name"] = r["char"].rsplit("-", 1)[0]
        d["class_name"] = CLASSES[r["class"]]
        d["result"] = json.loads(r["result"]) if r["result"] else None
        d["pending"] = r["state"] in (0, 1)
        if r["state"] == 0:
            d["ahead"] = con.execute(
                "SELECT COUNT(*) FROM sl_jobs WHERE state = 1 OR (state = 0 AND (created < ? OR (created = ? AND rowid < ?)))",
                (r["queued"], r["queued"], r["nr"])).fetchone()[0]
        out.append(d)
    return out


def _nameless(p: dict) -> dict:
    """Without the names of items and enchants: the game knows them itself."""
    p = {k: v for k, v in p.items() if k != "talents"}
    for k in ("set", "upgrades"):
        p[k] = [{a: b for a, b in i.items() if a not in ("name", "ench")} for i in p.get(k) or []]
    p["setups"] = [{**s, "items": [{a: b for a, b in i.items() if a != "name"} for i in s.get("items") or []]} for s in p.get("setups") or []]
    return p


SCENES = (("raid", "Raid boss"), ("boss", "Dungeon boss"), ("pack", "Dungeon cleave (4 targets)"))


def fight_title(p: dict) -> str:
    """The fight a spec's first set is for; results from before the ticks are for the raid."""
    return dict(SCENES).get(p.get("fight") or "raid", "")


def scenes(p: dict) -> list[dict]:
    """The other fights of a spec: their numbers, and the items that differ from the first one's set."""
    first = {(i["id"], i.get("e"), i.get("s")) for i in p.get("set") or []}
    out = []
    for key, title in SCENES:
        d = (p.get("scenes") or {}).get(key)
        if d and not d.get("err"):
            out.append({**d, "title": title, "key": key,
                        "other": [i for i in d.get("set") or [] if (i["id"], i.get("e"), i.get("s")) not in first]})
    return out


def ingame(con, uid: str) -> dict:
    """For the app: every character's newest result in the addon's format, and whether more is on its way."""
    chars, pending = {}, 0
    for c in of_user(con, uid):
        pending += c["pending"]
        if c["result"]:
            r = {k: v for k, v in c["result"].items() if k != "profiles"}
            r["profiles"] = []
            for p in c["result"]["profiles"]:
                p = _nameless(p)
                if isinstance(p.get("scenes"), dict):
                    p["scenes"] = {k: _nameless(d) for k, d in p["scenes"].items()}
                r["profiles"].append(p)
            chars[c["char"]] = r
    return {"pending": pending, "online": online(), "chars": chars}


def notify_on(con, uid: str) -> bool:
    r = con.execute("SELECT sim_dm FROM users WHERE discord_id = ?", (uid,)).fetchone()
    return bool(r and r["sim_dm"])


def set_notify(con, uid: str, on: bool) -> None:
    con.execute("UPDATE users SET sim_dm = ? WHERE discord_id = ?", (1 if on else 0, uid))


def due(con) -> list[dict]:
    """Finished results nobody was told about; marks them told."""
    rows = [dict(r) for r in con.execute(
        """SELECT c.discord_id, c.src, c.char, c.shown, j.finished, j.result, u.sim_dm FROM sl_chars c
             JOIN sl_jobs j ON j.hash = c.shown JOIN users u USING (discord_id)
            WHERE c.shown = c.hash AND c.told IS NOT c.shown""")]
    for r in rows:
        con.execute("UPDATE sl_chars SET told = shown WHERE discord_id = ? AND src = ? AND char = ?",
                    (r["discord_id"], r["src"], r["char"]))
    fresh = int(time.time()) - 3600
    return [r for r in rows if r["sim_dm"] and (r["finished"] or 0) > fresh]


def migrate(con) -> None:
    if "sim_dm" not in {r["name"] for r in con.execute("PRAGMA table_info(users)")}:
        con.execute("ALTER TABLE users ADD COLUMN sim_dm INTEGER")   # DM when a sim is done (NULL = off)


# ------------------------------------------------------------------ English names (the worker writes German)
EN = {
    "prot_balanced": "Prot balanced", "prot_survival": "Prot survival", "prot_threat": "Prot threat", "fury": "Fury",
    "fury2h": "Fury two-hand", "arms": "Arms", "pprot_balanced": "Protection balanced",
    "pprot_survival": "Protection survival", "pprot_threat": "Protection threat", "ret": "Retribution",
    "ret_shock": "Holy Shock", "holy_pal": "Holy", "bm": "Beast Mastery", "mm": "Marksmanship", "sv": "Survival",
    "sv_weave": "Survival weaving", "sv_melee": "Survival melee", "mutilate": "Mutilate",
    "combat_sinister_strike": "Combat Sinister Strike", "combat_venom": "Combat venom",
    "combat_backstab": "Combat Backstab", "subtlety_death_mark": "Subtlety", "hemo_seal_fate": "Hemorrhage",
    "shadow": "Shadow", "disc": "Discipline", "holy_priest": "Holy", "elemental": "Elemental",
    "enhancement": "Enhancement", "resto_sham": "Restoration", "arcane": "Arcane", "arcane_fire": "Arcane Fire",
    "fire": "Fire", "ffb": "Frostfire", "frost_incin": "Frost Incinerate", "frost_med": "Frost Meditation",
    "aff_wrack": "Affliction", "demo_shadow_brand": "Demonology Shadow", "demo_fire_brand": "Demonology Fire",
    "destro": "Destruction", "balance": "Balance", "cat": "Cat", "bear_balanced": "Bear balanced",
    "bear_survival": "Bear survival", "bear_threat": "Bear threat", "resto_druid": "Restoration",
}
SOURCE_EN = (("Hergestellt: ", "Crafted: "), ("Händler: ", "Vendor: "), ("Ruf: ", "Reputation: "))


def spec_name(p: dict, de: bool) -> str:
    return p.get("name") or p["key"] if de else EN.get(p["key"], p.get("name") or p["key"])


def source_text(src: str | None, de: bool) -> str:
    src = src or ""
    if not de:
        for a, b in SOURCE_EN:
            if src.startswith(a):
                return b + src[len(a):]
    return src
