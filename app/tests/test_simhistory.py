import copy
import re

from foreverline_app import simhistory, simline
from test_simline import EXPORT, RESULT, make, up, user, work

LIVE = ("simline", "sim_pick", "sim_buffs", "sim_history", "bot", "lang")
HIST = "/simline/history"


def result(**more):
    r = copy.deepcopy(RESULT)
    r["profiles"][0].update({"talents": "30--05", "fight": "raid", **more})
    r["profiles"][0]["scenes"] = {"pack": {"dps": 1500.0, "set": [{"slot": 1, "id": 11, "e": 0, "s": 0, "name": "Cleave Helm", "ench": ""}]}}
    r["profiles"].append({"key": "arms", "name": "Waffen", "err": "geht nicht"})
    return {"result": r}


def sim(c, h, name="Testo Sterone-Forever", export=EXPORT, src="abcdef123456", **more):
    up(c, h, {name: export}, src)
    job = work(c).json()
    assert work(c, job["id"] + "/result", result(**more)).json()["wanted"]


def ids(text):
    return re.findall(r'href="/simline/history/([0-9]+)"', text)


def test_kept_shared_and_deleted(tmp_path):
    c, fake, app = make(tmp_path, LIVE)
    with c:
        h, csrf = user(c, fake)
        icons = EXPORT.replace(";items=", ";ic=12784:135:4,18466:134:3,bad,5:x:1;items=")
        sim(c, h, export=icons)
        page = c.get(HIST).text
        assert "Testo Sterone" in page and "1029" in page and ids(page) == ["1"]     # nothing for the spec that failed
        one = c.get(HIST + "/1").text
        assert "Arcanite Reaper" in one and "q-epic" in one and "Improved Heroic Strike" in one and "3/3" in one and "by 3 Rage" in one and "<path" in one
        assert "Cleave Helm" not in one and "Cleave Helm" in c.get(HIST + "/1?fight=pack").text
        assert "<b>X</b>" not in one

        # a second sim keeps the first; the same upload again adds nothing
        sim(c, h, export=EXPORT.replace("12784:0:0:b", "12784:0:0:b,99:0:0:b"), dps=1100)
        up(c, h, {"Testo Sterone-Forever": EXPORT.replace("12784:0:0:b", "12784:0:0:b,99:0:0:b")})
        assert ids(c.get(HIST).text) == ["2", "1"] and ids(c.get(HIST + "?sort=old").text) == ["1", "2"]
        up(c, h, {})                                            # character gone from the addon: history stays
        assert len(ids(c.get(HIST).text)) == 2

        # somebody else sees nothing until it is shared
        h2, csrf2 = user(c, fake, "2", "Bert")
        for url in (HIST, HIST + "?who=1", HIST + "?q=reaper", HIST + "?cls=WARRIOR&spec=fury"):
            assert not ids(c.get(url).text) and "Testo" not in c.get(url).text and "Alex" not in c.get(url).text
        assert c.get(HIST + "/1").status_code == 404
        c.post(HIST + "/share", data={"csrf_token": csrf2, "share": "on"})     # sharing one's own opens nobody else's
        assert c.get(HIST + "/1").status_code == 404

        h, csrf = user(c, fake)
        assert c.post(HIST + "/share", data={"csrf_token": "x", "share": "on"}).status_code == 400
        c.post(HIST + "/share", data={"csrf_token": csrf, "share": "on"})
        h2, csrf2 = user(c, fake, "2", "Bert")
        assert len(ids(c.get(HIST).text)) == 2 and "Alex" in c.get(HIST + "/1").text and not ids(c.get(HIST + "?mine=1").text)
        assert "/simline/history/delete" not in c.get(HIST + "/1").text
        c.post(HIST + "/delete", data={"csrf_token": csrf2, "entry": "1"})     # not his
        c.post(HIST + "/delete", data={"csrf_token": csrf2, "entry": "all", "sure": "1"})
        assert len(ids(c.get(HIST).text)) == 2

        h, csrf = user(c, fake)
        c.post(HIST + "/share", data={"csrf_token": csrf, "share": "off"})
        user(c, fake, "2", "Bert")
        assert c.get(HIST + "/1").status_code == 404 and not ids(c.get(HIST).text)

        h, csrf = user(c, fake)
        c.post(HIST + "/delete", data={"csrf_token": csrf, "entry": "1"})
        assert ids(c.get(HIST).text) == ["2"]
        c.post(HIST + "/delete", data={"csrf_token": csrf, "entry": "all"})    # not without the tick
        assert ids(c.get(HIST).text) == ["2"]
        c.post(HIST + "/delete", data={"csrf_token": csrf, "entry": "all", "sure": "1"})
        assert not ids(c.get(HIST).text)


def test_deleted_stays_deleted_and_account(tmp_path):
    c, fake, app = make(tmp_path, LIVE)
    with c:
        h, csrf = user(c, fake)
        sim(c, h)
        c.post(HIST + "/delete", data={"csrf_token": csrf, "entry": "1"})
        up(c, h, {"Testo Sterone-Forever": EXPORT})            # the same state again brings nothing back
        assert not ids(c.get(HIST).text)
        up(c, h, {"Testo Sterone-Forever": EXPORT, "Twin-Forever": EXPORT})    # simmed before: straight into the history
        assert len(ids(c.get(HIST).text)) == 1 and ids(c.get(HIST + "?q=twin").text) and not ids(c.get(HIST + "?q=testo").text)
        assert c.post("/me/delete", data={"csrf_token": csrf, "confirm": "yes"}).status_code in (200, 303)
        user(c, fake)
        assert not ids(c.get(HIST).text)


def test_click_brings_an_old_result_into_the_history(tmp_path):
    c, fake, app = make(tmp_path)
    old = EXPORT.replace(";items=", ";n=100;items=")
    with c:
        h, _ = user(c, fake)
        up(c, h, {"Testo Sterone-Forever": old})
        work(c, work(c).json()["id"] + "/result", {"result": RESULT})
    c, fake, app = make(tmp_path, LIVE)
    with c:
        h, _ = user(c, fake)
        assert up(c, h, {"Testo Sterone-Forever": old}).json()["queued"] == 0          # no click, no sim
        new = old.replace("n=100", "n=99999999999")
        assert up(c, h, {"Testo Sterone-Forever": new}).json()["queued"] == 1
        assert "Arcanite Reaper" in c.get("/simline").text                             # the old one shows meanwhile
        work(c, work(c).json()["id"] + "/result", result())
        assert len(ids(c.get(HIST).text)) == 1
        assert up(c, h, {"Testo Sterone-Forever": new}).json()["queued"] == 0


def test_one_page(tmp_path):
    c, fake, app = make(tmp_path, LIVE)
    with c:
        h, _ = user(c, fake)
        assert "How it works" in c.get("/simline").text
        up(c, h, {"Testo Sterone-Forever": EXPORT})
        page = c.get("/simline").text
        assert "Next in the queue" in page and 'http-equiv="refresh"' in page
        assert 'http-equiv="refresh"' not in c.get("/simline?q=x").text        # not while someone filters
        job = work(c).json()["id"]
        work(c, job + "/result", result())
        page = c.get("/simline").text
        assert "Newest sim" in page and "<details>" not in page and ids(page) == ["1"] and "refresh" not in page
        assert "/simline?mine=1&amp;q=Testo%20Sterone" in page or "/simline?mine=1&amp;q=Testo+Sterone" in page
        r = c.get(HIST + "?mine=1&q=testo", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/simline?mine=1&q=testo"
        app_con = c.post(HIST + "/delete", data={"csrf_token": re.search(r'csrf_token" value="([^"]+)', page).group(1), "entry": "1"})
        assert app_con.status_code == 200 and "<details>" in app_con.text      # the newest result stays readable
        # only failures: one line instead of a list
        up(c, h, {"Bank-Forever": EXPORT.replace("level=60", "level=1")})
        bad = {"result": {**RESULT, "profiles": [{"key": "cat", "name": "Katze", "err": "x"}]}}
        work(c, work(c).json()["id"] + "/result", bad)
        page = c.get("/simline").text
        assert "Bank" in page and "no result" in page and "<details>" not in page and "Cat" not in page


def test_filters(tmp_path):
    c, fake, app = make(tmp_path, LIVE)
    with c:
        h, _ = user(c, fake)
        sim(c, h)
        n = lambda q: len(ids(c.get(HIST + q).text))
        assert n("?cls=WARRIOR&spec=fury&fight=raid&fight=pack&q=arcanite+testo&who=1&mine=1") == 1
        assert n("?q=cleave+helm") == 1 and n("?q=%25") == 0 and n("?q=_") == 0 and n("?q=%5C") == 0
        assert n("?cls=MAGE") == n("?spec=arms") == n("?fight=boss") == n("?who=2") == 0
        assert n("?cls=X&spec=%27&page=99999&sort=zz&page=x") == 1
        for bad in ("/0", "/x", "/99999999999999999999", "/%C2%B2"):
            assert c.get(HIST + bad).status_code == 404


def test_off_until_live(tmp_path):
    c, fake, app = make(tmp_path)
    with c:
        h, _ = user(c, fake)
        sim(c, h)
        assert c.get(HIST).status_code == 404 and c.get(HIST + "/1").status_code == 404
        assert HIST not in c.get("/simline").text and HIST not in c.get("/me").text
        assert "talents" not in c.get("/api/simline/results", headers=h).json()["chars"]["Testo Sterone-Forever"]["profiles"][0]
    c, fake, app = make(tmp_path, LIVE)                         # nothing from before shows up afterwards
    with c:
        user(c, fake)
        assert not ids(c.get(HIST).text)


def test_talent_data():
    for cls, trees in simhistory.TREES.items():
        for tree in trees:
            places = {tuple(t["at"]) for t in tree["t"]}
            assert len(places) == len(tree["t"])
            for t in tree["t"]:
                assert len(t["en"]) == len(t["de"]) == t["max"] and t["icon"] > 0 and all(t["n"]) and t["at"][1] < 4, t
                assert not t["need"] or tuple(t["need"]) in places
                assert not any(x in text for text in t["en"] + t["de"] for x in "$|@{\\"), t


def test_trees():
    for cls, trees in simhistory.TREES.items():
        assert cls in simline.CLASSES and len(trees) == 3
        full = "-".join("".join(str(t["max"]) for t in tree["t"]) for tree in trees)
        assert all(x["spent"] == sum(t["max"] for t in tree["t"]) for x, tree in zip(simhistory.trees(cls, full), trees))
    for bad in (None, "", "1-1-1-1", "9" * 40, "²", "abc"):
        assert simhistory.trees("WARRIOR", bad) is None
