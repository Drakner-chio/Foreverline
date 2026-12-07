# Foreverline

The website **[foreverline.de](https://foreverline.de)** – one home for all my addons for
*World of Warcraft: Forever*.

The site builds itself from the addon repos. To add or remove an addon, edit
[`addons.yml`](addons.yml) – everything else is pulled from the addon's own repo:

| On the site | Comes from |
|---|---|
| Description, pictures | `docs/curseforge.md` (pictures are copied, never hot-linked) |
| Icon | `media/icon-400.png` |
| Short text, accent colour | TOC `## Notes`, colour of `## Title` |
| "What's new" | newest 3 entries of `CHANGELOG.md` |
| Latest version | newest GitHub release (falls back to the changelog) |

## How it gets online

1. A push here, a daily run or a manual run (*Actions → Build site → Run workflow*) starts
   [`build.yml`](.github/workflows/build.yml).
2. `generator/generate.py` writes the static site into `dist/`.
3. If anything changed, it is packed into a Caddy image and pushed to
   `ghcr.io/drakner-chio/foreverline:latest`.
4. The server checks every 15 minutes (`server/update.sh` via cron) and switches over.

Build locally:

```sh
pip install -r generator/requirements.txt
python generator/generate.py
python -m http.server -d dist 8000
```

## Server

Files for `/opt/foreverline/` on the server are in [`server/`](server/).

## Fonts

Space Grotesk and Inter, self-hosted, under the SIL Open Font License (see `site/static/fonts/`).

---

Foreverline is a fan project. It is not affiliated with or endorsed by Blizzard Entertainment.
World of Warcraft is a trademark of Blizzard Entertainment, Inc.
