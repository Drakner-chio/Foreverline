# Hinweise für Claude (Foreverline)

- Chat-Sprache mit Alex: Deutsch. Seiten-UI und Addon-Texte: Englisch.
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
Alex bestätigt, erscheint erst mit `app_live: true` in `legal.yml`. Heatline und GearShare: Module
gebaut (8.12.), Datenschutztext steht in `datenschutz.html` hinter `heatline_live`/`gearshare_live`
in `legal.yml`; live erst, wenn Alex den Text bestätigt hat – dann **beides** umstellen: die Schalter in
`legal.yml` und `LIVE` in `app/foreverline_app/main.py`.

**Icons (8.12.2026):** Item-Icons holt der **Server** einmal über die Icon-Datei-ID von wago.tools
(`/api/casc/<id>?download`, BLP → PNG mit Pillow), speichert sie unter `/data/icons` und liefert sie
selbst aus (`/icon/<id>.png`). Besucher-Browser fragen nie bei Dritten an → Datenschutz bleibt
unverändert. Nie Icons direkt von Wowhead/Blizzard/wago einbinden (Hotlinking).
