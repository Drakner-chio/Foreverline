# Hinweise für Claude (Foreverline)

- Chat-Sprache mit Alex: Deutsch. Seiten-UI und Addon-Texte: Englisch. app.foreverline.de gibt es zusätzlich
  auf Deutsch: englischer Text in den Templates ist der Schlüssel (`{{ t("…") }}`), die deutsche Fassung steht in
  `app/foreverline_app/i18n.py` – neue Texte immer mit `t()` schreiben und dort übersetzen.
- Nichts erfinden bei Impressum/Datenschutz – nur echte Angaben von Alex (`legal.yml`).
- Auf der Seite nie „Strava“ erwähnen (`forbidden_words` in `addons.yml` bricht den Build ab).

## Datenschutz muss mitwachsen

Die Datenschutzerklärung (`site/templates/datenschutz.html`, DE + EN) beschreibt den heutigen
Stand: keine Cookies, kein Tracking, kein JavaScript, keine Formulare, keine Konten, kein
Access-Log, alles vom eigenen Server, Hoster Hetzner (Nürnberg, AV-Vertrag vom 07.12.2026).

**Jede Änderung, die daran etwas ändert, braucht im selben Zug eine angepasste
Datenschutzerklärung** (Datum `privacy_date_*` in `legal.yml` mitziehen) – und Alex muss es vor
dem Livegang bestätigen. Beispiele:

- Upload-App, Bestenlisten, Daten-Module (Spielerdaten, Charakternamen, Uploads)
- Formulare, Konten, Logins, Kommentare
- Access-Logs, Statistik/Analyse, Cookies, localStorage
- Inhalte oder Skripte von Dritten (Einbettungen, CDNs, externe Schriften/Bilder)
- neue Dienstleister (z. B. anderer Hoster, Mail-Dienst, Discord-Bot auf dem Server)

Vorher prüfen, ob ein neuer AV-Vertrag nötig ist und ob die CSP im `docker/Caddyfile` passt.

**Stand 8.12.2026:** Der Teil für app.foreverline.de + Foreverline-App (Discord-Login, Craftline,
NameScore, Gatherline, Paceline, App mit GitHub-Update-Prüfung) steht in `datenschutz.html`, von
Alex bestätigt, erscheint erst mit `app_live: true` in `legal.yml`. Heatline und GearShare: Text
am 8.12. abends von Alex bestätigt, beide live (`heatline_live`/`gearshare_live` in `legal.yml` +
`LIVE` in `app/foreverline_app/main.py`). Neue Module immer so: Text hinter Schalter, Alex bestätigt,
dann beide Stellen zusammen umstellen.

**Icons (8.12.2026):** Item-Icons holt der **Server** einmal über die Icon-Datei-ID von wago.tools
(`/api/casc/<id>?download`, BLP → PNG mit Pillow), speichert sie unter `/data/icons` und liefert sie
selbst aus (`/icon/<id>.png`). Besucher-Browser fragen nie bei Dritten an → Datenschutz bleibt
unverändert. Nie Icons direkt von Wowhead/Blizzard/wago einbinden (Hotlinking).

**Zonenkarten (8.12.2026):** Hinter Heatline-Bildern und den Gatherline-Routenbildern (`/routes/img/<ref>`, Route aus der Teilen-Zeile) liegt die Weltkarte der Zone. Der Server holt sie
selbst: Zuordnung uiMapID → Kacheln aus wago.tools-Tabellen (`UiMapXMapArt`, `UiMapArtTile`,
`branch=wow_classic_era`), Kacheln (BLP) über `/api/casc/<id>`, zusammengesetzt zu 1002×668 und unter
`/data/maps` gespeichert. Darüber kommen alle aufgedeckten Gebiete (`WorldMapOverlay` + `WorldMapOverlayTile`), damit die Karte voll aufgedeckt ist. Auch hier kein Hotlinking.

**ForeverDB (17.12.2026):** GearShare-Herkunft „wo droppt was“ holt der Server täglich aus `forever.json.gz` (ForeverDB-Release, GPL-3.0 / Drop Tables CC BY-SA 4.0), liest es nur als JSON (ijson) und speichert eine Herkunft pro Item (`fdb_origin`): Boss > Trash > Truhe > Quest > Händler (Horde bevorzugt) > Weltdrop > Kreatur ohne Ort. Logik geändert → `LOGIC` in `foreverdb.py` hochzählen (erzwingt Neuimport). Vorrang: eigene Drops > ForeverDB > Journal. Quellenangabe auf `/gearshare` und `/gearshare/drops` ist Pflicht.

**Discord-Bot (9.12.2026):** Ein Bot „Foreverline“ (gleiche Discord-App wie der Login) ersetzt den
NameScore-Bot auf Unraid: `app/foreverline_app/discordbot.py`. Ohne Gateway: Posts/Rollen über die
REST-API (Bot-Token), Slash-Befehle (`/namescore`, `/craft`, `/foreverline channel`) kommen als
signierte HTTP-Requests an `/discord/interactions` (Ed25519, Public Key). Was gepostet wird, ergibt sich
aus dem Vergleich vor/nach einem Upload; Wochenrückblick sonntags 19 Uhr. Wer unter /me „Don't mention
me“ wählt, wird nirgends genannt und bekommt keine Rangrolle. Schalter: `bot_live` in `legal.yml` +
`"bot"` in `LIVE` – Text am 10.12.2026 von Alex bestätigt, beide umgestellt (live).

**Seit 10.12.2026 live (Text von Alex bestätigt):** `mac_live` + `"mac"` (Mac-App), `lang_live` + `"lang"`
(Sprachwahl wird beim Konto gespeichert; ohne Wahl nach Browser), `member_role_live` + `"memberrole"` (Bot gibt
beim Login die Rolle aus `/foreverline memberrole`).

**Craftline-Sammellisten (11.12.2026):** `craftlists.py`, Seiten `/craftline/lists` + `/craftline/list/<id>`,
Bot `/list`, `/have`, Autovervollständigung (auch `/craft`), Posts „neue Liste“ / „Liste komplett“. Jeder lädt nur
Kopf/Zeilen hoch, die er zuletzt geändert hat (`by == account`), plus `haves[account]`; neuestes `u` gewinnt.
Schalter: `craftline_lists_live` + `"cl_lists"` – Text am 11.12.2026 von Alex bestätigt, beide live. Die App
braucht dafür Version ≥ 0.3.1.

**Sammellisten Teil 2 (11.12.2026):** Listen `per = "player"` (Menge × angehakte Mitspieler, `members[account]`,
nur der eigene Haken wird hochgeladen) und `/list import` (Text/.txt → `cl_imports` mit Version → `/api/ingame` →
`ForeverlineData.craftline.lists = { {key, v, text} }`, Craftline übernimmt jede Version einmal als `I-<key>`).
Schalter: `craftline_lists2_live` + `"cl_lists2"` – Text am 11.12.2026 von Alex bestätigt, live. App ≥ 0.3.1.

**Berufs-Abklingzeiten (22.12.2026):** `cooldowns.py`, Tabelle `cl_cds` (pro WoW-Account, Upload ersetzt alles,
`told` = r, für das die DM raus ist), `users.cd_dm` (NULL/1 = an). App lädt `CraftlineDB.cds` nur für
`acc == account` ohne `told` (App ≥ 0.3.3). Bot: DM zur Zeit `r` (nur wenn höchstens 12 h her), gleiche Abklingzeit
(Char, Beruf, `d`, `r` ±120 s) = eine Zeile mit Text vor dem „:“; `/cd mine|all|notify`. Seite: Produktseite „CD in …“
pro Crafter, Berufe-Seite, /me mit Schalter. Schalter: `craftline_cds_live` + `"cl_cds"` – Text am 22.12.2026 von Alex
bestätigt, beide live.

**Simline (live seit 24.12.2026):** `simline.py`, Seite `/simline`, Bot `/sim show|notify`. Upload
`{src, chars: {"Name-Realm": "SIMLINE1;…"}}`; jeder Stand eines Charakters ist ein Auftrag in `sl_jobs` (Schlüssel = Hash
ohne Name und ohne Ort der Items). Der Rechner zu Hause (Container aus `Drakner-chio/Simline`) **holt** Aufträge über
`/api/simline/worker/next`, meldet `…/progress` und `…/result` (Schlüssel `SIM_WORKER_KEY`, ≥ 32 Zeichen); er bekommt nie
Name, Realm oder Konto. Ergebnisse sieht nur der Besitzer. Die App (≥ 0.4.0) holt sie über `/api/simline/results` und schreibt
`Interface/AddOns/Simline/Results.lua`, auch während WoW läuft. DM ist standardmäßig aus (`users.sim_dm`). Schalter:
`simline_live` in `legal.yml` + `"simline"` in `LIVE` – Text am 24.12.2026 von Alex bestätigt, beide an.
Seit Simline 0.5: Ergebnisse haben je Skillung `scenes.boss|pack` (Dungeon-Boss, Dungeon-Cleave).
Seit Simline 0.6 wird nur auf Klick im Spiel gesimt; der Export trägt dann `n` (Klick, wird verworfen), `want` (Skillungen) und
`fights` (raid, boss, pack). `profil.fight` sagt, für welchen Kampf das erste Set ist. Schalter `sim_pick` in `LIVE` +
`simline_pick_live` in `legal.yml` (an seit 25.12.2026, Text von Alex bestätigt); aus = Häkchen werden verworfen und alles gerechnet. Fertige Sims werden nicht mehr von selbst erneuert.
Seit Simline 0.7 kommen die gewählten Buffs mit (`rb` Raid, `db` Dungeon, `none` = keine). Schalter `sim_buffs` in `LIVE` +
`simline_buffs_live` in `legal.yml` (an seit 25.12.2026, Text von Alex bestätigt); aus = Buffs werden verworfen.
**Sim-Verlauf** (`simhistory.py`, seit 27.12.2026 Teil der einen Seite `/simline`: oben eigene Charaktere mit Status, darunter alle Sims; `simline.html` ist nur noch
die Seite bei Schalter aus; Einzelseite `/simline/history/{id}`, Tabelle `sl_history`, Craftline-Look): jede fertige Sim je Skillung, eingetragen in
`finish()`; bleibt bis zum Löschen (einzeln, alle, mit dem Konto). Andere sehen Einträge nur bei `users.sim_share` (Standard aus) – die
einzige Regel dafür ist `simhistory.VISIBLE`, jede Abfrage muss sie benutzen. Nie rückwirkend füllen, Gelöschtes darf ein neuer Upload
nicht zurückbringen. Talente und Item-Symbole kommen ab Simline 0.9 (`talents` im Ergebnis, `ic` im Export → `sl_icons`), Talentbäume in
`talents.json` (`tools/talents.py`: Bäume und englische Texte aus WoWSims, deutsche Texte und Symbole aus den Spieldaten bei wago.tools;
nach einem Patch mit neuen Talenten neu erzeugen). Schalter: `sim_history` in `LIVE` + `simline_history_live` in `legal.yml` (an seit 27.12.2026, Text von Alex bestätigt).
Seit Simline 0.8: `setups` je Kampf (Sets, denen höchstens 3 Teile fehlen); Aufträge laufen mit voller Genauigkeit (`fast: false`).

**„Katze oder Freundin?“ (30.12.2026):** Running Gag der Gruppe, im Bot: `/katze [minuten]` startet eine Discord-Umfrage
(natives Poll, Standard 2 min, 1 min–7 Tage; Discord kann nur volle Stunden, der Bot beendet sie per `…/polls/{id}/expire`) im eigenen Kanal (`/foreverline channel addon:katze`, zählt nicht bei „all“); nur
eine Runde gleichzeitig. Nach dem Ende holt `pump()` die Summen (nie, wer abgestimmt hat) und postet Ergebnis +
Gesamtstand (`bot_polls`). Kein Name im Text (Alex' Wunsch). Bot braucht im Kanal „Umfragen erstellen“.

**Mitgliedschaft (2.1.2027):** Der Bot prüft stündlich jedes Konto (`GET /guilds/{g}/members/{id}`); nur ein 404 (nicht mehr auf
dem Server: verlassen, gekickt, gebannt) setzt `users.left_guild` → kein Login (Session weg), kein Upload-Schlüssel, keine DMs.
Wieder auf dem Server (Prüfung oder neuer Login) → `left_guild = NULL`. Schalter: `membercheck` in `LIVE` + `member_check_live`
in `legal.yml` – Text am 2.1.2027 von Alex bestätigt, beide an.
