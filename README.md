# magira-engine

Eine [Godot 4](https://godotengine.org/).NET-Spiel-Engine mit C#-Codebasis und GUT-Tests.

## Voraussetzungen

- **Godot 4.7.2** mit Mono (Download: [Godot Releases](https://github.com/godotengine/godot/releases/tag/4.7.2-stable))
- **Python 3** (für die Leak-Checks in `tools/`)
- **dotnet** (für den C#-Build und `dotnet test`)
- **Git**

## Projektstruktur

```
.
├── game/                  # Godot-Projekt
│   ├── game.csproj        # C#-Projekt (net8.0)
│   ├── project.godot      # Godot-Projektkonfiguration
│   ├── Logic/             # C#-Logik ohne Godot-Abhängigkeit
│   ├── addons/gut/        # GUT-Testframework (importiert)
│   └── tests/             # GUT-Tests (.gd)
├── tests/
│   └── Game.Tests/        # xUnit-Tests für game/Logic (net8.0)
├── scripts/
│   ├── check-messages     # Prüft Commits (Nachrichten, Dateien), PR-Texte und Branch-Namen (CI)
│   └── test.sh            # Startet alle Tests (dotnet, GUT, Python)
├── tools/
│   ├── leak_check.py      # Sucht nach Namen in Quelldateien
│   ├── leak_hashes.py     # Erstellt Hashes von Namen zur Leak-Prüfung
│   └── leak_common.py     # Gemeinsame Funktionen
├── tools/tests/
│   ├── test_check_messages.py  # Python-Tests für scripts/check-messages
│   └── test_leak.py       # Python-Tests für die Leak-Tools
└── .github/workflows/
    ├── ci.yml             # GitHub Actions CI (Tests)
    └── leak-check.yml     # GitHub Actions Leak-Check
```

## Tests starten

Alle Tests auf einmal:

```sh
./scripts/test.sh
```

Das Skript führt drei Test-Suiten nacheinander aus:

| Suite | Beschreibung | Voraussetzung |
|-------|-------------|----------------|
| `dotnet test` | xUnit-Tests in `tests/Game.Tests` (.NET) | .NET SDK |
| `GUT (game/tests)` | Godot-Szenario-Tests (headless) | `godot-mono` |
| `Python (tools/tests)` | Unit-Tests für Leak-Tools | Python 3 |

> **Hinweis:** `dotnet test` führt die xUnit-Tests in `tests/Game.Tests` aus; `scripts/test.sh` schlägt fehl, wenn dabei kein Test ausgeführt wurde. Die GUT-Suite enthält einen Rauchtest in `game/tests/test_smoke.gd`.

Einzelne Suiten lassen sich ebenfalls ausführen:

```sh
# Nur dotnet
dotnet test

# Nur GUT-Tests (erfordert vorherigen Import)
godot-mono --headless --path game --import
godot-mono --headless --path game \
    -s res://addons/gut/gut_cmdln.gd \
    -gconfig= -gdir=res://tests -ginclude_subdirs -gexit

# Nur Python-Tests
python3 -m unittest discover -s tools/tests
```

> **Hinweis:** Es wird empfohlen, `./scripts/test.sh` zu verwenden, da es alle Voraussetzungen (z. B. Godot-Import für GUT) selbstständig handhabt.

## Leak-Check

Die Leak-Tools in `tools/` suchen in Textdateien sowie in Datei- und Verzeichnisnamen nach Namen aus einer Klartextliste oder einer gesalzenen SHA-256-Hash-Datei, damit vertrauliche Namen (z. B. von Charakteren) nicht im Repo oder in Logs landen.

```sh
# Klartext-Namensliste prüfen
python3 tools/leak_check.py --names namen.txt

# Hash-basierte Prüfung (empfohlen, keine Klartextnamen im Repo)
python3 tools/leak_hashes.py --names namen.txt --salt salt.txt --out namen.hashes
python3 tools/leak_check.py --hashes namen.hashes --salt salt.txt
```

- `--root .` — Root-Verzeichnis anpassen (Standard: aktuelles Verzeichnis)
- `--staged` — Nur gestagte Dateien prüfen (Git-Index)
- `--message DATEI` — Nur eine Commit-Nachricht prüfen (nicht zusammen mit `--staged` oder `--commit`)
- `--commit SHA` — Nur die in diesem Commit hinzugefügten oder geänderten Dateien prüfen (Pfade und Inhalt aus dem Commit)
- `--ignore erlaubt.txt` — Erlaubte Wörter/Wortfolgen ausschließen
- `--zeige-woerter` — Gefundene Namen zusätzlich zur Datei:Zeile ausgeben

Pro Treffer wird nur `Datei:Zeile` ausgegeben (ohne den gefundenen Namen), damit die Ausgabe auch in Logs sicher ist. Mit `--zeige-woerter` wird das Wort angehängt.

Treffer in Datei- oder Verzeichnisnamen erscheinen als `Datei: Name im Pfad`. Betroffene
Pfadteile werden in allen Meldungen durch `***` ersetzt (z. B. `art/***/icon.png`);
`--zeige-woerter` zeigt den vollen Pfad.

**Exit-Code:** 0 = keine Treffer, 1 = Treffer gefunden, 2 = Fehler (auch bei leerer Namens-
oder Hash-Liste, fehlerhafter Hash-Zeile, `--root` ohne Verzeichnis oder nicht lesbarer Datei).

- **Pfade:** Die Namen aller geprüften Dateien und ihrer Verzeichnisse werden
  geprüft, auch bei Binärdateien und `.uid`.
- **Inhalt geprüft:** jede Datei ohne NUL-Byte, unabhängig von der Endung. Dateien mit NUL-Byte
  gelten als binär (außer Texte mit UTF-16/32-BOM); bei Dateien über 5 MB zählen dafür die
  ersten 8 KB. Der Inhalt von `.uid` wird nicht geprüft, `game/addons` gar nicht.
- **3D-Modelle (`.glb`):** Von binären glTF-Dateien (erkannt an den Magic Bytes `glTF`, nicht an
  der Endung) wird der komplette JSON-Chunk geprüft (Node-, Mesh-, Material-, Animationsnamen),
  der Binärteil nicht. Die Zeilennummer zählt im JSON. Ein abgeschnittenes oder ungültiges GLB
  gilt als nicht lesbar (Warnung, Exit-Code 2), ebenso eine `.glb`-Datei, von der nur der
  Git-LFS-Zeiger vorliegt (dann `git lfs pull` ausführen). Mit `--staged` und `--commit`
  wird der Inhalt über Git LFS geholt.
- **Dateiliste:** In einem Git-Arbeitsbaum versionierte Dateien (auch in `bin`/`obj`) und
  unversionierte, nicht ignorierte Dateien, ohne Git alle Dateien. Unversionierte Dateien und
  Dateien ohne Git werden in `.git`, `.godot`, `.mono`, `bin` und `obj` übersprungen.
- **Kodierungen:** UTF-8, UTF-16/32 mit BOM und Windows-1252 (Bytes, die kein gültiges UTF-8 sind).
  UTF-16/32 ohne BOM gilt wegen der NUL-Bytes als binär.
- **Escapes:** `\uXXXX` (auch Surrogatpaare), z. B. aus `json.dump` oder C#-/GDScript-Strings,
  wird zusätzlich aufgelöst geprüft. Ebenso gelten `\n`, `\r` und `\t` zusätzlich als Leerraum,
  damit z. B. `Max\nMustermann` gefunden wird; der Originaltext wird weiter geprüft (Windows-Pfade
  wie `C:\new`). Andere Escape-Formen (`\UXXXXXXXX`, `\xXX`) werden nicht aufgelöst.
- **Zeichenreferenzen:** XML-/HTML-Referenzen, dezimal (`&#228;`), hexadezimal (`&#xE4;`) und
  benannt (`&auml;`, `&apos;`), werden in allen Dateien zusätzlich aufgelöst geprüft; ohne
  Semikolon (`&#228`), doppelt kodiert (`&amp;#228;`) oder in der DTD selbst definiert nicht.
- **Zusammenschreibung:** Mehrteilige Einträge werden auch als ein Wort gefunden
  (`Max Mustermann` trifft `maxmustermann` und `MAXMUSTERMANN`), wenn diese Form ohne
  Leerzeichen, Bindestriche und Apostrophe mindestens 6 Buchstaben hat; kürzere fielen zu oft
  mit gewöhnlichen Wörtern zusammen. Als Teil eines längeren Wortes (`npcmaxmustermann`) wird
  sie nicht gefunden. Ausnahmen über `--ignore`: `maxmustermann` erlaubt nur diese Form,
  `Max Mustermann` beide.
- **Hashes neu erzeugen:** Ältere Hash-Dateien funktionieren weiter, enthalten die
  Zusammenschreibungen aber nicht. Die Datei mit `leak_hashes.py` neu erzeugen und das
  Repo-Secret `LEAK_HASHES` mit dem neuen Inhalt aktualisieren.
- **Genitiv-s:** Einträge gelten auch mit deutschem Genitiv-s: `Max Mustermann` trifft
  `Max Mustermanns`, `maxmustermanns` und `max_mustermanns.png`, `Jörg Müller` auch
  `Joerg Muellers`. Voraussetzung: Der Eintrag hat mindestens 4 Buchstaben (`MIN_GENITIV`;
  sonst würde z. B. aus `Han` der Name `Hans`) und endet nicht auf s, ß, x oder z.
  `--ignore` erlaubt mit einem Eintrag auch dessen Genitiv. Hash-Dateien bis `v2` enthalten
  die Genitivformen nicht: Die Datei mit `leak_hashes.py` neu erzeugen und das Repo-Secret
  `LEAK_HASHES` mit dem neuen Inhalt aktualisieren.
- **Formatversion:** Die Kopfzeile der Hash-Datei nennt die Version (`leak_hashes v3`).
  Ist sie älter oder neuer als die der Tools oder fehlt die Kopfzeile, warnt `leak_check`
  auf stderr (im Full-Tree-Lauf und mit `--staged`, nicht mit `--message` und `--commit`).
  Der Exit-Code bleibt gleich. Bei älterer Version die Datei neu erzeugen und das Secret
  `LEAK_HASHES` aktualisieren, bei neuerer zuerst die Tools aktualisieren.
- **Typografische Zeichen:** Einträge der Namens- und Ignore-Liste mit Zeichen wie in `O’Brien`
  gelten auch für die ASCII-Schreibweise `O'Brien` (in der Hash-Datei zwei Hashes). Hash-Dateien
  aus älteren Versionen, deren Liste solche Zeichen enthält, müssen neu erzeugt werden (auch das
  Secret `LEAK_HASHES`).
- **Umlaute und ß:** Einträge der Namens- und Ignore-Liste gelten auch in ASCII-Umschrift
  (ä→ae, ö→oe, ü→ue, ß→ss): `Jörg Müller` trifft auch `joerg_mueller`, `JoergMueller` und
  `Joerg Mueller`, `Weißhaupt` auch `Weisshaupt` und `WEISSHAUPT`. Zusätzlich wird nur ß→ss
  ersetzt, damit `Jörg Weiß` auch `JÖRG WEISS` trifft. Nicht erkannt werden gemischte
  Schreibweisen (`Jörg Mueller`) und weggelassene Umlautpunkte (`Jorg Muller`); umgekehrt
  trifft ein Eintrag `Joerg` nicht `Jörg`. Hash-Dateien aus älteren Versionen enthalten die
  Umschriften nicht: Wenn die Liste Umlaute oder ß enthält, die Datei mit `leak_hashes.py`
  neu erzeugen und das Repo-Secret `LEAK_HASHES` mit dem neuen Inhalt aktualisieren.
- **Große Dateien:** über 1 MB wird blockweise (~1 MB, an Zeilenenden getrennt) geprüft,
  damit der Speicher begrenzt bleibt; Namen über eine Blockgrenze werden gefunden.
- **Pre-Commit:** `cp scripts/pre-commit .git/hooks/pre-commit`; Pfade über `LEAK_HASHES`
  und `LEAK_SALT` (Standard `~/.config/magira/`). Ohne die Dateien wird übersprungen.
- **Commit-Nachrichten:** `cp scripts/commit-msg .git/hooks/commit-msg` installiert einen
  Hook, der jede neue Nachricht mit `--message DATEI` prüft; Pfade wie beim Pre-Commit.
  Ausgegeben wird `COMMIT_EDITMSG:Zeile`. Auch `#`-Zeilen zählen (Git behält sie z. B.
  bei `commit -m`), also auch Branch- und Dateinamen im Kommentarblock des Editors;
  der Diff von `commit -v` zählt nicht. Die abgelehnte Nachricht bleibt in der von
  `git rev-parse --git-path COMMIT_EDITMSG` genannten Datei.
- **CI:** Job `leak-check` läuft, wenn die Repo-Secrets `LEAK_HASHES` (Dateiinhalt) und
  `LEAK_SALT` (Dateiinhalt) gesetzt sind, sonst wird er mit Hinweis übersprungen.
  Er prüft den Dateibaum und über `scripts/check-messages` alle Commits des PRs bzw. Pushes
  sowie PR-Titel, -Text (auch nach deren Bearbeitung) und den Namen des Quell-Branches. Bei jedem Commit zählen die Nachricht
  und die Pfade und Inhalte der darin hinzugefügten oder geänderten Dateien. So fällt auch ein
  Name auf, den ein späterer Commit wieder entfernt; er muss dann aus der Historie verschwinden.
  Bei Merge-Commits zählen nur Dateien, die von allen Eltern abweichen. Ist die Basis unbekannt
  (z. B. nach einem Force-Push), wird die gesamte Historie geprüft. Ausgegeben wird
  `commit-SHA:Zeile` (Nachricht), `commit-SHA:Datei:Zeile`, `commit-SHA:Datei: Name im Pfad`,
  `pr-title:Zeile`, `pr-body:Zeile` oder `pr-branch:1`. Der Check kann die Veröffentlichung
  eines Branch-Namens nicht verhindern, nur melden. Bekannte Grenze: GitHub selbst kann den
  Branch-Namen in den Checkout-Zeilen des Logs anzeigen.

## Lizenz

[MIT License](LICENSE) © 2026 2eno
