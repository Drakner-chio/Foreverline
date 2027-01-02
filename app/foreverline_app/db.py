"""SQLite storage. One file, no server. All personal data hangs off `users`
and goes with ON DELETE CASCADE, so deleting a user removes everything."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    discord_id   TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    created      INTEGER NOT NULL,
    last_login   INTEGER NOT NULL,
    last_upload  INTEGER,
    token_hash   TEXT UNIQUE
);

-- a Craftline account id (one per WoW account) belongs to exactly one person
CREATE TABLE IF NOT EXISTS wow_accounts (
    account_id   TEXT PRIMARY KEY,
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE,
    label        TEXT
);

CREATE TABLE IF NOT EXISTS chars (
    name         TEXT PRIMARY KEY,
    account_id   TEXT NOT NULL REFERENCES wow_accounts(account_id) ON DELETE CASCADE,
    class        TEXT,
    stamp        INTEGER,
    updated      INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS char_profs (
    char_name    TEXT NOT NULL REFERENCES chars(name) ON DELETE CASCADE,
    prof         TEXT NOT NULL,
    rank         INTEGER,
    max          INTEGER,
    PRIMARY KEY (char_name, prof)
);

CREATE TABLE IF NOT EXISTS char_recipes (
    char_name    TEXT NOT NULL REFERENCES chars(name) ON DELETE CASCADE,
    prof         TEXT NOT NULL,
    recipe_key   TEXT NOT NULL,
    PRIMARY KEY (char_name, recipe_key)
);
CREATE INDEX IF NOT EXISTS char_recipes_key ON char_recipes(recipe_key);

-- game data, not personal: recipe definitions and item names/prices
CREATE TABLE IF NOT EXISTS recipes (
    key          TEXT PRIMARY KEY,
    item         INTEGER,
    spell        INTEGER,
    made         INTEGER NOT NULL DEFAULT 1,
    prof         TEXT,
    name         TEXT,
    reagents     TEXT NOT NULL,      -- JSON [[id, count], ...]
    updated      INTEGER NOT NULL
);

-- ---------------------------------------------------------------- NameScore
CREATE TABLE IF NOT EXISTS ns_profile (
    discord_id     TEXT PRIMARY KEY REFERENCES users(discord_id) ON DELETE CASCADE,
    opt_out        INTEGER NOT NULL DEFAULT 0,
    opt_out_ts     INTEGER,
    show_in_judges INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS ns_chars (
    name         TEXT PRIMARY KEY,           -- Vorname-Nachname
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE,
    faction      TEXT,
    judge_count  INTEGER NOT NULL DEFAULT 0, -- never goes down
    updated      INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS ns_conflicts (     -- a second person claimed a character
    name         TEXT NOT NULL,
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE,
    at           INTEGER NOT NULL,
    PRIMARY KEY (name, discord_id)
);
CREATE TABLE IF NOT EXISTS ns_votes (
    key          TEXT NOT NULL,              -- player, G:guild or P:owner:pet
    voter        TEXT NOT NULL,              -- own character that voted
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE,
    s            INTEGER NOT NULL,           -- 1..10, 0 = vote deleted (kept as marker)
    tags         TEXT NOT NULL DEFAULT '[]',
    ts           INTEGER NOT NULL,
    PRIMARY KEY (key, voter)
);
CREATE INDEX IF NOT EXISTS ns_votes_key ON ns_votes(key);

-- --------------------------------------------------------------- Gatherline
CREATE TABLE IF NOT EXISTS gl_routes (
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE,
    src          TEXT NOT NULL,              -- hash of the WoW account folder
    uid          TEXT NOT NULL,
    code         TEXT NOT NULL,
    name         TEXT,
    map          INTEGER,
    zone         TEXT,
    kinds        TEXT NOT NULL DEFAULT '[]',
    nodes        INTEGER,
    length       INTEGER,
    walked       INTEGER,
    own          INTEGER,
    updated      INTEGER,
    locale       TEXT,
    uploaded     INTEGER NOT NULL,
    PRIMARY KEY (discord_id, src, uid)
);

-- ----------------------------------------------------------------- Paceline
CREATE TABLE IF NOT EXISTS pl_accounts (
    account      TEXT PRIMARY KEY,
    discord_id   TEXT NOT NULL REFERENCES users(discord_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS pl_runs (
    account      TEXT NOT NULL REFERENCES pl_accounts(account) ON DELETE CASCADE,
    id           TEXT NOT NULL,
    char         TEXT NOT NULL,
    realm        TEXT,
    class        TEXT,
    race         TEXT,
    faction      TEXT,
    start_level  INTEGER,
    level        INTEGER,
    time         INTEGER,
    xp           INTEGER,
    started      TEXT,
    started_at   INTEGER,
    finished_at  INTEGER,
    finished     INTEGER NOT NULL DEFAULT 0,
    game         TEXT,
    addon        TEXT,
    locale       TEXT,
    levels       TEXT NOT NULL DEFAULT '{}',
    suspicious   TEXT,                       -- reason, if the numbers do not add up
    uploaded     INTEGER NOT NULL,
    PRIMARY KEY (account, id)
);
CREATE TABLE IF NOT EXISTS pl_segs (
    account      TEXT NOT NULL,
    run_id       TEXT NOT NULL,
    idx          INTEGER NOT NULL,
    key          TEXT NOT NULL,
    gid          TEXT,
    rxp          TEXT,
    label        TEXT,
    total        INTEGER,
    step         INTEGER,
    time         INTEGER,
    xp           INTEGER,
    done         INTEGER NOT NULL DEFAULT 0,
    at           INTEGER,
    done_at      INTEGER,
    marks        TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (account, run_id, idx),
    FOREIGN KEY (account, run_id) REFERENCES pl_runs(account, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS pl_segs_key ON pl_segs(key, done);

CREATE TABLE IF NOT EXISTS items (
    id           INTEGER PRIMARY KEY,
    name         TEXT,
    icon         INTEGER,
    ah           INTEGER,
    vendor       INTEGER,
    t            INTEGER,            -- when the price was read in game
    locale       TEXT
);
"""


def connect(path: str) -> sqlite3.Connection:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(SCHEMA)
    from .craftlists import SCHEMA as LISTS, migrate as lists_migrate   # Craftline collection lists
    con.executescript(LISTS)
    from .tooltips import SCHEMA as TOOLTIPS
    con.executescript(TOOLTIPS)
    from .foreverdb import SCHEMA as FOREVERDB   # where items drop (ForeverDB)
    con.executescript(FOREVERDB)
    from .cooldowns import SCHEMA as CDS, migrate as cds_migrate   # Craftline profession cooldowns
    con.executescript(CDS)
    from .simline import SCHEMA as SIMLINE, migrate as simline_migrate   # best gear sets
    from .simhistory import SCHEMA as SIMHIST, migrate as simhist_migrate   # finished sims to look up later
    con.executescript(SIMLINE)
    lists_migrate(con)
    migrate(con)
    cds_migrate(con)
    simline_migrate(con)
    con.executescript(SIMHIST)
    simhist_migrate(con)
    return con


ITEM_EXTRA = {"q": "INTEGER", "ilvl": "INTEGER", "req": "INTEGER", "cls": "INTEGER", "sub": "INTEGER", "slot": "TEXT"}


def migrate(con: sqlite3.Connection) -> None:
    """Adds columns that came later (item quality, level, type, slot)."""
    have = {r["name"] for r in con.execute("PRAGMA table_info(items)")}
    for col, typ in ITEM_EXTRA.items():
        if col not in have:
            con.execute(f"ALTER TABLE items ADD COLUMN {col} {typ}")
    rcols = {r["name"] for r in con.execute("PRAGMA table_info(recipes)")}
    if "icon" not in rcols:
        con.execute("ALTER TABLE recipes ADD COLUMN icon INTEGER")
    if "slot" not in rcols:
        con.execute("ALTER TABLE recipes ADD COLUMN slot TEXT")   # enchants: slot they go on (Craftline 0.3.10)
    if "lang" not in {r["name"] for r in con.execute("PRAGMA table_info(users)")}:
        con.execute("ALTER TABLE users ADD COLUMN lang TEXT")   # "en" / "de", chosen on the site
    if "left_guild" not in {r["name"] for r in con.execute("PRAGMA table_info(users)")}:
        # set when the bot finds the person is no longer on the Discord server (left or banned): no access
        con.execute("ALTER TABLE users ADD COLUMN left_guild INTEGER")


def now() -> int:
    return int(time.time())


def purge_inactive(con: sqlite3.Connection, retention_days: int) -> int:
    """Deletes everyone who has not uploaded (or, never having uploaded, not
    logged in) for retention_days. Returns how many people were removed."""
    cutoff = now() - retention_days * 86400
    cur = con.execute(
        "DELETE FROM users WHERE COALESCE(last_upload, last_login) < ?", (cutoff,))
    n = cur.rowcount
    if n:
        prune_game_data(con)
    # NameScore: votes older than 180 days no longer count (the addon drops them too)
    con.execute("DELETE FROM ns_votes WHERE ts < ?", (now() - 180 * 86400,))
    return n


def delete_user(con: sqlite3.Connection, discord_id: str) -> None:
    con.execute("DELETE FROM users WHERE discord_id = ?", (discord_id,))
    prune_game_data(con)


def prune_game_data(con: sqlite3.Connection) -> None:
    """Drops recipe and item rows nobody's character refers to any more."""
    con.execute("DELETE FROM recipes WHERE key NOT IN (SELECT DISTINCT recipe_key FROM char_recipes)")
    con.execute("""
        DELETE FROM items WHERE id NOT IN (
            SELECT item FROM recipes WHERE item IS NOT NULL
            UNION
            SELECT CAST(json_extract(r.value, '$[0]') AS INTEGER)
              FROM recipes, json_each(recipes.reagents) AS r
            UNION
            SELECT item FROM cl_entries WHERE del = 0
        )""")
