import json
import time

import httpx
from fastapi.testclient import TestClient

from test_app import FakeDiscord, icon_transport, login, no_fdb, no_maps, settings
from test_bot import KEY
import dataclasses
import re

from foreverline_app import simline
from foreverline_app.icons import Icons
from foreverline_app.main import create_app

WKEY = "w" * 40
EXPORT = ("SIMLINE1;key=Testo Sterone-Forever;name=Testo Sterone;class=WARRIOR;race=Orc;level=60;prof=Mining;active=3;"
          "tal.3=04-05-0505;bank=1;t=123;items=18466:0:0:e13,12784:0:0:b,1639:0:-12:k")
RESULT = {"sim": "v1", "t": 5, "total": 1, "bank": True, "owned": "x", "unknown": [], "profiles": [
    {"key": "fury", "name": "Fury", "dps": 1029.4, "own": True, "set": [{"slot": 16, "id": 12784, "e": 0, "s": 0, "name": "Arcanite Reaper", "ench": ""}],
     "upgrades": [{"id": 17068, "slot": 16, "gain": 3.21, "src": "Händler: <b>X</b>", "list": "BiS", "name": "Deathbringer"}], "alts": [], "lists": []}]}


def make(tmp_path, live=("simline", "sim_pick", "sim_buffs", "bot", "lang"), dms=None):
    fake = FakeDiscord()

    def discord_api(req):
        if dms is not None and req.url.path.endswith("/messages"):
            dms.append(json.loads(req.content)["content"])
        return httpx.Response(200, json={"id": "77"} if req.method == "POST" else [])
    s = dataclasses.replace(settings(tmp_path), sim_worker_key=WKEY, bot_token="t", bot_public_key=KEY.verify_key.encode().hex())
    app = create_app(s, fake, Icons(str(tmp_path / "icons"), icon_transport()), live_modules=set(live), maps=no_maps(tmp_path),
                     bot_transport=httpx.MockTransport(discord_api), fdb_transport=no_fdb())
    return TestClient(app, base_url="http://test"), fake, app


def user(c, fake, uid="1", name="Alex"):
    c.cookies.clear()
    login(c, fake, uid, name)
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/me").text).group(1)
    tok = re.search(r'class="token">([^<]+)<', c.post("/me/token", data={"csrf_token": csrf}).text).group(1)
    return {"Authorization": f"Bearer {tok}"}, csrf


def up(c, h, chars, src="abcdef123456"):
    return c.post("/api/simline/upload", json={"src": src, "chars": chars}, headers=h)


def work(c, path="next", data=None, key=WKEY):
    return c.post(f"/api/simline/worker/{path}", json=data or {}, headers={"Authorization": f"Bearer {key}"})


def test_from_upload_to_result(tmp_path):
    dms = []
    c, fake, app = make(tmp_path, dms=dms)
    with c:
        h, csrf = user(c, fake)
        assert work(c).status_code == 204
        assert up(c, h, {"Testo Sterone-Forever": EXPORT}).json()["queued"] == 1
        page = c.get("/simline").text
        assert "Testo Sterone" in page and 'http-equiv="refresh"' in page
        assert c.get("/api/simline/results", headers=h).json()["pending"] == 1
        c.post("/simline/notify", data={"csrf_token": csrf, "dm": "on"})

        job = work(c).json()
        assert "Testo" not in json.dumps(job) and "Forever" not in json.dumps(job) and "t=123" not in job["export"]
        assert work(c).status_code == 204                      # handed out once
        assert work(c, job["id"] + "/progress", {"done": 1, "total": 6}).json()["wanted"]
        assert "1 / 6" in c.get("/simline").text
        assert work(c, job["id"] + "/result", {"result": RESULT}).json()["wanted"]

        page = c.get("/simline").text
        assert "Arcanite Reaper" in page and "1029 DPS" in page and "+3.2 %" in page and "http-equiv" not in page
        assert "<b>X</b>" not in page                          # escaped
        r = c.get("/api/simline/results", headers=h).json()
        assert r["pending"] == 0 and r["chars"]["Testo Sterone-Forever"]["profiles"][0]["set"][0] == {"slot": 16, "id": 12784, "e": 0, "s": 0}
        for _ in range(50):
            if dms:
                break
            time.sleep(.02)
        assert len(dms) == 1 and "Testo Sterone" in dms[0]

        # moving an item is no new job; a new item is, and the old result stays until the new one is there
        assert up(c, h, {"Testo Sterone-Forever": EXPORT.replace("12784:0:0:b", "12784:0:0:e16")}).json()["queued"] == 0
        assert up(c, h, {"Testo Sterone-Forever": EXPORT + ",17068:0:0:b"}).json()["queued"] == 1
        r = c.get("/api/simline/results", headers=h).json()
        assert r["pending"] == 1 and r["chars"]
        new = work(c).json()
        assert new["id"] != job["id"]
        work(c, new["id"] + "/result", {"result": RESULT})
        assert app.state.con.execute("SELECT COUNT(*) FROM sl_jobs").fetchone()[0] == 1


def test_only_mine_and_gone_with_the_account(tmp_path):
    c, fake, app = make(tmp_path)
    con = app.state.con
    with c:
        h1, csrf = user(c, fake)
        up(c, h1, {"Testo Sterone-Forever": EXPORT})
        h2, _ = user(c, fake, "2", "Bea")
        assert up(c, h2, {"Zwilling-Forever": EXPORT}).json()["queued"] == 0      # the same gear: one job
        assert "Testo" not in c.get("/simline").text
        assert list(c.get("/api/simline/results", headers=h2).json()["chars"]) == []
        assert app.state.bot._cmd_sim("show", {"character": "Testo"}, "2") == app.state.bot.T["sim_unknown"].format(q="Testo")
        up(c, h2, {})                                                               # no longer shared
        assert con.execute("SELECT COUNT(*) FROM sl_jobs").fetchone()[0] == 1       # the other one still needs it
        job = work(c).json()
        c.cookies.clear()
        login(c, fake, "1")
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/me").text).group(1)
        c.post("/me/delete", data={"csrf_token": csrf, "confirm": "yes"})
        assert con.execute("SELECT (SELECT COUNT(*) FROM sl_jobs) + (SELECT COUNT(*) FROM sl_chars)").fetchone()[0] == 0
        assert work(c, job["id"] + "/result", {"result": RESULT}).json() == {"wanted": False}


def test_bad_input_and_keys(tmp_path):
    c, fake, app = make(tmp_path)
    with c:
        h, _ = user(c, fake)
        for bad in ["", "hello", EXPORT.replace("WARRIOR", "BARD"), EXPORT.replace("level=60", "level=99"), EXPORT + ",x", EXPORT.replace("tal.3=04", "tal.3=a")]:
            assert up(c, h, {"A-B": bad}).status_code == 422, bad
        assert up(c, h, {"A;B": EXPORT}).status_code == 422
        assert c.post("/api/simline/upload", json=[1], headers=h).status_code == 422
        assert work(c, key="x" * 40).status_code == 401
        assert c.post("/api/simline/worker/next", headers=h).status_code == 401
        up(c, h, {"A-B": EXPORT})
        job = work(c).json()["id"]
        assert work(c, job + "/result", {"result": {"profiles": [1]}}).status_code == 422
        assert work(c, job + "/result", {"error": "boom"}).json()["wanted"]
        assert "did not work" in c.get("/simline").text


def test_stuck_job_comes_back(tmp_path):
    c, fake, app = make(tmp_path)
    with c:
        h, _ = user(c, fake)
        up(c, h, {"A-B": EXPORT})
        for _ in range(simline.MAX_TRIES):
            assert work(c).status_code == 200
            app.state.con.execute("UPDATE sl_jobs SET started = started - 99999")
        assert work(c).status_code == 204
        assert app.state.con.execute("SELECT state FROM sl_jobs").fetchone()[0] == 3


def test_discord_and_german(tmp_path):
    c, fake, app = make(tmp_path)
    with c:
        h, csrf = user(c, fake)
        bot = app.state.bot
        assert "/simline" in bot._cmd_sim("show", {}, "1")
        up(c, h, {"Testo Sterone-Forever": EXPORT})
        assert "⏳" in bot._cmd_sim("show", {}, "1")
        work(c, work(c).json()["id"] + "/result", {"result": RESULT})
        text = bot._cmd_sim("show", {"character": "testo"}, "1")
        assert "1029 DPS" in text and "Deathbringer" in text and "Händler" in text
        a = bot.interaction({"type": 2, "data": {"name": "sim", "options": [{"type": 1, "name": "show"}]}, "member": {"user": {"id": "1"}}})
        assert a["data"]["flags"] & 64                       # only the asker sees it
        c.post("/lang", data={"csrf_token": csrf, "lang": "de"})
        assert "Lohnt sich zu holen" in c.get("/simline").text


def test_off_until_live(tmp_path):
    c, fake, app = make(tmp_path, live=("bot",))
    with c:
        h, _ = user(c, fake)
        assert up(c, h, {"A-B": EXPORT}).status_code == 404
        assert work(c).status_code == 404 and c.get("/simline").status_code == 404
        assert c.get("/api/simline/results", headers=h).status_code == 404
        assert "/simline" not in c.get("/").text


def test_dungeons(tmp_path):
    c, fake, app = make(tmp_path)
    con = app.state.con
    with c:
        h, _ = user(c, fake)
        up(c, h, {"Testo Sterone-Forever": EXPORT})
        job = work(c).json()
        res = json.loads(json.dumps(RESULT))
        same = res["profiles"][0]["set"]
        res["profiles"][0]["scenes"] = {
            "boss": {"dps": 500.2, "set": same, "upgrades": [], "alts": [], "lists": []},
            "pack": {"dps": 800.9, "set": [{"slot": 16, "id": 1, "e": 0, "s": 0, "name": "Ravager", "ench": ""}], "alts": [], "lists": [],
                     "upgrades": [{"id": 2, "slot": 1, "gain": 1.5, "src": "X", "list": "Pre-BiS", "name": "Helmchen"}]}}
        assert work(c, job["id"] + "/result", {"result": res}).json()["wanted"]
        page = c.get("/simline").text
        assert "500 DPS" in page and "801 DPS" in page and "Ravager" in page and "Helmchen" in page and "too." in page
        got = c.get("/api/simline/results", headers=h).json()["chars"]["Testo Sterone-Forever"]["profiles"][0]
        assert got["scenes"]["pack"]["set"] == [{"slot": 16, "id": 1, "e": 0, "s": 0}]
        assert "Cleave 801" in app.state.bot._cmd_sim("show", {}, "1").replace("cleave", "Cleave")


def test_ticks(tmp_path):
    picked = EXPORT.replace(";items=", ";n=7;want=arms,fury;fights=boss,pack;items=")
    c, fake, app = make(tmp_path)
    with c:
        h, _ = user(c, fake)
        assert up(c, h, {"Testo Sterone-Forever": picked}).json()["queued"] == 1
        job = work(c).json()
        assert ";want=arms,fury;fights=boss,pack" in job["export"] and "n=7" not in job["export"]
        work(c, job["id"] + "/result", {"error": "boom"})
        assert up(c, h, {"Testo Sterone-Forever": picked.replace("n=7", "n=8")}).json()["queued"] == 1    # a click tries again
        res = json.loads(json.dumps(RESULT))
        res["profiles"][0]["fight"] = "boss"
        res["want"] = "arms,fury|boss,pack"
        work(c, work(c).json()["id"] + "/result", {"result": res})
        assert "Best set: Dungeon boss" in c.get("/simline").text
        assert c.get("/api/simline/results", headers=h).json()["chars"]["Testo Sterone-Forever"]["want"] == "arms,fury|boss,pack"
        assert "Ini-Boss 1029 DPS" in app.state.bot._cmd_sim("show", {}, "1") or "dungeon boss 1029 DPS" in app.state.bot._cmd_sim("show", {}, "1")
        assert up(c, h, {"Testo Sterone-Forever": picked.replace("n=7", "n=9")}).json()["queued"] == 0    # done already
        for bad in ("fights=moon", "want=A;fights=boss", "want=a,,b;fights=boss"):
            assert up(c, h, {"A-B": EXPORT.replace(";items=", f";{bad};items=")}).status_code == 422, bad


def test_ticks_wait_for_the_privacy_text(tmp_path):
    c, fake, app = make(tmp_path, live=("simline",))
    with c:
        h, _ = user(c, fake)
        up(c, h, {"A-B": EXPORT.replace(";items=", ";n=7;want=arms;fights=boss;items=")})
        assert "want" not in work(c).json()["export"]


def test_buffs(tmp_path):
    mine = EXPORT.replace(";items=", ";n=7;want=arms;fights=boss;rb=;db=fort,wf;items=")
    c, fake, app = make(tmp_path)
    with c:
        h, _ = user(c, fake)
        up(c, h, {"A-B": mine})
        assert ";db=fort,wf" in work(c).json()["export"]
        assert up(c, h, {"A-B": mine.replace("fort,wf", "none")}).json()["queued"] == 1
        assert up(c, h, {"A-B": mine.replace("fort,wf", "fort, wf")}).status_code == 422
    c, fake, app = make(tmp_path / "off", live=("simline", "sim_pick"))
    with c:
        h, _ = user(c, fake)
        up(c, h, {"A-B": mine})
        text = work(c).json()["export"]
        assert "want=arms" in text and "db=" not in text      # waits for the privacy text


def test_missing_set_pieces(tmp_path):
    c, fake, app = make(tmp_path)
    with c:
        h, _ = user(c, fake)
        up(c, h, {"A-B": EXPORT})
        first = work(c).json()
        assert first["fast"] is False
        work(c, first["id"] + "/result", {"result": RESULT})
        up(c, h, {"A-B": EXPORT.replace(";items=", ";v=2;items=")})
        job = work(c).json()                                   # a newer addon asks for more: another job
        assert job["id"] != first["id"] and ";v=2" in job["export"]
        res = json.loads(json.dumps(RESULT))
        res["profiles"][0]["setups"] = [{"id": 189, "name": "Battlegear of <Valor>", "n": 4, "gain": 2.44, "items": [
            {"id": 7, "slot": 1, "src": "Händler: Bob", "name": "Helm"}, {"id": 8, "slot": 3, "src": "", "name": "Schultern"}]}]
        work(c, job["id"] + "/result", {"result": res})
        page = c.get("/simline").text
        assert "Battlegear of &lt;Valor&gt;" in page and "Schultern" in page and "+2.4 %" in page and "Vendor: Bob" in page
        got = c.get("/api/simline/results", headers=h).json()["chars"]["A-B"]["profiles"][0]["setups"][0]
        assert got["items"][0] == {"id": 7, "slot": 1, "src": "Händler: Bob"}
