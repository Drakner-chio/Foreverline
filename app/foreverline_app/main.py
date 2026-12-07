"""app.foreverline.de – web app (FastAPI, server-rendered, no JavaScript)."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import secrets
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import config as config_mod
from . import craftline
from .db import connect, delete_user, now, purge_inactive
from .discord import DiscordClient, DiscordError, authorize_url

log = logging.getLogger("foreverline")
HERE = Path(__file__).parent
SESSION_DAYS = 7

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


def create_app(settings=None, discord: DiscordClient | None = None) -> FastAPI:
    settings = settings or config_mod.load()
    con = connect(settings.db_path)
    discord = discord or DiscordClient(settings.discord_client_id, settings.discord_client_secret,
                                       settings.redirect_uri)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        async def housekeeping():
            while True:
                n = purge_inactive(con, settings.retention_days)
                if n:
                    log.info("removed %d inactive people (retention %d days)", n, settings.retention_days)
                await asyncio.sleep(24 * 3600)
        task = asyncio.create_task(housekeeping())
        yield
        task.cancel()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SessionMiddleware, secret_key=settings.session_secret,
                       session_cookie="fl_session", max_age=SESSION_DAYS * 86400,
                       same_site="lax", https_only=settings.secure_cookies)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.state.con, app.state.settings = con, settings

    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["money"] = craftline.money
    templates.env.filters["date"] = lambda t: (
        datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d") if t else "–")
    templates.env.globals["PROF_NAMES"] = craftline.PROF_NAMES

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
        row = con.execute("SELECT discord_id, name, last_upload, token_hash IS NOT NULL AS has_token "
                          "FROM users WHERE discord_id = ?", (uid,)).fetchone()
        if not row:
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

    def page(request: Request, name: str, user: dict | None, status: int = 200, **ctx) -> HTMLResponse:
        return templates.TemplateResponse(request, name, {"user": user, "csrf": csrf(request), **ctx},
                                          status_code=status)

    # ------------------------------------------------------------- login
    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request, q: str = "", prof: str = ""):
        user = current_user(request)
        if not user:
            return page(request, "login.html", None)
        prof = prof if prof in craftline.PROFS else ""
        results = craftline.search(con, q, prof or None)
        return page(request, "search.html", user, q=q, prof=prof, results=results,
                    profs=craftline.PROFS)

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
                    "ON CONFLICT(discord_id) DO UPDATE SET name = excluded.name, last_login = excluded.last_login",
                    (uid, name, t, t))
        request.session.clear()
        request.session["uid"] = uid
        return RedirectResponse("/", 303)

    @app.post("/logout")
    async def logout(request: Request, csrf_token: str = Form("")):
        check_csrf(request, csrf_token)
        request.session.clear()
        return RedirectResponse("/", 303)

    # ------------------------------------------------------------- pages
    @app.get("/recipe/{key}", response_class=HTMLResponse)
    async def recipe_page(request: Request, key: str, user: dict = Depends(require_user)):
        r = craftline.recipe(con, key) if craftline.KEY_RE.match(key) else None
        if not r:
            return page(request, "message.html", user, status=404, title="Not found",
                        text="Nobody in the group knows this recipe (any more).")
        return page(request, "recipe.html", user, r=r)

    @app.get("/crafter/{discord_id}", response_class=HTMLResponse)
    async def crafter_page(request: Request, discord_id: str, user: dict = Depends(require_user)):
        c = craftline.crafter(con, discord_id) if discord_id.isdigit() else None
        if not c:
            return page(request, "message.html", user, status=404, title="Not found",
                        text="This person has not uploaded anything.")
        return page(request, "crafter.html", user, c=c)

    @app.get("/professions", response_class=HTMLResponse)
    async def professions_page(request: Request, user: dict = Depends(require_user)):
        return page(request, "professions.html", user, profs=craftline.professions(con))

    # --------------------------------------------------- my data / tokens
    @app.get("/me", response_class=HTMLResponse)
    async def me_page(request: Request, user: dict = Depends(require_user)):
        return page(request, "me.html", user, c=craftline.crafter(con, user["discord_id"]), new_token=None)

    @app.post("/me/token", response_class=HTMLResponse)
    async def new_token(request: Request, csrf_token: str = Form(""), user: dict = Depends(require_user)):
        check_csrf(request, csrf_token)
        token = "flu_" + secrets.token_urlsafe(32)
        con.execute("UPDATE users SET token_hash = ? WHERE discord_id = ?", (token_hash(token), user["discord_id"]))
        user["has_token"] = True
        return page(request, "me.html", user, c=craftline.crafter(con, user["discord_id"]), new_token=token)

    @app.post("/me/delete", response_class=HTMLResponse)
    async def delete_me(request: Request, csrf_token: str = Form(""), confirm: str = Form(""),
                        user: dict = Depends(require_user)):
        check_csrf(request, csrf_token)
        if confirm != "yes":
            return RedirectResponse("/me", 303)
        delete_user(con, user["discord_id"])
        request.session.clear()
        return page(request, "message.html", None, title="Deleted",
                    text="Your account and everything you uploaded have been deleted.")

    # ------------------------------------------------------------- upload
    @app.post("/api/craftline/upload")
    async def upload(request: Request):
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            return JSONResponse({"error": "missing upload key"}, 401)
        row = con.execute("SELECT discord_id FROM users WHERE token_hash = ?",
                          (token_hash(auth[7:].strip()),)).fetchone()
        if not row:
            return JSONResponse({"error": "unknown upload key"}, 401)
        body = await request.body()
        if len(body) > settings.max_upload_bytes:
            return JSONResponse({"error": "upload too large"}, 413)
        try:
            up = craftline.parse_upload(json.loads(body))
            res = craftline.import_upload(con, row["discord_id"], up)
        except json.JSONDecodeError:
            return JSONResponse({"error": "not JSON"}, 400)
        except craftline.UploadError as e:
            return JSONResponse({"error": str(e)}, 422)
        return JSONResponse({"ok": True, **res.as_dict()})

    @app.get("/healthz")
    async def healthz():
        return Response("ok", media_type="text/plain")

    return app


def app_factory() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    return create_app()
