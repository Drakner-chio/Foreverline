"""WoW-like item tooltips, read from the game by the addons (Craftline, GearShare).

Per item an optional field ``tt``: the tooltip lines as the game shows them,
``{ {left, leftColour, right, rightColour}, … }`` – colours as "rrggbb", right side optional.
Stored per item and language (game data, no personal data); the newest upload wins.
On the site the tooltip is a hidden box that shows on hover/focus – no JavaScript.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time

from markupsafe import Markup, escape

from . import i18n

SCHEMA = """
CREATE TABLE IF NOT EXISTS item_tooltips (
    item         INTEGER NOT NULL,
    locale       TEXT NOT NULL,
    lines        TEXT NOT NULL,
    t            INTEGER NOT NULL,
    PRIMARY KEY (item, locale)
);
"""

HEX = re.compile(r"^[0-9a-fA-F]{6}$")
CTRL = re.compile(r"[\x00-\x1f]|\|c[0-9a-fA-F]{8}|\|r|\|T[^|]*\|t|\|n")
MAX_LINES = 40
QUALITY_HEX = ["9d9d9d", "ffffff", "1eff00", "0070dd", "a335ee", "ff8000", "e6cc80", "00ccff"]
# The page allows no inline styles (CSP): every colour is shown as the nearest of the game's tooltip colours.
PALETTE = {"white": "ffffff", "grey": "9d9d9d", "green": "1eff00", "blue": "0070dd", "epic": "a335ee",
           "legendary": "ff8000", "artifact": "e6cc80", "yellow": "ffd100", "red": "ff2020", "light": "71d5ff",
           "dim": "808080", "gold": "ffd200"}


def _cls(hex_: str) -> str:
    r, g, b = (int(hex_[i:i + 2], 16) for i in (0, 2, 4))
    best = min(PALETTE.items(), key=lambda kv: sum((x - y) ** 2 for x, y in zip(
        (r, g, b), (int(kv[1][i:i + 2], 16) for i in (0, 2, 4)))))
    return "c-" + best[0]


def _txt(v) -> str:
    return CTRL.sub("", v)[:160].strip() if isinstance(v, str) else ""


def _col(v) -> str | None:
    return v.lower() if isinstance(v, str) and HEX.match(v) else None


def parse(raw) -> list[list] | None:
    """Checks the lines from an upload; None if there is nothing usable."""
    if isinstance(raw, dict):   # Lua array that came as an object {"1": …}
        raw = [raw[k] for k in sorted(raw, key=lambda k: int(k) if str(k).isdigit() else 0)]
    if not isinstance(raw, list):
        return None
    out = []
    for ln in raw[:MAX_LINES]:
        if isinstance(ln, dict):
            ln = [ln.get(k) for k in sorted(ln, key=lambda k: int(k) if str(k).isdigit() else 0)]
        if not isinstance(ln, list) or not ln:
            continue
        left, lc = _txt(ln[0]), _col(ln[1] if len(ln) > 1 else None)
        right, rc = _txt(ln[2] if len(ln) > 2 else None), _col(ln[3] if len(ln) > 3 else None)
        if left or right:
            out.append([left, lc or "ffffff", right, rc or "ffffff"])
    return out or None


def store(con: sqlite3.Connection, item: int, locale: str | None, lines: list | None) -> None:
    if lines and item:
        con.execute("""INSERT INTO item_tooltips (item, locale, lines, t) VALUES (?, ?, ?, ?)
                       ON CONFLICT(item, locale) DO UPDATE SET lines = excluded.lines, t = excluded.t""",
                    (item, locale or "enUS", json.dumps(lines, ensure_ascii=False), int(time.time())))


def lines_for(con: sqlite3.Connection, item: int) -> list | None:
    """Lines in the reader's language if there are any, otherwise in any language."""
    want = "deDE" if i18n.current.get() == "de" else "enUS"
    rows = {r["locale"]: r["lines"] for r in con.execute(
        "SELECT locale, lines FROM item_tooltips WHERE item = ?", (item,))}
    raw = rows.get(want) or next(iter(rows.values()), None)
    return json.loads(raw) if raw else None


def render(con: sqlite3.Connection, item: int | None, name: str = "", quality: int | None = None,
           extra: list[str] | None = None) -> Markup:
    """The hidden tooltip box for an item (shown by CSS on hover of the surrounding .tt)."""
    if not item:
        return Markup("")
    lines = lines_for(con, item)
    if not lines:   # nothing from the game yet: at least the name in its quality colour
        q = QUALITY_HEX[quality] if quality is not None and 0 <= quality < len(QUALITY_HEX) else "ffffff"
        lines = [[name or f"Item {item}", q, "", ""]] + [[e, "ffffff", "", ""] for e in (extra or []) if e]
    parts = []
    for i, (left, lc, right, rc) in enumerate(lines):
        cls = "tt-l tt-title" if i == 0 else "tt-l"
        row = f'<span class="{cls}"><span class="{_cls(lc)}">{escape(left)}</span>'
        if right:
            row += f'<span class="tt-r {_cls(rc)}">{escape(right)}</span>'
        parts.append(row + "</span>")
    return Markup('<span class="wow-tt" role="tooltip">' + "".join(parts) + "</span>")
