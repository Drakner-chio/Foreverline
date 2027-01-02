"""The Foreverline Discord bot – without a gateway connection.

* Posts go out through Discord's REST API with the bot token.
* Slash commands come in as HTTP requests (Discord's "Interactions Endpoint URL",
  https://app.foreverline.de/discord/interactions), signed with Ed25519 and checked here.
* NameScore judge ranks become Discord roles (same names as the old NameScore bot, so existing
  roles are taken over).

What gets posted comes from comparing the data before and after an upload: new recipes, group
records, level milestones, new shared routes, NameScore rank-ups and new hall-of-fame entries.
Who switched "Don't mention me in Discord" off on /me is left out everywhere.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from . import craftline, craftlists, heatline, namescore, paceline

log = logging.getLogger("foreverline.bot")
API = "https://discord.com/api/v10"
ADDONS = ["namescore", "craftline", "paceline", "heatline", "gatherline"]
NO_PREVIEWS = 1 << 2          # message flag SUPPRESS_EMBEDS: no link previews of app pages
EPHEMERAL = 1 << 6
TZ = ZoneInfo("Europe/Berlin")

SCHEMA = """
CREATE TABLE IF NOT EXISTS bot_settings (
    key          TEXT PRIMARY KEY,
    value        TEXT
);
CREATE TABLE IF NOT EXISTS bot_quiet (               -- "don't mention me in Discord"
    discord_id   TEXT PRIMARY KEY REFERENCES users(discord_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS bot_ranks (               -- judge rank last given as role
    discord_id   TEXT PRIMARY KEY,                   -- kept after a deletion until the role is gone
    rank         INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    addon        TEXT NOT NULL,
    kind         TEXT NOT NULL,
    n            INTEGER NOT NULL DEFAULT 1,
    text         TEXT NOT NULL,
    created      INTEGER NOT NULL,
    state        INTEGER NOT NULL DEFAULT 0          -- 0 waiting, 1 posted, 2 no channel
);
CREATE TABLE IF NOT EXISTS bot_polls (               -- "Katze oder Freundin?" rounds (only vote totals)
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    channel      TEXT NOT NULL,
    message      TEXT NOT NULL,
    started      INTEGER NOT NULL,
    ends         INTEGER NOT NULL,
    cat          INTEGER,
    gf           INTEGER,
    done         INTEGER NOT NULL DEFAULT 0          -- 0 running, 1 counted, 2 message gone
);
"""

# ------------------------------------------------------------------ NameScore ranks (as in the addon)
STEPS = namescore.STEPS
RANK_NAMES = {
    "de": {
        "H": ["Namensspäher", "Grunzer der Grammatik", "Waffenträger der Silben", "Schlachtrufer der Rechtschreibung",
              "Rottenmeister der Nachnamen", "Steinwache der Spitznamen", "Blutwache der Wortspiele",
              "Zornbringer der Rufnamen", "Klingenmeister der Konsonanten", "Feldherr der Namen", "Sturmreiter der Lore",
              "Kriegsherr der Namensgebung", "Kriegsfürst des Wortwitzes", "Oberster Kriegsfürst der Namen"],
        "A": ["Namensgefreiter", "Fußknecht der Buchstaben", "Landsknecht der Silben", "Feldwebel der Rechtschreibung",
              "Fähnrich der Nachnamen", "Leutnant der Spitznamen", "Hauptmann der Wortspiele", "Kürassier der Rufnamen",
              "Ritter der Konsonanten", "Feldkommandant der Namen", "Rittmeister der Lore", "Marschall der Namensgebung",
              "Feldmarschall des Wortwitzes", "Großmarschall der Namen"],
    },
    "en": {"H": namescore.RANKS["H"], "A": namescore.RANKS["A"]},
}
TIERS = [(2, 0x9D9D9D, "📜"), (4, 0xFFFFFF, "🪶"), (7, 0x1EFF00, "🗡️"), (10, 0x0070DD, "🛡️"),
         (13, 0xA335EE, "⚔️"), (14, 0xFF8000, "👑")]
HOIST_FROM = 10
SCORE_COLOURS = [(9.5, 0xFF8000), (8.5, 0xA335EE), (7.0, 0x0070DD), (5.0, 0x1EFF00), (3.0, 0xFFFFFF), (0, 0x9D9D9D)]
QUALITY_DE = {"Legendary": "Legendär", "Epic": "Episch", "Rare": "Selten", "Uncommon": "Ungewöhnlich",
              "Common": "Gewöhnlich", "Junk": "Schrott"}
TAGS_DE = {"Funny": "Lustig", "Epic": "Episch", "Creative": "Kreativ", "Wordplay": "Wortspiel", "Lore": "Lore",
           "Classic": "Klassiker", "Cute": "Süß", "Cringe": "Cringe"}


def tier(rank: int) -> tuple[int, str]:
    for upto, colour, emoji in TIERS:
        if rank <= upto:
            return colour, emoji
    return TIERS[-1][1], TIERS[-1][2]


def rank_name(rank: int, faction: str | None, lang: str) -> str | None:
    if rank < 1:
        return None
    return RANK_NAMES.get(lang, RANK_NAMES["en"])["A" if faction == "A" else "H"][rank - 1]


def role_name(rank: int, faction: str | None, lang: str) -> str:
    return f"{tier(rank)[1]} {rank_name(rank, faction, lang)}"


def all_role_names(lang: str) -> set[str]:
    return {role_name(r, f, lang) for r in range(1, 15) for f in ("H", "A")}


# ------------------------------------------------------------------ texts
TEXT = {
    "de": {
        "rankup": "🎖️ {who} ist jetzt **{rank}**! ({n} Namen bewertet mit {char})",
        "fame_one": "✨ Neu in der Ruhmeshalle: **{name}** – **{q} {score:.1f}**{tags}",
        "fame_many": "✨ **{n} neue Einträge** in der Ruhmeshalle, darunter:",
        "recipe": "🔨 {who}: **{char}** kann jetzt **[{item}]({url})** herstellen{first}",
        "first": " – als Erste(r) in der Gruppe!",
        "day_title": "🔨 Neue Rezepte heute",
        "day_line": "• **{char}**{who}: {n} – {items}",
        "day_joined": "• 🧰 **{char}**{who} ist neu bei Craftline – Rezepte: {n}",
        "day_first": "⭐ = als Erste(r) in der Gruppe",
        "recipes": "🔨 {who}: **{char}** hat {n} neue Rezepte gelernt, darunter {items}",
        "joined_craft": "🧰 {who} ist mit **{char}** bei Craftline dabei – Rezepte: {n}",
        "record": "⏱️ Neuer Gruppenrekord bei **{label}**: **{char}** ({who}) in **{time}**{before}",
        "record_before": " – vorher {time} von {char}",
        "level": "🎉 **{char}** ({who}) hat Level **{level}** erreicht!",
        "route": "🌿 {who} teilt eine neue Route: **[{name}]({url})**{zone}",
        "routes": "🌿 {who} teilt {n} neue Routen, darunter {names}",
        "ns_week": "📅 Die Woche bei NameScore",
        "ns_votes": "**{n}** neue Stimmen · **{e}** neue Einträge in der Ruhmeshalle",
        "ns_best": "🏅 **Name der Woche:** {name} – {q} {score:.1f}{tags}",
        "ns_judge": "⚖️ **Fleißigster Richter:** {name} ({n} Stimmen)",
        "ns_tag": "🏷️ **Beliebtester Tag:** {tag}",
        "hl_week": "📅 Die Woche bei Heatline",
        "hl_line": "`{i}.` {who} – **{km} km**",
        "hl_total": "Zusammen **{km} km** in den letzten 7 Tagen.",
        "pl_week": "📅 Die Woche bei Paceline",
        "cl_week": "📅 Die Woche bei Craftline",
        "cl_sum": "**{n}** neue Rezepte in der Gruppe gelernt.",
        "gl_week": "📅 Die Woche bei Gatherline",
        "gl_sum": "**{n}** neue Routen geteilt.",
        "more": "… und {n} weitere",
        "not_found": "Keinen bewerteten Namen „{q}“ gefunden (oder noch zu wenige Stimmen).",
        "votes": "{n} Stimmen",
        "no_rank": "{who} hat noch keinen Richterrang.",
        "rank": "{icon} {who} – **{rank}** · {n} Namen bewertet{next}",
        "next": "\nNoch {missing} bis {name}",
        "top": "🏆 Die fleißigsten Richter",
        "empty": "Noch keine Daten.",
        "no_craft": "Niemand in der Gruppe kann „{q}“ herstellen – jedenfalls hat es noch keiner hochgeladen.",
        "craft_title": "Wer kann das herstellen?",
        "channel_set": "{addon}: Posts gehen jetzt in diesen Kanal.",
        "channel_off": "{addon}: keine Posts mehr.",
        "member_set": "Wer sich auf app.foreverline.de anmeldet, bekommt jetzt die Rolle <@&{role}>. "
                      "Alle bisherigen bekommen sie in den nächsten Sekunden.",
        "member_off": "Es wird keine Rolle mehr vergeben (die bisher vergebenen bleiben).",
        "quiet": "Du hast eingestellt, dass der Bot dich nicht erwähnt.",
        "unknown": "Das kenne ich nicht.",
        "week_quiet": "Diese Woche war es ruhig.",
        "list_new": "📋 Neue Sammelliste von {who}: **[{name}]({url})**{note}",
        "list_done": "🎉 Sammelliste **[{name}]({url})** ist komplett – alles da!",
        "lists_title": "📋 Sammellisten",
        "list_line": "{mark} **[{name}]({url})** – {have}/{want} Stück ({pct} %)",
        "list_head": "📋 **[{name}]({url})** – {have}/{want} Stück ({pct} %){rest}",
        "list_rest": " · Rest etwa {gold}",
        "list_item": "{mark} {have}/{qty} **{item}**{who}",
        "list_none": "Noch keine Sammellisten – anlegen in Craftline im Spiel („Lists“).",
        "list_unknown": "Keine Sammelliste „{q}“ gefunden.",
        "have_none": "„{q}“ steht auf keiner Sammelliste (gezählt wird nur, was auf einer Liste steht).",
        "have_nobody": "Niemand in der Gruppe hat **{item}** (laut letztem Upload).",
        "have_title": "🎒 Wer hat **{item}**? Zusammen **{n}**",
        "cl_lists_week": "Offene Sammellisten:",
        "imported": "📥 Sammelliste **{name}** eingelesen (Version {v}, {n} Items). Mit der Foreverline-App kommt sie "
                    "beim nächsten Abgleich von selbst in Craftline. Ohne App: in Craftline unter „Als Text "
                    "importieren/teilen“ einfügen:",
        "import_same": "📥 Sammelliste **{name}** ist schon so eingelesen (Version {v}). Zum Einfügen in Craftline:",
        "import_bad": "Konnte die Liste nicht lesen: {err}",
        "import_need": "Bitte den Listentext oder eine .txt-Datei angeben.",
        "import_long": "(Die Einzeile ist zu lang für Discord – mit der Foreverline-App kommt die Liste trotzdem ins Spiel.)",
        "cd_ready": "⏰ Deine Abklingzeit ist bereit: {items}",
        "cd_item": "**{name}** ({char})",
        "cd_mine_title": "⏳ Deine Berufs-Abklingzeiten",
        "cd_all_title": "⏳ Berufs-Abklingzeiten der Gruppe",
        "cd_line": "{mark} **{name}** – {char}{who}: {when}",
        "cd_ready_now": "bereit",
        "cd_in": "in {w}",
        "cd_none": "Keine Berufs-Abklingzeiten bekannt. Craftline lernt sie, wenn der Beruf auf dem Charakter einmal "
                   "offen war; hochgeladen werden sie mit der Foreverline-App.",
        "cd_none_all": "Noch keine Berufs-Abklingzeiten in der Gruppe bekannt.",
        "cd_on": "Du bekommst eine Direktnachricht, wenn eine deiner Abklingzeiten bereit ist.",
        "cd_off": "Keine Direktnachrichten mehr zu deinen Abklingzeiten. Wieder an: /cd notify on",
        "cd_nouser": "Du bist auf app.foreverline.de noch nicht angemeldet.",
        "cd_footer": "Abschalten: /cd notify off",
        "sim_ready": "🎯 Simline ist fertig: {chars}\nIm Spiel `/reload`, dann `/simline`. Oder hier: {url}",
        "sim_footer": "Abschalten: /sim notify off",
        "sim_none": "Von dir liegt noch nichts vor. So geht es los: {url}",
        "sim_unknown": "Keinen deiner Charaktere mit „{q}“ gefunden.",
        "sim_wait": "⏳ wird gerade simuliert",
        "sim_fail": "⚠️ die letzte Sim hat nicht geklappt",
        "sim_est": "geschätzt",
        "sim_tank": "{t} Bedrohung/s, {h} Leben",
        "sim_boss": "Ini-Boss",
        "sim_pack": "Ini-Cleave",
        "sim_up": "bestes Upgrade: {item} (+{g:.1f} %){src}",
        "sim_on": "Du bekommst eine Direktnachricht, wenn eine Sim fertig ist.",
        "sim_off": "Keine Direktnachrichten mehr zu deinen Sims.",
    },
    "en": {
        "rankup": "🎖️ {who} is now **{rank}**! ({n} names rated with {char})",
        "fame_one": "✨ New in the hall of fame: **{name}** – **{q} {score:.1f}**{tags}",
        "fame_many": "✨ **{n} new entries** in the hall of fame, among them:",
        "recipe": "🔨 {who}: **{char}** can now craft **[{item}]({url})**{first}",
        "first": " – first in the group!",
        "day_title": "🔨 New recipes today",
        "day_line": "• **{char}**{who}: {n} – {items}",
        "day_joined": "• 🧰 **{char}**{who} joined Craftline – recipes: {n}",
        "day_first": "⭐ = first in the group",
        "recipes": "🔨 {who}: **{char}** learned {n} new recipes, among them {items}",
        "joined_craft": "🧰 {who} joined Craftline with **{char}** – recipes: {n}",
        "record": "⏱️ New group record for **{label}**: **{char}** ({who}) in **{time}**{before}",
        "record_before": " – was {time} by {char}",
        "level": "🎉 **{char}** ({who}) reached level **{level}**!",
        "route": "🌿 {who} shares a new route: **[{name}]({url})**{zone}",
        "routes": "🌿 {who} shares {n} new routes, among them {names}",
        "ns_week": "📅 The week at NameScore",
        "ns_votes": "**{n}** new votes · **{e}** new entries in the hall of fame",
        "ns_best": "🏅 **Name of the week:** {name} – {q} {score:.1f}{tags}",
        "ns_judge": "⚖️ **Busiest judge:** {name} ({n} votes)",
        "ns_tag": "🏷️ **Favourite tag:** {tag}",
        "hl_week": "📅 The week at Heatline",
        "hl_line": "`{i}.` {who} – **{km} km**",
        "hl_total": "Together **{km} km** in the last 7 days.",
        "pl_week": "📅 The week at Paceline",
        "cl_week": "📅 The week at Craftline",
        "cl_sum": "**{n}** new recipes learned in the group.",
        "gl_week": "📅 The week at Gatherline",
        "gl_sum": "**{n}** new routes shared.",
        "more": "… and {n} more",
        "not_found": "No rated name \"{q}\" found (or too few votes yet).",
        "votes": "{n} votes",
        "no_rank": "{who} has no judge rank yet.",
        "rank": "{icon} {who} – **{rank}** · {n} names rated{next}",
        "next": "\n{missing} more to {name}",
        "top": "🏆 Top judges",
        "empty": "No data yet.",
        "no_craft": "Nobody in the group can craft \"{q}\" – at least nobody uploaded it yet.",
        "craft_title": "Who can craft this?",
        "channel_set": "{addon}: posts now go to this channel.",
        "channel_off": "{addon}: no more posts.",
        "member_set": "Everyone who logs in on app.foreverline.de now gets <@&{role}>. "
                      "Everyone so far gets it in the next seconds.",
        "member_off": "No role is given any more (roles already given stay).",
        "quiet": "You asked the bot not to mention you.",
        "unknown": "I don't know that one.",
        "week_quiet": "A quiet week.",
        "list_new": "📋 New collection list by {who}: **[{name}]({url})**{note}",
        "list_done": "🎉 Collection list **[{name}]({url})** is complete – everything is there!",
        "lists_title": "📋 Collection lists",
        "list_line": "{mark} **[{name}]({url})** – {have}/{want} pieces ({pct} %)",
        "list_head": "📋 **[{name}]({url})** – {have}/{want} pieces ({pct} %){rest}",
        "list_rest": " · the rest costs about {gold}",
        "list_item": "{mark} {have}/{qty} **{item}**{who}",
        "list_none": "No collection lists yet – make one in Craftline in the game (\"Lists\").",
        "list_unknown": "No collection list \"{q}\" found.",
        "have_none": "\"{q}\" is on no collection list (only listed items are counted).",
        "have_nobody": "Nobody in the group has **{item}** (as of the last upload).",
        "have_title": "🎒 Who has **{item}**? Together **{n}**",
        "cl_lists_week": "Open collection lists:",
        "imported": "📥 Collection list **{name}** read in (version {v}, {n} items). With the Foreverline app it comes "
                    "into Craftline at the next sync. Without the app: paste it in Craftline under \"Import/share as "
                    "text\":",
        "import_same": "📥 Collection list **{name}** is already read in like this (version {v}). To paste in Craftline:",
        "import_bad": "Could not read the list: {err}",
        "import_need": "Please give the list text or a .txt file.",
        "import_long": "(The one-liner is too long for Discord – with the Foreverline app the list still comes into the game.)",
        "cd_ready": "⏰ Your cooldown is ready: {items}",
        "cd_item": "**{name}** ({char})",
        "cd_mine_title": "⏳ Your profession cooldowns",
        "cd_all_title": "⏳ The group's profession cooldowns",
        "cd_line": "{mark} **{name}** – {char}{who}: {when}",
        "cd_ready_now": "ready",
        "cd_in": "in {w}",
        "cd_none": "No profession cooldowns known. Craftline learns them once the profession was open on the "
                   "character; the Foreverline app uploads them.",
        "cd_none_all": "No profession cooldowns known in the group yet.",
        "cd_on": "You get a direct message when one of your cooldowns is ready.",
        "cd_off": "No more direct messages about your cooldowns. Back on: /cd notify on",
        "cd_nouser": "You haven't logged in on app.foreverline.de yet.",
        "cd_footer": "Turn off: /cd notify off",
        "sim_ready": "🎯 Simline is done: {chars}\nIn the game `/reload`, then `/simline`. Or here: {url}",
        "sim_footer": "Turn off: /sim notify off",
        "sim_none": "There is nothing from you yet. How to start: {url}",
        "sim_unknown": "None of your characters matches “{q}”.",
        "sim_wait": "⏳ being simmed right now",
        "sim_fail": "⚠️ the last sim did not work",
        "sim_est": "estimated",
        "sim_tank": "{t} threat/s, {h} health",
        "sim_boss": "dungeon boss",
        "sim_pack": "dungeon cleave",
        "sim_up": "best upgrade: {item} (+{g:.1f} %){src}",
        "sim_on": "You get a direct message when a sim is done.",
        "sim_off": "No more direct messages about your sims.",
    },
}

# ------------------------------------------------------------------ addon cards (/foreverline info)
SITE = "https://foreverline.de"
INFO = {
    "namescore": {"name": "NameScore", "cf": 1788050, "wago": "https://addons.wago.io/addons/QKyqVaK7",
                  "web": ("/namescore", "Hall of fame", "Ruhmeshalle"), "data": True,
                  "cmds": "/namescore name · rank · top · week",
                  "en": "Rate player, guild and pet names – community score in the tooltip.",
                  "de": "Spieler-, Gilden- und Begleiternamen bewerten – der Score der Community steht im Tooltip."},
    "craftline": {"name": "Craftline", "cf": 1854141, "web": ("/craftline", "Open the shop", "Shop öffnen"),
                  "data": True, "cmds": "/craft <Item> · /list show · /list import · /have <Item>",
                  "en": "A shop for your group's professions: every recipe the group can craft, with auction "
                        "prices, orders, collection lists and a seller page.",
                  "de": "Ein Shop für die Berufe der Gruppe: jedes Rezept, das jemand herstellen kann, mit "
                        "Auktionspreisen, Bestellungen, Sammellisten und Verkäuferseite."},
    "paceline": {"name": "Paceline", "cf": 1852125, "web": ("/paceline", "Leaderboards", "Bestenlisten"),
                 "data": True,
                 "en": "Leveling splits per RestedXP guide: race your best times or a friend's ghost, live time delta "
                       "and XP/h.",
                 "de": "Leveling-Splits pro RestedXP-Guide: gegen die eigene Bestzeit oder den Ghost eines Freundes, "
                       "mit Live-Zeitabstand und EP/h."},
    "heatline": {"name": "Heatline", "cf": 1842566, "web": ("/heatline", "Heatmaps", "Heatmaps"), "data": True,
                 "en": "Your own heatmap: everywhere your character has been, on the world map – with activities "
                       "and statistics.",
                 "de": "Deine eigene Heatmap: überall, wo dein Charakter war, auf der Weltkarte – mit Aktivitäten "
                       "und Statistik."},
    "gatherline": {"name": "Gatherline", "cf": 1802518, "web": ("/routes", "Shared routes", "Geteilte Routen"),
                   "data": True,
                   "en": "Gathering routes over the real ground, and a guide round them.",
                   "de": "Sammelrouten über echte Laufwege – und eine Führung, die dich herumbringt."},
    "gearshare": {"name": "GearShare", "cf": 1804590, "web": ("/gearshare", "Wish lists & drops",
                                                              "Wunschlisten & Drops"), "data": True,
                  "en": "Who in your group gets the biggest upgrade from a drop – everyone rates it with their own Pawn.",
                  "de": "Wem in der Gruppe ein Drop das größte Upgrade bringt – jeder bewertet mit seinem eigenen Pawn."},
    "syncline": {"name": "Syncline", "cf": 1833016,
                 "en": "Keeps your group in the same RestedXP guide: the group leader picks, everyone follows.",
                 "de": "Hält die Gruppe im selben RestedXP-Guide: Der Gruppenleiter wählt, alle folgen."},
    "sideline": {"name": "Sideline", "cf": 1846843,
                 "en": "Fills RestedXP guide gaps with side quests, catches up skipped quest chains, checks your bags.",
                 "de": "Füllt Lücken in RestedXP-Guides mit Nebenquests, holt übersprungene Questreihen nach und "
                       "prüft deine Taschen."},
    # Not on CurseForge: the Foreverline app installs it (tick in the app), source on GitHub.
    "simline": {"name": "Simline", "repo": "https://github.com/Drakner-chio/Simline", "icon": "/static/simline.png",
                "web": ("/simline", "Your best sets", "Deine besten Sets"), "data": True, "app_only": True,
                "cmds": "/sim show [character] · /sim notify on|off",
                "en": "Sims your best gear sets from bags and bank – every class and spec, computed on our own "
                      "server with WoWSims (healers and characters below 60 by stat weights). Equip a set in the "
                      "game with one click; only you see your results.",
                "de": "Rechnet deine besten Ausrüstungs-Sets aus Taschen und Bank – für jede Klasse und Skillung, "
                      "auf unserem eigenen Server mit WoWSims (Heiler und Charaktere unter 60 nach Stat-Gewichten). "
                      "Im Spiel mit einem Klick anlegen; deine Ergebnisse siehst nur du."},
}
INFO_TEXT = {
    "de": {"web": "🌐 Auf app.foreverline.de", "addon": "📦 Addon", "join": "⚙️ Mitmachen", "cmds": "🤖 Befehle",
           "page": "Addon-Seite", "app_only": "In der Foreverline-App das Häkchen „Install the Simline addon“ setzen",
           "join_text": "[Foreverline-App]({base}/me) installieren – sie lädt nur deine eigenen "
                                               "Daten hoch. Anleitung unter *Meine Daten*.",
           "posted": "Karte für {addon} gepostet und angepinnt.", "updated": "Karte für {addon} aktualisiert.",
           "pin_failed": " (Anpinnen ging nicht – fehlt dem Bot das Recht „Nachrichten anheften“?)",
           "post_failed": "Konnte hier nicht posten – der Bot braucht in diesem Kanal „Nachrichten senden“ und „Links einbetten“."},
    "en": {"web": "🌐 On app.foreverline.de", "addon": "📦 Addon", "join": "⚙️ Join in", "cmds": "🤖 Commands",
           "page": "Addon page", "app_only": "Tick “Install the Simline addon” in the Foreverline app",
           "join_text": "Install the [Foreverline app]({base}/me) – it only uploads your own data. "
                                              "How-to under *My data*.",
           "posted": "Card for {addon} posted and pinned.", "updated": "Card for {addon} updated.",
           "pin_failed": " (pinning failed – does the bot have “Pin Messages”?)",
           "post_failed": "Could not post here – the bot needs “Send Messages” and “Embed Links” in this channel."},
}

COMMANDS = [
    {"name": "namescore", "description": "NameScore: scores and judge ranks", "options": [
        {"type": 1, "name": "name", "description": "Look up the score of a player, guild or pet",
         "options": [{"type": 3, "name": "name", "description": "Name as in the game", "required": True}]},
        {"type": 1, "name": "rank", "description": "Judge rank of you or another member",
         "options": [{"type": 6, "name": "member", "description": "Member (default: you)"}]},
        {"type": 1, "name": "top", "description": "The judges who rated the most names"},
        {"type": 1, "name": "week", "description": "The NameScore week"},
    ]},
    {"name": "craft", "description": "Craftline: who in the group can craft an item?", "options": [
        {"type": 3, "name": "item", "description": "Item or recipe name (part of it is enough)", "required": True,
         "autocomplete": True}]},
    {"name": "list", "description": "Craftline collection lists", "options": [
        {"type": 1, "name": "show", "description": "All lists, or one with what is still missing and who has what",
         "options": [{"type": 3, "name": "name", "description": "Which list (empty: all lists)", "autocomplete": True}]},
        {"type": 1, "name": "import", "description": "Read in a list (Craftline list text) – it comes into the game",
         "options": [{"type": 3, "name": "text", "description": "The list text (lines may be separated by ;)"},
                     {"type": 11, "name": "file", "description": "…or the list as a .txt file"}]}]},
    {"name": "have", "description": "Craftline: who in the group has an item from a collection list?", "options": [
        {"type": 3, "name": "item", "description": "Item on a list", "required": True, "autocomplete": True}]},
    {"name": "cd", "description": "Craftline: profession cooldowns (Transmute, Mooncloth …)", "options": [
        {"type": 1, "name": "mine", "description": "Your own cooldowns"},
        {"type": 1, "name": "all", "description": "Who in the group has what ready (handy for orders)"},
        {"type": 1, "name": "notify", "description": "Direct message when one of your cooldowns is ready",
         "options": [{"type": 3, "name": "state", "description": "on or off", "required": True,
                      "choices": [{"name": "on", "value": "on"}, {"name": "off", "value": "off"}]}]}]},
    {"name": "sim", "description": "Simline: your best gear sets (only you see the answer)", "options": [
        {"type": 1, "name": "show", "description": "The best sets of your characters",
         "options": [{"type": 3, "name": "character", "description": "Which character (empty: the newest)",
                      "autocomplete": True}]},
        {"type": 1, "name": "notify", "description": "Direct message when a sim is done",
         "options": [{"type": 3, "name": "state", "description": "on or off", "required": True,
                      "choices": [{"name": "on", "value": "on"}, {"name": "off", "value": "off"}]}]}]},
    {"name": "katze", "description": "Katze oder Freundin? Startet eine neue Abstimmung",
     "options": [{"type": 4, "name": "minuten", "description": "Wie lange abgestimmt wird (Standard 2 Minuten)",
                  "min_value": 1, "max_value": 10080}]},
    {"name": "foreverline", "description": "Foreverline bot settings", "default_member_permissions": str(1 << 5),
     "options": [{"type": 1, "name": "channel", "description": "Admin: post an addon's news in this channel",
                  "options": [{"type": 3, "name": "addon", "description": "Which addon", "required": True,
                               "choices": [{"name": a, "value": a} for a in ADDONS + ["all", "katze"]]},
                              {"type": 5, "name": "off", "description": "Stop posting for this addon"}]},
                 {"type": 1, "name": "info", "description": "Admin: post (or update) an addon's card here and pin it",
                  "options": [{"type": 3, "name": "addon", "description": "Which addon", "required": True,
                               "choices": [{"name": INFO[a]["name"], "value": a} for a in INFO]}]},
                 {"type": 1, "name": "memberrole",
                  "description": "Admin: give this role to everyone who logs in on app.foreverline.de",
                  "options": [{"type": 8, "name": "role", "description": "The role (e.g. one that unlocks the addon channels)"},
                              {"type": 5, "name": "off", "description": "Stop giving a role"}]}]},
]


def verify(public_key: str, signature: str, timestamp: str, body: bytes) -> bool:
    """Discord signs every interaction; anything that doesn't check out is refused."""
    try:
        from nacl.exceptions import BadSignatureError
        from nacl.signing import VerifyKey
        VerifyKey(bytes.fromhex(public_key)).verify(timestamp.encode() + body, bytes.fromhex(signature))
        return True
    except (BadSignatureError, ValueError, TypeError):
        return False


def fmt_time(sec) -> str:
    sec = int(sec or 0)
    h, rest = divmod(sec, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class Bot:
    def __init__(self, con, token: str, app_id: str, guild_id: str, public_key: str, base_url: str,
                 lang: str = "de", recap_day: int = 6, recap_hour: int = 19,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.con, self.token, self.app_id, self.guild = con, token, app_id, guild_id
        self.public_key, self.base = public_key, base_url.rstrip("/")
        self.lang = lang if lang in TEXT else "en"
        self.T = TEXT[self.lang]
        self.recap_day, self.recap_hour = recap_day, recap_hour
        self.daily_hour = 20          # daily Craftline report (new recipes), Europe/Berlin
        self.transport = transport
        self.lock = asyncio.Lock()
        self.members_due = True       # give the member role to everyone once after start / a change
        self.lists_live = False       # Craftline collection lists (set by the app)
        self.import_live = False      # /list import and per-player lists
        self.cds_live = False         # profession cooldowns: DMs and /cd
        self.sim_live = False         # Simline: DMs and /sim
        self.todo: list = []          # work a slash command started (posting a card)
        self.todo_token: str | None = None
        con.executescript(SCHEMA)

    # ------------------------------------------------------------ settings, people
    def get(self, key: str) -> str | None:
        r = self.con.execute("SELECT value FROM bot_settings WHERE key = ?", (key,)).fetchone()
        return r["value"] if r else None

    def set(self, key: str, value: str | None) -> None:
        if value is None:
            self.con.execute("DELETE FROM bot_settings WHERE key = ?", (key,))
        else:
            self.con.execute("INSERT OR REPLACE INTO bot_settings (key, value) VALUES (?, ?)", (key, value))

    def channel(self, addon: str) -> str | None:
        return self.get(f"channel:{addon}") or self.get("channel:all")

    def quiet(self, uid: str) -> bool:
        return self.con.execute("SELECT 1 FROM bot_quiet WHERE discord_id = ?", (uid,)).fetchone() is not None

    def quiet_ids(self) -> set[str]:
        return {r[0] for r in self.con.execute("SELECT discord_id FROM bot_quiet")}

    def who(self, uid: str) -> str:
        return f"<@{uid}>"

    def event(self, addon: str, kind: str, text: str, n: int = 1, state: int = 0) -> None:
        self.con.execute("INSERT INTO bot_events (addon, kind, n, text, created, state) VALUES (?, ?, ?, ?, ?, ?)",
                         (addon, kind, n, text, int(time.time()), state))

    def daily_craftline(self) -> str | None:
        """Today's new recipes, one line per character (collected events, state 3)."""
        T = self.T
        rows = list(self.con.execute("SELECT id, text FROM bot_events WHERE state = 3 AND kind = 'recipe' ORDER BY id"))
        per: dict[tuple, dict] = {}
        for r in rows:
            try:
                d = json.loads(r["text"])
            except ValueError:
                continue
            e = per.setdefault((d["uid"], d["char"]), {"uid": d["uid"], "char": d["char"], "joined": False, "items": []})
            e["joined"] = e["joined"] or d.get("joined", False)
            for title, first in d["items"]:
                if title not in [i[0] for i in e["items"]]:
                    e["items"].append([title, first])
        if not per:
            return None
        quiet = self.quiet_ids()
        lines = [f"**{T['day_title']}**"]
        for e in per.values():
            who = "" if e["uid"] in quiet else f" ({self.who(e['uid'])})"
            if e["joined"]:
                lines.append(T["day_joined"].format(char=e["char"], who=who, n=len(e["items"])))
                continue
            shown = [f"{t}{' ⭐' if first else ''}" for t, first in e["items"][:8]]
            more = f" {T['more'].format(n=len(e['items']) - 8)}" if len(e["items"]) > 8 else ""
            lines.append(T["day_line"].format(char=e["char"], who=who, n=len(e["items"]),
                                              items=", ".join(shown) + more))
        if any(first for e in per.values() for _, first in e["items"] if not e["joined"]):
            lines.append(T["day_first"])
        return "\n".join(lines)[:2000]

    def due_day(self, now: datetime | None = None) -> str | None:
        now = now or datetime.now(TZ)
        if self.daily_hour < 0 or now.hour < self.daily_hour:
            return None
        day = now.strftime("%Y-%m-%d")
        return None if self.get("daily_day") == day else day

    # ------------------------------------------------------------ before / after an upload
    def snapshot(self, module: str, uid: str):
        con = self.con
        if module == "craftline":
            mine = {(r[0], r[1]) for r in con.execute("""
                SELECT cr.char_name, cr.recipe_key FROM char_recipes cr JOIN chars c ON c.name = cr.char_name
                  JOIN wow_accounts a ON a.account_id = c.account_id WHERE a.discord_id = ?""", (uid,))}
            return {"mine": mine, "chars": {c for c, _ in mine},
                    "known": {r[0] for r in con.execute("SELECT DISTINCT recipe_key FROM char_recipes")},
                    "lists": {l["id"]: l["done"] for l in craftlists.lists(con)} if self.lists_live else {}}
        if module == "namescore":
            return {"fame": {s["key"] for s in namescore.scores(con)}}
        if module == "paceline":
            return {"best": self._pl_best(), "levels": self._pl_levels(uid)}
        if module == "gatherline":
            return {(r[0], r[1]) for r in con.execute("SELECT src, uid FROM gl_routes WHERE discord_id = ?", (uid,))}
        return None

    def after_upload(self, module: str, uid: str, snap) -> bool:
        """Records what's new. Returns True if the judge rank roles should be checked."""
        try:
            if module == "namescore":
                self._ns_after(snap)
                return True
            if module == "craftline" and self.lists_live:
                self._lists_after(uid, snap)
            if self.quiet(uid):
                return False
            if module == "craftline":
                self._cl_after(uid, snap)
            elif module == "paceline":
                self._pl_after(uid, snap)
            elif module == "gatherline":
                self._gl_after(uid, snap)
        except Exception as e:  # noqa: BLE001 – a post must never break an upload
            log.warning("bot: %s after upload failed: %s", module, e)
        return False

    def _ns_after(self, snap) -> None:
        T = self.T
        new = [s for s in namescore.scores(self.con) if s["key"] not in snap["fame"]]
        if not new:
            return

        def line(s):
            q = QUALITY_DE.get(s["quality_name"], s["quality_name"]) if self.lang == "de" else s["quality_name"]
            tags = s["tags"][:2]
            if self.lang == "de":
                tags = [TAGS_DE.get(t, t) for t in tags]
            return T["fame_one"].format(name=s["label"], q=q, score=s["score"],
                                        tags=(" · " + ", ".join(tags)) if tags else "")
        if len(new) <= 3:
            for s in new:
                self.event("namescore", "fame", line(s))
        else:
            text = "\n".join([T["fame_many"].format(n=len(new))] + ["• " + line(s)[2:] for s in new[:3]])
            self.event("namescore", "fame", text, n=len(new))

    def _cl_after(self, uid: str, snap) -> None:
        T, con = self.T, self.con
        after = self.snapshot("craftline", uid)
        new = sorted(after["mine"] - snap["mine"])
        if not new:
            return
        by_char: dict[str, list[str]] = {}
        for char, key in new:
            by_char.setdefault(char, []).append(key)

        def title(key):
            r = con.execute("""SELECT r.key, r.name, i.name AS item_name FROM recipes r
                                 LEFT JOIN items i ON i.id = r.item WHERE r.key = ?""", (key,)).fetchone()
            return craftline.recipe_title(r) if r else key

        # not posted right away: collected for the daily Craftline report (state 3)
        for char, keys in by_char.items():
            data = {"uid": uid, "char": char.split("-")[0], "joined": char not in snap["chars"],
                    "items": [[title(k), k not in snap["known"]] for k in keys]}
            self.event("craftline", "recipe", json.dumps(data, ensure_ascii=False), n=len(keys), state=3)

    def list_url(self, lid: str) -> str:
        return f"{self.base}/craftline/list/{quote(lid, safe='')}"

    def _lists_after(self, uid: str, snap) -> None:
        """New lists (made by the uploader) and lists that just became complete – done even when quiet."""
        T, quiet = self.T, self.quiet(uid)
        for l in craftlists.lists(self.con):
            before = snap["lists"].get(l["id"])
            if before is None and l["by_id"] == uid:
                who = l["by"] if quiet else self.who(uid)
                self.event("craftline", "list", T["list_new"].format(
                    who=who, name=l["name"], url=self.list_url(l["id"]), note=f" – {l['note']}" if l["note"] else ""))
            elif before is False and l["done"]:
                self.event("craftline", "list", T["list_done"].format(name=l["name"], url=self.list_url(l["id"])))

    def _pl_best(self) -> dict:
        best: dict[str, dict] = {}
        for s in paceline._done_segs(self.con):  # noqa: SLF001
            k = paceline.board_key(s)
            if k not in best or s["time"] < best[k]["time"]:
                best[k] = {"time": s["time"], "uid": s["discord_id"], "char": s["char"],
                           "label": s["label"] or s["rxp"] or s["key"]}
        return best

    def _pl_levels(self, uid: str) -> dict:
        return {r["char"]: r["level"] or 0 for r in self.con.execute("""
            SELECT r.char, MAX(r.level) AS level FROM pl_runs r JOIN pl_accounts a USING (account)
             WHERE a.discord_id = ? AND r.suspicious IS NULL GROUP BY r.char""", (uid,))}

    def _pl_after(self, uid: str, snap) -> None:
        T = self.T
        quiet = self.quiet_ids()
        for k, b in self._pl_best().items():
            old = snap["best"].get(k)
            if b["uid"] != uid or not old or b["time"] >= old["time"]:
                continue
            before = "" if old["uid"] in quiet else T["record_before"].format(time=fmt_time(old["time"]),
                                                                               char=old["char"])
            self.event("paceline", "record", T["record"].format(label=b["label"], char=b["char"], who=self.who(uid),
                                                                time=fmt_time(b["time"]), before=before))
        for char, level in self._pl_levels(uid).items():
            old = snap["levels"].get(char)
            if old is None:
                continue
            hit = [lv for lv in range(old + 1, level + 1) if lv % 10 == 0 or lv == 60]
            if hit:
                self.event("paceline", "level", T["level"].format(char=char, who=self.who(uid), level=max(hit)))

    def _gl_after(self, uid: str, snap) -> None:
        T = self.T
        rows = [dict(r) for r in self.con.execute(
            "SELECT src, uid, name, zone FROM gl_routes WHERE discord_id = ? ORDER BY name", (uid,))]
        new = [r for r in rows if (r["src"], r["uid"]) not in snap]
        if not new:
            return
        if len(new) <= 2:
            for r in new:
                self.event("gatherline", "route", T["route"].format(
                    who=self.who(uid), name=r["name"] or "Route", url=f"{self.base}/routes/{uid}-{r['src']}-{r['uid']}",
                    zone=f" ({r['zone']})" if r["zone"] else ""))
        else:
            names = ", ".join(f"**{r['name'] or 'Route'}**" for r in new[:3])
            self.event("gatherline", "route", T["routes"].format(who=self.who(uid), n=len(new), names=names),
                       n=len(new))

    # ------------------------------------------------------------ weekly
    def weekly(self, addon: str) -> str | None:
        T, con = self.T, self.con
        since = int(time.time()) - 7 * 86400
        quiet = self.quiet_ids()
        if addon == "namescore":
            w = namescore.week(con)
            if not w["votes"]:
                return None
            lines = [f"**{T['ns_week']}**", T["ns_votes"].format(n=w["votes"], e=len(w["new_in_fame"]))]
            b = w["name_of_week"]
            if b:
                q = QUALITY_DE.get(b["quality_name"], b["quality_name"]) if self.lang == "de" else b["quality_name"]
                tags = [TAGS_DE.get(t, t) if self.lang == "de" else t for t in b["tags"][:2]]
                lines.append(T["ns_best"].format(name=f"**{b['label']}**", q=q, score=b["score"],
                                                 tags=(" · " + ", ".join(tags)) if tags else ""))
            if w["busiest"]:
                lines.append(T["ns_judge"].format(name=f"**{w['busiest']['name']}**", n=w["busiest"]["n"]))
            if w["tag"]:
                lines.append(T["ns_tag"].format(tag=TAGS_DE.get(w["tag"], w["tag"]) if self.lang == "de" else w["tag"]))
            return "\n".join(lines)
        if addon == "heatline":
            people = [p for p in heatline.overview(con)["people"] if p["week"] > 0]
            if not people:
                return None
            lines = [f"**{T['hl_week']}**"]
            shown = [p for p in people if p["discord_id"] not in quiet][:5]
            for i, p in enumerate(shown, 1):
                lines.append(T["hl_line"].format(i=i, who=self.who(p["discord_id"]), km=heatline.km(p["week"])))
            lines.append(T["hl_total"].format(km=heatline.km(sum(p["week"] for p in people))))
            return "\n".join(lines)
        evs = [dict(r) for r in con.execute(
            "SELECT kind, n, text FROM bot_events WHERE addon = ? AND created >= ? ORDER BY id", (addon, since))]
        if addon == "paceline":
            recs = [e["text"] for e in evs if e["kind"] in ("record", "level")]
            if not recs:
                return None
            more = T["more"].format(n=len(recs) - 8) if len(recs) > 8 else None
            return "\n".join([f"**{T['pl_week']}**"] + recs[:8] + ([more] if more else []))
        if addon == "craftline":
            n = sum(e["n"] for e in evs if e["kind"] == "recipe")
            lines = [T["cl_sum"].format(n=n)] if n else []
            open_lists = [l for l in craftlists.lists(con) if not l["done"]] if self.lists_live else []
            if open_lists:
                lines.append(T["cl_lists_week"])
                lines += ["• " + T["list_line"].format(mark="", name=l["name"], url=self.list_url(l["id"]),
                                                       have=l["have"], want=l["want"], pct=l["pct"]).strip()
                          for l in open_lists[:5]]
            return f"**{T['cl_week']}**\n" + "\n".join(lines) if lines else None
        if addon == "gatherline":
            n = sum(e["n"] for e in evs if e["kind"] == "route")
            return f"**{T['gl_week']}**\n" + T["gl_sum"].format(n=n) if n else None
        return None

    def due_week(self, now: datetime | None = None) -> str | None:
        now = now or datetime.now(TZ)
        if self.recap_day < 0 or now.weekday() != self.recap_day or now.hour < self.recap_hour:
            return None
        week = now.strftime("%G-%V")
        return None if self.get("recap_week") == week else week

    # ------------------------------------------------------------ Discord REST
    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=API, timeout=20, transport=self.transport,
                                 headers={"Authorization": f"Bot {self.token}",
                                          "User-Agent": "DiscordBot (https://foreverline.de, 1)"})

    async def _req(self, h: httpx.AsyncClient, method: str, url: str, **kw) -> httpx.Response:
        for _ in range(3):
            r = await h.request(method, url, **kw)
            if r.status_code != 429:
                return r
            await asyncio.sleep(min(float(r.json().get("retry_after", 1)), 30))
        return r

    async def send(self, h, channel: str, text: str) -> bool:
        r = await self._req(h, "POST", f"/channels/{channel}/messages",
                            json={"content": text[:2000], "flags": NO_PREVIEWS, "allowed_mentions": {"parse": []}})
        if r.status_code >= 300:
            log.warning("bot: posting to %s failed: HTTP %s %s", channel, r.status_code, r.text[:200])
        return r.status_code < 300

    async def register(self) -> None:
        async with self._client() as h:
            cmds = [c for c in COMMANDS if (c["name"] != "cd" or self.cds_live) and (c["name"] != "sim" or self.sim_live)]
            r = await self._req(h, "PUT", f"/applications/{self.app_id}/guilds/{self.guild}/commands", json=cmds)
            if r.status_code >= 300:
                log.warning("bot: registering commands failed: HTTP %s %s", r.status_code, r.text[:300])

    async def pump(self) -> int:
        """Posts waiting events and, once a week, the recaps."""
        sent = 0
        async with self.lock, self._client() as h:
            for e in list(self.con.execute("SELECT * FROM bot_events WHERE state = 0 ORDER BY id LIMIT 30")):
                ch = self.channel(e["addon"])
                ok = bool(ch) and await self.send(h, ch, e["text"])
                self.con.execute("UPDATE bot_events SET state = ? WHERE id = ?", (1 if ok else 2, e["id"]))
                sent += ok
            day = self.due_day()
            if day:
                self.set("daily_day", day)
                text = self.daily_craftline()
                ch = self.channel("craftline")
                ok = bool(text and ch) and await self.send(h, ch, text)
                if text:
                    self.con.execute("UPDATE bot_events SET state = ? WHERE state = 3", (1 if ok else 2,))
                    sent += ok
            week = self.due_week()
            if week:
                self.set("recap_week", week)
                for addon in ADDONS:
                    ch = self.channel(addon)
                    text = ch and self.weekly(addon)
                    if text:
                        sent += await self.send(h, ch, text)
            self.con.execute("DELETE FROM bot_events WHERE created < ?", (int(time.time()) - 30 * 86400,))
            sent += await self.poll_results(h)
            if self.cds_live:
                sent += await self.cooldown_dms(h)
            if self.sim_live:
                sent += await self.sim_dms(h)
        return sent

    # ------------------------------------------------------------ profession cooldowns
    def user_T(self, uid: str) -> dict:
        r = self.con.execute("SELECT lang FROM users WHERE discord_id = ?", (uid,)).fetchone()
        return TEXT.get(r["lang"] if r and r["lang"] in TEXT else self.lang, self.T)

    async def dm(self, h, uid: str, text: str) -> bool:
        if self.con.execute("SELECT 1 FROM users WHERE discord_id = ? AND left_guild IS NOT NULL", (uid,)).fetchone():
            return False   # no longer on the server
        r = await self._req(h, "POST", "/users/@me/channels", json={"recipient_id": uid})
        if r.status_code >= 300:
            log.warning("bot: DM channel for %s failed: HTTP %s", uid, r.status_code)
            return False
        ch = r.json().get("id")
        r = await self._req(h, "POST", f"/channels/{ch}/messages",
                            json={"content": text[:2000], "allowed_mentions": {"parse": []}})
        if r.status_code >= 300:   # e.g. DMs closed for server members
            log.info("bot: DM to %s failed: HTTP %s", uid, r.status_code)
        return r.status_code < 300

    async def cooldown_dms(self, h) -> int:
        """One DM per person with every cooldown that just got ready. Told once – also when it fails."""
        from . import cooldowns
        per: dict[str, list] = {}
        for g in cooldowns.due(self.con):
            per.setdefault(g["discord_id"], []).append(g)
        sent = 0
        for uid, groups in per.items():
            for g in groups:
                cooldowns.mark_told(self.con, g)
            if not cooldowns.notify_on(self.con, uid):
                continue
            T = self.user_T(uid)
            items = ", ".join(T["cd_item"].format(name=g["name"], char=g["short"]) for g in groups)
            sent += await self.dm(h, uid, T["cd_ready"].format(items=items) + f"\n-# {T['cd_footer']}")
        return sent

    # ------------------------------------------------------------ Simline
    async def sim_dms(self, h) -> int:
        """One DM per person who wants it, for every sim that just got done."""
        from . import simline
        per: dict[str, list] = {}
        for r in simline.due(self.con):
            per.setdefault(r["discord_id"], []).append(r["char"].rsplit("-", 1)[0])
        sent = 0
        for uid, chars in per.items():
            T = self.user_T(uid)
            text = T["sim_ready"].format(chars=", ".join(f"**{c}**" for c in chars), url=f"{self.base}/simline")
            sent += await self.dm(h, uid, text + f"\n-# {T['sim_footer']}")
        return sent

    def _cmd_sim(self, sub: str | None, args: dict, uid: str) -> str:
        """Always answered privately: what someone owns is nobody else's business."""
        from . import simline
        T, con = self.user_T(uid), self.con
        if not con.execute("SELECT 1 FROM users WHERE discord_id = ?", (uid,)).fetchone():
            return T["cd_nouser"]
        if sub == "notify":
            on = args.get("state") == "on"
            simline.set_notify(con, uid, on)
            return T["sim_on" if on else "sim_off"]
        chars = simline.of_user(con, uid)
        if not chars:
            return T["sim_none"].format(url=f"{self.base}/simline")
        q = str(args.get("character") or "").strip()[:60]
        hits = [c for c in chars if q.lower() in c["name"].lower()]
        if not hits:
            return T["sim_unknown"].format(q=q)
        c, de = hits[0], T is TEXT["de"]
        lines = [f"**[{c['name']}]({self.base}/simline)**"
                 + (f" – {T['sim_wait']}" if c["pending"] else f" – {T['sim_fail']}" if c["state"] == 3 else "")]
        for p in (c["result"] or {}).get("profiles", []):
            if p.get("err"):
                continue
            if p.get("est"):
                value = T["sim_est"]
            elif p.get("dps"):
                value = f"{p['dps']:.0f} DPS"
            else:
                value = T["sim_tank"].format(t=round(p.get("threat") or 0), h=round(p.get("health") or 0))
            if (p.get("fight") or "raid") != "raid":
                value = f"{T['sim_' + p['fight']]} {value}"
            for d in simline.scenes(p):
                value += f" · {T['sim_' + d['key']]} " + (f"{d['dps']:.0f}" if d.get("dps") else f"{d.get('threat') or 0:.0f}")
            line = f"• **{simline.spec_name(p, de)}**: {value}"
            if p.get("upgrades"):
                u = p["upgrades"][0]
                src = simline.source_text(u.get("src"), de)
                line += " · " + T["sim_up"].format(item=u.get("name") or u["id"], g=u["gain"], src=f" – {src}" if src else "")
            if len("\n".join(lines)) + len(line) > 1900:
                break
            lines.append(line)
        return "\n".join(lines)

    def _cmd_cd(self, sub: str | None, args: dict, uid: str) -> tuple[str, bool]:
        from . import cooldowns
        T, con = self.T, self.con
        if not con.execute("SELECT 1 FROM users WHERE discord_id = ?", (uid,)).fetchone():
            return T["cd_nouser"], True
        if sub == "notify":
            on = args.get("state") == "on"
            cooldowns.set_notify(con, uid, on)
            return T["cd_on" if on else "cd_off"], True
        mine = sub != "all"
        groups = cooldowns.of_user(con, uid) if mine else cooldowns.everyone(con)
        if not groups:
            return T["cd_none" if mine else "cd_none_all"], True
        now = int(time.time())
        quiet = self.quiet_ids()
        groups.sort(key=lambda g: (g["r"] > now, g["r"], g["short"]))
        lines = [f"**{T['cd_mine_title' if mine else 'cd_all_title']}**"]
        for g in groups[:25]:
            ready = g["r"] <= now
            who = "" if mine or g["discord_id"] in quiet else f" ({self.who(g['discord_id'])})"
            when = T["cd_ready_now"] if ready else T["cd_in"].format(w=cooldowns.wait_text(g["r"] - now, self.lang == "de"))
            lines.append(T["cd_line"].format(mark="✅" if ready else "⏳", name=g["name"], char=g["short"],
                                             who=who, when=when))
        return "\n".join(lines), mine

    async def sync_roles(self, only: set[str] | None = None) -> int:
        """Gives everyone the role of their best NameScore judge rank; posts rank-ups."""
        con, T = self.con, self.T
        quiet = self.quiet_ids()
        want: dict[str, tuple[int, str | None, str, int]] = {}
        for r in con.execute("SELECT discord_id, name, faction, judge_count FROM ns_chars ORDER BY judge_count"):
            want[r["discord_id"]] = (namescore.rank_of(r["judge_count"]), r["faction"], r["name"], r["judge_count"])
        known = {r[0]: r[1] for r in con.execute("SELECT discord_id, rank FROM bot_ranks")}
        people = (set(want) | set(known)) if only is None else set(only)
        if not people:
            return 0
        changed = 0
        ours = all_role_names(self.lang)
        async with self.lock, self._client() as h:
            r = await self._req(h, "GET", f"/guilds/{self.guild}/roles")
            if r.status_code >= 300:
                log.warning("bot: reading roles failed: HTTP %s", r.status_code)
                return 0
            roles = {x["name"]: x["id"] for x in r.json()}
            our_ids = {rid for name, rid in roles.items() if name in ours}
            for uid in sorted(people):
                rank, faction, char, n = want.get(uid, (0, None, "", 0))
                if uid in quiet:
                    rank = 0
                target = None
                if rank > 0:
                    name = role_name(rank, faction, self.lang)
                    if name not in roles:
                        cr = await self._req(h, "POST", f"/guilds/{self.guild}/roles", json={
                            "name": name, "color": tier(rank)[0], "hoist": rank >= HOIST_FROM, "mentionable": False})
                        if cr.status_code >= 300:
                            log.warning("bot: creating role failed: HTTP %s", cr.status_code)
                            continue
                        roles[name] = cr.json()["id"]
                        our_ids.add(roles[name])
                    target = roles[name]
                m = await self._req(h, "GET", f"/guilds/{self.guild}/members/{uid}")
                if m.status_code == 404:
                    con.execute("DELETE FROM bot_ranks WHERE discord_id = ?", (uid,))
                    continue
                if m.status_code >= 300:
                    continue
                has = set(m.json().get("roles", []))
                for rid in (has & our_ids) - {target}:
                    await self._req(h, "DELETE", f"/guilds/{self.guild}/members/{uid}/roles/{rid}")
                    changed += 1
                if target and target not in has:
                    await self._req(h, "PUT", f"/guilds/{self.guild}/members/{uid}/roles/{target}")
                    changed += 1
                before = known.get(uid)
                if uid not in want or uid in quiet:
                    con.execute("DELETE FROM bot_ranks WHERE discord_id = ?", (uid,))
                    continue
                con.execute("INSERT OR REPLACE INTO bot_ranks (discord_id, rank) VALUES (?, ?)", (uid, rank))
                if before is not None and rank > before:
                    self.event("namescore", "rankup", T["rankup"].format(
                        who=self.who(uid), rank=rank_name(rank, faction, self.lang), n=n, char=char.replace("-", " ")))
        return changed

    async def check_members(self) -> int:
        """Whoever is no longer on the Discord server (left, kicked or banned) loses access to the site and the app
        (users.left_guild); coming back and logging in again gives it back. Only a clear "unknown member" counts."""
        blocked = 0
        async with self.lock, self._client() as h:
            for r in list(self.con.execute("SELECT discord_id, left_guild FROM users")):
                m = await self._req(h, "GET", f"/guilds/{self.guild}/members/{r['discord_id']}")
                if m.status_code == 404:
                    if r["left_guild"] is None:
                        self.con.execute("UPDATE users SET left_guild = ? WHERE discord_id = ?",
                                         (int(time.time()), r["discord_id"]))
                        log.info("bot: %s is no longer on the server: access blocked", r["discord_id"])
                        blocked += 1
                elif m.status_code < 300 and r["left_guild"] is not None:
                    self.con.execute("UPDATE users SET left_guild = NULL WHERE discord_id = ?", (r["discord_id"],))
        return blocked

    async def member_role(self, uids: list[str] | None = None, give: bool = True) -> int:
        """Gives (or takes away) the role an admin chose for people who log in on the site."""
        role = self.get("member_role")
        if not role:
            return 0
        if uids is None:
            uids = [r[0] for r in self.con.execute("SELECT discord_id FROM users")]
        done = 0
        async with self.lock, self._client() as h:
            for uid in uids:
                m = await self._req(h, "GET", f"/guilds/{self.guild}/members/{uid}")
                if m.status_code >= 300:
                    continue
                has = role in m.json().get("roles", [])
                if give and not has:
                    r = await self._req(h, "PUT", f"/guilds/{self.guild}/members/{uid}/roles/{role}")
                elif not give and has:
                    r = await self._req(h, "DELETE", f"/guilds/{self.guild}/members/{uid}/roles/{role}")
                else:
                    continue
                if r.status_code >= 300:
                    log.warning("bot: member role for %s: HTTP %s (is the bot's role above it?)", uid, r.status_code)
                else:
                    done += 1
        return done

    def info_embed(self, addon: str) -> dict:
        a, L = INFO[addon], INFO_TEXT[self.lang]
        if a.get("app_only"):   # no hub page, no CurseForge: installed by the Foreverline app
            site = self.base + a["web"][0]
            links = [L["app_only"], f"[GitHub]({a['repo']})"]
        else:
            site = f"{SITE}/{addon}/"
            links = [f"[{L['page']}]({site})", f"[CurseForge](https://www.curseforge.com/projects/{a['cf']})"]
        if a.get("wago"):
            links.append(f"[Wago]({a['wago']})")
        fields = []
        if a.get("web"):
            path, en, de = a["web"]
            fields.append({"name": L["web"], "value": f"[{de if self.lang == 'de' else en}]({self.base}{path})",
                           "inline": True})
        fields.append({"name": L["addon"], "value": " · ".join(links), "inline": True})
        if a.get("cmds"):
            cmds = a["cmds"] + (" · /cd" if addon == "craftline" and self.cds_live else "")
            fields.append({"name": L["cmds"], "value": f"`{cmds}`"})
        return {"title": a["name"], "url": site, "description": a.get(self.lang, a["en"]), "color": 0xFF6A2B,
                "thumbnail": {"url": self.base + a["icon"] if a.get("icon") else f"{SITE}/{addon}/icon.png"},
                "fields": fields,
                "footer": {"text": "Foreverline · foreverline.de"}}

    async def post_info(self, channel: str, addon: str) -> str:
        """Posts the addon card in the channel and pins it; a second time the card is updated in place."""
        L = INFO_TEXT[self.lang]
        key = f"info:{channel}:{addon}"
        body = {"embeds": [self.info_embed(addon)], "allowed_mentions": {"parse": []}}
        async with self.lock, self._client() as h:
            old = self.get(key)
            if old:
                r = await self._req(h, "PATCH", f"/channels/{channel}/messages/{old}", json=body)
                if r.status_code < 300:
                    return L["updated"].format(addon=INFO[addon]["name"])
            r = await self._req(h, "POST", f"/channels/{channel}/messages", json=body)
            if r.status_code >= 300:
                log.warning("bot: info card: HTTP %s %s", r.status_code, r.text[:200])
                return L["post_failed"]
            mid = r.json()["id"]
            self.set(key, mid)
            p = await self._req(h, "PUT", f"/channels/{channel}/pins/{mid}")
            text = L["posted"].format(addon=INFO[addon]["name"])
            return text + (L["pin_failed"] if p.status_code >= 300 else "")

    # ------------------------------------------------------------ "Katze oder Freundin?" (a running gag)
    POLL_Q = "Katze oder Freundin?"
    POLL_A = [("Katze", "🐱"), ("Freundin", "💕")]

    def cmd_katze(self, data: dict, args: dict) -> dict:
        ch = self.get("channel:katze")
        if not ch:
            return {"type": 4, "data": {"content": "Noch kein Kanal dafür: ein Admin legt ihn mit "
                                                   "`/foreverline channel addon:katze` fest.", "flags": EPHEMERAL}}
        run = self.con.execute("SELECT ends FROM bot_polls WHERE done = 0 ORDER BY id DESC LIMIT 1").fetchone()
        if run:
            return {"type": 4, "data": {"content": f"Es läuft schon eine Runde in <#{ch}> – sie endet <t:{run['ends']}:R>.",
                                        "flags": EPHEMERAL}}
        minutes = max(1, min(10080, int(args.get("minuten") or 2)))
        self.todo.append(self.start_poll(ch, minutes))
        self.todo_token = data.get("token")
        return {"type": 5, "data": {"flags": EPHEMERAL}}

    def poll_round(self) -> int:
        return self.con.execute("SELECT COUNT(*) FROM bot_polls WHERE done != 2").fetchone()[0] + 1

    async def start_poll(self, channel: str, minutes: int) -> str:
        # Discord polls run whole hours (at least 1); the bot ends its own poll early when the time is up.
        hours = max(1, -(-minutes // 60))
        n = self.poll_round()
        ends = int(time.time()) + minutes * 60
        # Discord's own "time left" shows the full hour; the real end is in the text
        body = {"content": f"🐱💕 **Runde {n}** – Abstimmung endet <t:{ends}:R>",
                "poll": {"question": {"text": self.POLL_Q},
                         "answers": [{"poll_media": {"text": t, "emoji": {"name": e}}} for t, e in self.POLL_A],
                         "duration": hours, "allow_multiselect": False, "layout_type": 1},
                "allowed_mentions": {"parse": []}}
        async with self.lock, self._client() as h:
            r = await self._req(h, "POST", f"/channels/{channel}/messages", json=body)
        if r.status_code >= 300:
            log.warning("bot: poll: HTTP %s %s", r.status_code, r.text[:200])
            return ("Konnte die Abstimmung nicht posten – darf der Bot in dem Kanal Nachrichten senden "
                    "und Umfragen erstellen?")
        self.con.execute("INSERT INTO bot_polls (channel, message, started, ends) VALUES (?, ?, ?, ?)",
                         (channel, r.json()["id"], ends - minutes * 60, ends))
        span = f"{minutes} min" if minutes < 120 else f"{minutes // 60} h" + (f" {minutes % 60} min" if minutes % 60 else "")
        return f"Runde {n} läuft in <#{channel}> – {span}."

    def poll_totals(self) -> tuple[int, int, int]:
        r = self.con.execute("SELECT COUNT(*), COALESCE(SUM(cat), 0), COALESCE(SUM(gf), 0) FROM bot_polls "
                             "WHERE done = 1").fetchone()
        return r[0], r[1], r[2]

    async def poll_results(self, h) -> int:
        """Counts finished rounds (only the totals Discord shows, never who voted) and posts the score."""
        sent = 0
        now = int(time.time())
        for p in list(self.con.execute("SELECT * FROM bot_polls WHERE done = 0 AND ends <= ?", (now,))):
            # end it now (Discord would only stop at the next full hour); harmless if it is already over
            x = await self._req(h, "POST", f"/channels/{p['channel']}/polls/{p['message']}/expire")
            if x.status_code >= 300 and x.status_code != 404:
                log.warning("bot: ending poll %s: HTTP %s %s", p["message"], x.status_code, x.text[:200])
            r = await self._req(h, "GET", f"/channels/{p['channel']}/messages/{p['message']}")
            if r.status_code == 404:
                self.con.execute("UPDATE bot_polls SET done = 2 WHERE id = ?", (p["id"],))
                continue
            if r.status_code >= 300:   # 403: the bot may not read the channel's history
                log.warning("bot: reading poll %s: HTTP %s %s", p["message"], r.status_code, r.text[:200])
                continue
            poll = r.json().get("poll") or {}
            res = poll.get("results") or {}
            if not res.get("is_finalized") and now < p["ends"] + 300:
                continue                      # Discord is still counting; try again shortly
            ids = {a.get("answer_id"): (a.get("poll_media") or {}).get("text") for a in poll.get("answers") or []}
            count = {ids.get(c.get("id")): int(c.get("count") or 0) for c in res.get("answer_counts") or []}
            cat, gf = count.get("Katze", 0), count.get("Freundin", 0)
            self.con.execute("UPDATE bot_polls SET cat = ?, gf = ?, done = 1 WHERE id = ?", (cat, gf, p["id"]))
            n = self.con.execute("SELECT COUNT(*) FROM bot_polls WHERE done != 2 AND id <= ?", (p["id"],)).fetchone()[0]
            rounds, tc, tg = self.poll_totals()
            win = ("🐱 Die Katze gewinnt!" if cat > gf else "💕 Die Freundin gewinnt!" if gf > cat
                   else "🤝 Unentschieden!" if cat else "Niemand hat abgestimmt.")
            lead = ("Katze führt" if tc > tg else "Freundin führt" if tg > tc else "Gleichstand")
            text = (f"📊 **Runde {n}:** 🐱 Katze {cat} – 💕 Freundin {gf}. {win}\n"
                    f"Gesamtstand nach {rounds} {'Runde' if rounds == 1 else 'Runden'}: 🐱 {tc} : {tg} 💕 – {lead}.")
            q = await self._req(h, "POST", f"/channels/{p['channel']}/messages",
                                json={"content": text, "allowed_mentions": {"parse": []},
                                      "message_reference": {"message_id": p["message"], "fail_if_not_exists": False}})
            sent += q.status_code < 300
        return sent

    async def followup(self, token: str, text: str) -> None:
        """Replaces the 'thinking …' answer of a slash command."""
        async with self._client() as h:
            await self._req(h, "PATCH", f"/webhooks/{self.app_id}/{token}/messages/@original",
                            json={"content": text, "allowed_mentions": {"parse": []}})

    # ------------------------------------------------------------ slash commands
    def interaction(self, data: dict) -> dict:
        if data.get("type") == 1:
            return {"type": 1}
        if data.get("type") != 2:
            return {"type": 4, "data": {"content": self.T["unknown"], "flags": EPHEMERAL}}
        cmd = data.get("data", {})
        member = data.get("member") or {}
        perms = int(member.get("permissions") or 0)
        uid = (member.get("user") or data.get("user") or {}).get("id", "")
        opts = cmd.get("options") or []
        sub = opts[0] if opts and opts[0].get("type") == 1 else None
        args = {o["name"]: o.get("value") for o in ((sub or {}).get("options") or opts) if o.get("type") != 1}
        try:
            text, private = self._command(cmd.get("name"), sub and sub["name"], args, uid, perms)
        except Exception as e:  # noqa: BLE001
            log.warning("bot: command failed: %s", e)
            text, private = self.T["unknown"], True
        return {"type": 4, "data": {"content": text[:2000], "allowed_mentions": {"parse": []},
                                    "flags": NO_PREVIEWS | (EPHEMERAL if private else 0)}}

    def _command(self, name: str, sub: str | None, args: dict, uid: str, perms: int) -> tuple[str, bool]:
        T, con = self.T, self.con
        if name == "craft":
            q = str(args.get("item") or "").strip()[:60]
            hits = craftline.search(con, q, limit=5) if q else []
            if not hits:
                return T["no_craft"].format(q=q), True
            quiet = self.quiet_ids()
            lines = [f"**{T['craft_title']}**"]
            for hit in hits:
                r = craftline.recipe(con, hit["key"])
                people = []
                for c in r["crafters"]:
                    who = c["char"].split("-")[0] if c["discord_id"] in quiet else \
                        f"{c['char'].split('-')[0]} ({self.who(c['discord_id'])})"
                    if who not in people:
                        people.append(who)
                lines.append(f"**[{r['title']}]({self.base}/craftline/recipe/{quote(r['key'], safe=':')})** – " + ", ".join(people[:8]))
            return "\n".join(lines), False
        if name == "list" and self.lists_live and sub in ("show", None):
            return self._cmd_list(str(args.get("name") or "")), False
        if name == "have" and self.lists_live:
            return self._cmd_have(str(args.get("item") or "")), False
        if name == "cd" and self.cds_live:
            return self._cmd_cd(sub, args, uid)
        if name == "sim" and self.sim_live:
            return self._cmd_sim(sub, args, uid), True
        if name == "namescore":
            if sub == "name":
                q = str(args.get("name") or "")[:40]
                hits = namescore.lookup(con, q)[:3]
                if not hits:
                    return T["not_found"].format(q=q), True
                out = []
                for s in hits:
                    qn = QUALITY_DE.get(s["quality_name"], s["quality_name"]) if self.lang == "de" else s["quality_name"]
                    tags = [TAGS_DE.get(t, t) if self.lang == "de" else t for t in s["tags"]]
                    out.append(f"**{s['label']}** ({s['sub']}) – **{qn} {s['score']:.1f}** · "
                               + T["votes"].format(n=s["votes"]) + (f" · {', '.join(tags)}" if tags else ""))
                return "\n".join(out), False
            if sub == "rank":
                target = str(args.get("member") or uid)
                who = self.who(target)
                row = con.execute("SELECT name, faction, judge_count FROM ns_chars WHERE discord_id = ? "
                                  "ORDER BY judge_count DESC LIMIT 1", (target,)).fetchone()
                if not row or self.quiet(target) or namescore.rank_of(row["judge_count"]) == 0:
                    return T["no_rank"].format(who=who), False
                n, r = row["judge_count"], namescore.rank_of(row["judge_count"])
                nxt = next((s for s in STEPS if s > n), None)
                nt = T["next"].format(missing=nxt - n, name=rank_name(r + 1, row["faction"], self.lang)) if nxt else ""
                return T["rank"].format(icon=tier(r)[1], who=who, rank=rank_name(r, row["faction"], self.lang),
                                        n=n, next=nt), False
            if sub == "top":
                rows = namescore.judges(con)[:10]
                if not rows:
                    return T["empty"], True
                lines = [f"**{T['top']}**"]
                for i, j in enumerate(rows, 1):
                    lines.append(f"`{i:>2}.` {tier(j['rank'])[1]} **{j['name']}** – "
                                 f"{rank_name(j['rank'], j['faction'], self.lang)} · {j['count']}")
                return "\n".join(lines), False
            if sub == "week":
                return self.weekly("namescore") or T["week_quiet"], False
        return T["unknown"], True

    def _who(self, who: list[dict]) -> str:
        quiet = self.quiet_ids()
        return ", ".join(f"{w['name']} {w['n']}" for w in who if w["discord_id"] not in quiet)

    def _cmd_list(self, q: str) -> str:
        T, con = self.T, self.con
        if not q:
            ls = craftlists.lists(con)
            if not ls:
                return T["list_none"]
            return "\n".join([f"**{T['lists_title']}**"] + [T["list_line"].format(
                mark="✅" if l["done"] else "⬜", name=l["name"], url=self.list_url(l["id"]), have=l["have"],
                want=l["want"], pct=l["pct"]) for l in ls[:15]])
        hit = next(iter(craftlists.find(con, q)), None)
        hit = craftlists.detail(con, hit["id"]) if hit else None
        if not hit:
            return T["list_unknown"].format(q=q[:40])
        rest = T["list_rest"].format(gold=craftline.money(hit["cost"])) if hit["missing"] and hit["cost"] else ""
        out = [T["list_head"].format(name=hit["name"], url=self.list_url(hit["id"]), have=hit["have"],
                                     want=hit["want"], pct=hit["pct"], rest=rest)]
        if hit["note"]:
            out.append(f"*{hit['note']}*")
        for ln in hit["lines"][:20]:
            who = self._who(ln["who"])
            out.append(T["list_item"].format(mark="✅" if not ln["need"] else "⬜", have=ln["have"], qty=ln["qty"],
                                             item=ln["name"], who=f" – {who}" if who else ""))
        if len(hit["lines"]) > 20:
            out.append(T["more"].format(n=len(hit["lines"]) - 20))
        return "\n".join(out)

    def _cmd_have(self, q: str) -> str:
        T = self.T
        item, who = craftlists.who_has(self.con, q[:60])
        if not item:
            return T["have_none"].format(q=q[:40])
        quiet = self.quiet_ids()
        who = [w for w in who if w["discord_id"] not in quiet]
        if not who:
            return T["have_nobody"].format(item=item["name"])
        lines = [T["have_title"].format(item=item["name"], n=sum(w["n"] for w in who))]
        lines += [f"• {w['name']} ({self.who(w['discord_id'])}) – **{w['n']}**" for w in who]
        return "\n".join(lines)

    def autocomplete(self, data: dict) -> dict:
        """Suggestions while typing: items for /craft and /have, list names for /list."""
        cmd = data.get("data") or {}
        opts = list(cmd.get("options") or [])
        for o in list(opts):                     # options of a subcommand
            opts += o.get("options") or []
        focused = next((o for o in opts if o.get("focused")), {})
        q = str(focused.get("value") or "").strip()
        con, choices = self.con, []
        if cmd.get("name") == "craft":
            choices = [h["title"] for h in craftline.search(con, q, limit=25)] if len(q) >= 2 else []
        elif cmd.get("name") == "list" and self.lists_live:
            choices = [l["name"] for l in craftlists.find(con, q)][:25]
        elif cmd.get("name") == "sim" and self.sim_live:
            from . import simline
            uid = ((data.get("member") or {}).get("user") or data.get("user") or {}).get("id", "")
            choices = [c["name"] for c in simline.of_user(con, uid) if q.lower() in c["name"].lower()]
        elif cmd.get("name") == "have" and self.lists_live:
            choices = [r[0] for r in con.execute(
                """SELECT DISTINCT i.name FROM cl_entries e JOIN items i ON i.id = e.item
                    WHERE e.del = 0 AND i.name IS NOT NULL AND i.name LIKE ? ORDER BY i.name LIMIT 25""",
                (f"%{q}%",))]
        seen = list(dict.fromkeys(c[:100] for c in choices if c))
        return {"type": 8, "data": {"choices": [{"name": c, "value": c} for c in seen[:25]]}}

    def set_channel(self, addon: str, channel_id: str, off: bool) -> str:
        if addon == "katze":          # the poll has its own channel only ("all" does not count)
            self.set("channel:katze", None if off else channel_id)
            return (self.T["channel_off"] if off else self.T["channel_set"]).format(addon="Katze oder Freundin?")
        targets = ADDONS if addon == "all" else [addon] if addon in ADDONS else []
        for a in (["all"] if addon == "all" else targets):
            self.set(f"channel:{a}", None if off else channel_id)
        if addon == "all" and off:
            for a in ADDONS:
                self.set(f"channel:{a}", None)
        return (self.T["channel_off"] if off else self.T["channel_set"]).format(addon=addon)

    def import_text(self, raw: str) -> str:
        T = self.T
        try:
            imp = craftlists.parse_import(raw)
        except ValueError as e:
            return T["import_bad"].format(err=str(e)[:200])
        old = self.con.execute("SELECT v, text FROM cl_imports WHERE key = ?", (imp["key"],)).fetchone()
        v = craftlists.store_import(self.con, imp)
        head = (T["import_same"] if old and old["text"] == imp["text"] else T["imported"]).format(
            name=imp["name"], v=v, n=imp["items"])
        line = craftlists.one_liner(imp["text"])
        if len(head) + len(line) + 10 > 2000:
            return head + "\n" + T["import_long"]
        return f"{head}\n```\n{line}\n```"

    async def import_file(self, url: str) -> str:
        try:
            async with httpx.AsyncClient(timeout=20, transport=self.transport) as h:
                r = await h.get(url)
            if r.status_code != 200 or len(r.content) > 20000:
                return self.T["import_bad"].format(err=f"HTTP {r.status_code}" if r.status_code != 200 else "file too big")
            return self.import_text(r.content.decode("utf-8", "replace"))
        except httpx.HTTPError as e:
            return self.T["import_bad"].format(err=str(e)[:100])

    def handle(self, data: dict) -> dict:
        if data.get("type") == 4:
            return self.autocomplete(data)
        cmd = data.get("data") or {}
        sub0 = (cmd.get("options") or [{}])[0]
        if data.get("type") == 2 and cmd.get("name") == "list" and sub0.get("name") == "import" and self.import_live:
            args = {o["name"]: o.get("value") for o in sub0.get("options") or []}
            if args.get("file"):
                att = ((cmd.get("resolved") or {}).get("attachments") or {}).get(str(args["file"])) or {}
                if not str(att.get("url", "")).startswith("https://cdn.discordapp.com/"):
                    return {"type": 4, "data": {"content": self.T["import_need"], "flags": EPHEMERAL}}
                self.todo.append(self.import_file(att["url"]))
                self.todo_token = data.get("token")
                return {"type": 5}                       # "thinking …", visible to all, answered by followup
            if not args.get("text"):
                return {"type": 4, "data": {"content": self.T["import_need"], "flags": EPHEMERAL}}
            return {"type": 4, "data": {"content": self.import_text(str(args["text"])),
                                        "allowed_mentions": {"parse": []}}}
        if data.get("type") == 2 and cmd.get("name") == "katze":
            return self.cmd_katze(data, {o["name"]: o.get("value") for o in cmd.get("options") or []})
        if data.get("type") == 2 and cmd.get("name") == "foreverline":
            perms = int((data.get("member") or {}).get("permissions") or 0)
            sub = (cmd.get("options") or [{}])[0]
            args = {o["name"]: o.get("value") for o in sub.get("options") or []}
            if not perms & (1 << 5):
                text = self.T["unknown"]
            elif sub.get("name") == "info" and args.get("addon") in INFO:
                self.todo.append(self.post_info(str(data.get("channel_id")), str(args["addon"])))
                self.todo_token = data.get("token")
                return {"type": 5, "data": {"flags": EPHEMERAL}}   # "thinking …", answered by followup
            elif sub.get("name") == "memberrole":
                if args.get("off") or not args.get("role"):
                    self.set("member_role", None)
                    text = self.T["member_off"]
                else:
                    self.set("member_role", str(args["role"]))
                    self.members_due = True
                    text = self.T["member_set"].format(role=args["role"])
            else:
                text = self.set_channel(str(args.get("addon")), str(data.get("channel_id")), bool(args.get("off")))
            return {"type": 4, "data": {"content": text, "flags": EPHEMERAL, "allowed_mentions": {"parse": []}}}
        return self.interaction(data)
