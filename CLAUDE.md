# CLAUDE.md

magira-engine ist eine Godot-4-.NET-Spiel-Engine (GDScript und C#). Das Projekt liegt in `game/`.

## Tests

```sh
./scripts/test.sh
```

- Das Skript führt alle Testarten aus (`dotnet test`, GUT-Tests aus `game/tests` headless, Python-Tests aus `tools/tests`). Bei jedem Fehler endet es mit Exit-Code != 0.
- Der Godot-Befehl kommt aus `GODOT` (Standard `godot-mono`), z. B. `GODOT=/pfad/zu/godot ./scripts/test.sh`.
- Die CI (`.github/workflows/ci.yml`, Job `tests`) ruft dasselbe Skript auf. Neue Testarten kommen als `run_suite`-Zeile in `scripts/test.sh`.
- Ohne Godot-Mono und dotnet läuft nur die Python-Suite: `python3 -m unittest discover -s tools/tests`.

## Struktur

- `game/` – Godot-Projekt (`project.godot`, `game.csproj`)
- `game/tests/` – GUT-Tests (GDScript)
- `game/addons/gut/` – GUT-Framework (Fremdcode, nicht ändern)
- `tools/` – Python-Werkzeuge (`leak_check.py`: Namens-Leak-Prüfung) und `tools/tests/`
- `scripts/test.sh` – zentraler Testlauf für lokal und CI
- `.github/workflows/ci.yml` – CI (Godot und .NET 8 werden dort geladen)

## Harte Regeln

- Nie auf `main` pushen. Änderungen laufen über Branch und PR.
- `game/addons/` nicht ändern (Fremdcode); `leak_check.py` ignoriert den Pfad ebenfalls.
- CI-Workflow und Godot-/.NET-Versionen in `ci.yml` nicht ohne Auftrag ändern.
- Binärdateien (`*.png`, `*.wav`, `*.ogg`, `*.blend`, `*.glb`) liegen in Git LFS (`.gitattributes`).
- Keine Klartext-Namenslisten oder Salts einchecken, die `leak_check.py` verwendet.
- Generierte Ordner (`.godot/`, `.mono/`, `bin/`, `obj/`) nicht einchecken.
- Themenregeln stehen in `.claude/rules/`.
