"""Settings, all from environment variables (see app/.env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    discord_client_id: str
    discord_client_secret: str
    discord_guild_id: str          # members of this Discord server get in
    session_secret: str
    base_url: str                  # e.g. https://app.foreverline.de
    db_path: str
    secure_cookies: bool = True
    retention_days: int = 365      # delete a person's data after this long without upload
    max_upload_bytes: int = 16 * 1024 * 1024
    bot_token: str = ""            # Discord bot (optional): token, app public key, language
    bot_public_key: str = ""
    bot_lang: str = "de"
    recap_day: int = 6             # weekly recap: 0 = Monday … 6 = Sunday, -1 = off
    recap_hour: int = 19
    sim_worker_key: str = ""       # Simline: the key of the computer that sims (empty: none may)

    @property
    def redirect_uri(self) -> str:
        return self.base_url.rstrip("/") + "/auth/callback"


def load() -> Settings:
    def need(name: str) -> str:
        v = os.environ.get(name, "").strip()
        if not v:
            raise RuntimeError(f"environment variable {name} is missing")
        return v

    secret = need("SESSION_SECRET")
    if len(secret) < 32:
        raise RuntimeError("SESSION_SECRET must be at least 32 characters")
    return Settings(
        discord_client_id=need("DISCORD_CLIENT_ID"),
        discord_client_secret=need("DISCORD_CLIENT_SECRET"),
        discord_guild_id=need("DISCORD_GUILD_ID"),
        session_secret=secret,
        base_url=os.environ.get("BASE_URL", "https://app.foreverline.de"),
        db_path=os.environ.get("DB_PATH", "/data/app.db"),
        secure_cookies=os.environ.get("SECURE_COOKIES", "1") != "0",
        retention_days=int(os.environ.get("RETENTION_DAYS", "365")),
        bot_token=os.environ.get("DISCORD_BOT_TOKEN", "").strip(),
        bot_public_key=os.environ.get("DISCORD_PUBLIC_KEY", "").strip(),
        bot_lang=os.environ.get("BOT_LANG", "de").strip() or "de",
        recap_day=int(os.environ.get("RECAP_DAY", "6")),
        recap_hour=int(os.environ.get("RECAP_HOUR", "19")),
        sim_worker_key=os.environ.get("SIM_WORKER_KEY", "").strip(),
    )
