"""Item icons, fetched once by the server and served from app.foreverline.de –
visitors' browsers never ask a third party.

Craftline only knows an icon's file id (a number). wago.tools serves the game
file (BLP) for a file id; Pillow turns it into a small PNG. Missing or broken
icons are remembered for a week, then tried again; pages fall back to the
profession glyph.
"""
from __future__ import annotations

import asyncio
import io
import logging
import time
from pathlib import Path

import httpx
from PIL import Image

log = logging.getLogger("foreverline.icons")
SOURCE = "https://wago.tools/api/casc/{id}?download"
RETRY_MISSING = 7 * 86400
SIZE = 64
PAUSE = 1.5            # seconds between two downloads
BATCH = 40             # at most this many per run; the rest follows in the next run


class RateLimited(Exception):
    """The source asked us to slow down (HTTP 429)."""


class Icons:
    def __init__(self, folder: str, transport: httpx.AsyncBaseTransport | None = None):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.transport = transport
        self._lock = asyncio.Lock()
        self._busy = False

    @staticmethod
    def valid(file_id) -> bool:
        return isinstance(file_id, int) and 1 <= file_id <= 99_999_999

    def path(self, file_id: int) -> Path:
        return self.dir / f"{file_id}.png"

    def has(self, file_id) -> bool:
        return self.valid(file_id) and self.path(file_id).exists()

    def url(self, file_id) -> str | None:
        return f"/icon/{file_id}.png" if self.has(file_id) else None

    def _missing_recently(self, file_id: int) -> bool:
        m = self.dir / f"{file_id}.missing"
        return m.exists() and m.stat().st_size > 0 and time.time() - m.stat().st_mtime < RETRY_MISSING

    def pending(self, ids) -> int:
        return sum(1 for i in dict.fromkeys(ids) if self.valid(i) and not self.has(i) and not self._missing_recently(i))

    async def fetch_many(self, ids) -> tuple[int, bool]:
        """Fetches up to BATCH icons that are not cached yet (one run at a time).
        Returns (how many were added, whether more are left to do)."""
        todo = [i for i in dict.fromkeys(ids) if self.valid(i) and not self.has(i) and not self._missing_recently(i)]
        if not todo or self._busy:
            return 0, bool(todo)
        self._busy = True
        added = 0
        try:
            async with httpx.AsyncClient(timeout=20, transport=self.transport, follow_redirects=True,
                                         headers={"User-Agent": "foreverline.de icon cache"}) as h:
                for n, i in enumerate(todo[:BATCH]):
                    if n:
                        await asyncio.sleep(PAUSE)  # be gentle
                    try:
                        if await self._fetch(h, i):
                            added += 1
                    except RateLimited:
                        log.info("icon source asks to slow down – continuing later")
                        break
        finally:
            self._busy = False
        if added:
            log.info("cached %d icons", added)
        return added, self.pending(ids) > 0

    async def _fetch(self, h: httpx.AsyncClient, file_id: int) -> bool:
        try:
            r = await h.get(SOURCE.format(id=file_id))
        except httpx.HTTPError as e:
            raise RateLimited() from e  # network trouble: just try again later
        if r.status_code == 429 or r.status_code >= 500:
            raise RateLimited()
        try:
            if r.status_code != 200 or len(r.content) > 2_000_000:
                raise ValueError(f"HTTP {r.status_code}")
            img = Image.open(io.BytesIO(r.content))
            img.load()
            img = img.convert("RGBA")
            if img.size != (SIZE, SIZE):
                img = img.resize((SIZE, SIZE), Image.LANCZOS)
            tmp = self.path(file_id).with_suffix(".tmp")
            img.save(tmp, "PNG", optimize=True)
            tmp.replace(self.path(file_id))
            return True
        except Exception as e:  # noqa: BLE001 – a file that really is not there or not readable
            log.info("icon %s not available: %s", file_id, e)
            # non-empty marker = real failure, retried after a week (empty markers of older versions are retried now)
            (self.dir / f"{file_id}.missing").write_text(str(e)[:200] or "failed")
            return False
