"""German for app.foreverline.de. The English text in the templates is the key.

Missing entries simply show the English text, so nothing breaks when a new string is added.
"""
from __future__ import annotations

from contextvars import ContextVar

LANGS = ("en", "de")
current: ContextVar[str] = ContextVar("lang", default="en")

# English for keys that are not plain English text (sentence endings that differ by language)
EN: dict[str, str] = {"~upload_end": ".", "~reload_end": ".", "NightElf": "Night Elf", "Scourge": "Undead",
                      "WindshaperSkyborne": "Skyborne", "HighOrderSkyborne": "Skyborne"}

DE: dict[str, str] = {
    # ---- frame
    "App": "App",
    "My data": "Meine Daten",
    "Log out": "Abmelden",
    "Impressum / Legal notice": "Impressum",
    "Datenschutz / Privacy": "Datenschutz",
    "Routes": "Routen",
    "Hello": "Hallo",
    "Go back": "Zurück",
    "Search": "Suchen",
    "Show": "Anzeigen",
    "Filter": "Filtern",
    "Details": "Details",
    "Delete": "Löschen",
    "show": "anzeigen",
    "hidden": "ausgeblendet",
    "Language": "Sprache",

    "~upload_end": " hoch.",
    "~reload_end": " machst.",
    "new vote": "neue Stimme",
    "vote": "Stimme",
    # Simline
    "your best sets": "deine besten Sets",
    "Simmed with WoWSims from what your characters own. Only you see this page.": "Mit WoWSims simuliert aus allem, was deine Charaktere besitzen. Diese Seite siehst nur du.",
    "The computer that sims is not reachable right now. Your characters stay in the queue.": "Der Rechner für die Sims ist gerade nicht erreichbar. Deine Charaktere bleiben in der Warteschlange.",
    "How it works": "So geht es",
    "In the settings of the Foreverline app: tick “Install the Simline addon”. Then start WoW once more.": "In den Einstellungen der Foreverline-App „Install the Simline addon“ anhaken. Danach WoW einmal neu starten.",
    "In the game: open your bank once, then the window with": "Im Spiel: einmal die Bank öffnen, dann das Fenster mit",
    "Tick what you want simmed and click “Sim now”.": "Häkchen setzen, was simuliert werden soll, und auf „Simulieren“ klicken.",
    "The game tells you when to reload again. Then /simline shows your sets.": "Das Spiel sagt dir, wann du neu laden kannst. Danach zeigt /simline deine Sets.",
    "In the queue, {n} job before it": "In der Warteschlange, {n} Auftrag davor",
    "In the queue, {n} jobs before it": "In der Warteschlange, {n} Aufträge davor",
    "Next in the queue": "Als Nächstes dran",
    "Being simmed": "Wird simuliert",
    "The sim did not work. Click “Sim now” in the game again to retry.": "Die Sim hat nicht geklappt. Klick im Spiel nochmal auf „Simulieren“.",
    "{n} item is not known to WoWSims.": "{n} Item kennt WoWSims nicht.",
    "{n} items are not known to WoWSims.": "{n} Items kennt WoWSims nicht.",
    "Bank not seen yet: open it once in the game, then sim again.": "Bank noch nicht erfasst: im Spiel einmal öffnen, dann neu simulieren.",
    "no result": "kein Ergebnis",
    "estimated by stat weights, not simmed": "nach Stat-Gewichten geschätzt, nicht simuliert",
    "threat/s": "Bedrohung/s",
    "damage/s taken": "Schaden/s erlitten",
    "health": "Leben",
    "possible": "möglich",
    "Best set": "Bestes Set",
    "Raid boss": "Raid-Boss",
    "Dungeon boss": "Dungeon-Boss",
    "Dungeon cleave (4 targets)": "Dungeon-Cleave (4 Ziele)",
    "Different from the first set:": "Anders als im ersten Set:",
    "The first set is the best one here, too.": "Hier ist auch das erste Set das beste.",
    "Worth getting for dungeons": "Lohnt sich für Dungeons",
    "Set": "Set",
    "set pieces": "Teile",
    "Worth getting": "Lohnt sich zu holen",
    "The bot sends you a direct message when a sim is done.": "Der Bot schickt dir eine Direktnachricht, wenn eine Sim fertig ist.",
    "The bot can send you a direct message when a sim is done.": "Der Bot kann dir eine Direktnachricht schicken, wenn eine Sim fertig ist.",
    "In Discord /sim show shows your sets, only to you.": "Im Discord zeigt /sim show deine Sets, nur für dich sichtbar.",
    "Simmed with": "Simuliert mit",
    "Raid: one boss, about 3 minutes, full raid buffs and consumables. Dungeon: a boss for 60 seconds or four targets for 30. Which buffs count you choose in the game. Healers and characters below level 60 are estimated.": "Raid: ein Boss, rund 3 Minuten, volle Raid-Buffs und Consumables. Dungeon: ein Boss für 60 Sekunden oder vier Ziele für 30. Welche Buffs zählen, wählst du im Spiel. Heiler und Charaktere unter Stufe 60 werden geschätzt.",
    "The best sets from your own bags and bank, simmed for every spec.": "Die besten Sets aus deinen Taschen und deiner Bank, für jede Skillung simuliert.",
    "character of yours": "Charakter von dir",
    "characters of yours": "Charaktere von dir",
    "characters": "Charaktere",
    "Only you see your gear and results. In the game /simline share off removes a character.": "Deine Ausrüstung und Ergebnisse siehst nur du. Im Spiel entfernt /simline share off einen Charakter.",
    "Ring 1": "Ring 1",
    "Ring 2": "Ring 2",
    "Trinket 1": "Schmuck 1",
    "Trinket 2": "Schmuck 2",
    "level": "Stufe",
    # Simline history
    "Sim history": "Sim-Verlauf", "Newest sim": "Neueste Sim", "show its sims": "Sims anzeigen",
    "Next rank": "Nächster Rang",
    "Sharing": "Teilen", "on": "an", "off": "aus", "Settings": "Einstellungen",
    "Search an item or a character …": "Item oder Charakter suchen …", "Search an item or a character": "Item oder Charakter suchen",
    "All classes": "Alle Klassen", "sim": "Sim", "sims": "Sims",
    "Whose": "Von wem", "Only mine": "Nur meine", "Fight": "Kampf", "Dungeon cleave": "Dungeon-Cleave",
    "Newest first": "Neueste zuerst", "Oldest first": "Älteste zuerst", "Highest value": "Höchster Wert",
    "Yours": "Deine", "estimated": "geschätzt", "by stat weights": "nach Stat-Gewichtung",
    "No sims yet. Every sim that is finished from now on appears here.": "Noch keine Sims. Jede Sim, die ab jetzt fertig wird, erscheint hier.",
    "Share with the group": "Mit der Gruppe teilen",
    "The group sees all your sims here, with character name, gear and talents.": "Die Gruppe sieht hier alle deine Sims, mit Charaktername, Ausrüstung und Talenten.",
    "Only you see your sims. If you share them, the group sees all of them here, with character name, gear and talents – earlier ones, too.": "Deine Sims siehst nur du. Wenn du sie teilst, sieht die Gruppe hier alle, mit Charaktername, Ausrüstung und Talenten – auch frühere.",
    "Stop sharing": "Nicht mehr teilen", "Share my sims": "Meine Sims teilen",
    "Delete my sims": "Meine Sims löschen", "Delete all my sims": "Alle meine Sims löschen", "Delete this sim": "Diese Sim löschen",
    "You have {n} sim here. It stays until you delete it.": "Du hast hier {n} Sim. Sie bleibt, bis du sie löschst.",
    "You have {n} sims here. They stay until you delete them.": "Du hast hier {n} Sims. Sie bleiben, bis du sie löschst.",
    "A single one you delete on its page.": "Eine einzelne löschst du auf ihrer Seite.",
    "Yes, really all of them": "Ja, wirklich alle",
    "This sim was deleted or is not shared (any more).": "Diese Sim wurde gelöscht oder wird nicht (mehr) geteilt.",
    "‹ Back to all sims": "‹ Zurück zu allen Sims", "Talents": "Talente",
    "The character's own talents": "Eigene Talente des Charakters",
    "Usual talents for this spec, not the character's own": "Übliche Talente für diese Skillung, nicht die eigenen",
    "Threat per second": "Bedrohung pro Sekunde", "Damage taken per second": "Erlittener Schaden pro Sekunde", "Health": "Gesundheit",
    "Worn at that time": "Damals getragen", "Buffs": "Buffs", "The usual ones": "Die üblichen", "None": "Keine",
    "Not recorded for this sim.": "Bei dieser Sim nicht gespeichert.", "Other sims of this spec": "Weitere Sims dieser Skillung",
    "In the game /simline share off removes a character. What was simmed stays in the history until you delete it there; the group only sees it if you share it.": "Im Spiel entfernt /simline share off einen Charakter. Was gesimt wurde, bleibt im Verlauf, bis du es dort löschst; die Gruppe sieht es nur, wenn du es teilst.",
    "Arms": "Waffen", "Fury": "Furor", "Protection": "Schutz", "Discipline": "Disziplin", "Holy": "Heilig", "Shadow": "Schatten",
    "Balance": "Gleichgewicht", "Feral Combat": "Wilder Kampf", "Restoration": "Wiederherstellung", "Retribution": "Vergeltung",
    "Beast Mastery": "Tierherrschaft", "Marksmanship": "Treffsicherheit", "Survival": "Überleben",
    "Assassination": "Meucheln", "Combat": "Kampf", "Subtlety": "Täuschung", "Arcane": "Arkan", "Fire": "Feuer", "Frost": "Frost",
    "Affliction": "Gebrechen", "Demonology": "Dämonologie", "Destruction": "Zerstörung",
    "Elemental": "Elementar", "Enhancement": "Verstärkung",
    "Fortitude": "Seelenstärke", "Divine Spirit": "Göttlicher Willen", "Arcane Intellect": "Arkane Intelligenz",
    "Mark of the Wild": "Mal der Wildnis", "Leader of the Pack": "Rudelführer", "Moonkin Aura": "Moonkin-Aura",
    "Faerie Fire": "Feenfeuer", "Blessing of Kings": "Segen der Könige", "Blessing of Might": "Segen der Macht",
    "Blessing of Wisdom": "Segen der Weisheit", "Judgement of Wisdom": "Richturteil der Weisheit",
    "Strength of Earth": "Stärke der Erde", "Windfury": "Windzorn", "Grace of Air": "Anmut der Lüfte", "Mana Spring": "Manaquelle",
    "Battle Shout": "Schlachtruf", "Sunder Armor": "Rüstung zerreißen", "Demoralizing Shout": "Demoralisierungsruf",
    "Expose Armor": "Rüstung schwächen", "Trueshot Aura": "Volltreffer-Aura", "Hunter's Mark": "Mal des Jägers",
    "Curse of Elements": "Fluch der Elemente", "Curse of Recklessness": "Fluch der Tollkühnheit", "Blood Pact": "Blutpakt",
    "Food": "Essen", "Weapon oil or stone": "Waffenöl oder -stein", "Flask": "Fläschchen",
    "Elixirs and scrolls": "Elixiere und Schriftrollen", "Potions and bombs": "Tränke und Bomben",
    "Human": "Mensch", "NightElf": "Nachtelf", "Dwarf": "Zwerg", "Gnome": "Gnom", "Scourge": "Untoter", "Undead": "Untoter",
    "WindshaperSkyborne": "Himmelsgeborener", "HighOrderSkyborne": "Himmelsgeborener",
    # classes, ways of moving
    "Warrior": "Krieger", "Paladin": "Paladin", "Hunter": "Jäger", "Rogue": "Schurke", "Priest": "Priester",
    "Shaman": "Schamane", "Mage": "Magier", "Warlock": "Hexenmeister", "Druid": "Druide",
    "foot": "zu Fuß", "mount": "Reittier", "swim": "Schwimmen", "taxi": "Flugroute", "fly": "Fliegen",
    "boat": "Schiff", "ghost": "als Geist",

    # ---- login / home
    "Who can craft what?": "Wer kann was herstellen?",
    "Recipes, crafters and material costs of our group – straight from Craftline. For members of our group's Discord server.":
        "Rezepte, Hersteller und Materialkosten unserer Gruppe – direkt aus Craftline. Für Mitglieder unseres "
        "Gruppen-Discord-Servers.",
    "Log in with Discord": "Mit Discord anmelden",
    "Discord tells us your user ID, your name and which servers you are on – only to check that you are a member. No email, no password. See the":
        "Discord teilt uns deine Nutzer-ID, deinen Namen und deine Server mit – nur um zu prüfen, ob du Mitglied "
        "bist. Keine E-Mail, kein Passwort. Mehr in der",
    "privacy policy": "Datenschutzerklärung",
    "Everything our group shares from the game. Upload your own data with the":
        "Alles, was unsere Gruppe aus dem Spiel teilt. Deine eigenen Daten lädst du mit der",
    "Foreverline app": "Foreverline-App",
    "Who can craft what, and what the materials cost.": "Wer was herstellen kann und was die Materialien kosten.",
    "recipes": "Rezepte",
    "recipe": "Rezept",
    "Hall of fame, name of the week and the judges.": "Ruhmeshalle, Name der Woche und die Richter.",
    "rated names": "bewertete Namen",
    "Shared gathering routes to import in the game.": "Geteilte Sammelrouten zum Importieren im Spiel.",
    "routes": "Routen",
    "Leveling leaderboards per RestedXP guide, ghosts for the game.":
        "Leveling-Bestenlisten pro RestedXP-Guide, Ghosts fürs Spiel.",
    "guides": "Guides",
    "Where the group has been – heatmaps per zone, this week's distances.":
        "Wo die Gruppe unterwegs war – Heatmaps pro Zone, die Strecken dieser Woche.",
    "zones": "Zonen",
    "Who wants what from which boss, and where items drop.": "Wer was von welchem Boss will und wo Items droppen.",
    "wishes": "Wünsche",

    # ---- My data
    "1 · Foreverline app": "1 · Foreverline-App",
    "The app runs next to the clock": "Die App läuft neben der Uhr",
    "Windows) or in the menu bar (Mac": "Windows) oder in der Menüleiste (Mac",
    "and uploads your own addon data when you log out or":
        "und lädt deine eigenen Addon-Daten hoch, wenn du dich ausloggst oder",
    "Download for Windows": "Download für Windows",
    "Download for Mac": "Download für Mac",
    "all versions": "alle Versionen",
    "Not code-signed: on first start Windows shows “Windows protected your PC” →":
        "Nicht signiert: Beim ersten Start zeigt Windows „Der Computer wurde durch Windows geschützt“ →",
    "More info": "Weitere Informationen",
    "Run anyway": "Trotzdem ausführen",
    "Mac: unzip, move": "Mac: entpacken,",
    "to": "nach",
    "Applications": "Programme",
    "open it once, then": "verschieben, einmal öffnen, dann",
    "System Settings": "Systemeinstellungen",
    "Privacy & Security": "Datenschutz & Sicherheit",
    "Open Anyway": "Trotzdem öffnen",
    "2 · Upload key": "2 · Upload-Schlüssel",
    "Your new key – paste it into the app now. It is shown": "Dein neuer Schlüssel – füg ihn jetzt in die App ein. Er wird",
    "only once": "nur einmal angezeigt",
    "; the old key no longer works.": "; der alte Schlüssel gilt nicht mehr.",
    "You have a key. Lost it, or someone else has it? Make a new one – the old one stops working.":
        "Du hast einen Schlüssel. Verloren, oder hat ihn jemand anderes? Mach einen neuen – der alte gilt dann nicht mehr.",
    "The app needs a key to upload for you.": "Die App braucht einen Schlüssel, um für dich hochzuladen.",
    "Make an upload key": "Upload-Schlüssel erstellen",
    "Make a new key": "Neuen Schlüssel erstellen",
    "Last upload": "Letzter Upload",
    ". Data of people who upload nothing for 12 months is deleted automatically.":
        ". Daten von Leuten, die 12 Monate nichts hochladen, werden automatisch gelöscht.",
    "Craftline – my characters": "Craftline – meine Charaktere",
    "No characters uploaded.": "Keine Charaktere hochgeladen.",
    "No professions scanned.": "Keine Berufe gescannt.",
    "next at": "nächster bei",
    "rated": "bewertet",
    "no rank yet": "noch kein Rang",
    "You opted out: your characters are shown nowhere.": "Du hast dich abgemeldet: Deine Charaktere werden nirgends gezeigt.",
    "Already claimed by someone else (an admin will check": "Schon von jemand anderem beansprucht (ein Admin schaut nach",
    "Nothing uploaded.": "Nichts hochgeladen.",
    "shared routes": "geteilte Routen",
    "Switch “Share on Foreverline” off in Gatherline to remove a route.":
        "Schalte in Gatherline „Share on Foreverline“ aus, um eine Route zu entfernen.",
    "No runs shared.": "Keine Läufe geteilt.",
    "Set a run to private in Paceline to remove it.": "Stell einen Lauf in Paceline auf privat, um ihn zu entfernen.",
    "shared characters": "geteilte Charaktere",
    "In Heatline: Settings → foreverline.de → “Share this character” off removes it.":
        "In Heatline: Settings → foreverline.de → „Share this character“ aus entfernt ihn.",
    "Discord bot": "Discord-Bot",
    "The Foreverline bot posts news from the addons in our Discord (new recipes, records, level milestones, shared routes, NameScore ranks, weekly recaps) and gives NameScore judge ranks as roles.":
        "Der Foreverline-Bot postet Neuigkeiten aus den Addons in unserem Discord (neue Rezepte, Rekorde, "
        "Level-Meilensteine, geteilte Routen, NameScore-Ränge, Wochenrückblicke) und vergibt die NameScore-Richterränge "
        "als Rollen.",
    "You are left out": "Du wirst ausgelassen",
    "the bot doesn't mention you and you get no rank role.": "der Bot erwähnt dich nicht und du bekommst keine Rangrolle.",
    "You are mentioned with your Discord name.": "Du wirst mit deinem Discord-Namen erwähnt.",
    "Mention me again": "Wieder erwähnen",
    "Don't mention me in Discord": "Im Discord nicht erwähnen",
    "In GearShare: Settings → Foreverline to stop sharing wish lists or drops.":
        "In GearShare: Settings → Foreverline, um Wunschlisten oder Drops nicht mehr zu teilen.",
    "Delete everything": "Alles löschen",
    "Deletes your account here and everything you uploaded. Your addons in the game are not affected.":
        "Löscht dein Konto hier und alles, was du hochgeladen hast. Deine Addons im Spiel bleiben, wie sie sind.",
    "Yes, delete all my data": "Ja, alle meine Daten löschen",

    # ---- Craftline
    "Crafting shop of your group": "Crafting-Shop deiner Gruppe",
    "Search the shop …": "Shop durchsuchen …",
    "Search the shop": "Shop durchsuchen",
    "My characters": "Meine Charaktere",
    "Who can do what": "Wer kann was",
    "Professions": "Berufe",
    "in the group": "in der Gruppe",
    "Rarity": "Seltenheit",
    "Mat cost up to": "Materialkosten bis",
    "Mat cost up to (gold)": "Materialkosten bis (Gold)",
    "any": "egal",
    "gold": "Gold",
    "More": "Mehr",
    "Only what I can craft": "Nur was ich herstellen kann",
    "Apply filters": "Filter anwenden",
    "Reset filters": "Filter zurücksetzen",
    "of": "von",
    "results": "Ergebnissen",
    "No results": "Keine Ergebnisse",
    "for “": "für „",
    "Sort": "Sortieren",
    "Go": "Los",
    "You can craft it": "Kannst du herstellen",
    "You can craft it yourself": "Kannst du selbst herstellen",
    "You can craft it yourself.": "Du kannst es selbst herstellen.",
    "Level": "Level",
    "mats": "Material",
    "crafter in the group": "Hersteller in der Gruppe",
    "crafters in the group": "Hersteller in der Gruppe",
    "by": "von",
    "‹ Previous": "‹ Zurück",
    "Next ›": "Weiter ›",
    "* some material prices unknown (nobody has scanned them with Auctionator yet). Ordering happens in the game – type":
        "* manche Materialpreise unbekannt (noch niemand hat sie mit Auctionator gescannt). Bestellt wird im Spiel – tippe",
    "Nothing matches these filters.": "Nichts passt zu diesen Filtern.",
    "Nobody has uploaded anything yet. Get the app under": "Noch hat niemand etwas hochgeladen. Die App gibt es unter",
    "Nobody has uploaded anything yet. Get your upload key under": "Noch hat niemand etwas hochgeladen. Deinen Upload-Schlüssel gibt es unter",
    "Nobody has uploaded anything yet.": "Noch hat niemand etwas hochgeladen.",
    "‹ Back to the shop": "‹ Zurück zum Shop",
    "Item level": "Gegenstandsstufe",
    "Requires level": "Benötigt Stufe",
    "mat cost": "Materialkosten",
    "some prices missing": "manche Preise fehlen",
    "Crafter": "Hersteller",
    "Crafters": "Hersteller",
    "Mats for 1×": "Material für 1×",
    "No materials known.": "Keine Materialien bekannt.",
    "material cost": "Materialkosten",
    "prices from": "Preise vom",
    "Auction price of the item": "Auktionspreis des Items",
    "Crafting is": "Herstellen ist",
    "cheaper than buying it.": "günstiger als kaufen.",
    "Buying it at the auction house is cheaper right now.": "Im Auktionshaus kaufen ist gerade günstiger.",
    "Order in the game": "Im Spiel bestellen",
    "Orders, cart and payment work in the Craftline window in the game – this page shows what the group can craft.":
        "Bestellungen, Warenkorb und Bezahlen laufen im Craftline-Fenster im Spiel – diese Seite zeigt, was die "
        "Gruppe herstellen kann.",
    "Search a recipe or item …": "Rezept oder Item suchen …",
    "Profession": "Beruf",
    "All professions": "Alle Berufe",
    "first 300": "die ersten 300",
    "Recipe": "Rezept",
    "Recipes": "Rezepte",
    "Nothing found.": "Nichts gefunden.",
    "Skill": "Skill",
    # professions, categories, sorting, rarity
    "Alchemy": "Alchemie", "Blacksmithing": "Schmiedekunst", "Enchanting": "Verzauberkunst",
    "Engineering": "Ingenieurskunst", "Leatherworking": "Lederverarbeitung", "Tailoring": "Schneiderei",
    "Cooking": "Kochkunst", "First Aid": "Erste Hilfe", "Mining": "Bergbau", "Jewelcrafting": "Juwelierskunst",
    "Inscription": "Inschriftenkunde", "Poisons": "Gifte",
    "Everything": "Alles", "Weapons": "Waffen", "Armor": "Rüstung", "Consumables": "Verbrauchbares",
    "Enchants": "Verzauberungen", "Bags": "Taschen", "Materials": "Materialien", "Other": "Sonstiges",
    "Name": "Name", "Mat cost: low to high": "Materialkosten: aufsteigend",
    "Mat cost: high to low": "Materialkosten: absteigend", "Most crafters": "Meiste Hersteller",
    "Auction price": "Auktionspreis",
    "Poor": "Schlecht", "Common": "Gewöhnlich", "Uncommon": "Ungewöhnlich", "Rare": "Selten", "Epic": "Episch",
    "Legendary": "Legendär", "Artifact": "Artefakt", "Heirloom": "Erbstück", "Junk": "Schrott",

    # ---- Craftline collection lists
    "Lists": "Listen",
    "What we gather": "Was wir sammeln",
    "Collection lists": "Sammellisten",
    "What the group wants to gather – made in Craftline in the game (“Lists” in the top bar). Who has what is counted in bags and bank of everyone who uploads.":
        "Was die Gruppe sammeln will – angelegt in Craftline im Spiel („Lists“ in der Kopfleiste). Wer was hat, "
        "wird in Taschen und Bank aller gezählt, die hochladen.",
    "complete": "komplett",
    "pieces": "Stück",
    "{n} line missing": "{n} Zeile fehlt",
    "{n} lines missing": "{n} Zeilen fehlen",
    "{n} item": "{n} Item",
    "{n} items": "{n} Items",
    "{n} list": "{n} Liste",
    "{n} lists": "{n} Listen",
    "{n} line": "{n} Zeile",
    "{n} lines": "{n} Zeilen",
    "No collection lists yet. Make one in Craftline in the game: “Lists” in the top bar.":
        "Noch keine Sammellisten. Leg eine in Craftline im Spiel an: „Lists“ in der Kopfleiste.",
    "‹ All lists": "‹ Alle Listen",
    "still to get for about": "Rest kostet etwa",
    "Have": "Vorhanden",
    "Who has it": "Wer hat es",
    "Price": "Preis",
    "Still costs": "Kostet noch",
    "AH": "AH",
    "craft": "herstellen",
    "* cheaper to craft than to buy. Prices from the last Craftline uploads. Orders and changes to the list: in Craftline in the game.":
        "* herstellen ist günstiger als kaufen. Preise aus den letzten Craftline-Uploads. Bestellungen und "
        "Änderungen an der Liste: in Craftline im Spiel.",
    "List by": "Liste von",
    "last change": "letzte Änderung",
    "last changed by you": "zuletzt von dir geändert",
    "your item counts for the lists are shared": "deine Item-Anzahlen für die Listen werden geteilt",
    "This list does not exist (any more).": "Diese Liste gibt es nicht (mehr).",
    "Quantities per player – takes part:": "Mengen pro Spieler – dabei sind:",
    "nobody ticked yet (in Craftline in the game)": "noch niemand angehakt (in Craftline im Spiel)",
    "each": "je Spieler",
    "per player": "pro Spieler",
    "{n} takes part": "{n} macht mit",
    "{n} take part": "{n} machen mit",

    "Who in the group has which profession – click a profession for its recipes in the shop.":
        "Wer in der Gruppe welchen Beruf hat – Klick auf einen Beruf zeigt seine Rezepte im Shop.",
    "{n} crafter": "{n} Hersteller",
    "{n} crafters": "{n} Hersteller",
    "Apprentice": "Lehrling", "Journeyman": "Geselle", "Expert": "Experte", "Artisan": "Fachmann",

    # ---- NameScore
    "Hall of fame": "Ruhmeshalle",
    "Judges": "Richter",
    "Judges – NameScore": "Richter – NameScore",
    "Look up a name …": "Namen nachschlagen …",
    "Type": "Art",
    "Guilds": "Gilden",
    "Companions": "Begleiter",
    "Score": "Score",
    "Votes": "Stimmen",
    "votes": "Stimmen",
    "Tags": "Tags",
    "No rated name found (a name needs 2 votes).": "Kein bewerteter Name gefunden (ein Name braucht 2 Stimmen).",
    "No name has 2 votes yet.": "Noch hat kein Name 2 Stimmen.",
    "Score = average rating out of 10 over the last 180 days, from 2 votes on. One vote per person counts. Who rated whom is never shown.":
        "Score = Durchschnitt von 10 über die letzten 180 Tage, ab 2 Stimmen. Pro Person zählt eine Stimme. Wer "
        "wen bewertet hat, wird nie gezeigt.",
    "new votes": "neue Stimmen",
    "Name of the week": "Name der Woche",
    "Busiest judge": "Fleißigster Richter",
    "Most used tag": "Beliebtester Tag",
    "New in the hall of fame": "Neu in der Ruhmeshalle",
    "Judge": "Richter",
    "Rank": "Rang",
    "Names rated": "Bewertete Namen",
    "No judges yet.": "Noch keine Richter.",
    "Players who switched off “show in judges” in NameScore are not listed.":
        "Wer in NameScore „show in judges“ ausgeschaltet hat, steht hier nicht.",
    "Player": "Spieler", "Guild": "Gilde",
    "Funny": "Lustig", "Creative": "Kreativ", "Wordplay": "Wortspiel", "Lore": "Lore", "Classic": "Klassiker",
    "Cute": "Süß", "Cringe": "Cringe",

    # ---- Gatherline
    "Routes – Gatherline": "Routen – Gatherline",
    "Gatherline routes": "Gatherline-Routen",
    "Zone": "Zone",
    "All zones": "Alle Zonen",
    "Node": "Vorkommen",
    "All nodes": "Alle Vorkommen",
    "Route": "Route",
    "Nodes": "Vorkommen",
    "Spawns": "Spawns",
    "Length": "Länge",
    "Shared by": "Geteilt von",
    "k yd": "Tsd. yd",
    "No routes shared yet. In Gatherline: share window of a route → “Share on Foreverline”.":
        "Noch keine Routen geteilt. In Gatherline: Teilen-Fenster einer Route → „Share on Foreverline“.",
    "Gold: the stops · the arrows show which way round the route goes.":
        "Gold: die Stopps · die Pfeile zeigen, in welche Richtung die Route läuft.",
    "Import in the game": "Im Spiel importieren",
    "Select the line, copy it (Ctrl+C), then in Gatherline": "Zeile markieren, kopieren (Strg+C), dann in Gatherline",
    "Routes → Import": "Routes → Import",
    "yards": "Yards",
    "real walking paths": "echte Laufwege",
    "Last change": "Letzte Änderung",

    # ---- GearShare
    "Drops – GearShare": "Drops – GearShare",
    "Drop database": "Drop-Datenbank",
    "Wish lists": "Wunschlisten",
    "Item, instance or boss …": "Item, Instanz oder Boss …",
    "Item": "Item",
    "Instance": "Instanz",
    "Boss": "Boss",
    "Seen by": "Gesehen von",
    "Times": "Mal",
    "No drops recorded yet.": "Noch keine Drops erfasst.",
    "Only what group members saw drop in instances. No names of who looted.":
        "Nur was Gruppenmitglieder in Instanzen droppen sahen. Keine Namen, wer gelootet hat.",
    "All instances": "Alle Instanzen",
    "No wish lists shared yet.": "Noch keine Wunschlisten geteilt.",
    "Greyed out = already has it. Item names appear once GearShare sends them; until then items show their number.":
        "Ausgegraut = hat es schon. Item-Namen erscheinen, sobald GearShare sie mitschickt; bis dahin steht die Nummer da.",

    "BiS": "BiS",
    "Unknown origin": "Herkunft unbekannt",
    "World drop": "Weltdrop",
    "Vendor": "Händler",
    "Filters": "Filter",
    "QR code for app.foreverline.de": "QR-Code für app.foreverline.de",
    "On your phone": "Auf dem Handy",
    "Scan the code with your phone's camera to open app.foreverline.de there. Log in with Discord, then it stays logged in for a week.":
        "Scanne den Code mit der Handykamera, dann öffnet sich app.foreverline.de dort. Mit Discord anmelden, danach bleibst du eine Woche angemeldet.",
    "Slot": "Platz", "Cloak": "Rücken", "Weapon": "Waffe", "Two-hand weapon": "Zweihandwaffe",
    "Shield": "Schild", "Held in off hand": "In Schildhand geführt", "Thrown": "Wurfwaffe",
    "Ammo": "Munition", "Bag": "Tasche",
    "Profession cooldown": "Berufs-Abklingzeit",
    "Profession cooldowns": "Berufs-Abklingzeiten",
    "CD in": "CD in",
    "CD ready": "CD bereit",
    "ready": "bereit",
    "The bot sends you a direct message when a profession cooldown of yours (Transmute, Mooncloth, Salt Shaker …) is ready.":
        "Der Bot schickt dir eine Direktnachricht, wenn eine deiner Berufs-Abklingzeiten (Transmutieren, Mondstoff, Salzstreuer …) bereit ist.",
    "No direct messages about your profession cooldowns.": "Keine Direktnachrichten zu deinen Berufs-Abklingzeiten.",
    "No direct messages": "Keine Direktnachrichten",
    "Send me direct messages": "Direktnachrichten schicken",
    "In Discord: /cd notify on or off.": "Im Discord: /cd notify on oder off.",
    "little data": "wenig Daten",
    "Item origins: ForeverDB (GPL-3.0) · includes Drop Tables contributors (CC BY-SA 4.0)":
        "Herkunftsdaten: ForeverDB (GPL-3.0) · enthält Daten der Drop-Tables-Mitwirkenden (CC BY-SA 4.0)",
    "Crafted": "Hergestellt",
    "Craftable": "Herstellbar",
    "Craftable by": "Herstellbar von",
    "Trash": "Trash",
    "Prices from the auction house (GearShare or Craftline); “craft” = material cost of the cheapest recipe in the group, the cheaper way is highlighted.":
        "Preise aus dem Auktionshaus (GearShare oder Craftline); „herstellen“ = Materialkosten des günstigsten Rezepts "
        "in der Gruppe, der günstigere Weg ist grün.",
    "Head": "Kopf", "Neck": "Hals", "Shoulder": "Schulter", "Shirt": "Hemd", "Chest": "Brust", "Waist": "Taille",
    "Legs": "Beine", "Feet": "Füße", "Wrist": "Handgelenke", "Hands": "Hände", "Finger": "Finger",
    "Trinket": "Schmuck", "Back": "Rücken", "Main hand": "Waffenhand", "Off hand": "Schildhand",
    "Ranged": "Distanz", "Tabard": "Wappenrock",
    "{n}. choice": "{n}. Wahl",

    # ---- Heatline
    "distance": "Strecke",
    "moving": "in Bewegung",
    "total time": "Gesamtzeit",
    "km/h moving": "km/h in Bewegung",
    "Zones": "Zonen",
    "Green: start · red: end.": "Grün: Start · Rot: Ziel.",
    "Where the group's characters have been. Only game-world positions; shared per character in Heatline.":
        "Wo die Charaktere der Gruppe unterwegs waren. Nur Positionen in der Spielwelt; geteilt pro Charakter in Heatline.",
    "This week": "Diese Woche",
    "7 days": "7 Tage",
    "All time": "Gesamt",
    "Nobody shares yet.": "Noch teilt niemand.",
    "Players": "Spieler",
    "Distance": "Strecke",
    "last logout": "zuletzt ausgeloggt",
    "Activities (last 30 days": "Aktivitäten (letzte 30 Tage",
    "Whose heatmap": "Wessen Heatmap",
    "Whole group": "Ganze Gruppe",
    "{km} km in this zone.": "{km} km in dieser Zone.",
    "{km} km in this zone by {n} player.": "{km} km in dieser Zone von {n} Spieler.",
    "{km} km in this zone by {n} players.": "{km} km in dieser Zone von {n} Spielern.",
    "The brighter, the more often someone went there.": "Je heller, desto öfter war jemand dort.",

    # ---- Paceline
    "Leaderboards": "Bestenlisten",
    "Character": "Charakter",
    "Time": "Zeit",
    "XP": "EP",
    "ghost text": "Ghost-Text",
    "One entry per person (best time). Runs whose numbers do not add up are hidden.":
        "Ein Eintrag pro Person (Bestzeit). Läufe, deren Zahlen nicht aufgehen, werden ausgeblendet.",
    "Paceline leaderboards": "Paceline-Bestenlisten",
    "Fastest finished RestedXP guides. Rank 1 of every guide comes into the game as a ghost through the Foreverline app.":
        "Schnellste abgeschlossene RestedXP-Guides. Platz 1 jedes Guides kommt über die Foreverline-App als Ghost ins Spiel.",
    "Guide": "Guide",
    "Best": "Bestzeit",
    "No finished guides shared yet.": "Noch keine abgeschlossenen Guides geteilt.",
    "Ghost – Paceline": "Ghost – Paceline",
    "Ghost of": "Ghost von",
    "Without the Foreverline app: copy the line, then in the game type":
        "Ohne Foreverline-App: Zeile kopieren, dann im Spiel",
    "and paste it.": "eingeben und einfügen.",

    # ---- messages from the server
    "Login cancelled": "Anmeldung abgebrochen",
    "The Discord login was cancelled or has expired. Please try again.":
        "Die Discord-Anmeldung wurde abgebrochen oder ist abgelaufen. Bitte versuch es noch einmal.",
    "Discord did not answer": "Discord hat nicht geantwortet",
    "Logging in with Discord did not work. Please try again in a moment.":
        "Die Anmeldung mit Discord hat nicht geklappt. Bitte versuch es gleich noch einmal.",
    "No access": "Kein Zugang",
    "This page is only for members of our group's Discord server.":
        "Diese Seite ist nur für Mitglieder unseres Gruppen-Discord-Servers.",
    "Not found": "Nicht gefunden",
    "Nobody in the group knows this recipe (any more).": "Niemand in der Gruppe kennt dieses Rezept (mehr).",
    "This person has not uploaded anything.": "Diese Person hat nichts hochgeladen.",
    "Deleted": "Gelöscht",
    "Your account and everything you uploaded have been deleted.": "Dein Konto und alles, was du hochgeladen hast, wurden gelöscht.",
    "This route is not shared (any more).": "Diese Route wird nicht (mehr) geteilt.",
    "Nobody has finished this guide yet.": "Diesen Guide hat noch niemand abgeschlossen.",
    "This run is not shared.": "Dieser Lauf wird nicht geteilt.",
    "Nobody shares this zone.": "Diese Zone teilt niemand.",
    "Nothing shared.": "Nichts geteilt.",
}


def _ranks() -> None:
    # NameScore judge ranks: the English names map to the German ones of the same rank
    from . import namescore
    from .discordbot import RANK_NAMES
    for f in ("H", "A"):
        for en, de in zip(namescore.RANKS[f], RANK_NAMES["de"][f]):
            DE.setdefault(en, de)


def t(text, **kw) -> str:
    if text is None:
        return ""
    s = str(text)
    s = DE.get(s, EN.get(s, s)) if current.get() == "de" else EN.get(s, s)
    return s.format(**kw) if kw else s


def tn(one: str, many: str, n: int, **kw) -> str:
    return t(one if n == 1 else many, n=n, **kw)


def tsub(sub: str) -> str:
    """NameScore's "Player", "Guild", "Companion of X"."""
    if sub and sub.startswith("Companion of ") and current.get() == "de":
        return "Begleiter von " + sub[len("Companion of "):]
    return t(sub)


def pick(accept_language: str | None) -> str:
    for part in (accept_language or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGS:
            return code
    return "en"


_ranks_done = False


def setup(env) -> None:
    global _ranks_done
    if not _ranks_done:
        _ranks()
        _ranks_done = True
    env.globals.update(t=t, tn=tn, tsub=tsub)
    env.filters["tr"] = t
