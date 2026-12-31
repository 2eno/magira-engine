---
paths:
  - "tools/**/*.py"
---
# Python-Werkzeuge
- Nur Standardbibliothek; Tests mit `unittest` in `tools/tests/` (`python3 -m unittest discover -s tools/tests`).
- Bezeichner und Meldungen sind deutsch; diesen Stil beibehalten.
- `leak_check.py` gibt pro Treffer nur `Datei:Zeile` aus, nie das gefundene Wort (Ausgabe kann in Logs landen). Das beibehalten; Wörter nur mit `--zeige-woerter`.
- Exit-Codes von `leak_check.py`: 0 keine Treffer, 1 Treffer, 2 Fehler.
