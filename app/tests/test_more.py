import time

import pytest
from fastapi.testclient import TestClient

from test_app import FakeDiscord, get_token, icon_transport, login, settings
from foreverline_app import heatline
from foreverline_app.icons import Icons
from foreverline_app.main import create_app

NOW = int(time.time())


@pytest.fixture
def env2(tmp_path):
    fake = FakeDiscord()
    app = create_app(settings(tmp_path), fake, Icons(str(tmp_path / "icons"), icon_transport()),
                     live_modules={"craftline", "namescore", "gatherline", "paceline", "heatline", "gearshare"})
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
                                             "items": {"7719": {"slot": 1, "from": "gs", "have": False, "name": "Raging Berserker's Helm"}}}}}
    up2 = {"src": "def456def456", "format": 1, "locale": "enUS",
           "drops": {"7719": {"iid": 189, "eid": 445, "instance": "Scarlet Monastery", "boss": "Herod", "n": 1}},
           "wishlists": {"Bea-Forever": {"name": "Bea", "class": "PALADIN", "items": {"7719": {"slot": 1}}}}}
    assert client.post("/api/gearshare/upload", json=up1, headers=hs[0]).status_code == 200
    client.post("/api/gearshare/upload", json=up2, headers=hs[1])
    page = client.get("/gearshare").text
    assert "Scarlet Monastery" in page and "Herod" in page and "Drakner" in page and "Bea" in page
    assert "Raging Berserker" in page
    assert "Scarlet Monastery" in client.get("/gearshare/drops").text
    ing = client.get("/api/ingame", headers=hs[0]).json()["gearshare"]
    assert ing["drops"]["7719"]["instance"] == {"deDE": "Scharlachrotes Kloster", "enUS": "Scarlet Monastery"}
    assert ing["wishes"]["7719"] == ["Bea"]           # own character left out
    # wish list removed
    client.post("/api/gearshare/upload", json={**up2, "wishlists": {}}, headers=hs[1])
    assert client.get("/api/ingame", headers=hs[0]).json()["gearshare"]["wishes"] == {}


def test_modules_not_in_live_stay_closed(tmp_path):
    fake = FakeDiscord()
    app = create_app(settings(tmp_path), fake, Icons(str(tmp_path / "i"), icon_transport()),
                     live_modules={"craftline", "namescore", "gatherline", "paceline"})
    with TestClient(app, base_url="http://test") as client:
        login(client, fake)
        token, _ = get_token(client)
        h = {"Authorization": f"Bearer {token}"}
        assert client.post("/api/heatline/upload", json={"account": "x"}, headers=h).status_code == 404
        assert client.post("/api/gearshare/upload", json={}, headers=h).status_code == 404
        assert "gearshare" not in client.get("/api/ingame", headers=h).json()
        assert client.get("/heatline").status_code == 404
        assert "Heatline" not in client.get("/").text
