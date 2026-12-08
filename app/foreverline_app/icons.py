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
        return m.exists() and time.time() - m.stat().st_mtime < RETRY_MISSING

    async def fetch_many(self, ids) -> int:
        """Fetches all ids not cached yet (one run at a time). Returns how many were added."""
        todo = [i for i in dict.fromkeys(ids) if self.valid(i) and not self.has(i) and not self._missing_recently(i)]
        if not todo or self._busy:
            return 0
        self._busy = True
        added = 0
        try:
            async with httpx.AsyncClient(timeout=20, transport=self.transport, follow_redirects=True,
                                         headers={"User-Agent": "foreverline.de icon cache"}) as h:
                for i in todo:
                    if await self._fetch(h, i):
                        added += 1
                    await asyncio.sleep(0.2)  # be gentle
        finally:
            self._busy = False
        if added:
            log.info("cached %d icons", added)
        return added

    async def _fetch(self, h: httpx.AsyncClient, file_id: int) -> bool:
        try:
            r = await h.get(SOURCE.format(id=file_id))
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
        except Exception as e:  # noqa: BLE001 – any bad file just stays a glyph
            log.info("icon %s not available: %s", file_id, e)
            (self.dir / f"{file_id}.missing").touch()
            return False
