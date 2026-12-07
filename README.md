# magira-engine

Godot/C#-Spiel-Engine. Tests: `./scripts/test.sh` (siehe `CLAUDE.md`).

## Leak-Check (Namen in Dateien)

`tools/leak_check.py` sucht in Textdateien nach Namen aus einer Liste. Die Liste liegt
nie im Repo, sondern nur als gesalzene Hashes (`tools/leak_hashes.py` erzeugt sie).
Treffer werden nur als `Datei:Zeile` ausgegeben, nicht mit dem Wort.

```sh
python3 tools/leak_check.py --hashes namen.hashes --salt salt.txt            # ganzer Baum
python3 tools/leak_check.py --hashes namen.hashes --salt salt.txt --staged   # nur Index
```

Exit-Code 0 = sauber, 1 = Treffer, 2 = Fehler.

- **Geprüft:** `.gd .cs .md .json .tres .tscn .cfg .txt .py .yml .yaml .svg .import`.
  Nicht geprüft: `.uid`, Binärdateien (NUL-Byte), `game/addons`, `.git`, `.godot`, `.mono`, `bin`, `obj`.
- **Große Dateien:** über 5 MB wird blockweise (~1 MB, 3 Zeilen Überlappung) geprüft,
  damit der Speicher begrenzt bleibt.
- **Pre-Commit:** `cp scripts/pre-commit .git/hooks/pre-commit`; Pfade über `LEAK_HASHES`
  und `LEAK_SALT` (Standard `~/.config/magira/`). Ohne die Dateien wird übersprungen.
- **CI:** Job `leak-check` läuft, wenn die Repo-Secrets `LEAK_HASHES` (Dateiinhalt) und
  `LEAK_SALT` (Dateiinhalt) gesetzt sind, sonst wird er mit Hinweis übersprungen.
