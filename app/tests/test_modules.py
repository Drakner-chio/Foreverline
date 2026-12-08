import time

from test_app import env, get_token, login  # noqa: F401  (fixture)

from foreverline_app import namescore, paceline

NOW = int(time.time())


def setup_user(client, fake, uid, name):
    client.cookies.clear()
    login(client, fake, uid=uid, name=name)
    token, csrf = get_token(client)
    return {"Authorization": f"Bearer {token}"}, csrf


def ns_upload(chars, votes, judges=None, opt_out=False, opt_ts=0, show=True):
    return {"src": "abc123abc123", "chars": {c: {"f": "H"} for c in chars}, "votes": votes,
            "judges": judges or {}, "optOut": opt_out, "optOutTs": opt_ts, "showInJudges": show}


def v(key, voter, s, ts=NOW - 100, tags=()):
    return {"key": key, "voter": voter, "s": s, "ts": ts, "tags": list(tags)}


def test_namescore_rules(env):
    client, fake, app = env
    con = app.state.con
    h1, _ = setup_user(client, fake, "1", "Alex")
    h2, _ = setup_user(client, fake, "2", "Bea")
    h3, _ = setup_user(client, fake, "3", "Cid")

    # Alex votes with two twinks – only his newest vote counts
    r = client.post("/api/namescore/upload", headers=h1, json=ns_upload(
        ["Drak-Axt", "Twink-Eins"],
        [v("Pfeil-Bogen", "Drak-Axt", 10, NOW - 500, ["lustig"]), v("Pfeil-Bogen", "Twink-Eins", 2, NOW - 400),
         v("Pfeil-Bogen", "Fremd-Char", 1)],  # not his character: ignored
        judges={"Drak-Axt": 7}))
    assert r.status_code == 200, r.text
    assert r.json()["votes"] == 2
    assert namescore.scores(con) == []  # one person = one vote, needs 2

    client.post("/api/namescore/upload", headers=h2, json=ns_upload(["Bea-Bee"], [v("Pfeil-Bogen", "Bea-Bee", 6)]))
    s = namescore.scores(con)
    assert len(s) == 1 and s[0]["votes"] == 2 and s[0]["score"] == 4.0  # (2 + 6) / 2

    # an older upload never overwrites, a newer one does; s = 0 deletes
    client.post("/api/namescore/upload", headers=h2, json=ns_upload(["Bea-Bee"], [v("Pfeil-Bogen", "Bea-Bee", 1, NOW - 9000)]))
    assert namescore.scores(con)[0]["score"] == 4.0
    client.post("/api/namescore/upload", headers=h2, json=ns_upload(["Bea-Bee"], [v("Pfeil-Bogen", "Bea-Bee", 0, NOW - 10)]))
    assert namescore.scores(con) == []

    # votes older than 180 days are not stored
    client.post("/api/namescore/upload", headers=h3, json=ns_upload(["Cid-Cat"], [v("Pfeil-Bogen", "Cid-Cat", 9, NOW - 200 * 86400)]))
    assert con.execute("SELECT COUNT(*) FROM ns_votes WHERE voter = 'Cid-Cat'").fetchone()[0] == 0

    # opt-out hides the player and their companions
    client.post("/api/namescore/upload", headers=h3, json=ns_upload(["Cid-Cat"], [v("Pfeil-Bogen", "Cid-Cat", 8), v("P:Pfeil-Bogen:Fluffy", "Cid-Cat", 8)]))
    client.post("/api/namescore/upload", headers=h2, json=ns_upload(["Bea-Bee"], [v("P:Pfeil-Bogen:Fluffy", "Bea-Bee", 6, NOW - 5)]))
    keys = {x["key"] for x in namescore.scores(con)}
    assert keys == {"Pfeil-Bogen", "P:Pfeil-Bogen:Fluffy"}
    hp, _ = setup_user(client, fake, "4", "Pfeil")
    client.post("/api/namescore/upload", headers=hp, json=ns_upload(["Pfeil-Bogen"], [], opt_out=True, opt_ts=NOW))
    assert namescore.scores(con) == []

    # judge count never goes down
    client.post("/api/namescore/upload", headers=h1, json=ns_upload(["Drak-Axt"], [], judges={"Drak-Axt": 3}))
    assert con.execute("SELECT judge_count FROM ns_chars WHERE name = 'Drak-Axt'").fetchone()[0] == 7
    j = namescore.judges(con)
    assert j[0]["name"] == "Drak Axt" and j[0]["rank_name"] == "Grunt of Grammar"

    # someone else claiming Alex's character: not moved, marked
    r = client.post("/api/namescore/upload", headers=h2, json=ns_upload(["Drak-Axt"], []))
    assert "Drak-Axt" in r.json()["skipped"]
    assert con.execute("SELECT discord_id FROM ns_chars WHERE name = 'Drak-Axt'").fetchone()[0] == "1"

    assert client.get("/namescore").status_code == 200
    assert client.get("/namescore/judges").status_code == 200


def test_gatherline(env):
    client, fake, app = env
    con = app.state.con
    h, _ = setup_user(client, fake, "1", "Alex")
    route = {"uid": "a1b2c3d4e5f6", "code": "GL1^abc", "name": "Eisen", "map": 2548, "zone": "Flusslande",
             "kinds": ["Iron Deposit"], "nodes": 66, "length": 15791, "walked": True, "updated": NOW}
    up = {"src": "abc123abc123", "format": 1, "locale": "deDE",
          "routes": {"a1b2c3d4e5f6": route, "badbadbadbad": {"code": "x"}}}
    r = client.post("/api/gatherline/upload", headers=h, json=up)
    assert r.json()["routes"] == 1
    page = client.get("/routes").text
    assert "Eisen" in page
    assert "GL1^abc" in client.get("/routes/1-abc123abc123-a1b2c3d4e5f6").text
    # another WoW account folder keeps its own routes
    client.post("/api/gatherline/upload", headers=h, json={**up, "src": "def456def456"})
    assert con.execute("SELECT COUNT(*) FROM gl_routes").fetchone()[0] == 2
    # switched off -> removed for that folder only
    client.post("/api/gatherline/upload", headers=h, json={"src": "abc123abc123", "routes": {}})
    assert con.execute("SELECT src FROM gl_routes").fetchall()[0][0] == "def456def456"
    assert client.post("/api/gatherline/upload", headers=h, json={"src": "abc123abc123", "format": 2}).status_code == 422


def _gl_code(points, line=()):
    from foreverline_app.gatherline import DIGITS

    def enc(vals):
        out = ""
        for v in vals:
            k = max(0, min(262143, round((v + 0.5) * 10000)))
            out += DIGITS[k // 4096] + DIGITS[k // 64 % 64] + DIGITS[k % 64]
        return out
    flat = [v for p in points for v in p]
    flat_line = [v for p in line for v in p]
    return "GL1^000000^2548^Eisen^0.25,0.8,1^0^3^900^1^1.2^Mining=Iron~Gold^" + enc(flat) + "^" + enc(flat_line) + "^"


def test_gatherline_picture(env):
    from foreverline_app import gatherline
    client, fake, app = env
    h, _ = setup_user(client, fake, "1", "Alex")
    pts = [(0.4, 0.4), (0.6, 0.42), (0.5, 0.6)]
    d = gatherline.decode_code(_gl_code(pts))
    assert d and d["map"] == 2548 and len(d["stops"]) == 3 and d["line"] is None
    assert abs(d["stops"][1][0] - 0.6) < 1e-4
    line = [(0.4, 0.4), (0.5, 0.35), (0.6, 0.42), (0.55, 0.5), (0.5, 0.6)]
    assert len(gatherline.decode_code(_gl_code(pts, line))["line"]) == 5
    assert gatherline.decode_code("GL1^abc") is None and gatherline.decode_code("nonsense") is None
    png = gatherline.render_route(_gl_code(pts, line))
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n"
    route = {"uid": "a1b2c3d4e5f6", "code": _gl_code(pts), "name": "Eisen", "map": 2548, "zone": "Flusslande",
             "kinds": ["Iron Deposit"], "nodes": 3, "length": 900, "walked": True, "updated": NOW}
    client.post("/api/gatherline/upload", headers=h, json={"src": "abc123abc123", "routes": {"a1b2c3d4e5f6": route}})
    page = client.get("/routes/1-abc123abc123-a1b2c3d4e5f6").text
    assert "/routes/img/1-abc123abc123-a1b2c3d4e5f6" in page
    r = client.get("/routes/img/1-abc123abc123-a1b2c3d4e5f6")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get("/routes/img/1-abc123abc123-000000000000").status_code == 404


def run(char, seg_time, xp=5000, suspicious_time=False, done=True):
    return {"account": "acc00001", "char": char, "class": "WARRIOR", "faction": "Horde", "race": "Orc",
            "startLevel": 1, "level": 12, "time": 99999 if not suspicious_time else 10, "xp": 9000,
            "started": "2026-12-01 18:00", "startedAt": NOW - 9000, "finished": False,
            "levels": {"2": 300.4, "3": 700}, "segs": [
                {"key": "forever/Horde-01-12_Durotar.lua#1", "gid": "forever/Horde-01-12_Durotar.lua#1",
                 "rxp": "RXP\\Durotar", "label": "Durotar 1-12", "total": 120, "step": 120,
                 "time": seg_time, "xp": xp, "done": done, "at": NOW - 9000, "doneAt": NOW - 9000 + seg_time + 10,
                 "marks": {str(i): i * 10 for i in range(1, 50)}}]}


def test_paceline(env):
    client, fake, app = env
    con = app.state.con
    h1, _ = setup_user(client, fake, "1", "Alex")
    up = {"src": "abc123abc123", "account": "acc00001", "format": 1, "locale": "deDE",
          "runs": {"Drakner-1": run("Drakner", 3600), "Twink-2": run("Twink", 3000),
                   "Cheat-3": run("Cheat", 3600, xp=10**8), "Priv-4": {**run("Priv", 1), "private": True}}}
    r = client.post("/api/paceline/upload", headers=h1, json=up)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "runs": 3, "hidden": 1}

    h2, _ = setup_user(client, fake, "2", "Bea")
    up2 = {"src": "x1x1x1x1x1x1", "account": "acc00002", "runs": {"Bea-1": {**run("Bea", 4000), "account": "acc00002"}}}
    client.post("/api/paceline/upload", headers=h2, json=up2)
    # Alex's account cannot be taken over
    assert client.post("/api/paceline/upload", headers=h2, json=up).status_code == 422

    b = paceline.boards(con)
    assert len(b) == 1 and b[0]["time"] == 3000 and b[0]["people"] == 2
    board = paceline.board(con, b[0]["key"])
    assert [r["char"] for r in board["rows"]] == ["Twink", "Bea"]  # one entry per person, cheat hidden

    txt = paceline.export(con, "acc00001", "Twink-2")
    f = txt.split("^")
    assert f[0] == "PCL1" and f[1] == "Twink" and len(f) == 15 and f[9] == "2:300,3:700"
    seg = f[10].split("~")
    assert seg[0] == "forever/Horde-01-12_Durotar.lua#1" and seg[3] == "3000" and seg[5] == "1"
    assert len(seg[6].split(",")) == 30  # marks thinned to 30

    ing = client.get("/api/ingame", headers=h1).json()
    assert ing["paceline"]["ghosts"][0]["player"] == "Twink"
    assert client.get("/api/ingame").status_code == 401

    # sharing switched off removes the runs
    client.post("/api/paceline/upload", headers=h1, json={**up, "share": False})
    assert con.execute("SELECT COUNT(*) FROM pl_runs WHERE account = 'acc00001'").fetchone()[0] == 0

    assert client.get("/paceline").status_code == 200


def test_pages_and_delete_everything(env):
    client, fake, app = env
    con = app.state.con
    h, csrf = setup_user(client, fake, "1", "Alex")
    client.post("/api/namescore/upload", headers=h, json=ns_upload(["Drak-Axt"], [v("X-Y", "Drak-Axt", 7)]))
    client.post("/api/gatherline/upload", headers=h, json={"src": "abc123abc123", "routes": {
        "a1b2c3d4e5f6": {"code": "GL1^a", "name": "R"}}})
    client.post("/api/paceline/upload", headers=h, json={"account": "acc00001", "runs": {"R-1": run("Drakner", 100)}})
    for path in ("/", "/me", "/craftline", "/craftline/professions", "/namescore", "/routes", "/paceline"):
        assert client.get(path).status_code == 200, path
    assert client.post("/api/unknown/upload", headers=h, json={}).status_code == 404
    client.post("/me/delete", data={"csrf_token": csrf, "confirm": "yes"})
    for table in ("users", "ns_chars", "ns_votes", "ns_profile", "gl_routes", "pl_accounts", "pl_runs", "pl_segs"):
        assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
