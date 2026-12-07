"""The three Discord calls the login needs (OAuth2 authorization code flow)."""
from __future__ import annotations

from urllib.parse import urlencode

import httpx

API = "https://discord.com/api/v10"
AUTHORIZE = "https://discord.com/oauth2/authorize"
SCOPES = "identify guilds"


class DiscordError(Exception):
    pass


def authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    return AUTHORIZE + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": SCOPES, "state": state,
    })


class DiscordClient:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.client_id, self.client_secret, self.redirect_uri = client_id, client_secret, redirect_uri
        self.transport = transport

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=15, transport=self.transport,
                                 headers={"User-Agent": "foreverline-app (https://foreverline.de)"})

    async def exchange(self, code: str) -> str:
        async with self._http() as h:
            r = await h.post(API + "/oauth2/token", data={
                "grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri,
            }, auth=(self.client_id, self.client_secret))
        if r.status_code != 200:
            raise DiscordError(f"token exchange failed ({r.status_code})")
        return r.json()["access_token"]

    async def me_and_guilds(self, token: str) -> tuple[dict, list[str]]:
        auth = {"Authorization": f"Bearer {token}"}
        async with self._http() as h:
            me = await h.get(API + "/users/@me", headers=auth)
            guilds = await h.get(API + "/users/@me/guilds", headers=auth)
            # we only need the token once – give it back right away
            await h.post(API + "/oauth2/token/revoke", data={"token": token},
                         auth=(self.client_id, self.client_secret))
        if me.status_code != 200 or guilds.status_code != 200:
            raise DiscordError("could not read the Discord profile")
        return me.json(), [g["id"] for g in guilds.json()]
