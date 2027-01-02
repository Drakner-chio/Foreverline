"""app.foreverline.de – web app (FastAPI, server-rendered, no JavaScript)."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import config as config_mod
from . import cooldowns, craftline, gatherline, gearshare, heatline, namescore, paceline, simhistory, simline
from .db import connect, delete_user, now, purge_inactive
from .discord import DiscordClient, DiscordError, authorize_url
from . import craftlists, foreverdb, i18n, tooltips
from .discordbot import SCHEMA as BOT_SCHEMA, Bot, verify as verify_interaction
from .icons import Icons
from .maps import Maps

log = logging.getLogger("foreverline")
HERE = Path(__file__).parent
SESSION_DAYS = 7

# Modules whose data the site accepts and shows. A module only goes in here together with its part of
# the privacy policy (site/templates/datenschutz.html, legal.yml) after Alex confirmed it – see CLAUDE.md.
LIVE = {"craftline", "namescore", "gatherline", "paceline", "heatline", "gearshare", "bot", "mac", "lang",
        "memberrole", "cl_lists", "cl_lists2", "cl_cds", "simline", "sim_pick", "sim_buffs",
        "sim_history", "membercheck"}

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self'; font-src 'self'; "
                               "script-src 'none'; object-src 'none'; base-uri 'self'; "
                               "form-action 'self' https://discord.com; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store",
}


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_app(settings=None, discord: DiscordClient | None = None, icons: Icons | None = None,
               live_modules=None, maps: Maps | None = None, bot_transport=None, fdb_transport=None) -> FastAPI:
    settings = settings or config_mod.load()
    con = connect(settings.db_path)
    con.executescript(heatline.SCHEMA)
    con.executescript(gearshare.SCHEMA)
    gearshare.migrate(con)
    con.executescript(BOT_SCHEMA)
    live = set(live_modules or LIVE)
    icons = icons or Icons(str(Path(settings.db_path).parent / "icons"))
    maps = maps or Maps(str(Path(settings.db_path).parent / "maps"))
    # the Discord bot only runs when it is live (privacy text confirmed) and has its keys
    bot = Bot(con, settings.bot_token, settings.discord_client_id, settings.discord_guild_id,
              settings.bot_public_key, settings.base_url, settings.bot_lang, settings.recap_day,
              settings.recap_hour, bot_transport) \
        if "bot" in live and settings.bot_token and settings.bot_public_key else None
    craftline.MEMBERS_LIVE[0] = "cl_lists2" in live      # per-player ticks of collection lists
    simline.BUFFS[0] = "sim_buffs" in live               # ticked buffs
    simline.PICK[0] = "sim_pick" in live                 # ticks for specs and fights
    simhistory.ON[0] = "sim_history" in live             # finished sims are kept
    cooldowns.LIVE[0] = "cl_cds" in live                 # profession cooldowns (upload, pages, DMs)
    if bot:
        bot.lists_live = "cl_lists" in live
        bot.import_live = "cl_lists2" in live
        bot.cds_live = "cl_cds" in live
        bot.sim_live = "simline" in live

    def wanted_maps() -> list[int]:
        ids = [r[0] for r in con.execute("SELECT DISTINCT map_id FROM hl_maps")]
        ids += [r[0] for r in con.execute("SELECT DISTINCT map FROM gl_routes WHERE map > 0")]
        return list(dict.fromkeys(ids))

    def wanted_icons() -> list[int]:
        ids = [r[0] for r in con.execute("SELECT icon FROM items WHERE icon IS NOT NULL")]
        ids += [r[0] for r in con.execute("SELECT icon FROM recipes WHERE icon IS NOT NULL")]
        if "sim_history" in live:      # only what the history really shows
            ids += [r[0] for r in con.execute("SELECT icon FROM sl_icons")]
            ids += simhistory.talent_icons(con)
        return [int(i) for i in ids]
    discord = discord or DiscordClient(settings.discord_client_id, settings.discord_client_secret,
                                       settings.redirect_uri)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        async def housekeeping():
            while True:
                n = purge_inactive(con, settings.retention_days)
                if n:
                    log.info("removed %d inactive people (retention %d days)", n, settings.retention_days)
                more = False
                try:
                    _, more = await icons.fetch_many(wanted_icons())
                except Exception as e:  # noqa: BLE001
                    log.warning("icon fetch failed: %s", e)
                if "heatline" in live or "gatherline" in live:
                    try:
                        _, more_maps = await maps.fetch_many(wanted_maps())
                        more = more or more_maps
                    except Exception as e:  # noqa: BLE001
                        log.warning("map fetch failed: %s", e)
                if "gearshare" in live:   # where items drop (ForeverDB), checked about once a day
                    try:
                        res = await foreverdb.refresh(con, str(Path(settings.db_path).parent / "foreverdb"),
                                                      fdb_transport)
                        if res != "not due":
                            log.info("ForeverDB: %s", res)
                    except Exception as e:  # noqa: BLE001
                        log.warning("ForeverDB update failed: %s", e)
                # icons still to do: come back in 10 minutes, otherwise every 6 hours
                await asyncio.sleep(600 if more else 6 * 3600)
        async def bot_loop():
            with contextlib.suppress(Exception):
                await bot.register()
            last_sync = last_members = 0.0
            while True:
                try:
                    if "membercheck" in live and asyncio.get_running_loop().time() - last_members > 3600:
                        last_members = asyncio.get_running_loop().time()
                        await bot.check_members()   # left or banned → no access to the site and the app
                    if asyncio.get_running_loop().time() - last_sync > 6 * 3600:
                        last_sync = asyncio.get_running_loop().time()
                        await bot.sync_roles()
                        bot.members_due = True
                    if bot.members_due and "memberrole" in live:
                        bot.members_due = False
                        await bot.member_role()
                    await bot.pump()
                except Exception as e:  # noqa: BLE001
                    log.warning("bot: %s", e)
                await asyncio.sleep(20)
        tasks = [asyncio.create_task(housekeeping())]
        if bot:
            tasks.append(asyncio.create_task(bot_loop()))
        yield
        for t in tasks:
            t.cancel()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SessionMiddleware, secret_key=settings.session_secret,
                       session_cookie="fl_session", max_age=SESSION_DAYS * 86400,
                       same_site="lax", https_only=settings.secure_cookies)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.state.con, app.state.settings, app.state.bot = con, settings, bot

    templates = Jinja2Templates(directory=HERE / "templates")
    i18n.setup(templates.env)
    templates.env.filters["money"] = craftline.money
    templates.env.filters["gold"] = craftline.money_html
    templates.env.globals["icon_url"] = icons.url

    def cd_wait(r: int | None) -> str:
        """'' when ready, else '1d 3h' (German: '1T 3h')."""
        left = (r or 0) - int(time.time())
        return cooldowns.wait_text(left, i18n.current.get() == "de") if left > 0 else ""
    templates.env.globals["cd_wait"] = cd_wait
    templates.env.filters["when"] = lambda t: datetime.fromtimestamp(t, ZoneInfo("Europe/Berlin")).strftime(
        "%d.%m.%Y, %H:%M" if i18n.current.get() == "de" else "%Y-%m-%d %H:%M")
    templates.env.filters["date"] = lambda t: (
        datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d") if t else "–")
    templates.env.globals["PROF_NAMES"] = craftline.PROF_NAMES
    templates.env.globals["tooltip"] = lambda item, name="", q=None, extra=None: tooltips.render(con, item, name, q, extra)
    templates.env.globals["LIVE"] = live
    templates.env.globals["sim_spec"] = lambda p: simline.spec_name(p, i18n.current.get() == "de")
    templates.env.globals["sim_fight"] = simline.fight_title
    templates.env.globals["sim_scenes"] = simline.scenes
    templates.env.globals["sim_source"] = lambda s: simline.source_text(s, i18n.current.get() == "de")
    templates.env.filters["km"] = heatline.km

    def duration(sec):
        if sec is None:
            return "–"
        sec = int(sec)
        h, rest = divmod(sec, 3600)
        m, s_ = divmod(rest, 60)
        return f"{h}:{m:02d}:{s_:02d}" if h else f"{m}:{s_:02d}"
    templates.env.filters["dur"] = duration

    @app.middleware("http")
    async def headers(request: Request, call_next):
        resp = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            resp.headers.setdefault(k, v)
        return resp

    # ----------------------------------------------------------- helpers
    def current_user(request: Request) -> dict | None:
        uid = request.session.get("uid")
        if not uid:
            return None
        row = con.execute("SELECT discord_id, name, last_upload, lang, token_hash IS NOT NULL AS has_token "
                          "FROM users WHERE discord_id = ? AND left_guild IS NULL", (uid,)).fetchone()
        if not row:   # unknown, or no longer on the Discord server
            request.session.clear()
            return None
        return dict(row)

    def require_user(request: Request) -> dict:
        user = current_user(request)
        if not user:
            raise HTTPException(status_code=303, headers={"Location": "/"})
        return user

    def csrf(request: Request) -> str:
        if "csrf" not in request.session:
            request.session["csrf"] = secrets.token_urlsafe(24)
        return request.session["csrf"]

    def check_csrf(request: Request, token: str) -> None:
        if not hmac.compare_digest(token or "", request.session.get("csrf", "")):
            raise HTTPException(status_code=400, detail="invalid form token – reload the page")

    def mine(user: dict) -> dict:
        uid = user["discord_id"]
        return {"c": craftline.crafter(con, uid), "ns": namescore.mine(con, uid),
                "my_routes": con.execute("SELECT COUNT(*) FROM gl_routes WHERE discord_id = ?", (uid,)).fetchone()[0],
                "my_runs": paceline.my_runs(con, uid),
                "my_hl": con.execute("SELECT COUNT(*) FROM hl_chars c JOIN hl_accounts a USING (account) WHERE a.discord_id = ?", (uid,)).fetchone()[0],
                "my_lists": craftlists.mine(con, uid),
                "my_wishes": con.execute("SELECT COUNT(*) FROM gs_wishes WHERE discord_id = ?", (uid,)).fetchone()[0],
                "quiet": con.execute("SELECT 1 FROM bot_quiet WHERE discord_id = ?", (uid,)).fetchone() is not None,
                "cd_dm": cooldowns.notify_on(con, uid),
                "my_sims": con.execute("SELECT COUNT(*) FROM sl_chars WHERE discord_id = ?", (uid,)).fetchone()[0],
                "sim_dm": simline.notify_on(con, uid),
                "my_cds": cooldowns.of_user(con, uid) if "cl_cds" in live else []}

    def apply_lang(request: Request, user: dict | None) -> str:
        lang = (user or {}).get("lang") if "lang" in live else None
        if lang not in i18n.LANGS:
            lang = i18n.pick(request.headers.get("accept-language"))
        i18n.current.set(lang)
        return lang

    def page(request: Request, name: str, user: dict | None, status: int = 200, **ctx) -> HTMLResponse:
        lang = apply_lang(request, user)
        return templates.TemplateResponse(request, name, {"user": user, "csrf": csrf(request), "lang": lang, **ctx},
                                          status_code=status)

    @app.post("/lang")
    async def set_lang(request: Request, csrf_token: str = Form(""), lang: str = Form(""), next: str = Form("/"),
                       user: dict = Depends(require_user)):
        check_csrf(request, csrf_token)
        if "lang" in live and lang in i18n.LANGS:
            con.execute("UPDATE users SET lang = ? WHERE discord_id = ?", (lang, user["discord_id"]))
        # back to the same page – only paths on this site
        return RedirectResponse(next if next.startswith("/") and not next.startswith("//") else "/", 303)

    # ------------------------------------------------------------- login
    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request):
        user = current_user(request)
        if not user:
            return page(request, "login.html", None)
        counts = {
            "recipes": con.execute("SELECT COUNT(DISTINCT recipe_key) FROM char_recipes").fetchone()[0],
            "names": len(namescore.scores(con)),
            "routes": con.execute("SELECT COUNT(*) FROM gl_routes").fetchone()[0],
            "boards": len(paceline.boards(con)),
            "zones": len(heatline.overview(con)["zones"]) if "heatline" in live else 0,
            "wishes": con.execute("SELECT COUNT(*) FROM gs_wishes").fetchone()[0] if "gearshare" in live else 0,
            "sims": con.execute("SELECT COUNT(*) FROM sl_chars WHERE discord_id = ?", (user["discord_id"],)).fetchone()[0],
        }
        return page(request, "home.html", user, counts=counts)

    @app.get("/craftline", response_class=HTMLResponse)
    async def craftline_shop(request: Request, user: dict = Depends(require_user)):
        qp = request.query_params
        profs = [p for p in qp.getlist("prof") if p in craftline.PROFS]
        players = [p for p in qp.getlist("who") if p.isdigit()]
        rarity = [r for r in qp.getlist("rarity") if r in craftline.QUALITY]
        places = [p for p in qp.getlist("slot") if p in craftline.PLACE_NAMES]
        cat = qp.get("cat", "all") if qp.get("cat") in craftline.CATEGORY_NAMES else "all"
        sort = qp.get("sort") if qp.get("sort") in dict(craftline.SORTS) else "name"
        try:
            max_gold = float(qp.get("max", "").replace(",", ".")) if qp.get("max") else None
        except ValueError:
            max_gold = None
        try:
            pg = int(qp.get("page", "1"))
        except ValueError:
            pg = 1
        q = qp.get("q", "")[:80]
        res = craftline.shop(con, user["discord_id"], q, profs, players, cat,
                             int(max_gold * 10000) if max_gold is not None else None,
                             qp.get("mine") == "1", rarity, sort, pg, places)

        def link(**change):
            params = [(k, v) for k, v in qp.multi_items() if k not in change and k != "page"]
            for k, v in change.items():
                if v is not None:
                    params.append((k, v))
            return "/craftline" + ("?" + urlencode(params) if params else "")

        return page(request, "shop.html", user, s=res, q=q, profs=profs, players=players, rarity=rarity,
                    places=places, PLACES=craftline.PLACES,
                    cat=cat, sort=sort, max=qp.get("max", ""), mine=qp.get("mine") == "1", link=link,
                    PROFS=craftline.PROFS, CATEGORIES=craftline.CATEGORIES, SORTS=craftline.SORTS,
                    QUALITY=list(zip(craftline.QUALITY[:6], craftline.QUALITY_NAMES[:6])))

    @app.get("/login")
    async def login(request: Request):
        state = secrets.token_urlsafe(24)
        request.session["oauth_state"] = state
        return RedirectResponse(authorize_url(settings.discord_client_id, settings.redirect_uri, state), 303)

    @app.get("/auth/callback")
    async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
        expected = request.session.pop("oauth_state", None)
        if error or not code or not expected or not hmac.compare_digest(state, expected):
            return page(request, "message.html", None, status=400, title="Login cancelled",
                        text="The Discord login was cancelled or has expired. Please try again.")
        try:
            token = await discord.exchange(code)
            me, guilds = await discord.me_and_guilds(token)
        except (DiscordError, KeyError, ValueError) as e:
            log.warning("discord login failed: %s", e)
            return page(request, "message.html", None, status=502, title="Discord did not answer",
                        text="Logging in with Discord did not work. Please try again in a moment.")
        if settings.discord_guild_id not in guilds:
            # not a member: nothing is stored
            return page(request, "message.html", None, status=403, title="No access",
                        text="This page is only for members of our group's Discord server.")
        uid = str(me["id"])
        name = (me.get("global_name") or me.get("username") or "?")[:64]
        t = now()
        con.execute("INSERT INTO users (discord_id, name, created, last_login) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(discord_id) DO UPDATE SET name = excluded.name, last_login = excluded.last_login, "
                    "left_guild = NULL",   # back on the server: access again
                    (uid, name, t, t))
        request.session.clear()
        request.session["uid"] = uid
        if bot and "memberrole" in live:  # unlocks the addon channels in Discord
            asyncio.get_running_loop().create_task(bot.member_role([uid]))
        return RedirectResponse("/", 303)

    @app.post("/logout")
    async def logout(request: Request, csrf_token: str = Form("")):
        check_csrf(request, csrf_token)
        request.session.clear()
        return RedirectResponse("/", 303)

    # ------------------------------------------------------------- pages
    @app.get("/craftline/recipe/{key}", response_class=HTMLResponse)
    async def recipe_page(request: Request, key: str, user: dict = Depends(require_user)):
        r = craftline.product(con, user["discord_id"], key) if craftline.KEY_RE.match(key) else None
        if not r:
            return page(request, "message.html", user, status=404, title="Not found",
                        text="Nobody in the group knows this recipe (any more).")
        if "cl_cds" in live:   # profession cooldown per crafter of this recipe
            cds = cooldowns.by_recipe(con).get(key, {})
            for c in r["crafters"]:
                c["cd"] = cds.get(c["char"].split("-")[0])
        return page(request, "recipe.html", user, r=r, CATEGORY_NAMES=craftline.CATEGORY_NAMES)

    @app.get("/craftline/crafter/{discord_id}", response_class=HTMLResponse)
    async def crafter_page(request: Request, discord_id: str, user: dict = Depends(require_user)):
        c = craftline.crafter(con, discord_id) if discord_id.isdigit() else None
        if not c:
            return page(request, "message.html", user, status=404, title="Not found",
                        text="This person has not uploaded anything.")
        return page(request, "crafter.html", user, c=c)

    @app.get("/craftline/lists", response_class=HTMLResponse)
    async def lists_page(request: Request, user: dict = Depends(require_user)):
        need("cl_lists")
        return page(request, "cl_lists.html", user, lists=craftlists.lists(con))

    @app.get("/craftline/list/{lid}", response_class=HTMLResponse)
    async def list_page(request: Request, lid: str, user: dict = Depends(require_user)):
        need("cl_lists")
        lst = craftlists.detail(con, lid)
        if not lst:
            return page(request, "message.html", user, status=404, title="Not found",
                        text="This list does not exist (any more).")
        return page(request, "cl_list.html", user, l=lst)

    @app.get("/craftline/professions", response_class=HTMLResponse)
    async def professions_page(request: Request, user: dict = Depends(require_user)):
        cds: dict = {}
        if "cl_cds" in live:   # cooldowns per character and profession
            for g in cooldowns.everyone(con):
                cds.setdefault((g["short"], g["prof"]), []).append(g)
        return page(request, "professions.html", user, profs=craftline.professions(con), cds=cds)

    # --------------------------------------------------- my data / tokens
    @app.get("/me", response_class=HTMLResponse)
    async def me_page(request: Request, user: dict = Depends(require_user)):
        return page(request, "me.html", user, **mine(user), new_token=None)

    @app.post("/me/token", response_class=HTMLResponse)
    async def new_token(request: Request, csrf_token: str = Form(""), user: dict = Depends(require_user)):
        check_csrf(request, csrf_token)
        token = "flu_" + secrets.token_urlsafe(32)
        con.execute("UPDATE users SET token_hash = ? WHERE discord_id = ?", (token_hash(token), user["discord_id"]))
        user["has_token"] = True
        return page(request, "me.html", user, **mine(user), new_token=token)

    @app.post("/me/delete", response_class=HTMLResponse)
    async def delete_me(request: Request, csrf_token: str = Form(""), confirm: str = Form(""),
                        user: dict = Depends(require_user)):
        check_csrf(request, csrf_token)
        if confirm != "yes":
            return RedirectResponse("/me", 303)
        delete_user(con, user["discord_id"])
        if bot:  # take the rank role (and the member role) away again
            asyncio.get_running_loop().create_task(bot.sync_roles({user["discord_id"]}))
            if "memberrole" in live:
                asyncio.get_running_loop().create_task(bot.member_role([user["discord_id"]], give=False))
        request.session.clear()
        return page(request, "message.html", None, title="Deleted",
                    text="Your account and everything you uploaded have been deleted.")

    @app.post("/me/discord")
    async def me_discord(request: Request, csrf_token: str = Form(""), mention: str = Form(""),
                         user: dict = Depends(require_user)):
        check_csrf(request, csrf_token)
        if mention == "no":
            con.execute("INSERT OR IGNORE INTO bot_quiet (discord_id) VALUES (?)", (user["discord_id"],))
        else:
            con.execute("DELETE FROM bot_quiet WHERE discord_id = ?", (user["discord_id"],))
        if bot:
            asyncio.get_running_loop().create_task(bot.sync_roles({user["discord_id"]}))
        return RedirectResponse("/me", 303)

    @app.post("/simline/notify")
    async def simline_notify(request: Request, csrf_token: str = Form(""), dm: str = Form(""),
                             user: dict = Depends(require_user)):
        need("simline")
        check_csrf(request, csrf_token)
        simline.set_notify(con, user["discord_id"], dm == "on")
        return RedirectResponse("/simline", 303)

    @app.post("/me/cooldowns")
    async def me_cooldowns(request: Request, csrf_token: str = Form(""), dm: str = Form(""),
                           user: dict = Depends(require_user)):
        check_csrf(request, csrf_token)
        cooldowns.set_notify(con, user["discord_id"], dm == "on")
        return RedirectResponse("/me", 303)

    @app.post("/discord/interactions")
    async def interactions(request: Request):
        if not bot:
            return JSONResponse({"error": "not here"}, 404)
        body = await request.body()
        if not verify_interaction(bot.public_key, request.headers.get("x-signature-ed25519", ""),
                                  request.headers.get("x-signature-timestamp", ""), body):
            return JSONResponse({"error": "bad signature"}, 401)
        answer = bot.handle(json.loads(body))
        if bot.todo:  # e.g. an addon card to post: done after answering, then the answer is replaced
            work, token = bot.todo[:], bot.todo_token
            bot.todo.clear()

            async def run():
                for w in work:
                    text = await w
                    if token:
                        with contextlib.suppress(Exception):
                            await bot.followup(token, text)
            asyncio.get_running_loop().create_task(run())
        if bot.members_due and "memberrole" in live:  # a member role was just chosen: give it to everyone now
            bot.members_due = False
            asyncio.get_running_loop().create_task(bot.member_role())
        return JSONResponse(answer)

    # ------------------------------------------------------------- upload
    MODULES = {"craftline": craftline, "namescore": namescore, "gatherline": gatherline, "paceline": paceline,
               "heatline": heatline, "gearshare": gearshare, "simline": simline}

    def token_user(request: Request) -> str | None:
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            return None
        row = con.execute("SELECT discord_id FROM users WHERE token_hash = ? AND left_guild IS NULL",
                          (token_hash(auth[7:].strip()),)).fetchone()
        return row["discord_id"] if row else None

    @app.post("/api/{module}/upload")
    async def upload(request: Request, module: str):
        mod = MODULES.get(module) if module in live else None
        if not mod:
            return JSONResponse({"error": "unknown module"}, 404)
        uid = token_user(request)
        if not uid:
            return JSONResponse({"error": "missing or unknown upload key"}, 401)
        body = await request.body()
        if len(body) > settings.max_upload_bytes:
            return JSONResponse({"error": "upload too large"}, 413)
        try:
            up = mod.parse_upload(json.loads(body))
            if module == "craftline" and "cl_lists" not in live:
                up["lists"] = None          # collection lists: not live yet
            snap = bot.snapshot(module, uid) if bot else None
            res = mod.import_upload(con, uid, up)
        except json.JSONDecodeError:
            return JSONResponse({"error": "not JSON"}, 400)
        except craftline.UploadError as e:
            return JSONResponse({"error": str(e)}, 422)
        res = res if isinstance(res, dict) else res.as_dict()
        if bot:
            roles = bot.after_upload(module, uid, snap)

            async def tell():
                with contextlib.suppress(Exception):
                    if roles:
                        await bot.sync_roles({uid})
                    await bot.pump()
            asyncio.get_running_loop().create_task(tell())
        if module == "simline" and "sim_history" in live:
            asyncio.get_running_loop().create_task(icons.fetch_many(wanted_icons()))
        if module == "craftline":
            asyncio.get_running_loop().create_task(icons.fetch_many(wanted_icons()))
        if module in ("heatline", "gatherline"):
            asyncio.get_running_loop().create_task(maps.fetch_many(wanted_maps()))
        return JSONResponse({"ok": True, **res})

    @app.get("/api/ingame")
    async def ingame(request: Request):
        if not token_user(request):
            return JSONResponse({"error": "missing or unknown upload key"}, 401)
        uid = token_user(request)
        out = {"interface": "16001", "paceline": {"ghosts": paceline.ghosts(con)}}
        if "gearshare" in live:
            out["gearshare"] = gearshare.ingame(con, uid)
        if "cl_lists2" in live:   # lists read in with /list import; Craftline takes each version once
            out["craftline"] = {"lists": craftlists.ingame(con)}
        return JSONResponse(out)

    # -------------------------------------------------------------- Simline
    # One page: your characters with what is being simmed, below it all finished sims with filters.
    @app.get("/simline", response_class=HTMLResponse)
    async def simline_page(request: Request, user: dict = Depends(require_user)):
        need("simline")
        uid = user["discord_id"]
        chars = simline.of_user(con, uid)     # only your own
        about = dict(chars=chars, online=simline.online(), SLOTS=simline.SLOTS, pending=any(c["pending"] for c in chars),
                     sim_dm=simline.notify_on(con, uid), has_bot=bot is not None)
        if "sim_history" not in live:
            return page(request, "simline.html", user, **about)
        kept = {(r["char"], r["hash"]) for r in con.execute("SELECT DISTINCT char, hash FROM sl_history WHERE discord_id = ?", (uid,))}
        for c in chars:
            c["usable"] = bool(c["result"]) and any(not p.get("err") for p in c["result"]["profiles"])
            c["kept"] = any(name == c["char"] for name, _ in kept)
            c["now_kept"] = (c["char"], c["shown"]) in kept
        return sim_history(request, user, about)

    # Finished sims to look up later. Others' sims only while they share them (simhistory.VISIBLE).
    @app.get("/simline/history")
    async def sim_history_moved(request: Request, user: dict = Depends(require_user)):   # was a page of its own for an hour
        need("sim_history")
        return RedirectResponse("/simline" + (f"?{request.url.query}" if request.url.query else ""), 303)

    def sim_history(request: Request, user: dict, about: dict) -> HTMLResponse:
        qp = request.query_params
        cls = qp.get("cls", "") if qp.get("cls") in simline.CLASSES else ""
        specs = [s for s in qp.getlist("spec") if s in simline.EN][:60]
        fights = [f for f in dict(simhistory.FIGHTS) if f in qp.getlist("fight")]
        who = [w for w in qp.getlist("who") if w.isdigit()][:100]
        sort = qp.get("sort") if qp.get("sort") in dict(simhistory.SORTS) else "new"
        q, mine_only = qp.get("q", "")[:80], qp.get("mine") == "1"
        pg = int(qp["page"]) if re.fullmatch(r"[0-9]{1,6}", qp.get("page", "")) else 1
        res = simhistory.search(con, user["discord_id"], cls, specs, fights, who, mine_only, q, sort, pg)

        def link(**change):
            params = [(k, v) for k, v in qp.multi_items() if k not in change and k != "page"]
            params += [(k, v) for k, v in change.items() if v]
            return "/simline" + ("?" + urlencode(params) if params else "")

        return page(request, "sim_history.html", user, s=res, cls=cls, specs=specs, fights=fights, who=who, sort=sort, q=q,
                    mine=mine_only, link=link, plain=not (cls or specs or fights or who or q or mine_only or pg > 1), **about, CLASSES=simline.CLASSES, FIGHTS=simhistory.FIGHTS, SORTS=simhistory.SORTS,
                    share=simhistory.shares(con, user["discord_id"]), all_mine=con.execute(
                        "SELECT COUNT(*) FROM sl_history WHERE discord_id = ?", (user["discord_id"],)).fetchone()[0])

    @app.get("/simline/history/{entry}", response_class=HTMLResponse)
    async def sim_entry(request: Request, entry: str, fight: str = "", user: dict = Depends(require_user)):
        need("sim_history")
        e = simhistory.detail(con, user["discord_id"], int(entry), fight) if re.fullmatch(r"[0-9]{1,15}", entry) else None
        if not e:
            return page(request, "message.html", user, status=404, title="Not found",
                        text="This sim was deleted or is not shared (any more).")
        return page(request, "sim_entry.html", user, e=e, SLOTS=simline.SLOTS, CLASSES=simline.CLASSES)

    @app.post("/simline/history/share")
    async def sim_share(request: Request, csrf_token: str = Form(""), share: str = Form(""),
                        user: dict = Depends(require_user)):
        need("sim_history")
        check_csrf(request, csrf_token)
        simhistory.set_share(con, user["discord_id"], share == "on")
        return RedirectResponse("/simline", 303)

    @app.post("/simline/history/delete")
    async def sim_delete(request: Request, csrf_token: str = Form(""), entry: str = Form(""), sure: str = Form(""),
                         user: dict = Depends(require_user)):
        need("sim_history")
        check_csrf(request, csrf_token)
        if re.fullmatch(r"[0-9]{1,15}", entry):
            simhistory.delete(con, user["discord_id"], int(entry))
        elif entry == "all" and sure == "1":
            simhistory.delete(con, user["discord_id"])
        return RedirectResponse("/simline", 303)

    @app.get("/api/simline/results")
    async def simline_results(request: Request):
        """For the app: the newest results of the caller's own characters."""
        uid = token_user(request)
        if not uid:
            return JSONResponse({"error": "missing or unknown upload key"}, 401)
        if "simline" not in live:
            return JSONResponse({"error": "unknown module"}, 404)
        return JSONResponse(simline.ingame(con, uid))

    def worker(request: Request) -> None:
        """Only the computer that sims, with its own key."""
        key = settings.sim_worker_key
        if "simline" not in live or len(key) < 32:
            raise HTTPException(404)
        auth = request.headers.get("authorization", "")
        if not hmac.compare_digest(auth.encode(), f"Bearer {key}".encode()):
            raise HTTPException(401)

    async def worker_json(request: Request):
        body = await request.body()
        if len(body) > simline.MAX_RESULT:
            raise HTTPException(413)
        try:
            data = json.loads(body)
        except ValueError:
            raise HTTPException(400)
        if not isinstance(data, dict):
            raise HTTPException(400)
        return data

    @app.post("/api/simline/worker/next")
    async def worker_next(request: Request):
        worker(request)
        job = simline.claim(con)
        return JSONResponse(job) if job else Response(status_code=204)

    @app.post("/api/simline/worker/{job}/progress")
    async def worker_progress(request: Request, job: str):
        worker(request)
        data = await worker_json(request)
        try:
            return JSONResponse({"wanted": simline.progress(con, job, data.get("done"), data.get("total"))})
        except craftline.UploadError as e:
            return JSONResponse({"error": str(e)}, 422)

    @app.post("/api/simline/worker/{job}/result")
    async def worker_result(request: Request, job: str):
        worker(request)
        try:
            wanted = simline.finish(con, job, await worker_json(request))
        except craftline.UploadError as e:
            return JSONResponse({"error": str(e)}, 422)
        if wanted and bot:
            async def tell():
                with contextlib.suppress(Exception):
                    await bot.pump()
            asyncio.get_running_loop().create_task(tell())
        return JSONResponse({"wanted": wanted})

    # ------------------------------------------------------------ NameScore
    @app.get("/namescore", response_class=HTMLResponse)
    async def ns_fame(request: Request, kind: str = "", q: str = "", user: dict = Depends(require_user)):
        rows = namescore.lookup(con, q) if q else namescore.scores(con)
        if kind in ("player", "guild", "pet"):
            rows = [r for r in rows if r["kind"] == kind]
        return page(request, "ns_fame.html", user, rows=rows[:200], kind=kind, q=q, week=namescore.week(con))

    @app.get("/namescore/judges", response_class=HTMLResponse)
    async def ns_judges(request: Request, user: dict = Depends(require_user)):
        return page(request, "ns_judges.html", user, rows=namescore.judges(con))

    # ----------------------------------------------------------- Gatherline
    @app.get("/routes", response_class=HTMLResponse)
    async def gl_list(request: Request, zone: str = "", kind: str = "", user: dict = Depends(require_user)):
        zones, kinds = gatherline.filters(con)
        return page(request, "gl_list.html", user, rows=gatherline.routes(con, zone, kind),
                    zones=zones, kinds=kinds, zone=zone, kind=kind)

    @app.get("/routes/{ref}", response_class=HTMLResponse)
    async def gl_route(request: Request, ref: str, user: dict = Depends(require_user)):
        r = gatherline.route(con, ref)
        if not r:
            return page(request, "message.html", user, status=404, title="Not found",
                        text="This route is not shared (any more).")
        return page(request, "gl_route.html", user, r=r, has_picture=gatherline.decode_code(r["code"]) is not None)

    route_cache: dict = {}

    @app.get("/routes/img/{ref}")
    async def gl_route_png(request: Request, ref: str, user: dict = Depends(require_user)):
        r = gatherline.route(con, ref)
        if not r:
            return Response(status_code=404)
        key = (ref, r["uploaded"], maps.has(r["map"]))
        if key not in route_cache:
            if len(route_cache) > 200:
                route_cache.clear()
            route_cache[key] = await asyncio.to_thread(gatherline.render_route, r["code"], maps.image(r["map"]))
        if not route_cache[key]:
            return Response(status_code=404)
        age = 86400 if maps.has(r["map"]) else 300   # without the map yet: ask again soon
        return Response(route_cache[key], media_type="image/png", headers={"Cache-Control": f"private, max-age={age}"})

    # ------------------------------------------------------------- Paceline
    @app.get("/paceline", response_class=HTMLResponse)
    async def pl_boards(request: Request, user: dict = Depends(require_user)):
        return page(request, "pl_boards.html", user, rows=paceline.boards(con))

    @app.get("/paceline/board", response_class=HTMLResponse)
    async def pl_board(request: Request, key: str = "", user: dict = Depends(require_user)):
        b = paceline.board(con, key)
        if not b:
            return page(request, "message.html", user, status=404, title="Not found",
                        text="Nobody has finished this guide yet.")
        return page(request, "pl_board.html", user, b=b)

    @app.get("/paceline/export", response_class=HTMLResponse)
    async def pl_export(request: Request, account: str = "", run: str = "", user: dict = Depends(require_user)):
        txt = paceline.export(con, account, run)
        row = con.execute("SELECT char, suspicious FROM pl_runs WHERE account = ? AND id = ?", (account, run)).fetchone()
        if not txt or row["suspicious"]:
            return page(request, "message.html", user, status=404, title="Not found", text="This run is not shared.")
        return page(request, "pl_export.html", user, txt=txt, char=row["char"])

    @app.get("/icon/{name}")
    async def icon(name: str):
        from fastapi.responses import FileResponse
        stem = name[:-4] if name.endswith(".png") else ""
        if not stem.isdigit() or not icons.has(int(stem)):
            return Response(status_code=404)
        return FileResponse(icons.path(int(stem)), media_type="image/png",
                            headers={"Cache-Control": "public, max-age=2592000, immutable"})

    # ------------------------------------------------------------- Heatline
    def need(module: str):
        if module not in live:
            raise HTTPException(status_code=404)

    zone_cache: dict[tuple, bytes] = {}
    act_cache: dict[tuple, bytes | None] = {}

    @app.get("/heatline", response_class=HTMLResponse)
    async def hl_overview(request: Request, user: dict = Depends(require_user)):
        need("heatline")
        return page(request, "hl_overview.html", user, o=heatline.overview(con))

    @app.get("/heatline/zone/{map_id}", response_class=HTMLResponse)
    async def hl_zone(request: Request, map_id: int, who: str = "", user: dict = Depends(require_user)):
        need("heatline")
        z = heatline.zone(con, map_id, who if who.isdigit() else None)
        if not z:
            return page(request, "message.html", user, status=404, title="Not found", text="Nobody shares this zone.")
        return page(request, "hl_zone.html", user, z=z, who=who if who.isdigit() else "")

    @app.get("/heatline/img/zone/{map_id}")
    async def hl_zone_png(request: Request, map_id: int, who: str = "", user: dict = Depends(require_user)):
        need("heatline")
        z = heatline.zone(con, map_id, who if who.isdigit() else None)
        if not z or not z["rows"]:
            return Response(status_code=404)
        stamp = con.execute("SELECT MAX(uploaded) FROM hl_chars").fetchone()[0]
        key = (map_id, who, stamp, maps.has(map_id))
        if key not in zone_cache:
            if len(zone_cache) > 200:
                zone_cache.clear()
            zone_cache[key] = await asyncio.to_thread(heatline.render_zone, z["rows"], maps.image(map_id))
        kind = "image/png" if zone_cache[key][:4] == b"\x89PNG" else "image/jpeg"
        return Response(zone_cache[key], media_type=kind,
                        headers={"Cache-Control": f"private, max-age={600 if maps.has(map_id) else 120}"})

    @app.get("/heatline/player/{discord_id}", response_class=HTMLResponse)
    async def hl_player(request: Request, discord_id: str, user: dict = Depends(require_user)):
        need("heatline")
        p = heatline.player(con, discord_id) if discord_id.isdigit() else None
        if not p:
            return page(request, "message.html", user, status=404, title="Not found", text="Nothing shared.")
        return page(request, "hl_player.html", user, p=p)

    @app.get("/heatline/activity/{aid}", response_class=HTMLResponse)
    async def hl_activity(request: Request, aid: int, user: dict = Depends(require_user)):
        need("heatline")
        a = heatline.activity(con, aid)
        if not a:
            return page(request, "message.html", user, status=404, title="Not found", text="Nothing shared.")
        return page(request, "hl_activity.html", user, a=a)

    @app.get("/heatline/img/activity/{aid}")
    async def hl_activity_png(request: Request, aid: int, big: int = 0, user: dict = Depends(require_user)):
        need("heatline")
        a, zone_id = heatline.activity_zone(con, aid)
        if not a:
            return Response(status_code=404)
        key = ("act", aid, bool(big), a["yards"], a["stop"], maps.has(zone_id))
        if key not in act_cache:
            if len(act_cache) > 300:
                act_cache.clear()
            act_cache[key] = await asyncio.to_thread(heatline.render_activity, con, aid, maps, bool(big))
        img = act_cache[key]
        if not img:
            return Response(status_code=404)
        age = 86400 if maps.has(zone_id) else 300   # without map yet: ask again soon
        kind = "image/png" if img[:4] == b"\x89PNG" else "image/jpeg"
        return Response(img, media_type=kind, headers={"Cache-Control": f"private, max-age={age}"})

    # ------------------------------------------------------------ GearShare
    @app.get("/gearshare", response_class=HTMLResponse)
    async def gs_planner(request: Request, instance: str = "", user: dict = Depends(require_user)):
        need("gearshare")
        inst = int(instance) if instance.lstrip("-").isdigit() and len(instance) < 12 else None
        apply_lang(request, user)   # names in the planner come in the reader's language
        return page(request, "gs_planner.html", user, p=gearshare.planner(con, inst), instance=inst,
                    fdb_credit=foreverdb.ATTRIBUTION)

    @app.get("/gearshare/drops", response_class=HTMLResponse)
    async def gs_drops(request: Request, q: str = "", user: dict = Depends(require_user)):
        need("gearshare")
        return page(request, "gs_drops.html", user, rows=gearshare.drops(con, q[:80]), q=q,
                    fdb_credit=foreverdb.ATTRIBUTION)

    @app.get("/healthz")
    async def healthz():
        return Response("ok", media_type="text/plain")

    return app


def app_factory() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    return create_app()
