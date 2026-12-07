# magira-engine

Eine [Godot 4](https://godotengine.org/).NET-Spiel-Engine mit C#-Codebasis und GUT-Tests.

## Voraussetzungen

- **Godot 4.7.2** mit Mono/.NET (Download: [Godot Releases](https://github.com/godotengine/godot/releases/tag/4.7.2-stable))
- **.NET 8 SDK** (wird von Godot .NET benötigt)
- **Python 3** (für die Leak-Checks in `tools/`)
- **dotnet** (für C#-Build und `dotnet test`)
- **Git**

## Projektstruktur

```
.
├── game/                  # Godot-Projekt
│   ├── game.csproj        # C#-Projekt (net8.0)
│   ├── project.godot      # Godot-Projektkonfiguration
│   ├── addons/gut/        # GUT-Testframework (importiert)
│   └── tests/             # GUT-Tests (.gd)
├── scripts/
│   └── test.sh            # Startet alle Tests (dotnet, GUT, Python)
├── tools/
│   ├── leak_check.py      # Sucht nach Namen in Quelldateien
│   ├── leak_hashes.py     # Erstellt Hashes von Namen zur Leak-Prüfung
│   └── leak_common.py     # Gemeinsame Funktionen
├── tools/tests/
│   └── test_leak.py       # Python-Tests für die Leak-Tools
└── .github/workflows/
    └── ci.yml             # GitHub Actions CI
```

## Tests starten

Alle Tests auf einmal:

```sh
./scripts/test.sh
```

Das Skript führt drei Test-Suiten nacheinander aus:

| Suite | Beschreibung | Voraussetzung |
|-------|-------------|----------------|
| `dotnet test` | C#-Unit-Tests (.NET) | .NET SDK |
| `GUT (game/tests)` | Godot-Szenario-Tests (headless) | `godot-mono` |
| `Python (tools/tests)` | Unit-Tests für Leak-Tools | Python 3 |

Einzelne Suiten lassen sich ebenfalls ausführen:

```sh
# Nur C#-Tests
dotnet test game/game.csproj

# Nur GUT-Tests
godot-mono --headless --path game -s res://addons/gut/gut_cmdln.gd -gdir=res://tests -gexit

# Nur Python-Tests
python3 -m unittest discover -s tools/tests
```

> **Hinweis:** Detaillierte Informationen zum Testen und zur CI findest du in [CLAUDE.md](CLAUDE.md).

## Leak-Check

Die Leak-Tools in `tools/` durchsuchen den Code nach Namen (z. B. von Charakteren oder NPCs),
um versehentliche Festkodierungen zu entdecken.

```sh
# Klartext-Namensliste prüfen
python3 tools/leak_check.py --names namen.txt

# Hash-basierte Prüfung (empfohlen, keine Klartextnamen im Repo)
python3 tools/leak_hashes.py --names namen.txt --salt salt.txt --out namen.hashes
python3 tools/leak_check.py --hashes namen.hashes --salt salt.txt
```

- `--root .` — Root-Verzeichnis anpassen (Standard: aktuelles Verzeichnis)
- `--staged` — Nur gestagte Dateien prüfen (Git-Index)
- `--ignore erlaubt.txt` — Erlaubte Wörter ausschließen

## Lizenz

[MIT License](LICENSE) © 2026 2eno
