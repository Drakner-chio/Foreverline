#!/usr/bin/env python3
"""Builds the static Foreverline site into ./dist.

Reads addons.yml, pulls each addon's public files from GitHub
(docs/curseforge.md, media/icon-400.png, CHANGELOG.md, the TOC) and the
newest GitHub release, and renders one page per addon plus a start page.
All pictures are downloaded and served from foreverline.de itself, so a
visitor's browser never talks to a third party.

Usage:  python generator/generate.py [--out dist]
Env:    GITHUB_TOKEN (optional, for the releases API)
"""
from __future__ import annotations

import argparse
import hashlib
import html
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import markdown
import requests
import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
SITE_URL = "https://foreverline.de"
CHANGELOG_ENTRIES = 3
TIMEOUT = 30

session = requests.Session()
session.headers["User-Agent"] = "foreverline-site-builder"


class BuildError(Exception):
    pass


@dataclass
class Release:
    version: str
    date: str = ""
    url: str = ""


@dataclass
class Addon:
    name: str
    slug: str
    repo: str
    owner: str
    branch: str
    curseforge: int | None = None
    toc: str = ""
    links: list = field(default_factory=list)
    color: str = "#4fc3f7"
    notes: str = ""
    notes_de: str = ""
    description_html: str = ""
    changelog: list = field(default_factory=list)  # [{version, date, html}]
    release: Release | None = None

    @property
    def raw_base(self) -> str:
        return f"https://raw.githubusercontent.com/{self.owner}/{self.repo}/{self.branch}/"

    @property
    def github_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}"

    @property
    def curseforge_url(self) -> str:
        return f"https://www.curseforge.com/projects/{self.curseforge}" if self.curseforge else ""


# --------------------------------------------------------------------- fetch
def fetch(url: str, binary: bool = False, optional: bool = False):
    # GitHub now and then answers 429 or 5xx for a moment; that must not keep a changed page (privacy text) offline.
    for wait in (5, 20, 60, 0):
        r = session.get(url, timeout=TIMEOUT)
        if not wait or (r.status_code != 429 and r.status_code < 500):
            break
        time.sleep(wait)
    if r.status_code == 404 and optional:
        return None
    if r.status_code != 200:
        raise BuildError(f"{url}: HTTP {r.status_code}")
    return r.content if binary else r.text


def fetch_toc(a: Addon) -> str:
    name = a.toc or a.name
    for path in (f"{name}.toc", f"{name}/{name}.toc"):
        text = fetch(a.raw_base + path, optional=True)
        if text is not None:
            return text
    raise BuildError(f"{a.name}: no TOC found ({name}.toc)")


def parse_toc(a: Addon, toc: str) -> None:
    fields = {}
    for line in toc.splitlines():
        m = re.match(r"^##\s*([\w-]+)\s*:\s*(.*?)\s*$", line)
        if m:
            fields[m.group(1)] = m.group(2)
    m = re.search(r"\|c[fF]{2}([0-9a-fA-F]{6})", fields.get("Title", ""))
    if m:
        a.color = "#" + m.group(1).lower()
    a.notes = fields.get("Notes", "")
    a.notes_de = fields.get("Notes-deDE", "")


def parse_changelog(text: str) -> list[dict]:
    """Split CHANGELOG.md at '## ' headings; return the newest entries."""
    entries = []
    current = None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m and not line.startswith("###"):
            if current:
                entries.append(current)
            head = m.group(1)
            parts = re.split(r"\s+[–—-]\s+", head, maxsplit=1)
            version = parts[0].lstrip("vV")
            date = parts[1] if len(parts) > 1 else ""
            current = {"version": version, "date": date, "body": []}
        elif current is not None:
            current["body"].append(line)
    if current:
        entries.append(current)
    out = []
    for e in entries[:CHANGELOG_ENTRIES]:
        body = "\n".join(e["body"]).strip()
        out.append({"version": e["version"], "date": e["date"], "html": md(body)})
    return out


def latest_release(a: Addon) -> Release | None:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        r = session.get(
            f"https://api.github.com/repos/{a.owner}/{a.repo}/releases/latest",
            headers=headers, timeout=TIMEOUT,
        )
    except requests.RequestException as e:
        print(f"  ! {a.name}: releases API not reachable ({e})", file=sys.stderr)
        return None
    if r.status_code != 200:
        print(f"  ! {a.name}: releases API HTTP {r.status_code}", file=sys.stderr)
        return None
    j = r.json()
    return Release(
        version=(j.get("tag_name") or "").lstrip("vV"),
        date=(j.get("published_at") or "")[:10],
        url=j.get("html_url") or "",
    )


# ------------------------------------------------------------------ markdown
def md(text: str) -> str:
    return markdown.markdown(text, extensions=["extra", "sane_lists"], output_format="html")


IMG_SRC = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)(")', re.I)
IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)
EMPTY_P = re.compile(r"<p>\s*</p>")


def localize_images(a: Addon, body: str, out_dir: Path) -> str:
    """Download every picture the description uses and point to the local copy."""
    img_dir = out_dir / "img"
    seen: dict[str, str] = {}

    def drop_icon(tag: str) -> str:
        # The icon is already in the page header; don't show it twice.
        m = re.search(r'src="([^"]+)"', tag)
        return "" if m and m.group(1).endswith("media/icon-400.png") else tag

    body = IMG_TAG.sub(lambda m: drop_icon(m.group(0)), body)
    body = EMPTY_P.sub("", body)

    def repl(m: re.Match) -> str:
        url = html.unescape(m.group(2))
        if not url.startswith("http"):
            url = a.raw_base + url.lstrip("./")
        if url not in seen:
            name = Path(urlparse(url).path).name or "image"
            stem, ext = os.path.splitext(name)
            local = f"{stem}-{hashlib.sha1(url.encode()).hexdigest()[:6]}{ext}"
            img_dir.mkdir(parents=True, exist_ok=True)
            (img_dir / local).write_bytes(fetch(url, binary=True))
            seen[url] = f"img/{local}"
        return m.group(1) + seen[url] + m.group(3)

    body = IMG_SRC.sub(repl, body)
    # Lazy-load everything but the first picture (the banner).
    first = True

    def lazy(m: re.Match) -> str:
        nonlocal first
        tag = m.group(0)
        if first:
            first = False
            return tag
        return tag.replace("<img ", '<img loading="lazy" ', 1)

    return IMG_TAG.sub(lazy, body)


def external_links(body: str) -> str:
    return re.sub(
        r'<a href="(https?://[^"]+)"',
        r'<a href="\1" rel="noopener" target="_blank"',
        body,
    )


# --------------------------------------------------------------------- build
def load_config() -> tuple[dict, list[Addon]]:
    cfg = yaml.safe_load((ROOT / "addons.yml").read_text(encoding="utf-8"))
    owner, branch = cfg["owner"], cfg.get("branch", "main")
    addons = []
    for e in cfg["addons"]:
        addons.append(Addon(
            name=e["name"], slug=e["slug"], repo=e["repo"], owner=owner,
            branch=e.get("branch", branch), curseforge=e.get("curseforge"),
            toc=e.get("toc", ""), links=e.get("links", []),
        ))
    return cfg, addons


def build_addon(a: Addon, out: Path) -> None:
    print(f"- {a.name}")
    d = out / a.slug
    d.mkdir(parents=True, exist_ok=True)
    parse_toc(a, fetch_toc(a))
    (d / "icon.png").write_bytes(fetch(a.raw_base + "media/icon-400.png", binary=True))
    desc = fetch(a.raw_base + "docs/curseforge.md")
    a.description_html = external_links(localize_images(a, md(desc), d))
    cl = fetch(a.raw_base + "CHANGELOG.md", optional=True)
    a.changelog = parse_changelog(cl) if cl else []
    for e in a.changelog:
        e["html"] = external_links(e["html"])
    a.release = latest_release(a)
    if a.release is None and a.changelog:
        a.release = Release(version=a.changelog[0]["version"], date=a.changelog[0]["date"])


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:10]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "dist"))
    args = ap.parse_args()
    out = Path(args.out)

    cfg, addons = load_config()
    legal = yaml.safe_load((ROOT / "legal.yml").read_text(encoding="utf-8")) or {}
    legal["address"] = [l for l in (legal.get("address") or []) if str(l).strip()]
    legal["complete"] = bool(legal.get("publish") is True
                             and str(legal.get("name") or "").strip()
                             and legal["address"] and str(legal.get("email") or "").strip())
    if not legal["complete"]:
        print("  ! legal.yml not published or incomplete - imprint and privacy pages are not built", file=sys.stderr)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(SITE / "static", out / "static")

    # Per-addon accent colours go into a small stylesheet (no inline styles,
    # so the Content-Security-Policy can stay strict).
    for a in addons:
        build_addon(a, out)
    accents = "".join(f".a-{a.slug}{{--accent:{a.color}}}\n" for a in addons)
    (out / "static" / "accents.css").write_text(accents, encoding="utf-8")

    assets = {
        "css": file_hash(out / "static" / "site.css"),
        "accents": file_hash(out / "static" / "accents.css"),
    }
    env = Environment(
        loader=FileSystemLoader(SITE / "templates"),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True, lstrip_blocks=True,
    )
    common = {"addons": addons, "assets": assets, "site_url": SITE_URL, "legal": legal}

    pages = {"index.html": env.get_template("index.html").render(**common, page="home")}
    for a in addons:
        pages[f"{a.slug}/index.html"] = env.get_template("addon.html").render(
            **common, page=a.slug, addon=a)
    pages["404.html"] = env.get_template("404.html").render(**common, page="404")
    if legal["complete"]:
        for slug in ("impressum", "datenschutz"):
            pages[f"{slug}/index.html"] = env.get_template(f"{slug}.html").render(**common, page=slug)

    forbidden = [w.lower() for w in cfg.get("forbidden_words", [])]
    for path, text in pages.items():
        low = text.lower()
        for w in forbidden:
            if w in low:
                raise BuildError(f"forbidden word '{w}' found in {path}")
        (out / path).parent.mkdir(parents=True, exist_ok=True)
        (out / path).write_text(text, encoding="utf-8")

    urls = [f"{SITE_URL}/"] + [f"{SITE_URL}/{a.slug}/" for a in addons]
    if legal["complete"]:
        urls += [f"{SITE_URL}/impressum/", f"{SITE_URL}/datenschutz/"]
    (out / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{u}</loc></url>\n" for u in urls)
        + "</urlset>\n", encoding="utf-8")
    (out / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n", encoding="utf-8")

    print(f"Built {len(pages)} pages into {out}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BuildError as e:
        print(f"BUILD FAILED: {e}", file=sys.stderr)
        sys.exit(1)
