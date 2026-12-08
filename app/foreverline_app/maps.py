"""Zone maps behind Heatline pictures, fetched once by the server and kept in /data/maps –
visitors' browsers never ask a third party.

The game draws a zone map from 4 x 3 tiles of 256 px (UiMapArtTile, layer 0); the visible part is
1002 x 668 px and Heatline's positions (0..1) refer to exactly that area. Which tiles belong to a
map (UiMapXMapArt -> UiMapArtTile) comes from wago.tools' table export for WoW Classic Era,
the tiles themselves (BLP) from wago.tools by file id.

The base art is the unexplored parchment; the explored areas are drawn on top of it as overlays
(WorldMapOverlay: size + offset in the 1002 x 668 area, WorldMapOverlayTile: 256 px tiles with
alpha). We draw all of them, so the map looks fully explored.
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
import time
from pathlib import Path

import httpx
from PIL import Image

log = logging.getLogger("foreverline.maps")
TABLE = "https://wago.tools/db2/{table}/csv?branch=wow_classic_era"
FILE = "https://wago.tools/api/casc/{id}?download"
MAP_W, MAP_H = 1002, 668
TABLES_MAX_AGE = 30 * 86400
RETRY_MISSING = 7 * 86400
PAUSE = 1.5
VERSION = 2          # 2: with all explored areas
PER_RUN = 2


class SlowDown(Exception):
    pass


class Maps:
    def __init__(self, folder: str, transport: httpx.AsyncBaseTransport | None = None):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.transport = transport
        self._busy = False
        self._art: dict[int, int] | None = None
        self._tiles: dict[int, list[tuple[int, int, int]]] | None = None
        self._overlays: dict[int, list[dict]] = {}
        for old in self.dir.glob("*.jpg"):      # maps from an older version are built again
            if not old.stem.endswith(f"-v{VERSION}"):
                old.unlink(missing_ok=True)

    def path(self, map_id: int) -> Path:
        return self.dir / f"{map_id}-v{VERSION}.jpg"

    def has(self, map_id) -> bool:
        return isinstance(map_id, int) and self.path(map_id).exists()

    def image(self, map_id: int) -> Image.Image | None:
        if not self.has(map_id):
            return None
        try:
            return Image.open(self.path(map_id)).convert("RGB")
        except OSError:
            return None

    def _missing_recently(self, map_id: int) -> bool:
        m = self.dir / f"{map_id}.missing"
        return m.exists() and time.time() - m.stat().st_mtime < RETRY_MISSING

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=30, transport=self.transport, follow_redirects=True,
                                 headers={"User-Agent": "foreverline.de map cache"})

    async def _table(self, h: httpx.AsyncClient, name: str) -> list[dict]:
        f = self.dir / f"_{name}.csv"
        if not f.exists() or time.time() - f.stat().st_mtime > TABLES_MAX_AGE:
            r = await h.get(TABLE.format(table=name))
            if r.status_code == 429 or r.status_code >= 500:
                raise SlowDown()
            if r.status_code != 200 or not r.text.startswith("ID,"):
                raise ValueError(f"{name}: HTTP {r.status_code}")
            f.write_text(r.text, encoding="utf-8")
            await asyncio.sleep(PAUSE)
        return list(csv.DictReader(io.StringIO(f.read_text(encoding="utf-8"))))

    async def _load_tables(self, h: httpx.AsyncClient) -> None:
        if self._art is not None:
            return
        art: dict[int, int] = {}
        for r in await self._table(h, "UiMapXMapArt"):
            mid, aid, phase = int(r["UiMapID"]), int(r["UiMapArtID"]), int(r.get("PhaseID") or 0)
            if mid not in art or phase == 0:
                art[mid] = aid
        tiles: dict[int, list[tuple[int, int, int]]] = {}
        for r in await self._table(h, "UiMapArtTile"):
            if int(r.get("LayerIndex") or 0) != 0:
                continue
            tiles.setdefault(int(r["UiMapArtID"]), []).append(
                (int(r["RowIndex"]), int(r["ColIndex"]), int(r["FileDataID"])))
        self._art, self._tiles = art, tiles
        try:
            otiles: dict[int, list[tuple[int, int, int]]] = {}
            for r in await self._table(h, "WorldMapOverlayTile"):
                if int(r.get("LayerIndex") or 0) != 0:
                    continue
                otiles.setdefault(int(r["WorldMapOverlayID"]), []).append(
                    (int(r["RowIndex"]), int(r["ColIndex"]), int(r["FileDataID"])))
            overlays: dict[int, list[dict]] = {}
            for r in await self._table(h, "WorldMapOverlay"):
                t = otiles.get(int(r["ID"]))
                if t:
                    overlays.setdefault(int(r["UiMapArtID"]), []).append({
                        "w": int(r["TextureWidth"]), "h": int(r["TextureHeight"]),
                        "x": int(r["OffsetX"]), "y": int(r["OffsetY"]), "tiles": t})
            self._overlays = overlays
        except (KeyError, ValueError) as e:      # without overlays the map stays unexplored
            log.warning("map overlays not usable: %s", e)
            self._overlays = {}

    async def fetch_many(self, map_ids) -> tuple[int, bool]:
        """Builds the maps not cached yet, one run at a time. Returns (added, more to do)."""
        todo = [m for m in dict.fromkeys(map_ids) if isinstance(m, int) and not self.has(m)
                and not self._missing_recently(m)]
        if not todo or self._busy:
            return 0, bool(todo)
        self._busy = True
        added = 0
        try:
            async with self._client() as h:
                await self._load_tables(h)
                for m in todo[:PER_RUN]:
                    if await self._build(h, m):
                        added += 1
        except SlowDown:
            log.info("map source asks to slow down – continuing later")
        except (httpx.HTTPError, ValueError) as e:
            log.info("maps not reachable: %s", e)
        finally:
            self._busy = False
        if added:
            log.info("cached %d zone maps", added)
        return added, any(not self.has(m) and not self._missing_recently(m) for m in todo)

    async def _build(self, h: httpx.AsyncClient, map_id: int) -> bool:
        art_id = (self._art or {}).get(map_id, -1)
        tiles = (self._tiles or {}).get(art_id)
        if not tiles:
            (self.dir / f"{map_id}.missing").write_text("no map art")
            return False

        async def tile(fid: int) -> Image.Image:
            await asyncio.sleep(PAUSE)
            r = await h.get(FILE.format(id=fid))
            if r.status_code == 429 or r.status_code >= 500:
                raise SlowDown()
            if r.status_code != 200:
                raise ValueError(f"HTTP {r.status_code}")
            img = Image.open(io.BytesIO(r.content))
            img.load()
            return img.convert("RGBA")

        canvas = Image.new("RGBA", (1024, 768), (11, 13, 16, 255))
        try:
            for row, col, fid in tiles:
                canvas.paste((await tile(fid)).resize((256, 256)), (col * 256, row * 256))
            for ov in self._overlays.get(art_id, []):
                layer = Image.new("RGBA", (ov["w"], ov["h"]), (0, 0, 0, 0))
                for row, col, fid in ov["tiles"]:
                    layer.paste(await tile(fid), (col * 256, row * 256))   # clipped to the overlay
                canvas.alpha_composite(layer, (ov["x"], ov["y"]))
        except SlowDown:
            raise
        except Exception as e:  # noqa: BLE001
            log.info("map %s: %s", map_id, e)
            (self.dir / f"{map_id}.missing").write_text(str(e)[:200])
            return False
        tmp = self.path(map_id).with_suffix(".tmp")
        canvas.convert("RGB").crop((0, 0, MAP_W, MAP_H)).save(tmp, "JPEG", quality=88)
        tmp.replace(self.path(map_id))
        return True
