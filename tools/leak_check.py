#!/usr/bin/env python3
"""Sucht in Textdateien nach Namen aus einer Klartextliste oder einer Hash-Datei.

    python3 tools/leak_check.py --names klartext.txt [--root .] [--staged]
    python3 tools/leak_check.py --hashes namen.hashes --salt salt.txt [--root .] [--staged]
        [--ignore erlaubt.txt] [--zeige-woerter]

Mit --message DATEI wird statt des Verzeichnisbaums nur eine Commit-Nachricht
geprueft (fuer den commit-msg-Hook).

Mit --commit SHA werden nur die Dateien geprueft, die dieser Commit hinzufuegt oder
aendert, mit dem Inhalt aus dem Commit; bei einem Merge nur solche, die von allen
Eltern abweichen. --root bestimmt dann nur das Repo: Geprueft wird immer der ganze
Commit, auch die Eingabedateien selbst, falls sie darin liegen. Vor jeder Meldung
steht "commit-SHA:".

Geprueft wird der Inhalt jeder Datei ohne NUL-Byte (mit UTF-16/32-BOM auch trotz
NUL-Bytes), ausser .uid; game/addons bleibt ganz aussen vor. In einem
Git-Arbeitsbaum sind das alle versionierten Dateien und die nicht ignorierten
unversionierten, sonst alle Dateien. Unversionierte Dateien und Dateien ohne Git
werden in .git, .godot, .mono, bin und obj uebersprungen.

Von binaeren glTF-Dateien (GLB, erkannt an den Magic Bytes) wird der JSON-Chunk
geprueft. Ein ungueltiges GLB und eine .glb-Datei, von der nur der Git-LFS-Zeiger
vorliegt, gelten als nicht lesbar.

Aus jedem Text werden alle Wortfolgen aus 1 bis 4 Woertern gebildet, normalisiert
(NFC, Kleinschreibung, Leerraum) und mit der Liste bzw. den Hashes verglichen.
Woerter werden auf zwei Arten gebildet: mit Bindestrich/Apostroph als ein Wort
("Jean-Luc") und als reine Buchstabenfolgen, auch an Unterstrichen und
CamelCase-Grenzen geteilt ("npc_MaxMuster" -> "npc", "max", "muster").
Benachbarte Buchstabenfolgen werden mit Leerzeichen, '-' und "'" verbunden
("jean_luc" trifft "Jean-Luc"); typografische Apostrophe und Unicode-Bindestriche
gelten auch als "'" bzw. "-". Zusaetzlich zum Originaltext werden Fassungen mit
aufgeloesten \\uXXXX-Escapes (z. B. aus json.dump), mit \\n, \\r und \\t als
Leerzeichen und mit aufgeloesten XML-/HTML-Zeichenreferenzen (z. B. "&#228;",
"&apos;") geprueft.
Mehrteilige Eintraege gelten auch zusammengeschrieben ("Max Mustermann" trifft
"maxmustermann"), wenn diese Form mindestens 6 Buchstaben hat. Hash-Dateien
enthalten diese Formen nur, wenn leak_hashes.py sie mit erzeugt hat.
Eintraege und ihre Zusammenschreibungen gelten auch mit Genitiv-s ("Max Mustermann"
trifft "Max Mustermanns"), wenn sie mindestens 4 Buchstaben haben und nicht auf
s, ß, x oder z enden. Auch hier braucht es eine neu erzeugte Hash-Datei.
Passt die Formatversion in der Kopfzeile der Hash-Datei nicht (aelter, neuer oder
fehlt), erscheint eine Warnung auf stderr, ausser bei --message und --commit. Der
Exit-Code bleibt gleich.

Geprueft werden auch die Datei- und Verzeichnisnamen all dieser Dateien,
unabhaengig von Endung und Inhalt (auch bei .uid). Symlinks werden nicht verfolgt;
geprueft wird stattdessen ihr Zieltext, ebenfalls unabhaengig von der Endung, weil
Git genau diesen Text speichert.

Ausgabe pro Treffer nur "Datei:Zeile" bzw. "Datei: Name im Pfad" - ohne das Wort,
weil die Ausgabe auch in Logs oder bei einer KI landen kann. Pfadteile mit einem
Treffer werden in allen Meldungen durch "***" ersetzt. Mit --zeige-woerter kommt
das Wort dazu und der Pfad wird vollstaendig angezeigt.

Exit-Code: 0 = keine Treffer, 1 = Treffer, 2 = Fehler (auch bei leerer Namens- oder
Hash-Liste, fehlerhafter Hash-Zeile, --root ohne Verzeichnis oder wenn eine Datei nicht
lesbar bzw. ein Verzeichnis nicht auflistbar war und deshalb nicht geprueft werden
konnte; Treffer haben dann Vorrang: 1).
"""

import argparse
import codecs
import io
import os
import re
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from leak_common import (  # noqa: E402
    HASH_VERSION, MAX_WOERTER, hash_name, iter_kandidaten, lies_hashes, lies_liste, lies_salt, mit_genitiv,
    mit_zusammenschreibung, nach_ascii, nicht_auffindbare_zeilen, wortzahlen,
)

# Arbeitsbaum-Dateien ueber dieser Groesse werden zeilenweise gelesen statt komplett geladen.
MAX_GANZ_BYTES = 5 * 1024 * 1024
# Texte ueber dieser Laenge werden blockweise geprueft.
BLOCK_BYTES = 1024 * 1024
# Hoechstzahl gemerkter Wortfolgen in Pruefer; danach wird der Cache geleert.
MAX_CACHE = 100_000
SCHERE = " ------------------------ >8 ------------------------"  # nach dem Kommentarzeichen
# Jede Datei gilt als Text, unabhaengig von der Endung; Binaerdateien erkennt
# lies_datei an NUL-Bytes. Ausgenommen sind nur der Inhalt von .uid (enthaelt
# nur eine technische ID) und fremde Addons.
# Ausnahme: Mit UTF-16/32-BOM gilt eine Datei trotz NUL-Bytes als Text. Ohne BOM
# wird UTF-8 gelesen; ungueltige Bytes werden als Windows-1252 gedeutet.
IGNORIERTE_ENDUNGEN = {".uid"}
IGNORIERTE_PFADE = {"game/addons"}
# UTF-32 zuerst: die UTF-32-LE-BOM beginnt mit der UTF-16-LE-BOM.
BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"),
)

GLB_MAGIC = b"glTF"
LFS_ANFANG = b"version https://git-lfs.github.com/spec/v1"


class UngueltigesGlb(OSError):
    """Abgeschnittenes oder fehlerhaftes GLB: der JSON-Chunk ist nicht pruefbar."""


class LfsInhaltFehlt(OSError):
    """Statt des Modells liegt nur der Git-LFS-Zeiger vor."""


def _als_cp1252(fehler):
    """Deutet nur die ungueltigen Bytes als Windows-1252, damit ein einzelnes
    fremdes Byte die UTF-8-Umlaute im Rest der Datei nicht verfaelscht."""
    return fehler.object[fehler.start:fehler.end].decode("cp1252", "replace"), fehler.end


codecs.register_error("leak_cp1252", _als_cp1252)

# Build-Ausgabe. Gilt nie fuer versionierte oder gestagte Dateien.
IGNORIERTE_ORDNER = {".git", ".godot", ".mono", "bin", "obj"}


def ist_ausgeschlossen(relpfad):
    """relpfad mit '/' als Trenner, relativ zu --root."""
    return any(relpfad == p or relpfad.startswith(p + "/") for p in IGNORIERTE_PFADE)


def ist_textdatei(relpfad):
    """Ob der Inhalt geprueft wird (der Name wird immer geprueft)."""
    return os.path.splitext(relpfad)[1].lower() not in IGNORIERTE_ENDUNGEN


def dateien_im_baum(root, unlistbar, praefix=""):
    """Alle Dateien unter root/praefix, ohne Git.
    Nicht auflistbare Verzeichnisse kommen in die Menge unlistbar."""
    def merke(fehler):
        unlistbar.add(os.path.relpath(fehler.filename, root).replace(os.sep, "/"))

    for ordner, unterordner, dateien in os.walk(os.path.join(root, praefix), onerror=merke):
        rel_ordner = os.path.relpath(ordner, root).replace(os.sep, "/")
        rel_ordner = "" if rel_ordner == "." else rel_ordner + "/"
        unterordner[:] = sorted(
            u for u in unterordner
            if u not in IGNORIERTE_ORDNER and not ist_ausgeschlossen(rel_ordner + u + "/x")
        )
        # os.walk folgt Verzeichnis-Symlinks nicht; Name und Zieltext werden trotzdem geprueft.
        links = [u for u in unterordner if os.path.islink(os.path.join(ordner, u))]
        for name in sorted(dateien + links):
            rel = rel_ordner + name
            if not ist_ausgeschlossen(rel):
                yield rel


def _git(root, *args):
    return subprocess.run(["git", "-C", root] + list(args), check=True, capture_output=True).stdout


def _git_pfade(root, *args):
    return _git(root, *args).decode("utf-8", "surrogateescape").split("\0")


def _git_unversionierte(root, unlistbar):
    """Unversionierte, nicht ignorierte Dateien. Ein nicht auflistbares Verzeichnis
    meldet Git nur als Warnung (Exit-Code 0); es kommt in die Menge unlistbar."""
    lauf = subprocess.run(["git", "-C", root, "ls-files", "-z", "--others", "--exclude-standard"],
                          check=True, capture_output=True, env=dict(os.environ, LC_ALL="C"))
    # Die Pfade in Warnungen gelten ab der Wurzel des Arbeitsbaums, nicht ab root.
    praefix = _git(root, "rev-parse", "--show-prefix").rstrip(b"\n")
    muster = rb"^warning: could not open directory '" + re.escape(praefix) + rb"(.*?)/?': "
    for ordner in re.findall(muster, lauf.stderr, re.MULTILINE):
        ordner = ordner.decode("utf-8", "surrogateescape")
        if IGNORIERTE_ORDNER.isdisjoint(ordner.split("/")) and not ist_ausgeschlossen(ordner):
            unlistbar.add(ordner)
    return lauf.stdout.decode("utf-8", "surrogateescape").split("\0")


def git_dateien(root, unlistbar):
    """Versionierte Dateien unter root, dazu unversionierte, die weder ignoriert
    sind noch in IGNORIERTE_ORDNER liegen.
    None, wenn root in keinem Git-Arbeitsbaum liegt (oder Git fehlt)."""
    try:
        if _git(root, "rev-parse", "--is-inside-work-tree").strip() != b"true":
            return None
    except (OSError, subprocess.CalledProcessError):
        return None
    versioniert = _git_pfade(root, "ls-files", "-z", "--cached")
    unversioniert = _git_unversionierte(root, unlistbar)
    return sorted(set(filter(None, versioniert + [
        rel for rel in unversioniert if IGNORIERTE_ORDNER.isdisjoint(rel.split("/")[:-1])])))


def zu_pruefende_dateien(root, unlistbar):
    dateien = git_dateien(root, unlistbar)
    # Leer auch dann, wenn root selbst von einem aeusseren Repo ignoriert wird:
    # dann nicht stillschweigend nichts pruefen.
    if not dateien:
        yield from dateien_im_baum(root, unlistbar)
        return
    for rel in dateien:
        rel = rel.rstrip("/")  # eingebettete Repos meldet Git als "ordner/"
        if ist_ausgeschlossen(rel):
            continue
        pfad = os.path.join(root, rel)
        # Submodul oder eingebettetes Repo. Symlinks auf Ordner nicht verfolgen,
        # nur ihr Name und ihr Zieltext werden geprueft.
        if os.path.isdir(pfad) and not os.path.islink(pfad):
            yield from dateien_im_baum(root, unlistbar, rel)
            continue
        try:
            os.lstat(pfad)
        except (FileNotFoundError, NotADirectoryError):
            continue  # versioniert, aber im Arbeitsbaum geloescht
        except OSError:
            pass  # lies_datei meldet die Datei als nicht lesbar
        yield rel


def gestagte_dateien(root):
    for rel in _git_pfade(root, "diff", "--cached", "--name-only", "--diff-filter=ACMRT", "--relative", "-z"):
        if rel and not ist_ausgeschlossen(rel):
            yield rel


def commit_sha(root, commit):
    """Vollstaendige SHA; CalledProcessError, wenn es den Commit nicht gibt."""
    return _git(root, "rev-parse", "--verify", "--quiet", "--end-of-options",
                commit + "^{commit}").decode("ascii").strip()


def commit_dateien(root, sha):
    """{Pfad ab Repo-Wurzel: (Modus, Objekt-SHA)} der Dateien, die der Commit
    hinzufuegt oder aendert. "-c" nennt bei Merges nur Dateien, die von allen
    Eltern abweichen."""
    felder = iter(_git_pfade(root, "diff-tree", "-r", "--root", "-c", "--raw", "-z", "--no-commit-id",
                             "--no-abbrev", "--no-renames", "--ignore-submodules=none",
                             "--diff-filter=ACMRT", sha))
    dateien = {}
    for info in felder:
        if not info:
            continue
        rel = next(felder)
        # Je Elternteil ein ":", ein Modus und eine SHA; danach jeweils der Wert des Commits.
        eltern = len(info) - len(info.lstrip(":"))
        werte = info[eltern:].split(" ")
        if not ist_ausgeschlossen(rel):
            dateien[rel] = (werte[eltern], werte[2 * eltern + 1])
    return dateien


def _hat_index_modus(root, rel, modus):
    return _git(root, "--literal-pathspecs", "ls-files", "--stage", "-z", "--", rel).startswith(modus + b" ")


def ist_gitlink(root, rel):
    """Ist der Index-Eintrag ein Submodul (Modus 160000)?"""
    return _hat_index_modus(root, rel, b"160000")


def ist_symlink(root, rel, staged):
    if staged:
        return _hat_index_modus(root, rel, b"120000")
    return os.path.islink(os.path.join(root, rel))


def lies_linkziel(root, rel, staged):
    """Zieltext eines Symlinks, so wie Git ihn speichert."""
    if staged:
        daten = _git(root, "show", ":./" + rel)
    else:
        daten = os.fsencode(os.readlink(os.path.join(root, rel)))
    return daten.decode("utf-8", "leak_cp1252")


def erkenne_kodierung(anfang):
    """Liefert (kodierung, fehlerbehandlung) zum Dateianfang oder None (binaer)."""
    for bom, kodierung in BOMS:
        if anfang.startswith(bom):
            return kodierung, "replace"
    if b"\0" in anfang:
        return None
    return "utf-8", "leak_cp1252"


def ist_glb(anfang):
    """Magic Bytes und ein NUL-Byte in der Version; ohne NUL waere es normaler Text."""
    return anfang.startswith(GLB_MAGIC) and b"\0" in anfang[4:8]


def _lies_glb(f):
    """Text des JSON-Chunks. Der Rest der Datei wird nicht gelesen."""
    groesse = f.seek(0, os.SEEK_END)
    f.seek(0)
    kopf = f.read(20)  # Magic, Version, Gesamtlaenge; Laenge und Typ des ersten Chunks
    if len(kopf) < 20:
        raise UngueltigesGlb()
    _, _, gesamt, laenge, typ = struct.unpack("<4sIII4s", kopf)
    if typ != b"JSON" or gesamt != groesse or laenge > groesse - len(kopf):
        raise UngueltigesGlb()
    return f.read(laenge).decode("utf-8", "leak_cp1252")


def _ist_glb_zeiger(rel, daten):
    """Git-LFS-Zeiger einer .glb-Datei. Er enthaelt keine Magic Bytes, deshalb
    zaehlt hier die Endung; Zeiger anderer (binaerer) Formate sind unkritisch."""
    return rel.lower().endswith(".glb") and daten.startswith(LFS_ANFANG)


def lies_datei(root, rel, staged):
    """Liefert den Text, einen Zeilen-Iterator (grosse Dateien) oder None (binaer, Submodul)."""
    if staged:
        if ist_gitlink(root, rel):
            return None  # nur ein Commit-Verweis; "git show" faende nichts oder die Commit-Nachricht
        daten = _git(root, "show", ":./" + rel)
        if _ist_glb_zeiger(rel, daten):
            daten = _git(root, "cat-file", "--filters", ":./" + rel)  # Inhalt ueber Git LFS
    else:
        pfad = os.path.join(root, rel)
        with open(pfad, "rb") as f:
            if ist_glb(f.read(8)):
                return _lies_glb(f)
        if os.path.getsize(pfad) > MAX_GANZ_BYTES:
            return _zeilen_streamen(pfad)
        with open(pfad, "rb") as f:
            daten = f.read()
    return dekodiere(rel, daten)


def dekodiere(rel, daten):
    if ist_glb(daten):
        return _lies_glb(io.BytesIO(daten))
    if _ist_glb_zeiger(rel, daten):
        raise LfsInhaltFehlt()
    art = erkenne_kodierung(daten)
    if art is None:
        return None  # binaer
    return daten.decode(*art)


def lies_commit_datei(root, rel, modus, objekt):
    """Zu pruefender Text eines Eintrags aus commit_dateien oder None."""
    if modus == "160000":
        return None  # Submodul: nur ein Commit-Verweis
    if modus != "120000" and not ist_textdatei(rel):
        return None
    daten = _git(root, "cat-file", "blob", objekt)
    if modus == "120000":
        return daten.decode("utf-8", "leak_cp1252")
    if _ist_glb_zeiger(rel, daten):
        daten = _git(root, "cat-file", "--filters", "--path=" + rel, objekt)  # Inhalt ueber Git LFS
    return dekodiere(rel, daten)


def _zeilen_streamen(pfad):
    with open(pfad, "rb") as f:
        art = erkenne_kodierung(f.read(8192))
    if art is None:
        return None
    return _zeilen_generator(pfad, *art)


def _zeilen_generator(pfad, kodierung, fehler):
    # newline="\n": nur an LF trennen und nichts uebersetzen, auch bei UTF-16/32.
    with open(pfad, encoding=kodierung, errors=fehler, newline="\n") as f:
        yield from f


def lies_nachricht(pfad):
    """Text einer Commit-Nachricht. Zeilen mit "#" werden mitgeprueft, weil Git
    sie z. B. bei "commit -m" behaelt. Abgeschnitten wird nur der Diff, den
    "commit -v" unter die Scherenzeile haengt. Ungueltiges UTF-8 wird wie bei
    Dateien als Windows-1252 gedeutet."""
    with open(pfad, "rb") as f:
        zeilen = f.read().decode("utf-8", "leak_cp1252").split("\n")
    for i, zeile in enumerate(zeilen):
        if zeile[1:] == SCHERE and any(z.startswith("diff --git ") for z in zeilen[i + 1:]):
            zeilen = zeilen[:i]
            break
    return "\n".join(zeilen)


class Pruefer:
    def __init__(self, namen=None, hashes=None, salt=None, erlaubt=()):
        self.namen = set(namen or ())
        self.hashes = set(hashes or ())
        self.salt = salt
        self.erlaubt = set(erlaubt)
        self._cache = {}

    def ist_treffer(self, wortfolge):
        # lies_liste liefert immer auch die ASCII-Schreibweise; damit gilt ein
        # erlaubtes Wort fuer alle Schreibweisen.
        if nach_ascii(wortfolge) in self.erlaubt:
            return False
        ergebnis = self._cache.get(wortfolge)
        if ergebnis is None:
            if self.namen and wortfolge in self.namen:
                ergebnis = True
            elif self.hashes:
                ergebnis = hash_name(self.salt, wortfolge) in self.hashes
            else:
                ergebnis = False
            if len(self._cache) >= MAX_CACHE:
                self._cache.clear()
            self._cache[wortfolge] = ergebnis
        return ergebnis

    def pruefe_text(self, text):
        """Liefert sortierte Liste (zeile, wortfolge) der Treffer."""
        return sorted({(z, w) for z, w in iter_kandidaten(text) if self.ist_treffer(w)})

    def pruefe_pfad(self, relpfad):
        """Liefert (sortierte Woerter, Indizes der zu maskierenden Pfadteile).
        Wortfolgen duerfen ueber mehrere Pfadteile gehen."""
        teile = relpfad.split("/")

        def woerter(von, bis):
            return {w for _, w in self.pruefe_text("/".join(teile[von:bis]))}

        alle = woerter(0, len(teile))
        maskiert = set()
        if alle:
            for von in range(len(teile)):
                for bis in range(von + 1, len(teile) + 1):
                    # Nur die kleinsten Bereiche, die ein Wort enthalten.
                    if woerter(von, bis) - woerter(von + 1, bis) - woerter(von, bis - 1):
                        maskiert.update(range(von, bis))
        return sorted(alle), maskiert


def maskiere(relpfad, indizes):
    return "/".join("***" if i in indizes else t for i, t in enumerate(relpfad.split("/")))


def druckbar(pfad):
    """Nicht als UTF-8 darstellbare Bytes eines Dateinamens maskiert ausgeben."""
    return pfad.encode("utf-8", "backslashreplace").decode("utf-8")


def _lf_zeilen(text):
    """Zeilen inklusive LF. str.splitlines trennt auch an FF, U+2028 usw., die
    kandidaten nicht als Zeilenende zaehlt."""
    anfang = 0
    while anfang < len(text):
        ende = text.find("\n", anfang) + 1 or len(text)
        yield text[anfang:ende]
        anfang = ende


def _ueberlappung(block):
    """Ende eines Blocks, das mit dem naechsten erneut geprueft wird: so viele
    Zeilen, dass sie in jeder Schreibweise MAX_WOERTER - 1 Woerter enthalten.
    Zeilen ohne Woerter werden geleert, sie zaehlen nur fuer die Zeilennummern."""
    behalten, woerter = [], 0
    for zeile in reversed(block):
        wenigste, meiste = (0, 0) if zeile == "\n" else wortzahlen(zeile)
        behalten.append(zeile if meiste else "\n")
        woerter += wenigste
        if woerter >= MAX_WOERTER - 1:
            break
    return behalten[::-1]


def pruefe_gross(pruefer, text_oder_zeilen):
    """Wie Pruefer.pruefe_text, aber blockweise (~1 MB) mit Ueberlappung, damit
    der Speicherbedarf bei grossen Dateien begrenzt bleibt. Zeilennummern
    bleiben absolut."""
    if isinstance(text_oder_zeilen, str):
        text_oder_zeilen = _lf_zeilen(text_oder_zeilen)
    treffer = set()
    block, neu, erste = [], 0, 1  # neu = ungepruefte Zeichen, erste = Zeilennummer von block[0]

    def fertig():
        for z, w in pruefer.pruefe_text("".join(block)):
            treffer.add((z + erste - 1, w))

    for zeile in text_oder_zeilen:
        block.append(zeile)
        neu += len(zeile)
        if neu >= BLOCK_BYTES:
            fertig()
            behalten = _ueberlappung(block)
            erste += len(block) - len(behalten)
            block, neu = behalten, 0
    if neu:
        fertig()
    return sorted(treffer)


def warne_bei_anderer_version(version):
    """Ohne Inhalt und Pfad der Hash-Datei: beide koennten einen Namen enthalten."""
    if version == HASH_VERSION:
        return
    if version is None or version < HASH_VERSION:
        grund = ("hat eine aeltere Formatversion oder keine Kopfzeile, neuere Schreibweisen "
                 "werden nicht geprueft. Mit leak_hashes.py neu erzeugen")
    else:
        grund = ("hat eine neuere Formatversion als dieses leak_check. Tools aktualisieren, "
                 "dann mit leak_hashes.py neu erzeugen")
    print("Warnung: Hash-Datei %s und das Secret LEAK_HASHES aktualisieren." % grund, file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    quelle = parser.add_mutually_exclusive_group(required=True)
    quelle.add_argument("--names", help="Klartext-Namensliste")
    quelle.add_argument("--hashes", help="Hash-Datei von leak_hashes.py (braucht --salt)")
    parser.add_argument("--salt", help="Salt-Datei (nur mit --hashes)")
    parser.add_argument("--root", default=".", help="Wurzelverzeichnis (Standard: .)")
    umfang = parser.add_mutually_exclusive_group()
    umfang.add_argument("--staged", action="store_true", help="nur gestagte Dateien (Inhalt aus dem Index)")
    umfang.add_argument("--message", help="nur diese Commit-Nachricht pruefen")
    umfang.add_argument("--commit", metavar="SHA", help="nur die in diesem Commit geaenderten Dateien pruefen")
    parser.add_argument("--ignore", help="Liste erlaubter Woerter/Wortfolgen")
    parser.add_argument("--zeige-woerter", action="store_true", help="gefundene Woerter mit ausgeben")
    args = parser.parse_args(argv)

    if args.hashes and not args.salt:
        parser.error("--hashes braucht --salt")
    if args.names and args.salt:
        parser.error("--salt nur zusammen mit --hashes")

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        # Ohne Pfad: er koennte selbst einen Namen enthalten.
        print("Fehler: --root ist kein Verzeichnis.", file=sys.stderr)
        return 2
    try:
        erlaubt = (mit_genitiv(mit_zusammenschreibung(w for _, w in lies_liste(args.ignore)))
                   if args.ignore else ())
        if args.names:
            namen = lies_liste(args.names)
            pruefer = Pruefer(namen=mit_genitiv(mit_zusammenschreibung(n for _, n in namen)), erlaubt=erlaubt)
            nicht_auffindbar = nicht_auffindbare_zeilen(namen)
            if nicht_auffindbar:
                # Ohne Pfad: er koennte selbst einen Namen enthalten.
                print(
                    "Warnung: %d Eintrag/Eintraege kann leak_check nicht in dieser Schreibweise finden "
                    "(mehr als %d Woerter oder Zeichen ausser Buchstaben, Leerzeichen, '-' und \"'\"). "
                    "Zeilen in --names: %s"
                    % (len(nicht_auffindbar), MAX_WOERTER, ", ".join(map(str, nicht_auffindbar))),
                    file=sys.stderr,
                )
        else:
            hashes, version = lies_hashes(args.hashes)
            pruefer = Pruefer(hashes=hashes, salt=lies_salt(args.salt), erlaubt=erlaubt)
    except (OSError, ValueError) as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 2
    if not (pruefer.namen or pruefer.hashes):
        print("Fehler: %s enthaelt keine Eintraege, nichts zu pruefen." % ("--names" if args.names else "--hashes"),
              file=sys.stderr)
        return 2

    if args.message:
        try:
            text = lies_nachricht(args.message)
        except OSError as e:
            # Ohne str(e): die Meldung enthielte den Pfad.
            print("Fehler: Commit-Nachricht nicht lesbar (%s)" % e.__class__.__name__, file=sys.stderr)
            return 2
        treffer = pruefer.pruefe_text(text)
        # Nur der Dateiname: der volle Pfad koennte selbst einen Namen enthalten.
        datei = os.path.basename(args.message)
        if not args.zeige_woerter:
            datei = maskiere(datei, pruefer.pruefe_pfad(datei)[1])
        if args.zeige_woerter:
            for zeile, wort in treffer:
                print("%s:%d: %s" % (datei, zeile, wort))
        else:
            for zeile in sorted({z for z, _ in treffer}):
                print("%s:%d" % (datei, zeile))
        return 1 if treffer else 0

    # Nicht bei --message und --commit: check-messages ruft beide je Lauf mehrfach auf.
    if args.hashes and args.commit is None:
        warne_bei_anderer_version(version)

    # Die Eingabedateien selbst nicht durchsuchen, falls sie im Baum liegen.
    eigene = {os.path.realpath(p) for p in (args.names, args.hashes, args.salt, args.ignore) if p}

    praefix = ""
    unlistbar = set()
    try:
        if args.commit is not None:
            sha = commit_sha(root, args.commit)
            praefix = "commit-%s:" % sha
            dateien = commit_dateien(root, sha)
        else:
            dateien = list(gestagte_dateien(root) if args.staged else zu_pruefende_dateien(root, unlistbar))
    except (OSError, subprocess.CalledProcessError) as e:
        # Ohne str(e): die Meldung enthielte den Pfad.
        print("Fehler beim Auflisten der Dateien (%s)" % e.__class__.__name__, file=sys.stderr)
        return 2

    treffer_gesamt = 0
    dateien_mit_treffern = 0
    nicht_lesbar = 0
    for rel in dateien:
        pfad_woerter, maskiert = pruefer.pruefe_pfad(rel)
        anzeige = praefix + druckbar(rel if args.zeige_woerter else maskiere(rel, maskiert))
        if pfad_woerter:
            if args.zeige_woerter:
                for wort in pfad_woerter:
                    print("%s: Name im Pfad: %s" % (anzeige, wort))
                treffer_gesamt += len(pfad_woerter)
            else:
                print("%s: Name im Pfad" % anzeige)
                treffer_gesamt += 1

        treffer = []
        try:
            if args.commit is not None:
                text = lies_commit_datei(root, rel, *dateien[rel])
            elif ist_symlink(root, rel, args.staged):
                text = lies_linkziel(root, rel, args.staged)
            elif ist_textdatei(rel) and os.path.realpath(os.path.join(root, rel)) not in eigene:
                text = lies_datei(root, rel, args.staged)
            else:
                text = None
            if isinstance(text, str) and len(text) <= BLOCK_BYTES:
                treffer = pruefer.pruefe_text(text)
            elif text is not None:
                treffer = pruefe_gross(pruefer, text)
        except (OSError, subprocess.CalledProcessError) as e:
            print("Warnung: %s nicht lesbar (%s)" % (anzeige, e.__class__.__name__), file=sys.stderr)
            nicht_lesbar += 1
        if not treffer:
            dateien_mit_treffern += bool(pfad_woerter)
            continue
        dateien_mit_treffern += 1
        if args.zeige_woerter:
            for zeile, wort in treffer:
                print("%s:%d: %s" % (anzeige, zeile, wort))
            treffer_gesamt += len(treffer)
        else:
            zeilen = sorted({z for z, _ in treffer})
            for zeile in zeilen:
                print("%s:%d" % (anzeige, zeile))
            treffer_gesamt += len(zeilen)

    for rel in sorted(unlistbar):
        anzeige = druckbar(rel if args.zeige_woerter else maskiere(rel, pruefer.pruefe_pfad(rel)[1]))
        print("Warnung: Verzeichnis %s nicht auflistbar" % anzeige, file=sys.stderr)

    if treffer_gesamt:
        print("%d Treffer in %d Datei(en)." % (treffer_gesamt, dateien_mit_treffern), file=sys.stderr)
        return 1
    if nicht_lesbar or unlistbar:
        print("%d Datei(en) und %d Verzeichnis(se) nicht lesbar, Pruefung unvollstaendig."
              % (nicht_lesbar, len(unlistbar)), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
