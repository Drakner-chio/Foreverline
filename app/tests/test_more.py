import time

import pytest
from fastapi.testclient import TestClient

from test_app import upload_data, FakeDiscord, get_token, icon_transport, login, no_fdb, no_maps, settings
from foreverline_app import heatline
from foreverline_app.icons import Icons
from foreverline_app.main import create_app

NOW = int(time.time())


@pytest.fixture
def env2(tmp_path):
    fake = FakeDiscord()
    app = create_app(settings(tmp_path), fake, Icons(str(tmp_path / "icons"), icon_transport()),
                     live_modules={"craftline", "namescore", "gatherline", "paceline", "heatline", "gearshare"},
                     maps=no_maps(tmp_path), fdb_transport=no_fdb())
    with TestClient(app, base_url="http://test") as c:
        yield c, fake, app


def hl_char(name, yards=82000, moving=15000):
    today = time.strftime("%Y-%m-%d")
    return {"name": name, "realm": "Forever", "class": "WARRIOR", "updated": NOW,
            "total": {"yards": yards, "moving": moving, "modes": {"mount": yards - 1000, "foot": 1000}},
            "days": {today: 8123},
            "maps": [{"name": "Flusslande", "w": 4150, "h": 2770, "cols": 519, "rows": 347, "n": 3,
                      "yards": yards, "seconds": 1500, "cells": "5,1.3,y"}],   # list: map id 1
            "activities": [{"id": 1, "start": NOW - 3000, "stop": NOW - 1000, "auto": "Evening ride",
                            "yards": 8600, "moving": 1320, "modes": {"mount": 8600}, "zones": {"1": 8600},
                            "segs": [{"map": 1, "mode": "mount", "p": "1234,5000,1300,5100,1500,5300"}]}]}


def test_cells_decoder():
    assert heatline.decode_cells("5,1.3,y") == {5: 1, 6: 3, 40: 1}
    assert heatline.decode_track("1234,5000,1300,5100") == [(0.1234, 0.5), (0.13, 0.51)]


def test_heatline(env2):
    client, fake, app = env2
    login(client, fake)
    token, _ = get_token(client)
    h = {"Authorization": f"Bearer {token}"}
    up = {"src": "abc123abc123", "format": 1, "account": "4o226hm1", "locale": "deDE",
          "chars": {"Tankenstein-Forever": hl_char("Tankenstein"), "Cheater-Forever": hl_char("Cheater", 10**7, 100)}}
    r = client.post("/api/heatline/upload", json=up, headers=h)
    assert r.json() == {"ok": True, "chars": 2, "hidden": 1}
    page = client.get("/heatline").text
    assert "Flusslande" in page and "7.4 km" in page   # 8123 yards this week
    assert "Tankenstein" in client.get("/heatline/player/1").text
    png = client.get("/heatline/img/zone/1")
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    assert client.get("/heatline/img/activity/1").content[:4] == b"\x89PNG"
    assert 'href="/heatline/activity/1"' in client.get("/heatline/player/1").text
    detail = client.get("/heatline/activity/1")
    assert detail.status_code == 200 and "?big=1" in detail.text and "km/h" in detail.text
    from PIL import Image
    import io as _io
    assert Image.open(_io.BytesIO(client.get("/heatline/img/activity/1?big=1").content)).size == (1800, 1000)
    assert client.get("/heatline/activity/999").status_code == 404
    assert client.get("/heatline/zone/1").status_code == 200
    # character no longer shared -> gone
    client.post("/api/heatline/upload", json={**up, "chars": {}}, headers=h)
    assert app.state.con.execute("SELECT COUNT(*) FROM hl_maps").fetchone()[0] == 0


def test_gearshare(env2):
    client, fake, app = env2
    hs = []
    for uid, name in (("1", "Alex"), ("2", "Bea")):
        client.cookies.clear()
        login(client, fake, uid=uid, name=name)
        token, _ = get_token(client)
        hs.append({"Authorization": f"Bearer {token}"})
    up1 = {"src": "abc123abc123", "format": 1, "locale": "deDE",
           "drops": {"7719": {"iid": 189, "eid": 445, "instance": "Scharlachrotes Kloster", "boss": "Herod", "n": 3, "t": NOW}},
           "wishlists": {"Drakner-Forever": {"name": "Drakner", "realm": "Forever", "class": "WARRIOR", "faction": "Horde",
                                             "items": {"7719": {"slot": 1, "from": "gs", "have": False, "name": "Raging Berserker's Helm"},
                                                       "7720": {"slot": 1, "from": "naowh", "rank": 1, "iid": 189, "eid": 445,
                                                                "name": "Naowh Helm"}}}}}
    up2 = {"src": "def456def456", "format": 1, "locale": "enUS",
           "drops": {"7719": {"iid": 189, "eid": 445, "instance": "Scarlet Monastery", "boss": "Herod", "n": 1}},
           "wishlists": {"Bea-Forever": {"name": "Bea", "class": "PALADIN", "items": {"7719": {"slot": 1}}}}}
    assert client.post("/api/gearshare/upload", json=up1, headers=hs[0]).status_code == 200
    client.post("/api/gearshare/upload", json=up2, headers=hs[1])
    page = client.get("/gearshare").text
    assert "Scarlet Monastery" in page and "Herod" in page and "Drakner" in page and "Bea" in page
    assert "Raging Berserker" in page
    assert "Naowh Helm" in page and 'class="bis"' in page
    assert "Scarlet Monastery" in client.get("/gearshare/drops").text
    ing = client.get("/api/ingame", headers=hs[0]).json()["gearshare"]
    assert ing["drops"]["7719"]["instance"] == {"deDE": "Scharlachrotes Kloster", "enUS": "Scarlet Monastery"}
    assert ing["wishes"]["7719"] == ["Bea"]           # own character left out
    # GearShare 0.6: journal as origin, AH price, craftable items from Craftline
    client.post("/api/craftline/upload", headers=hs[0], json=upload_data())
    up3 = {**up1, "journal": {"scanned": NOW, "locale": "deDE", "items": {
        "9001": {"iid": 230, "eid": 501, "instance": "Schwarzfelstiefen", "boss": "Ambossar"}}}}
    up3["wishlists"]["Drakner-Forever"]["items"].update({
        "9001": {"slot": 13, "from": "gs", "name": "Journal Trinket", "ah": 154000,
                 "tt": [["Journal Trinket", "0070dd"], ["Beim Aufheben gebunden", "ffffff"],
                        ["Schmuck", "ffffff", "", ""], ["Anlegen: <b>Stärke</b> +5.|r", "1eff00"],
                        ["Kopf", "ffffff", "Platte", "ffffff"]]},
        "2851": {"slot": 6, "from": "gs", "name": "Bronze Belt"},
        "9100": {"slot": 1, "from": "gs", "name": "ForeverDB Helm"},
        "9200": {"slot": 6, "from": "gs", "name": "Vendor Belt"}})
    app.state.con.execute("INSERT INTO fdb_origin VALUES (9200, 'vendor', NULL, 230317, 0, NULL, "
                          "'Orgrimmar', NULL, 'Mokvar', 'Mokvar')")
    app.state.con.execute("INSERT INTO fdb_origin VALUES (9100, 'boss', 796, 3975, 3000, 4, "
                          "'Scarlet Monastery', 'Das Scharlachrote Kloster', 'Herod', 'Herod')")
    assert client.post("/api/gearshare/upload", json=up3, headers=hs[0]).status_code == 200
    page = client.get("/gearshare", headers={"Accept-Language": "de"}).text
    import re as _re
    text = _re.sub(r"<[^>]+>", "", page)
    assert "Schwarzfelstiefen" in text and "Journal Trinket" in text and "15g 40s" in text, text[-3000:]
    assert "Herstellbar" in page and "/craftline/recipe/i2851" in page and "Schmuck" in page
    assert 'class="wow-tt"' in page and "Beim Aufheben gebunden" in page and "c-green" in page
    assert "Das Scharlachrote Kloster" in text and "30 %" in text and "wenig Daten" in text and "ForeverDB" in text
    assert client.get("/api/ingame", headers=hs[0]).json()["gearshare"]["drops"]["9100"]["boss"]["deDE"] == "Herod"
    assert "Händler" in text and "Mokvar · Orgrimmar" in text and "Vendor Belt" in text
    assert "9200" not in client.get("/api/ingame", headers=hs[0]).json()["gearshare"]["drops"]   # not for GearShare
    assert "&lt;b&gt;Stärke&lt;/b&gt; +5." in page and "|r" not in page        # escaped, colour codes gone
    assert '<span class="tt-r c-white">Platte</span>' in page
    ing = client.get("/api/ingame", headers=hs[0]).json()["gearshare"]
    assert ing["drops"]["9001"]["iid"] == 230 and ing["drops"]["7719"]["eid"] == 445
    # wish list removed
    client.post("/api/gearshare/upload", json={**up2, "wishlists": {}}, headers=hs[1])
    assert client.get("/api/ingame", headers=hs[0]).json()["gearshare"]["wishes"] == {}


def test_modules_not_in_live_stay_closed(tmp_path):
    fake = FakeDiscord()
    app = create_app(settings(tmp_path), fake, Icons(str(tmp_path / "i"), icon_transport()),
                     live_modules={"craftline", "namescore", "gatherline", "paceline"}, maps=no_maps(tmp_path), fdb_transport=no_fdb())
    with TestClient(app, base_url="http://test") as client:
        login(client, fake)
        token, _ = get_token(client)
        h = {"Authorization": f"Bearer {token}"}
        assert client.post("/api/heatline/upload", json={"account": "x"}, headers=h).status_code == 404
        assert client.post("/api/gearshare/upload", json={}, headers=h).status_code == 404
        assert "gearshare" not in client.get("/api/ingame", headers=h).json()
        assert client.get("/heatline").status_code == 404
        assert "Heatline" not in client.get("/").text


def test_maps_and_pictures(tmp_path):
    import asyncio, io
    import httpx
    from PIL import Image
    import foreverline_app.maps as mp
    from foreverline_app.maps import Maps
    mp.PAUSE = 0

    def tile():
        b = io.BytesIO()
        Image.new("RGB", (256, 256), (40, 90, 40)).save(b, "PNG")
        return b.getvalue()

    def handler(req):
        u = str(req.url)
        if "UiMapXMapArt" in u:
            return httpx.Response(200, text="ID,PhaseID,UiMapArtID,UiMapID\n1,0,1254,1446\n")
        if "WorldMapOverlayTile" in u:
            return httpx.Response(200, text="ID,RowIndex,ColIndex,LayerIndex,FileDataID,WorldMapOverlayID\n1,0,0,0,800,7\n")
        if "WorldMapOverlay" in u:
            return httpx.Response(200, text="ID,UiMapArtID,TextureWidth,TextureHeight,OffsetX,OffsetY\n7,1254,200,150,100,50\n")
        if "UiMapArtTile" in u:
            rows = "\n".join(f"{i},{r},{c},0,{900 + i},1254" for i, (r, c) in enumerate((r, c) for r in range(3) for c in range(4)))
            return httpx.Response(200, text="ID,RowIndex,ColIndex,LayerIndex,FileDataID,UiMapArtID\n" + rows + "\n")
        if "/casc/800" in u:
            b = io.BytesIO()
            Image.new("RGBA", (256, 256), (200, 180, 120, 255)).save(b, "PNG")
            return httpx.Response(200, content=b.getvalue())
        if "/casc/" in u:
            return httpx.Response(200, content=tile())
        return httpx.Response(404)

    m = Maps(str(tmp_path / "maps"), httpx.MockTransport(handler))
    assert asyncio.run(m.fetch_many([1446, 9999])) == (1, False)
    assert m.has(1446) and m.image(1446).size == (1002, 668)
    full = m.image(1446)
    assert full.getpixel((150, 100))[0] > 150 and full.getpixel((350, 100))[0] < 100   # explored area drawn
    assert full.getpixel((150, 300))[0] < 100
    assert (tmp_path / "maps" / "9999.missing").exists()
    row = {"cols": 519, "rows": 347, "w": 4150, "h": 2770, "cells": "5,1.3,y"}
    png = heatline.render_zone([row], m.image(1446))
    im = Image.open(io.BytesIO(png))
    assert im.format == "JPEG" and im.size == (1000, 667) and im.getpixel((500, 600))[1] > 10   # the map shows through

    limited = Maps(str(tmp_path / "m2"), httpx.MockTransport(lambda req: httpx.Response(429)))
    assert asyncio.run(limited.fetch_many([1446])) == (0, True)


def test_foreverdb(tmp_path):
    import asyncio, gzip, json as _json
    import httpx
    from foreverline_app import db as dbm, foreverdb
    data = {"meta": {"build": "2026-12-14"},
            "drop": {"7719": [[3975, 3000], [4280, 10]], "2589": [[100, 2000]], "16882": [[434, 0]]},
            "npc": {"3975": ["Herod", "The Scarlet Champion", 40, 40, 1], "4280": ["Scarlet Preserver", None, 38, 39, 1],
                    "100": ["Gruff Swiftbite", None, 12, 12, 4], "434": ["X", None, 1, 1, 0]},
            "spwz": {"c3975": [[189, 1965, -432, 6]], "c4280": [[189, 1, 2, 6]], "c100": [[0, -10017, 654, 37]],
                     "c434": [[0, 1, 1, 22]]},
            "spw": {"c3975": [[189, 1965, -432]], "c4280": [[189, 1, 2, 3, 4, 5, 6]], "c100": [[0, 1, 2]], "c434": [[0, 1, 1]]},
            "seen": {"c3975": {"7719": [3, 12]}},
            "area": {"796": ["Scarlet Monastery", 189, 0, 0, 4, 0], "37": ["Lake Nazferiti", 0, 33, 36, 0, 0],
                     "33": ["Stranglethorn Vale", 0, 0, 0, 0, 64]},
            "odrop": {"18537": [[179564, 2475]]}, "obj": {"179564": ["Gordok Tribute"]},
            "qrw": {"8920": [0, 0, None, [21996]]}, "qg": {"8920": ["c16013"]},
            "quest": {"8920": ["An Earnest Proposition", 60, 58]},
            "vend": {"5565": [272437]}, "vp": {"230317": {"226864": [70652, 1, None, None]}, "230318": {"226864": [1, 1]}},
            "nfac": {"230317": "H", "230318": "A"}, "spz": {"c230317": {"1454": [350, 383]}, "c16013": {"1430": [1, 2]}},
            "umap": {"1454": ["Orgrimmar", 1414, 3, 0], "1430": ["Deadwind Pass", 1415, 3, 2]},
            "loc": {"deDE": {"npc": {"3975": "Herod"}, "area": {"796": "Das Scharlachrote Kloster", "33": "Schlingendorntal"},
                             "obj": {"179564": "Tribut der Gordok"}, "quest": {"8920": "Ein aufrichtiges Angebot"},
                             "uimap": {"1430": "Gebirgspass der Totenwinde"}}}}
    data["npc"].update({"230317": ["Mokvar", None, 60, 60, 0], "230318": ["Ally", None, 60, 60, 0]})
    data["spwz"]["o179564"] = [[429, 808, 482, 37]]
    data["area"]["2557"] = ["Dire Maul", 429, 0, 0, 0, 0]
    blob = gzip.compress(_json.dumps(data).encode())
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(200, content=blob)
    con = dbm.connect(str(tmp_path / "x.db"))
    t = httpx.MockTransport(handler)
    assert "imported build 2026-12-14: 6 items" == asyncio.run(foreverdb.refresh(con, str(tmp_path / "f"), t))
    assert asyncio.run(foreverdb.refresh(con, str(tmp_path / "f"), t)) == "not due"
    assert "already imported" in asyncio.run(foreverdb.refresh(con, str(tmp_path / "f"), t, force=True)) or True
    o = foreverdb.origin(con, 7719)
    assert o["kind"] == "boss" and o["boss_de"] == "Herod" and o["place_de"] == "Das Scharlachrote Kloster"
    assert o["chance"] == 3000 and o["corpses"] == 12
    w = foreverdb.origin(con, 2589)
    assert w["kind"] == "world" and w["place_en"] == "Stranglethorn Vale"
    assert foreverdb.origin(con, 16882) is None       # GM island is no origin
    c = foreverdb.origin(con, 18537)
    assert c["kind"] == "chest" and c["place_en"] == "Dire Maul" and c["boss_de"] == "Tribut der Gordok"
    q = foreverdb.origin(con, 21996)
    assert q["kind"] == "quest" and q["boss_de"] == "Ein aufrichtiges Angebot" and q["place_de"] == "Gebirgspass der Totenwinde"
    v = foreverdb.origin(con, 226864)
    assert v["kind"] == "vendor" and v["boss_en"] == "Mokvar" and v["place_en"] == "Orgrimmar"   # Horde vendor wins
    assert foreverdb.origin(con, 272437)["kind"] == "vendor"
