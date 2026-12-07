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
    return con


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
        )""")
