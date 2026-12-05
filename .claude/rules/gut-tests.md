---
paths:
  - "game/tests/**"
---
# GUT-Tests
- Testdateien heißen `test_*.gd` in `game/tests/` (Unterordner erlaubt, `-ginclude_subdirs`).
- Lauf headless über `./scripts/test.sh`; GUT braucht vorher `godot-mono --headless --path game --import` (macht das Skript selbst).
- `*.gd.uid`-Dateien gehören zu den Skripten und werden mit eingecheckt.
