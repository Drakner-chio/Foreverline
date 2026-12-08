# app.foreverline.de

Group tools behind a Discord login. First module: **Craftline** – who in the group can craft what,
and what the materials cost.

- Login: Discord OAuth2 (`identify guilds`); only members of `DISCORD_GUILD_ID` get in.
  For non-members nothing is stored.
- Data: SQLite in `/data/app.db`. Everything personal hangs off the Discord user and is deleted with
  it ("My data → Delete everything", or automatically after `RETENTION_DAYS` without upload).
- Upload: `POST /api/craftline/upload` with `Authorization: Bearer <upload key>` and the filtered
  `CraftlineDB` as JSON (format in `foreverline_app/craftline.py`). Only characters whose `account`
  equals the uploaded `account` are stored.
- No JavaScript, no third-party requests, strict CSP.

```sh
pip install -r app/requirements-dev.txt
cd app && python -m pytest
```

**Not live yet.** Before it goes online the privacy policy (`site/templates/datenschutz.html`)
must describe it and Alex must confirm – see `CLAUDE.md`. Go-live steps: `server/compose.yml` (service `app`)
and the commented block in `docker/Caddyfile`.
