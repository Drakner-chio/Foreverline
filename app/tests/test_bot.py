import json
import re
import time

import httpx
from fastapi.testclient import TestClient
from nacl.signing import SigningKey

from test_app import FakeDiscord, GUILD, icon_transport, login, no_maps, settings, upload_data
from test_modules import ns_upload, setup_user, v

from foreverline_app.config import Settings
from foreverline_app.icons import Icons
from foreverline_app.main import create_app

KEY = SigningKey.generate()
LIVE = {"craftline", "namescore", "gatherline", "paceline", "heatline", "gearshare", "bot", "memberrole", "lang"}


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
        if p.startswith("/webhooks/"):
            self.followups.append(json.loads(req.content)["content"])
            return httpx.Response(200, json={})
        if "/pins/" in p:
            self.pins.append(p.split("/")[-1])
            return httpx.Response(204)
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
                     maps=no_maps(tmp_path), bot_transport=httpx.MockTransport(rest))
    with TestClient(app, base_url="http://test") as client:
        bot = app.state.bot
        assert wait(lambda: rest.commands is not None)
        assert {c["name"] for c in rest.commands} == {"namescore", "craft", "foreverline"}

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
        assert wait(lambda: any("Craftline" in m for _, m in rest.messages))
        data = upload_data()
        data["chars"]["Drakner"]["profs"]["blacksmithing"]["recipes"]["i9999"] = True
        data["recipes"]["i9999"] = {"item": 9999, "prof": "blacksmithing", "name": "Schwert", "reagents": [[2841, 1]]}
        client.post("/api/craftline/upload", headers=h1, json=data)
        assert wait(lambda: any("Schwert" in m and "Erste" in m for _, m in rest.messages))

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

        # weekly recap text
        assert "Craftline" in bot.weekly("craftline")
