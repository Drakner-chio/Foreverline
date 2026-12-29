import re
import time

import pytest
from fastapi.testclient import TestClient

from foreverline_app import craftline
from foreverline_app.config import Settings
from foreverline_app.db import purge_inactive
from foreverline_app.discord import DiscordClient, DiscordError
from foreverline_app.main import create_app

GUILD = "105067025352654848"


class FakeDiscord(DiscordClient):
    def __init__(self):
        super().__init__("cid", "secret", "http://test/auth/callback")
        self.users = {}       # code -> (me, guilds)

    async def exchange(self, code):
        if code not in self.users:
            raise DiscordError("bad code")
        return code

    async def me_and_guilds(self, token):
        return self.users[token]


def settings(tmp_path):
    return Settings(discord_client_id="cid", discord_client_secret="secret", discord_guild_id=GUILD,
                    session_secret="x" * 40, base_url="http://test", db_path=str(tmp_path / "app.db"),
                    secure_cookies=False)


def png_bytes():
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGBA", (64, 64), (200, 120, 40, 255)).save(b, "PNG")
    return b.getvalue()


def no_fdb():
    import httpx
    return httpx.MockTransport(lambda req: httpx.Response(404))


def no_maps(tmp_path):
    import httpx
    from foreverline_app.maps import Maps
    return Maps(str(tmp_path / "maps"), httpx.MockTransport(lambda req: httpx.Response(404)))


def icon_transport():
    import httpx
    def handler(req):
        if "/casc/1/" in str(req.url) or str(req.url).split("/casc/")[1].startswith("1?"):
            return httpx.Response(200, content=png_bytes())
        return httpx.Response(404)
    return httpx.MockTransport(handler)


@pytest.fixture
def env(tmp_path):
    from foreverline_app.icons import Icons
    fake = FakeDiscord()
    app = create_app(settings(tmp_path), fake, Icons(str(tmp_path / "icons"), icon_transport()),
                     maps=no_maps(tmp_path), fdb_transport=no_fdb())
    with TestClient(app, base_url="http://test") as c:
        yield c, fake, app


def login(client, fake, uid="1", name="Alex", guilds=(GUILD,)):
    code = f"code-{uid}"
    fake.users[code] = ({"id": uid, "global_name": name}, list(guilds))
    r = client.get("/login", follow_redirects=False)
    state = re.search(r"state=([^&]+)", r.headers["location"]).group(1)
    return client.get(f"/auth/callback?code={code}&state={state}", follow_redirects=False)


def get_token(client):
    page = client.get("/me").text
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    page = client.post("/me/token", data={"csrf_token": csrf}).text
    return re.search(r'<code class="token">([^<]+)</code>', page).group(1), csrf


def upload_data(account="ACC1", chars=None, items=None):
    return {
        "account": account, "locale": "deDE",
        "chars": chars if chars is not None else {
            "Drakner": {"account": account, "class": "WARRIOR", "stamp": 1,
                        "profs": {"blacksmithing": {"rank": 150, "max": 225, "recipes": {"i2851": True}}}},
            "Fremder": {"account": "OTHER", "profs": {"tailoring": {"rank": 1, "recipes": {"i2580": True}}}},
        },
        "recipes": {
            "i2851": {"item": 2851, "made": 1, "prof": "blacksmithing", "name": "Bronzene Kettenhandschuhe",
                      "reagents": [[2841, 4], [2880, 2]]},
            "i2580": {"item": 2580, "prof": "tailoring", "reagents": [[2589, 1]]},
        },
        "items": items if items is not None else {
            "2851": {"n": "Bronzene Kettenhandschuhe", "i": 1, "ah": 5000, "t": 100},
            "2841": {"n": "Bronzebarren", "ah": 120, "v": None, "t": 100},
            "2880": {"n": "Schwacher Fluss", "v": 4.6, "t": 100},
            "2589": {"n": "Leinenstoff", "ah": 10, "t": 100},
        },
    }


def test_login_page_and_access_denied_for_non_members(env):
    client, fake, app = env
    assert "Log in with Discord" in client.get("/").text
    assert "/static/qr-app.svg" in client.get("/").text and client.get("/static/qr-app.svg").status_code == 200
    r = login(client, fake, uid="9", guilds=("123",))
    assert r.status_code == 403
    assert app.state.con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0  # nothing stored


def test_login_rejects_wrong_state(env):
    client, fake, _ = env
    fake.users["c"] = ({"id": "1"}, [GUILD])
    client.get("/login")
    assert client.get("/auth/callback?code=c&state=wrong").status_code == 400


def test_pages_need_login(env):
    client, _, _ = env
    r = client.get("/craftline/professions", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"


def test_upload_flow_and_views(env):
    client, fake, app = env
    assert login(client, fake).status_code == 303
    token, _ = get_token(client)

    assert client.post("/api/craftline/upload", json=upload_data()).status_code == 401
    r = client.post("/api/craftline/upload", json=upload_data(), headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["chars"] == 1 and body["recipes"] == 1 and "Fremder" in body["skipped"]

    con = app.state.con
    # the other person's character and its recipe were never stored
    assert con.execute("SELECT COUNT(*) FROM chars").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM recipes WHERE key = 'i2580'").fetchone()[0] == 0
    assert con.execute("SELECT vendor FROM items WHERE id = 2880").fetchone()[0] == 5  # 4.6 rounded

    page = client.get("/craftline?q=bronze").text
    assert "Bronzene Kettenhandschuhe" in page
    page = client.get("/craftline/recipe/i2851").text
    # 4 x 120 + 2 x 5 = 490 copper
    assert '4<i class="s">s</i> 90<i class="c">c</i>' in page and "Drakner" in page and "Alex" in page
    assert "Blacksmithing" in client.get("/craftline/professions").text


def test_prices_merge_keeps_known_and_newest(tmp_path):
    from foreverline_app.db import connect
    con = connect(str(tmp_path / "m.db"))
    craftline.merge_item(con, 1, {"n": "A", "i": None, "ah": 100, "v": 50, "t": 10}, "deDE")
    craftline.merge_item(con, 1, {"n": None, "i": None, "ah": None, "v": None, "t": 20}, "enUS")
    row = con.execute("SELECT * FROM items WHERE id = 1").fetchone()
    assert (row["name"], row["ah"], row["vendor"], row["t"]) == ("A", 100, 50, 10)
    craftline.merge_item(con, 1, {"n": "A", "i": None, "ah": 80, "v": None, "t": 5}, "deDE")  # older
    assert con.execute("SELECT ah FROM items WHERE id = 1").fetchone()[0] == 100
    craftline.merge_item(con, 1, {"n": "A", "i": None, "ah": 80, "v": None, "t": 30}, "deDE")
    row = con.execute("SELECT * FROM items WHERE id = 1").fetchone()
    assert (row["ah"], row["vendor"], row["t"]) == (80, 50, 30)


def test_account_belongs_to_one_person(env):
    client, fake, _ = env
    login(client, fake, uid="1")
    t1, _ = get_token(client)
    client.post("/api/craftline/upload", json=upload_data(), headers={"Authorization": f"Bearer {t1}"})
    client.cookies.clear()
    login(client, fake, uid="2", name="Mallory")
    t2, _ = get_token(client)
    r = client.post("/api/craftline/upload", json=upload_data(), headers={"Authorization": f"Bearer {t2}"})
    assert r.status_code == 422


def test_removed_chars_disappear_and_delete_everything(env):
    client, fake, app = env
    login(client, fake)
    token, csrf = get_token(client)
    h = {"Authorization": f"Bearer {token}"}
    client.post("/api/craftline/upload", json=upload_data(), headers=h)
    client.post("/api/craftline/upload", json=upload_data(chars={}), headers=h)
    con = app.state.con
    assert con.execute("SELECT COUNT(*) FROM chars").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM recipes").fetchone()[0] == 0

    client.post("/api/craftline/upload", json=upload_data(), headers=h)
    r = client.post("/me/delete", data={"csrf_token": csrf, "confirm": "yes"})
    assert "deleted" in r.text
    for table in ("users", "wow_accounts", "chars", "char_recipes", "recipes", "items"):
        assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table


def test_delete_needs_csrf(env):
    client, fake, _ = env
    login(client, fake)
    assert client.post("/me/delete", data={"csrf_token": "nope", "confirm": "yes"}).status_code == 400


def test_retention(env):
    client, fake, app = env
    login(client, fake)
    con = app.state.con
    assert purge_inactive(con, 365) == 0
    old = int(time.time()) - 366 * 86400
    con.execute("UPDATE users SET last_login = ?, last_upload = NULL", (old,))
    assert purge_inactive(con, 365) == 1


def test_bad_uploads(env):
    client, fake, _ = env
    login(client, fake)
    token, _ = get_token(client)
    h = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/craftline/upload", content=b"nope", headers=h).status_code == 400
    assert client.post("/api/craftline/upload", json={"chars": {}}, headers=h).status_code == 422
    assert client.post("/api/craftline/upload", json=[1], headers=h).status_code == 422


def test_security_headers(env):
    client, _, _ = env
    r = client.get("/")
    assert "script-src 'none'" in r.headers["content-security-policy"]


def test_money():
    assert craftline.money(None) == "–"
    assert craftline.money(5) == "5c"
    assert craftline.money(490) == "4s 90c"
    assert craftline.money(1234567) == "123g 45s 67c"


def test_shop_filters(env):
    client, fake, app = env
    login(client, fake)
    token, _ = get_token(client)
    data = upload_data()
    data["items"]["2851"].update({"q": 2, "cls": 4, "req": 15})
    client.post("/api/craftline/upload", json=data, headers={"Authorization": f"Bearer {token}"})
    page = client.get("/craftline").text
    assert "Bronzene Kettenhandschuhe" in page and "You can craft it yourself" in page
    assert "Uncommon" in page  # rarity filter appears once qualities are known
    assert "Bronzene" in client.get("/craftline?cat=armor&rarity=uncommon&sort=cost").text
    assert "Nothing matches" in client.get("/craftline?cat=weapons").text
    assert "Nothing matches" in client.get("/craftline?max=0.01").text
    assert "Bronzene" in client.get("/craftline?max=1&prof=blacksmithing&mine=1").text
    page = client.get("/craftline/recipe/i2851").text
    assert "Requires level 15" in page and "/crl Bronzene Kettenhandschuhe" in page


def test_shop_slot_filter(env):
    client, fake, app = env
    login(client, fake)
    token, _ = get_token(client)
    data = upload_data()
    data["chars"]["Drakner"]["profs"]["enchanting"] = {"rank": 300, "max": 300, "recipes": {"e20011": True, "e20025": True}}
    data["recipes"]["e20011"] = {"spell": 20011, "prof": "enchanting", "name": "Armschiene - Ausdauer",
                                 "reagents": [[2589, 1]], "slot": "INVTYPE_WRIST"}
    data["recipes"]["e20025"] = {"spell": 20025, "prof": "enchanting", "name": "Brust - Werte",
                                 "reagents": [[2589, 1]], "slot": "evil'slot"}
    data["items"]["2851"]["slot"] = "INVTYPE_HAND"
    client.post("/api/craftline/upload", json=data, headers={"Authorization": f"Bearer {token}"})
    page = client.get("/craftline").text
    assert "Wrist" in page and 'value="INVTYPE_HAND"' in page and "evil" not in page
    page = client.get("/craftline?slot=INVTYPE_WRIST").text
    assert "Armschiene - Ausdauer" in page and "Bronzene" not in page and "Brust - Werte" not in page
    assert "Armschiene" not in client.get("/craftline?slot=INVTYPE_HAND").text


def test_icons(env, tmp_path):
    import asyncio
    client, fake, app = env
    from foreverline_app.icons import Icons
    icons = Icons(str(tmp_path / "ic2"), icon_transport())
    import foreverline_app.icons as icmod
    icmod.PAUSE = 0
    assert asyncio.run(icons.fetch_many([1, 2, 2])) == (1, False)
    assert icons.has(1) and not icons.has(2) and (tmp_path / "ic2" / "2.missing").exists()
    assert asyncio.run(icons.fetch_many([2])) == (0, False)  # missing ones wait a week
    # HTTP 429: nothing is marked missing, the rest stays to do
    import httpx
    limited = Icons(str(tmp_path / "ic3"), httpx.MockTransport(lambda req: httpx.Response(429)))
    assert asyncio.run(limited.fetch_many([5, 6])) == (0, True)
    assert not list((tmp_path / "ic3").glob("*.missing"))
    login(client, fake)
    token, _ = get_token(client)
    data = upload_data()
    data["items"]["2851"]["i"] = 1
    client.post("/api/craftline/upload", json=data, headers={"Authorization": f"Bearer {token}"})
    import time; time.sleep(0.5)
    page = client.get("/craftline").text
    assert '<img src="/icon/1.png"' in page
    r = client.get("/icon/1.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get("/icon/../x.png").status_code == 404
    assert client.get("/icon/999.png").status_code == 404
