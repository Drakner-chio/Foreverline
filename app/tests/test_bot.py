import json
import re
import time

import httpx
from fastapi.testclient import TestClient
from nacl.signing import SigningKey

from test_app import FakeDiscord, GUILD, icon_transport, login, no_fdb, no_maps, settings, upload_data
from test_modules import ns_upload, setup_user, v

from foreverline_app.config import Settings
from foreverline_app.icons import Icons
from foreverline_app.main import create_app

KEY = SigningKey.generate()
LIVE = {"craftline", "namescore", "gatherline", "paceline", "heatline", "gearshare", "bot", "memberrole", "lang",
        "cl_lists", "cl_lists2"}


class FakeRest:
    def __init__(self):
        self.roles = []            # [{"id", "name"}]
        self.members = {"1": set(), "2": set()}
        self.messages = []         # (channel, content)
        self.commands = None
        self.cards, self.pins, self.edits, self.followups = [], [], [], []

    def __call__(self, req: httpx.Request):
        p, m = req.url.path.replace("/api/v10", ""), req.method
        if p.endswith("/commands"):
            self.commands = json.loads(req.content)
            return httpx.Response(200, json=[])
        if str(req.url) in getattr(self, "files", {}):
            return httpx.Response(200, content=self.files[str(req.url)])
        if "/polls/" in p and p.endswith("/expire"):
            self.expired = getattr(self, "expired", 0) + 1
            return httpx.Response(200, json={})
        if p == "/users/@me/channels":
            return httpx.Response(200, json={"id": "dm" + json.loads(req.content)["recipient_id"]})
        if p.startswith("/webhooks/"):
            self.followups.append(json.loads(req.content)["content"])
            return httpx.Response(200, json={})
        if "/pins/" in p:
            self.pins.append(p.split("/")[-1])
            return httpx.Response(204)
        if m == "GET" and re.match(r"/channels/\d+/messages/\d+$", p):
            if getattr(self, "poll", None) is None:
                return httpx.Response(404, json={})
            return httpx.Response(200, json={"id": p.split("/")[-1], "poll": self.poll})
        if m == "PATCH" and p.startswith("/channels/"):
            self.edits.append(p.split("/")[-1])
            return httpx.Response(200, json={})
        if m == "POST" and p.startswith("/channels/"):
            data = json.loads(req.content)
            if "embeds" in data:
                self.cards.append(data["embeds"][0])
                return httpx.Response(200, json={"id": str(900 + len(self.cards))})
            self.messages.append((p.split("/")[2], data["content"]))
            return httpx.Response(200, json={"id": "1"})
        if p == f"/guilds/{GUILD}/roles":
            if m == "GET":
                return httpx.Response(200, json=self.roles)
            role = {"id": str(100 + len(self.roles)), **json.loads(req.content)}
            self.roles.append(role)
            return httpx.Response(200, json=role)
        mm = re.match(rf"/guilds/{GUILD}/members/(\d+)(?:/roles/(\d+))?$", p)
        if mm:
            uid, rid = mm.groups()
            if uid not in self.members:
                return httpx.Response(404, json={})
            if m == "GET":
                return httpx.Response(200, json={"roles": sorted(self.members[uid])})
            (self.members[uid].add if m == "PUT" else self.members[uid].discard)(rid)
            return httpx.Response(204)
        return httpx.Response(404, json={})


def signed(client, data):
    body = json.dumps(data).encode()
    ts = str(int(time.time()))
    sig = KEY.sign(ts.encode() + body).signature.hex()
    return client.post("/discord/interactions", content=body,
                       headers={"X-Signature-Ed25519": sig, "X-Signature-Timestamp": ts,
                                "Content-Type": "application/json"})


def wait(cond, secs=3.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_bot(tmp_path):
    rest = FakeRest()
    s = settings(tmp_path)
    s = Settings(**{**s.__dict__, "bot_token": "tok", "bot_public_key": KEY.verify_key.encode().hex(),
                    "recap_day": -1})
    fake = FakeDiscord()
    app = create_app(s, fake, Icons(str(tmp_path / "icons"), icon_transport()), live_modules=LIVE,
                     maps=no_maps(tmp_path), bot_transport=httpx.MockTransport(rest), fdb_transport=no_fdb())
    with TestClient(app, base_url="http://test") as client:
        bot = app.state.bot
        assert wait(lambda: rest.commands is not None)
        assert {c["name"] for c in rest.commands} == {"namescore", "craft", "foreverline", "list", "have", "katze"}

        # signatures are checked; PING answered
        assert client.post("/discord/interactions", content=b"{}", headers={
            "X-Signature-Ed25519": "00" * 64, "X-Signature-Timestamp": "1"}).status_code == 401
        assert signed(client, {"type": 1}).json() == {"type": 1}

        # channel: only with Manage Server
        cmd = {"type": 2, "channel_id": "555", "data": {"name": "foreverline", "options": [
            {"type": 1, "name": "channel", "options": [{"type": 3, "name": "addon", "value": "all"}]}]}}
        assert "kenne" in signed(client, {**cmd, "member": {"permissions": "0", "user": {"id": "1"}}}).text
        signed(client, {**cmd, "member": {"permissions": str(1 << 5), "user": {"id": "1"}}})
        assert bot.channel("craftline") == "555"

        # Craftline: first upload = "joined", a new recipe later = its own post
        h1, csrf1 = setup_user(client, fake, "1", "Alex")
        client.post("/api/craftline/upload", headers=h1, json=upload_data())
        assert wait(lambda: bot.con.execute("SELECT COUNT(*) FROM bot_events WHERE state = 3").fetchone()[0] == 1)
        data = upload_data()
        data["chars"]["Drakner"]["profs"]["blacksmithing"]["recipes"]["i9999"] = True
        data["recipes"]["i9999"] = {"item": 9999, "prof": "blacksmithing", "name": "Schwert", "reagents": [[2841, 1]]}
        client.post("/api/craftline/upload", headers=h1, json=data)
        assert wait(lambda: bot.con.execute("SELECT COUNT(*) FROM bot_events WHERE state = 3").fetchone()[0] == 2)
        assert not any("Schwert" in m for _, m in rest.messages)      # nothing posted right away
        day = bot.daily_craftline()
        assert "Neue Rezepte heute" in day and "neu bei Craftline – Rezepte: 2" in day
        assert day.count("Drakner") == 1                              # one line per character
        bot.con.execute("UPDATE bot_events SET state = 1 WHERE state = 3")   # as after the daily post

        # /craft answers who can craft it
        r = signed(client, {"type": 2, "member": {"permissions": "0", "user": {"id": "2"}},
                            "data": {"name": "craft", "options": [{"type": 3, "name": "item", "value": "schwert"}]}})
        assert "Drakner" in r.json()["data"]["content"] and "<@1>" in r.json()["data"]["content"]

        # NameScore: judge rank becomes a role, a rank-up is posted
        client.post("/api/namescore/upload", headers=h1, json=ns_upload(["Drak-Axt"], [v("Pfeil-Bogen", "Drak-Axt", 8)],
                                                                        judges={"Drak-Axt": 3}))
        assert wait(lambda: rest.members["1"])
        assert rest.roles[0]["name"].endswith("Namensspäher")
        client.post("/api/namescore/upload", headers=h1, json=ns_upload(["Drak-Axt"], [v("Pfeil-Bogen", "Drak-Axt", 8)],
                                                                        judges={"Drak-Axt": 6}))
        assert wait(lambda: any("Grunzer der Grammatik" in m for _, m in rest.messages))
        assert len(rest.members["1"]) == 1          # old role gone, new one there
        r = signed(client, {"type": 2, "member": {"permissions": "0", "user": {"id": "2"}},
                            "data": {"name": "namescore", "options": [{"type": 1, "name": "rank", "options": [
                                {"type": 6, "name": "member", "value": "1"}]}]}})
        assert "Grunzer" in r.json()["data"]["content"]

        # "don't mention me": no posts, role removed
        client.post("/me/discord", data={"csrf_token": csrf1, "mention": "no"}, follow_redirects=False)
        assert wait(lambda: not rest.members["1"])
        n = len(rest.messages)
        data["chars"]["Drakner"]["profs"]["blacksmithing"]["recipes"]["i8888"] = True
        data["recipes"]["i8888"] = {"item": 8888, "prof": "blacksmithing", "name": "Axt", "reagents": [[2841, 1]]}
        client.post("/api/craftline/upload", headers=h1, json=data)
        time.sleep(0.3)
        assert len(rest.messages) == n
        assert bot.daily_craftline() is None                          # quiet: not in the daily report either
        assert "Mention me again" in client.get("/me").text

        # member role: set by an admin, given to everyone who logged in, taken away on delete
        role_cmd = {"type": 2, "channel_id": "555", "member": {"permissions": str(1 << 5), "user": {"id": "1"}},
                    "data": {"name": "foreverline", "options": [
                        {"type": 1, "name": "memberrole", "options": [{"type": 8, "name": "role", "value": "777"}]}]}}
        assert "777" in signed(client, role_cmd).json()["data"]["content"]
        assert wait(lambda: "777" in rest.members["1"])

        # language: German from the browser, switch stored for the account
        assert "Meine Daten" in client.get("/me", headers={"Accept-Language": "de-DE,de"}).text
        client.post("/lang", data={"csrf_token": csrf1, "lang": "en", "next": "/me"}, follow_redirects=False)
        assert "My data" in client.get("/me", headers={"Accept-Language": "de-DE,de"}).text
        client.post("/lang", data={"csrf_token": csrf1, "lang": "de", "next": "//evil"}, follow_redirects=False)
        assert "Abmelden" in client.get("/").text

        client.post("/me/delete", data={"csrf_token": csrf1, "confirm": "yes"}, follow_redirects=False)
        assert wait(lambda: "777" not in rest.members["1"])

        # addon card: posted and pinned, the second time updated in place
        info = {"type": 2, "channel_id": "555", "token": "tok1", "member": {"permissions": str(1 << 5), "user": {"id": "1"}},
                "data": {"name": "foreverline", "options": [
                    {"type": 1, "name": "info", "options": [{"type": 3, "name": "addon", "value": "craftline"}]}]}}
        assert signed(client, info).json()["type"] == 5
        assert wait(lambda: rest.followups)
        card = rest.cards[0]
        assert card["title"] == "Craftline" and card["thumbnail"]["url"].endswith("/craftline/icon.png")
        assert rest.pins == ["901"] and "angepinnt" in rest.followups[0]
        signed(client, info)
        assert wait(lambda: len(rest.followups) == 2) and rest.edits == ["901"] and len(rest.cards) == 1

        # Simline: no CurseForge, no hub page – the app installs it
        sim = bot.info_embed("simline")
        assert sim["thumbnail"]["url"].endswith("/static/simline.png") and sim["url"].endswith("/simline")
        addon = next(f["value"] for f in sim["fields"] if "Addon" in f["name"])
        assert "GitHub" in addon and "curseforge" not in addon and "/sim show" in str(sim["fields"])
        assert client.get("/static/simline.png").status_code == 200

        # weekly recap text
        assert "Craftline" in bot.weekly("craftline")


def lists_upload(account, lists, haves, extra_items=None):
    data = upload_data(account=account, chars={
        f"Char{account}": {"account": account, "class": "MAGE", "stamp": 1,
                           "profs": {"blacksmithing": {"rank": 1, "max": 75, "recipes": {"i2851": True}}}}})
    data["items"].update(extra_items or {})
    data["lists"], data["haves"] = lists, haves
    return data


def test_collection_lists(tmp_path):
    rest = FakeRest()
    s = settings(tmp_path)
    s = Settings(**{**s.__dict__, "bot_token": "tok", "bot_public_key": KEY.verify_key.encode().hex(), "recap_day": -1})
    fake = FakeDiscord()
    app = create_app(s, fake, Icons(str(tmp_path / "icons"), icon_transport()), live_modules=LIVE,
                     maps=no_maps(tmp_path), bot_transport=httpx.MockTransport(rest), fdb_transport=no_fdb())
    with TestClient(app, base_url="http://test") as client:
        bot = app.state.bot
        bot.set("channel:all", "555")
        h1, _ = setup_user(client, fake, "1", "Alex")
        rune = {"14047": {"n": "Runenstoff", "ah": 400, "t": 100}, "12360": {"n": "Arkanitbarren", "ah": 9000, "t": 100}}
        # Alex makes a list; a line someone else changed last is not his to upload
        lists = {"ACC1-L1": {"id": "ACC1-L1", "name": "Tier 0.5", "note": "Quest", "by": "ACC1", "u": 5, "created": 5,
                             "entries": {"2851": {"qty": 2, "by": "ACC1", "u": 5},
                                         "14047": {"qty": 40, "by": "ACC1", "u": 6, "note": "Stoff"},
                                         "12360": {"qty": 1, "by": "ACC2", "u": 9}}}}
        r = client.post("/api/craftline/upload", headers=h1,
                        json=lists_upload("ACC1", lists, {"ACC1": {"u": 7, "n": {"14047": 10, "2851": 2}}}, rune))
        assert r.status_code == 200, r.text
        assert wait(lambda: any("Neue Sammelliste" in m and "Tier 0.5" in m for _, m in rest.messages))
        page = client.get("/craftline/list/ACC1-L1").text
        assert "Tier 0.5" in page and "Runenstoff" in page and "Arkanit" not in page
        assert "10 / 40" in page and "Alex" in page
        assert "Tier 0.5" in client.get("/craftline/lists").text
        assert "1 list" in client.get("/me").text or "1 Liste" in client.get("/me").text

        # Bo adds the other line and has the rest: list complete -> post
        h2, _ = setup_user(client, fake, "2", "Bo")
        lists2 = {"ACC1-L1": {"id": "ACC1-L1", "name": "Old name", "by": "ACC1", "u": 1,
                              "entries": {"12360": {"qty": 1, "by": "ACC2", "u": 9}}}}
        client.post("/api/craftline/upload", headers=h2,
                    json=lists_upload("ACC2", lists2, {"ACC2": {"u": 8, "n": {"14047": 30, "12360": 1}}}, rune))
        assert wait(lambda: any("komplett" in m for _, m in rest.messages))
        assert "Arkanitbarren" in client.get("/craftline/list/ACC1-L1").text

        def cmd(command, **opts):
            return signed(client, {"type": 2, "member": {"permissions": "0", "user": {"id": "2"}},
                                   "data": {"name": command, "options": [{"type": 3, "name": k, "value": v}
                                                                     for k, v in opts.items()]}}).json()["data"]["content"]
        assert "Tier 0.5" in cmd("list") and "✅" in cmd("list")
        detail = cmd("list", name="tier")
        assert "Runenstoff" in detail and "Bo 30" in detail
        assert "40" in cmd("have", item="runen") and "<@2>" in cmd("have", item="runen")
        auto = signed(client, {"type": 4, "data": {"name": "list", "options": [
            {"type": 3, "name": "name", "value": "ti", "focused": True}]}}).json()
        assert auto["type"] == 8 and auto["data"]["choices"][0]["name"] == "Tier 0.5"
        auto = signed(client, {"type": 4, "data": {"name": "craft", "options": [
            {"type": 3, "name": "item", "value": "bronz", "focused": True}]}}).json()
        assert auto["data"]["choices"]

        # /list import: text with ; or a file; saved with version, one-liner back, into the game
        text = "Craftline list; key: t05; name: T0.5 Questreihe; per: player; # Teil 2; 16006 1 Teil 2 - Ingi; 13423 10 Alchemie"
        r = signed(client, {"type": 2, "member": {"permissions": "0", "user": {"id": "2"}},
                            "data": {"name": "list", "options": [{"type": 1, "name": "import", "options": [
                                {"type": 3, "name": "text", "value": text}]}]}}).json()
        assert "Version 1" in r["data"]["content"] and "key: t05; name: T0.5 Questreihe" in r["data"]["content"]
        h = {"Authorization": h2["Authorization"]}
        game = client.get("/api/ingame", headers=h).json()["craftline"]["lists"]
        assert game == [{"key": "t05", "v": 1, "text": game[0]["text"]}] and "\n16006 1 Teil 2 - Ingi" in game[0]["text"]
        rest.files = {"https://cdn.discordapp.com/a/list.txt": (text.replace("; ", "\n") + "\n12360 2 neu").encode()}
        r = signed(client, {"type": 2, "token": "tok9", "member": {"permissions": "0", "user": {"id": "2"}},
                            "data": {"name": "list", "options": [{"type": 1, "name": "import", "options": [
                                {"type": 11, "name": "file", "value": "55"}]}],
                                     "resolved": {"attachments": {"55": {"url": "https://cdn.discordapp.com/a/list.txt"}}}}}).json()
        assert r["type"] == 5
        assert wait(lambda: any("Version 2" in f for f in rest.followups))
        bad = signed(client, {"type": 2, "member": {"permissions": "0", "user": {"id": "2"}},
                              "data": {"name": "list", "options": [{"type": 1, "name": "import", "options": [
                                  {"type": 3, "name": "text", "value": "hallo welt"}]}]}}).json()
        assert "nicht lesen" in bad["data"]["content"]

        # per-player list from the game: quantity x players who ticked
        per = {"I-t05": {"id": "I-t05", "name": "T0.5 Questreihe", "by": "ACC2", "u": 20, "per": "player",
                         "members": {"ACC2": {"on": True, "u": 21}},
                         "entries": {"14047": {"qty": 10, "by": "ACC2", "u": 20}}}}
        client.post("/api/craftline/upload", headers=h2,
                    json=lists_upload("ACC2", per, {"ACC2": {"u": 30, "n": {"14047": 30}}}, rune))
        p = client.get("/craftline/list/I-t05").text
        assert "Bo" in p and "10 je Spieler" not in p   # English page by default
        assert "30 / 10" in p or "10 / 10" in p

        # Alex deletes his account: his list header and lines go, Bo's line stays
        from foreverline_app.db import delete_user
        delete_user(app.state.con, "1")
        rest_list = client.get("/craftline/list/ACC1-L1").text
        assert "Arkanitbarren" in rest_list and "Runenstoff" not in rest_list and "Tier 0.5" not in rest_list


def test_cooldowns(tmp_path):
    from foreverline_app import cooldowns
    rest = FakeRest()
    s = settings(tmp_path)
    s = Settings(**{**s.__dict__, "bot_token": "tok", "bot_public_key": KEY.verify_key.encode().hex(), "recap_day": -1})
    fake = FakeDiscord()
    app = create_app(s, fake, Icons(str(tmp_path / "icons"), icon_transport()), live_modules=LIVE | {"cl_cds"},
                     maps=no_maps(tmp_path), bot_transport=httpx.MockTransport(rest), fdb_transport=no_fdb())
    with TestClient(app, base_url="http://test") as client:
        bot = app.state.bot
        assert wait(lambda: rest.commands is not None) and "cd" in {c["name"] for c in rest.commands}
        h1, csrf1 = setup_user(client, fake, "1", "Alex")
        now = int(time.time())
        data = upload_data()
        data["recipes"]["i12360"] = {"item": 12360, "prof": "alchemy", "name": "Arkanit", "reagents": [[2841, 1]]}
        data["chars"]["Drakner"]["profs"]["alchemy"] = {"rank": 300, "max": 300, "recipes": {"i12360": True}}
        data["cds"] = {"Drakner-Forever": {"u": 5, "e": {
            "s17187": {"r": now + 30, "d": 172800, "prof": "alchemy", "n": "Transmutieren: Arkanit", "rk": "i12360"},
            "s11479": {"r": now + 60, "d": 172800, "prof": "alchemy", "n": "Transmutieren: Eisen zu Gold", "rk": "i3577"},
            "i15846": {"r": now + 7200, "d": 10800, "prof": "leatherworking", "n": "Salzstreuer"},
            "s1": {"r": now, "d": 60, "n": "too short"},
            "s18560": {"r": now + 4294967 + 3600, "d": 345600, "prof": "tailoring", "n": "Mondstoff"},
            "s99": {"r": now + 9 * 10**6, "d": 3600, "n": "impossible"},
            "x1": {"r": 1}}},
            "Fremder-Forever": {"u": 1, "e": {"s2": {"r": now - 50000, "d": 7200, "n": "Fremd"}}}}
        assert client.post("/api/craftline/upload", headers=h1, json=data).status_code == 200
        rows = bot.con.execute("SELECT key FROM cl_cds ORDER BY key").fetchall()
        assert [r[0] for r in rows] == ["i15846", "s11479", "s17187", "s18560", "s2"]
        moon = bot.con.execute("SELECT r FROM cl_cds WHERE key = 's18560'").fetchone()[0]
        assert abs(moon - (now + 3600)) <= 1          # Craftline 0.3.8: 2^32 ms too late, shifted back   # app filters foreign chars, server keeps format
        g = cooldowns.of_user(bot.con, "1")
        assert {x["name"] for x in g} == {"Transmutieren", "Salzstreuer", "Fremd", "Mondstoff"}
        # pages
        page = client.get("/craftline/recipe/i12360").text
        assert "CD in" in page
        assert "Transmutieren" in client.get("/craftline/professions").text
        assert "Transmutieren" in client.get("/me").text
        # /cd mine (private) and /cd all
        def cd(sub, uid="1", **opts):
            return signed(client, {"type": 2, "member": {"permissions": "0", "user": {"id": uid}},
                                   "data": {"name": "cd", "options": [{"type": 1, "name": sub, "options": [
                                       {"type": 3, "name": k, "value": v} for k, v in opts.items()]}]}}).json()["data"]
        mine = cd("mine")
        assert "Transmutieren" in mine["content"] and mine["flags"] & 64
        assert not cd("all")["flags"] & 64 and "<@1>" in cd("all")["content"]
        assert "angemeldet" in cd("mine", uid="77")["content"]
        # due: one DM with the shared transmute cooldown once
        bot.con.execute("UPDATE cl_cds SET r = ? WHERE key IN ('s17187', 's11479')", (now - 5,))
        bot.con.execute("UPDATE cl_cds SET r = ? WHERE key = 's11479'", (now - 50,))
        import asyncio
        asyncio.run(bot.pump())
        dms = [m for ch, m in rest.messages if ch == "dm1"]
        assert len(dms) == 1 and "Transmutieren" in dms[0] and "Drakner" in dms[0] and "Salzstreuer" not in dms[0]
        asyncio.run(bot.pump())
        assert len([m for ch, m in rest.messages if ch == "dm1"]) == 1          # told once
        # a new upload with the same r keeps "told"; switched off -> no DM
        assert "Keine Direkt" in cd("notify", state="off")["content"]
        bot.con.execute("UPDATE cl_cds SET r = ?, told = NULL WHERE key = 'i15846'", (now - 5,))
        asyncio.run(bot.pump())
        assert len([m for ch, m in rest.messages if ch == "dm1"]) == 1
        assert bot.con.execute("SELECT told FROM cl_cds WHERE key = 'i15846'").fetchone()[0] == now - 5
        # /me switch
        client.post("/me/cooldowns", data={"csrf_token": csrf1, "dm": "on"})
        assert cooldowns.notify_on(bot.con, "1")


def test_cooldowns_shared_timer():
    from foreverline_app import cooldowns
    now = int(time.time())
    base = {"char": "Dina-Forever", "prof": "alchemy", "d": 86400, "rk": None, "discord_id": "1", "player": "Dani",
            "account_id": "A", "told": None}
    rows = [dict(base, key="s1", r=now - 100, n="Transmutieren: Feuer zu Erde", d=None),
            dict(base, key="s2", r=now + 3600, n="Transmutieren: Arkanit"),
            dict(base, key="i3", r=0, n="Salzstreuer", d=10800)]
    g = cooldowns.group(rows)
    trans = [x for x in g if x["name"] == "Transmutieren"]
    assert len(trans) == 1 and trans[0]["r"] == now + 3600      # one shared timer, the newest time
    assert len(g) == 2


def test_katze_poll(tmp_path):
    rest = FakeRest()
    s = settings(tmp_path)
    s = Settings(**{**s.__dict__, "bot_token": "tok", "bot_public_key": KEY.verify_key.encode().hex(), "recap_day": -1})
    app = create_app(s, FakeDiscord(), Icons(str(tmp_path / "icons"), icon_transport()), live_modules=LIVE,
                     maps=no_maps(tmp_path), bot_transport=httpx.MockTransport(rest), fdb_transport=no_fdb())
    with TestClient(app, base_url="http://test") as client:
        bot = app.state.bot
        katze = {"type": 2, "channel_id": "1", "token": "tk", "member": {"permissions": "0", "user": {"id": "1"}},
                 "data": {"name": "katze"}}
        assert "Kanal" in signed(client, katze).json()["data"]["content"]          # no channel yet
        signed(client, {"type": 2, "channel_id": "777", "member": {"permissions": str(1 << 5), "user": {"id": "1"}},
                        "data": {"name": "foreverline", "options": [{"type": 1, "name": "channel", "options": [
                            {"type": 3, "name": "addon", "value": "katze"}]}]}})
        assert bot.channel("namescore") is None                                   # not the channel for news
        assert signed(client, katze).json()["type"] == 5
        assert wait(lambda: any(ch == "777" and "Runde 1" in t for ch, t in rest.messages))
        assert wait(lambda: any("Runde 1 läuft" in f and "2 min" in f for f in rest.followups))
        ends, started = bot.con.execute("SELECT ends, started FROM bot_polls").fetchone()
        assert ends - started == 120
        assert "läuft schon" in signed(client, katze).json()["data"]["content"]
        # round over: counts only (no voters)
        bot.con.execute("UPDATE bot_polls SET ends = ?", (int(time.time()) - 60,))
        rest.poll = {"answers": [{"answer_id": 1, "poll_media": {"text": "Katze"}},
                                 {"answer_id": 2, "poll_media": {"text": "Freundin"}}],
                     "results": {"is_finalized": True, "answer_counts": [{"id": 1, "count": 5}, {"id": 2, "count": 3}]}}
        import asyncio
        asyncio.run(bot.pump())
        assert rest.expired == 1                                                   # ended early by the bot
        res = [t for ch, t in rest.messages if ch == "777" and "📊" in t]
        assert len(res) == 1 and "Katze 5" in res[0] and "Freundin 3" in res[0] and "🐱 5 : 3 💕" in res[0]
        asyncio.run(bot.pump())
        assert len([t for ch, t in rest.messages if "📊" in t]) == 1               # counted once
        # next round adds up
        assert signed(client, katze).json()["type"] == 5
        assert wait(lambda: any("Runde 2" in t for ch, t in rest.messages))
        bot.con.execute("UPDATE bot_polls SET ends = ? WHERE done = 0", (int(time.time()) - 60,))
        rest.poll["results"]["answer_counts"] = [{"id": 1, "count": 1}, {"id": 2, "count": 4}]
        asyncio.run(bot.pump())
        last = [t for ch, t in rest.messages if "📊" in t][-1]
        assert "Runde 2" in last and "Freundin gewinnt" in last and "nach 2 Runden: 🐱 6 : 7 💕 – Freundin führt" in last


def test_left_server_loses_access(tmp_path):
    rest = FakeRest()
    s = settings(tmp_path)
    s = Settings(**{**s.__dict__, "bot_token": "tok", "bot_public_key": KEY.verify_key.encode().hex(), "recap_day": -1})
    fake = FakeDiscord()
    app = create_app(s, fake, Icons(str(tmp_path / "icons"), icon_transport()), live_modules=LIVE | {"membercheck"},
                     maps=no_maps(tmp_path), bot_transport=httpx.MockTransport(rest), fdb_transport=no_fdb())
    with TestClient(app, base_url="http://test") as client:
        bot = app.state.bot
        h, _ = setup_user(client, fake, "1", "Alex")
        assert client.get("/api/ingame", headers=h).status_code == 200
        assert "Log out" in client.get("/me").text
        import asyncio
        del rest.members["1"]                          # left the server (or banned): Discord answers 404
        assert asyncio.run(bot.check_members()) == 1
        assert client.get("/api/ingame", headers=h).status_code == 401
        assert client.post("/api/craftline/upload", headers=h, json=upload_data()).status_code == 401
        assert client.get("/me", follow_redirects=False).status_code == 303
        assert "Log in with Discord" in client.get("/").text
        rest.members["1"] = set()                      # back on the server
        asyncio.run(bot.check_members())
        assert client.get("/api/ingame", headers=h).status_code == 200
