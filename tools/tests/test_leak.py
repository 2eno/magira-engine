"""Tests fuer leak_hashes.py und leak_check.py - nur mit frei erfundenen Namen.

Ausfuehren: python3 -m unittest discover -s tools/tests
"""

import codecs
import contextlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import tracemalloc
import unicodedata
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import leak_check  # noqa: E402
import leak_common  # noqa: E402
import leak_hashes  # noqa: E402
from leak_common import hash_name, ist_auffindbar, kandidaten, normalisiere  # noqa: E402

ERFUNDENE_NAMEN = """\
# frei erfundene Testnamen
Brunhilde   Quarzfeld
Jean-Luc Pfeffermühl
Zorbo

Élodie Wackelstein
Xantippa
"""
SALT = "test-salt-1234\n"


def schreibe(pfad, inhalt, binaer=False):
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "wb" if binaer else "w", **({} if binaer else {"encoding": "utf-8"})) as f:
        f.write(inhalt)


def starte(modul, argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = modul.main(argv)
    return code, out.getvalue(), err.getvalue()


class TestNormalisierung(unittest.TestCase):
    def test_klein_und_leerraum(self):
        self.assertEqual(normalisiere("  Brunhilde \t QUARZFELD\n"), "brunhilde quarzfeld")

    def test_nfc(self):
        nfd = unicodedata.normalize("NFD", "Élodie")
        self.assertNotEqual(nfd, "Élodie")
        self.assertEqual(normalisiere(nfd), "élodie")

    def test_hash_ist_salt_plus_name(self):
        import hashlib
        self.assertEqual(hash_name(b"s", "zorbo"), hashlib.sha256(b"szorbo").hexdigest())


class TestKandidaten(unittest.TestCase):
    def woerter(self, text):
        return {w for _, w in kandidaten(text)}

    def test_ein_bis_vier_woerter(self):
        w = self.woerter("eins zwei drei vier fuenf")
        self.assertIn("eins", w)
        self.assertIn("eins zwei drei vier", w)
        self.assertNotIn("eins zwei drei vier fuenf", w)

    def test_bindestrich_und_einzelteile(self):
        w = self.woerter('var npc = "Jean-Luc"')
        self.assertIn("jean-luc", w)
        self.assertIn("jean", w)
        self.assertIn("luc", w)

    def test_snake_und_camel_case(self):
        w = self.woerter("var npc_brunhildeQuarzfeld = 1; class ZorboXantippaNPC")
        self.assertIn("brunhilde quarzfeld", w)
        self.assertIn("zorbo xantippa", w)
        self.assertIn("npc", w)

    def test_zeilennummer_und_umbruch(self):
        k = kandidaten("erste zeile\nhallo Brunhilde\nQuarzfeld ende")
        self.assertIn((2, "brunhilde quarzfeld"), k)
        self.assertIn((3, "quarzfeld"), k)

    def test_auffindbar(self):
        self.assertTrue(ist_auffindbar("jean-luc pfeffermühl"))
        self.assertFalse(ist_auffindbar("a b c d e"))
        self.assertFalse(ist_auffindbar("agent 007"))


class Basis(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.eingabe = os.path.join(self.tmp, "eingabe")
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(self.root)
        self.namen = os.path.join(self.eingabe, "namen.txt")
        self.salt = os.path.join(self.eingabe, "salt.txt")
        self.hashes = os.path.join(self.eingabe, "namen.hashes")
        schreibe(self.namen, ERFUNDENE_NAMEN)
        schreibe(self.salt, SALT)

    def datei(self, rel, inhalt, binaer=False):
        schreibe(os.path.join(self.root, rel), inhalt, binaer)

    def unlesbare_datei(self, rel):
        """Legt rel an; beim Lesen verhaelt sie sich wie eine inzwischen geloeschte Datei."""
        self.datei(rel, "sauber\n")
        original = leak_check.lies_datei

        def lies_datei(root, pfad, staged):
            if pfad == rel:
                raise FileNotFoundError(2, "Fehler", os.path.join(root, pfad))
            return original(root, pfad, staged)

        patch = mock.patch.object(leak_check, "lies_datei", lies_datei)
        patch.start()
        self.addCleanup(patch.stop)


class TestLeakHashes(Basis):
    def test_erzeugt_sortierte_hashes(self):
        code, out, err = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0)
        with open(self.hashes, encoding="utf-8") as f:
            zeilen = [z.strip() for z in f if not z.startswith("#")]
        # 5 Eintraege + 3 Zusammenschreibungen + 2 Umschriften ("ü"), jeweils auch mit Genitiv-s
        self.assertEqual(len(zeilen), 20)
        self.assertEqual(zeilen, sorted(zeilen))
        self.assertIn(hash_name(b"test-salt-1234", "brunhilde quarzfeld"), zeilen)
        self.assertNotIn("brunhilde", (out + err).lower())

    def test_warnt_ohne_namen_zu_nennen(self):
        schreibe(self.namen, "Zorbo\nAgent Siebenundneunzig 9\n")
        code, out, err = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0)
        self.assertIn("Warnung", err)
        self.assertIn(": 2", err)
        self.assertNotIn("siebenundneunzig", (out + err).lower())

    def test_leerer_salt(self):
        schreibe(self.salt, "\n")
        code, _, _ = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 2)


class TestLeakCheck(Basis):
    def setUp(self):
        super().setUp()
        self.datei("game/scripts/npc.gd", "extends Node\n\nvar name = \"Brunhilde  Quarzfeld\"\n")
        self.datei("docs/lore.md", "Kein Name hier.\nAber der Held heißt " +
                   unicodedata.normalize("NFD", "ÉLODIE wackelstein") + ".\n")
        self.datei("data/sauber.json", '{"titel": "Nichts zu sehen"}\n')
        # ignorierte Orte und Binaerdateien
        self.datei("game/addons/plugin/x.gd", "Zorbo\n")
        self.datei("game/.godot/cache.cfg", "Zorbo\n")
        self.datei("bin/a.txt", "Zorbo\n")
        self.datei("src/obj/b.cs", "Zorbo\n")
        self.datei("bild.png", b"\x89PNG\r\n\x1a\n\0\0\0\rZorbo\n", binaer=True)
        self.datei("binaer.txt", b"Zorbo\0\x01", binaer=True)

    def check(self, *extra):
        return starte(leak_check, ["--root", self.root] + list(extra))

    def erwartet(self, out):
        return sorted(out.splitlines())

    def test_klartext(self):
        code, out, err = self.check("--names", self.namen)
        self.assertEqual(code, 1)
        self.assertEqual(self.erwartet(out), ["docs/lore.md:2", "game/scripts/npc.gd:3"])
        self.assertNotIn("quarzfeld", (out + err).lower())
        self.assertNotIn("wackelstein", (out + err).lower())

    def test_svg_und_import_werden_geprueft_uid_nicht(self):
        self.datei("art/icon.svg", "<svg><title>Zorbo</title></svg>\n")
        self.datei("art/icon.png.import", "source_file=\"res://Zorbo.png\"\n")
        self.datei("art/a.gd.uid", "uid://Zorbo\n")
        code, out, _ = self.check("--names", self.namen)
        self.assertIn("art/icon.svg:1", out.splitlines())
        self.assertIn("art/icon.png.import:1", out.splitlines())
        self.assertNotIn("art/a.gd.uid:1", out.splitlines())

    def test_weitere_textarten_werden_geprueft(self):
        self.datei("game/game.csproj", "<Project><Authors>Zorbo</Authors></Project>\n")
        self.datei("magira.sln", "# Zorbo\n")
        self.datei("scripts/run.sh", "#!/bin/sh\n# Zorbo\n")
        self.datei("scripts/pre-commit", "#!/bin/sh\n# Zorbo\n")
        self.datei("LICENSE", "Copyright Zorbo\n")
        self.datei(".editorconfig", "# Zorbo\n")
        code, out, _ = self.check("--names", self.namen)
        zeilen = out.splitlines()
        for erwartet in ("game/game.csproj:1", "magira.sln:1", "scripts/run.sh:2",
                         "scripts/pre-commit:2", "LICENSE:1", ".editorconfig:1"):
            self.assertIn(erwartet, zeilen)

    def test_jede_endung_wird_geprueft(self):
        dateien = ("web/a.js", "scripts/b.ps1", "data/c.voellig-unbekannt")
        for rel in dateien:
            self.datei(rel, "Zorbo\n")
        code, out, _ = self.check("--names", self.namen)
        for rel in dateien:
            self.assertIn(rel + ":1", out.splitlines())

    def test_binaerdatei_mit_unbekannter_endung_wird_uebersprungen(self):
        self.datei("data/blob.bin", b"Zorbo\0\x01", binaer=True)
        code, out, _ = self.check("--names", self.namen)
        self.assertNotIn("data/blob.bin:1", out.splitlines())

    def test_binaerdatei_ohne_endung_wird_uebersprungen(self):
        self.datei("tools/blob", b"Zorbo\0\x01", binaer=True)
        code, out, _ = self.check("--names", self.namen)
        self.assertNotIn("tools/blob:1", out.splitlines())

    def test_datei_ueber_5_mb_blockweise(self):
        zeile = "lorem ipsum dolor sit amet\n"
        n = (6 * 1024 * 1024) // len(zeile)
        inhalt = zeile * 10 + "Brunhilde\nQuarzfeld\n" + zeile * n + "Zorbo\n" + zeile * 5
        self.datei("data/gross.txt", inhalt)
        self.assertGreater(os.path.getsize(os.path.join(self.root, "data/gross.txt")), 5 * 1024 * 1024)
        code, out, _ = self.check("--names", self.namen)
        zeilen = out.splitlines()
        self.assertIn("data/gross.txt:11", zeilen)           # Wortfolge ueber Zeilenumbruch
        self.assertIn("data/gross.txt:%d" % (10 + 2 + n + 1), zeilen)  # Treffer am Ende, absolute Zeile

    def test_grosse_binaerdatei_wird_uebersprungen(self):
        self.datei("data/gross.txt", b"Zorbo\0" + b"x" * (6 * 1024 * 1024), binaer=True)
        code, out, _ = self.check("--names", self.namen)
        self.assertNotIn("data/gross.txt", out)

    def test_hashes_gleiches_ergebnis(self):
        starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        code, out, _ = self.check("--hashes", self.hashes, "--salt", self.salt)
        self.assertEqual(code, 1)
        self.assertEqual(self.erwartet(out), ["docs/lore.md:2", "game/scripts/npc.gd:3"])

    def test_falscher_salt_findet_nichts(self):
        starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        schreibe(self.salt, "anderer-salt")
        code, out, _ = self.check("--hashes", self.hashes, "--salt", self.salt)
        self.assertEqual((code, out), (0, ""))

    def test_zeige_woerter(self):
        code, out, _ = self.check("--names", self.namen, "--zeige-woerter")
        self.assertEqual(code, 1)
        self.assertIn("game/scripts/npc.gd:3: brunhilde quarzfeld", out)
        self.assertIn("docs/lore.md:2: élodie wackelstein", out)

    def test_ignore_liste(self):
        erlaubt = os.path.join(self.eingabe, "erlaubt.txt")
        schreibe(erlaubt, "Brunhilde Quarzfeld\n")
        code, out, _ = self.check("--names", self.namen, "--ignore", erlaubt)
        self.assertEqual(code, 1)
        self.assertEqual(self.erwartet(out), ["docs/lore.md:2"])

    def test_keine_treffer(self):
        schreibe(self.namen, "Gibtsnichtname\n")
        code, out, _ = self.check("--names", self.namen)
        self.assertEqual((code, out), (0, ""))

    def test_unlesbare_datei_ist_fehler(self):
        schreibe(self.namen, "Gibtsnichtname\n")
        self.unlesbare_datei("kaputt.txt")
        code, out, err = self.check("--names", self.namen)
        self.assertEqual(code, 2)
        self.assertIn("kaputt.txt", err)
        self.assertIn("FileNotFoundError", err)

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "braucht Nicht-root")
    def test_datei_ohne_leserecht_ist_fehler(self):
        schreibe(self.namen, "Gibtsnichtname\n")
        self.datei("geheim.txt", "Nichts\n")
        pfad = os.path.join(self.root, "geheim.txt")
        os.chmod(pfad, 0)
        self.addCleanup(os.chmod, pfad, 0o600)
        code, _, err = self.check("--names", self.namen)
        self.assertEqual(code, 2)
        self.assertIn("PermissionError", err)

    def test_treffer_haben_vorrang_vor_unlesbar(self):
        self.unlesbare_datei("kaputt.txt")
        code, _, _ = self.check("--names", self.namen)
        self.assertEqual(code, 1)

    def test_eingabedateien_im_baum_werden_uebersprungen(self):
        namen_im_repo = os.path.join(self.root, "namen.txt")
        schreibe(namen_im_repo, ERFUNDENE_NAMEN)
        code, out, _ = self.check("--names", namen_im_repo)
        self.assertNotIn("namen.txt", out)

    def test_salt_ohne_hashes_ist_fehler(self):
        with self.assertRaises(SystemExit) as cm:
            self.check("--names", self.namen, "--salt", self.salt)
        self.assertEqual(cm.exception.code, 2)


@unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "braucht Nicht-root")
class TestNichtAuflistbar(Basis):
    """Verzeichnisse ohne Leserecht machen die Pruefung unvollstaendig."""

    def setUp(self):
        super().setUp()
        schreibe(self.namen, "Zorbo Quarz\n")
        self.datei("sauber.txt", "Nichts\n")

    def sperre(self, rel):
        pfad = os.path.join(self.root, rel)
        os.makedirs(pfad)
        os.chmod(pfad, 0o000)
        self.addCleanup(os.chmod, pfad, 0o755)

    def git_init(self):
        subprocess.run(["git", "-C", self.root, "init", "-q"], check=True, capture_output=True)

    def check(self, root=None):
        return starte(leak_check, ["--root", root or self.root, "--names", self.namen])

    def test_ohne_treffer_exit_2(self):
        self.sperre("zu")
        code, _, err = self.check()
        self.assertEqual(code, 2)
        self.assertIn("Verzeichnis zu nicht auflistbar", err)

    def test_treffer_haben_vorrang(self):
        self.sperre("zu")
        self.datei("treffer.txt", "Zorbo Quarz\n")
        code, _, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("Verzeichnis zu nicht auflistbar", err)

    def test_gelisteter_name_wird_maskiert(self):
        self.sperre("a/zorbo_quarz")
        code, out, err = self.check()
        self.assertEqual(code, 2)
        self.assertIn("a/***", err)
        self.assertNotIn("zorbo", (out + err).lower())

    def test_gelisteter_name_wird_mit_hashes_maskiert(self):
        starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.sperre("a/zorbo_quarz")
        code, out, err = starte(
            leak_check, ["--root", self.root, "--hashes", self.hashes, "--salt", self.salt])
        self.assertEqual(code, 2)
        self.assertIn("Verzeichnis a/*** nicht auflistbar", err)
        for teil in ("zorbo", "quarz"):
            self.assertNotIn(teil, out.lower())
            self.assertNotIn(teil, err.lower())

    def test_ignorierte_ordner_zaehlen_nicht(self):
        self.sperre("obj")
        self.sperre("game/addons")
        code, _, err = self.check()
        self.assertEqual(code, 0, err)

    @unittest.skipUnless(shutil.which("git"), "git nicht installiert")
    def test_git_arbeitsbaum(self):
        self.git_init()
        self.sperre("unter/zu")
        self.datei("unter/sauber.txt", "Nichts\n")
        for root, erwartet in ((self.root, "unter/zu"), (os.path.join(self.root, "unter"), "zu")):
            code, _, err = self.check(root)
            self.assertEqual(code, 2)
            self.assertIn("Verzeichnis %s nicht auflistbar" % erwartet, err)

    @unittest.skipUnless(shutil.which("git"), "git nicht installiert")
    def test_git_ignorierte_ordner_zaehlen_nicht(self):
        self.git_init()
        self.datei(".gitignore", "cache/\n")
        for rel in ("cache", "a/obj", "game/addons"):
            self.sperre(rel)
        code, _, err = self.check()
        self.assertEqual(code, 0, err)


class TestNichtAuffindbareEintraege(Basis):
    """--names warnt wie leak_hashes.py vor Eintraegen, die nie treffen koennen."""

    def check(self):
        return starte(leak_check, ["--root", self.root, "--names", self.namen])

    def test_warnt_einmal_mit_zeilennummern_ohne_namen(self):
        schreibe(self.namen, "Agent 47\nR2D2\n")
        self.datei("a.gd", "Nichts\n")
        code, out, err = self.check()
        self.assertEqual((code, out), (0, ""))
        self.assertEqual(err.count("Warnung"), 1)
        self.assertIn("nicht in dieser Schreibweise", err)
        self.assertIn("Zeilen in --names: 1, 2\n", err)
        self.assertNotIn("agent", err.lower())
        self.assertNotIn("r2d2", err.lower())

    def test_treffer_behalten_exit_code_1(self):
        schreibe(self.namen, "Zorbo\nAgent 47\n")
        self.datei("a.gd", "Zorbo\n")
        code, out, err = self.check()
        self.assertEqual((code, out), (1, "a.gd:1\n"))
        self.assertIn("Zeilen in --names: 2\n", err)

    def test_keine_warnung_bei_auffindbaren_eintraegen(self):
        # U+02BC am Wortende: nur eine der beiden Schreibweisen ist auffindbar.
        schreibe(self.namen, ERFUNDENE_NAMEN + "Zorbo\u02bc\n")
        self.datei("a.gd", "Nichts\n")
        code, _, err = self.check()
        self.assertEqual(code, 0)
        self.assertNotIn("Warnung", err)


class TestNichtsZuPruefen(Basis):
    """Faelle, in denen nichts geprueft wuerde, muessen mit Exit-Code 2 enden."""

    def setUp(self):
        super().setUp()
        self.datei("a.gd", "Zorbo\n")
        self.eintrag = hash_name(b"test-salt-1234", "zorbo")

    def check(self, *argv, root=None):
        return starte(leak_check, ["--root", root or self.root] + list(argv))

    def check_hashes(self):
        return self.check("--hashes", self.hashes, "--salt", self.salt)

    def test_leere_namensliste(self):
        schreibe(self.namen, "# nur Kommentar\n\n   \n")
        code, out, err = self.check("--names", self.namen)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("keine Eintraege", err)

    def test_leere_hash_datei(self):
        schreibe(self.hashes, leak_hashes.KOPFZEILE + "\n")
        code, out, err = self.check_hashes()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("keine Eintraege", err)

    def test_fehlerhafte_hash_zeile_ohne_inhalt_in_der_meldung(self):
        for zeile in ("Zorbo", self.eintrag[:-1], self.eintrag + "0", "g" * 64):
            with self.subTest(laenge=len(zeile)):
                # Ein gueltiger Hash davor darf die kaputte Zeile nicht verdecken.
                schreibe(self.hashes, "# Kopf\n%s\n%s\n" % (self.eintrag, zeile))
                code, out, err = self.check_hashes()
                self.assertEqual((code, out), (2, ""))
                self.assertIn("namen.hashes, Zeile 3", err)
                self.assertNotIn(zeile, err)
                self.assertNotIn("zorbo", err.lower())

    def test_hash_datei_mit_bom_findet_ersten_eintrag(self):
        schreibe(self.hashes, codecs.BOM_UTF8 + self.eintrag.encode("ascii") + b"\r\n", binaer=True)
        code, out, _ = self.check_hashes()
        self.assertEqual((code, out.splitlines()), (1, ["a.gd:1"]))

    def test_root_ist_kein_verzeichnis(self):
        for root in (os.path.join(self.tmp, "gibt-es-nicht"), os.path.join(self.root, "a.gd")):
            with self.subTest(root=os.path.basename(root)):
                code, out, err = self.check("--names", self.namen, root=root)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("--root", err)

    def test_leere_ignore_liste_ist_erlaubt(self):
        erlaubt = os.path.join(self.eingabe, "erlaubt.txt")
        schreibe(erlaubt, "")
        code, out, _ = self.check("--names", self.namen, "--ignore", erlaubt)
        self.assertEqual((code, out.splitlines()), (1, ["a.gd:1"]))

    def test_leak_hashes_schreibt_keine_leere_datei(self):
        schreibe(self.namen, "# nur Kommentar\n\n")
        code, _, err = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 2)
        self.assertIn("keine Eintraege", err)
        self.assertFalse(os.path.exists(self.hashes))


class TestHashVersion(Basis):
    KOPF_V1 = "# leak_hashes v1: sha256(salt + name), name normalisiert (NFC, lower, Leerraum)\n"

    def setUp(self):
        super().setUp()
        self.datei("a.gd", "Zorbo\n")
        self.eintrag = hash_name(SALT.strip().encode(), "zorbo") + "\n"

    def check(self, *extra):
        return starte(leak_check, ["--root", self.root, "--hashes", self.hashes, "--salt", self.salt] + list(extra))

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
                              + list(args), check=True, capture_output=True, text=True).stdout.strip()

    def warnungen(self, err):
        return [z for z in err.splitlines() if z.startswith("Warnung: Hash-Datei")]

    def pruefe_warnung(self, kopf, *extra):
        for inhalt, erwartet in (("Zorbo\n", 1), ("sauber\n", 0)):
            with self.subTest(kopf=kopf, code=erwartet):
                self.datei("a.gd", inhalt)
                if "--staged" in extra:
                    self.git("add", "a.gd")
                schreibe(self.hashes, kopf + self.eintrag)
                code, _, err = self.check(*extra)
                self.assertEqual(code, erwartet, err)
                self.assertEqual(len(self.warnungen(err)), 1, err)
                self.assertIn("leak_hashes.py", self.warnungen(err)[0])
                self.assertIn("LEAK_HASHES", self.warnungen(err)[0])

    def test_alte_oder_fehlende_kopfzeile(self):
        self.pruefe_warnung(self.KOPF_V1)
        self.pruefe_warnung("")

    def test_neuere_version(self):
        self.pruefe_warnung("# leak_hashes v%d: neu\n" % (leak_common.HASH_VERSION + 1))

    def test_staged(self):
        self.git("init", "-q")
        self.pruefe_warnung(self.KOPF_V1, "--staged")

    def test_frisch_erzeugte_datei_ohne_warnung(self):
        code, _, err = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0, err)
        code, _, err = self.check()
        self.assertEqual(code, 1, err)
        self.assertEqual(self.warnungen(err), [])

    def test_warnung_ohne_dateiinhalt(self):
        schreibe(self.hashes, "# Quarzfeld\n# leak_hashes v1: Pfeffer\n" + self.eintrag)
        _, _, err = self.check()
        self.assertEqual(len(self.warnungen(err)), 1, err)
        for inhalt in ("Quarzfeld", "Pfeffer", self.eintrag.strip()):
            self.assertNotIn(inhalt, err)

    def test_message_und_commit_ohne_warnung(self):
        schreibe(self.hashes, self.KOPF_V1 + self.eintrag)
        self.git("init", "-q")
        self.git("add", "a.gd")
        self.git("commit", "-q", "-m", "start")
        nachricht = os.path.join(self.eingabe, "nachricht")
        schreibe(nachricht, "Zorbo\n")
        for extra in (("--message", nachricht), ("--commit", self.git("rev-parse", "HEAD"))):
            with self.subTest(modus=extra[0]):
                code, _, err = self.check(*extra)
                self.assertEqual(code, 1, err)
                self.assertEqual(self.warnungen(err), [])


class TestSchreibvarianten(Basis):
    VARIANTEN = ("jean_luc", "JeanLuc", "JEAN_LUC", "Jean\u2011Luc", "O\u2019Brien")

    def setUp(self):
        super().setUp()
        schreibe(self.namen, "Jean-Luc\nO'Brien\n")
        for i, variante in enumerate(self.VARIANTEN):
            self.datei("v%d.gd" % i, "var x = %s\n" % variante)
        self.erwartet = ["v%d.gd:1" % i for i in range(len(self.VARIANTEN))]

    def test_klartext(self):
        code, out, _ = starte(leak_check, ["--root", self.root, "--names", self.namen])
        self.assertEqual((code, out.splitlines()), (1, self.erwartet))

    def test_hashes(self):
        starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        code, out, _ = starte(leak_check, ["--root", self.root, "--hashes", self.hashes, "--salt", self.salt])
        self.assertEqual((code, out.splitlines()), (1, self.erwartet))

    def test_gemischte_trenner_bis_vier_woerter(self):
        w = {w for _, w in kandidaten("Zorbo_Xan_O_Quarz")}
        self.assertIn("zorbo-xan o'quarz", w)
        self.assertIn("zorbo'xan-o-quarz", w)

    def test_unicode_zeichen_werden_auch_in_langen_namen_ersetzt(self):
        # 5 reine Buchstabenfolgen, aber nur 4 Woerter mit Verbindungen
        w = {w for _, w in kandidaten("Zorbo\u2010Xan van der O\u2019Quarz")}
        self.assertIn("zorbo-xan van der o'quarz", w)


class TestTypografischeListe(Basis):
    """Listeneintraege mit typografischen Zeichen gelten wie ihre ASCII-Schreibweise."""

    ASCII = "Jean-Luc\nO'Brien\n"
    TYPOGRAFISCH = "Jean\u2011Luc\nO\u2019Brien\n"
    VARIANTEN = ("O'Brien", "O\u2019Brien", "Jean-Luc", "Jean\u2011Luc", "jean_luc")

    def setUp(self):
        super().setUp()
        schreibe(self.namen, self.TYPOGRAFISCH)
        self.erlaubt = os.path.join(self.eingabe, "erlaubt.txt")
        for i, variante in enumerate(self.VARIANTEN):
            self.datei("v%d.gd" % i, "var x = %s\n" % variante)
        self.alle = ["v%d.gd:1" % i for i in range(len(self.VARIANTEN))]

    def check_beide(self, *extra):
        """Liefert {modus: (code, zeilen)} fuer --names und --hashes."""
        code, _, err = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0)
        self.assertNotIn("Warnung", err)
        ergebnis = {}
        for modus in (("--names", self.namen), ("--hashes", self.hashes, "--salt", self.salt)):
            code, out, _ = starte(leak_check, ["--root", self.root, *modus, *extra])
            ergebnis[modus[0]] = (code, out.splitlines())
        return ergebnis

    def test_findet_ascii_und_typografische_schreibweisen(self):
        self.assertEqual(self.check_beide(), {"--names": (1, self.alle), "--hashes": (1, self.alle)})

    def test_ignore_in_jeder_schreibweise_unterdrueckt_alle(self):
        for namen in (self.ASCII, self.TYPOGRAFISCH):
            for erlaubt in (self.ASCII, self.TYPOGRAFISCH):
                with self.subTest(namen=namen, erlaubt=erlaubt):
                    schreibe(self.namen, namen)
                    schreibe(self.erlaubt, erlaubt)
                    self.assertEqual(self.check_beide("--ignore", self.erlaubt),
                                     {"--names": (0, []), "--hashes": (0, [])})

    def test_ignore_gilt_auch_fuer_alte_hash_dateien(self):
        # Aeltere Hash-Dateien enthalten nur den Hash der typografischen Schreibweise.
        schreibe(self.hashes, hash_name(SALT.strip().encode(), "o\u2019brien") + "\n")
        argv = ["--root", self.root, "--hashes", self.hashes, "--salt", self.salt]
        code, out, _ = starte(leak_check, argv)
        self.assertEqual((code, out.splitlines()), (1, ["v1.gd:1"]))
        for erlaubt in (self.ASCII, self.TYPOGRAFISCH):
            with self.subTest(erlaubt=erlaubt):
                schreibe(self.erlaubt, erlaubt)
                code, out, _ = starte(leak_check, argv + ["--ignore", self.erlaubt])
                self.assertEqual((code, out), (0, ""))

    def test_modifier_apostroph_am_wortrand(self):
        # U+02BC ist ein Buchstabe und gehoert auch am Wortrand zum Wort.
        for name in ("\u02bcAbd", "Ibn \u02bcAbd", "Ka\u02bc", "\u02bcAbd O\u2019Brien"):
            with self.subTest(name=name):
                schreibe(self.namen, name + "\n")
                self.datei("rand.gd", "var x = %s\n" % name)
                for modus, (code, zeilen) in self.check_beide().items():
                    self.assertEqual((modus, code), (modus, 1))
                    self.assertIn("rand.gd:1", zeilen)
                schreibe(self.erlaubt, name + "\n")
                self.assertEqual(self.check_beide("--ignore", self.erlaubt),
                                 {"--names": (0, []), "--hashes": (0, [])})

    def test_warnung_nennt_zeile_nur_einmal(self):
        schreibe(self.namen, "O\u2019Brien\nO\u2019Brien 007\n")
        code, _, err = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0)
        self.assertIn("Warnung: 1 Eintrag", err)
        self.assertTrue(err.splitlines()[0].endswith(": 2"), err)


class TestUmschrift(Basis):
    """Umlaute und ß in Listeneintraegen gelten auch als ae/oe/ue/ss."""

    LISTE = "Jörg Müller\nWeißhaupt\nJörg Weiß\n"
    SCHREIBWEISEN = (
        "Jörg Müller", "joerg_mueller", "JoergMueller", "Joerg Mueller",
        "Weißhaupt", "Weisshaupt", "WEISSHAUPT", "JÖRG WEISS", "joerg_weiss",
    )
    PFADE = ("joerg_mueller.png", "JoergMueller.png", "Joerg Mueller.png",
             "Weisshaupt.png", "WEISSHAUPT/leer.png", "JÖRG WEISS.png")

    def setUp(self):
        super().setUp()
        schreibe(self.namen, self.LISTE)
        self.erlaubt = os.path.join(self.eingabe, "erlaubt.txt")

    def check_beide(self, *extra):
        """Liefert {modus: (code, zeilen)} fuer --names und --hashes."""
        code, _, err = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0)
        self.assertNotIn("Warnung", err)
        ergebnis = {}
        for modus in (("--names", self.namen), ("--hashes", self.hashes, "--salt", self.salt)):
            code, out, _ = starte(leak_check, ["--root", self.root, "--zeige-woerter", *modus, *extra])
            # Nur Fundstellen ohne das Wort: eine Stelle kann auf mehrere Arten treffen.
            ergebnis[modus[0]] = (code, sorted({z.rsplit(": ", 1)[0] for z in out.splitlines()}))
        return ergebnis

    def erwarte(self, fundstellen, *extra):
        ergebnis = (1 if fundstellen else 0, sorted(fundstellen))
        self.assertEqual(self.check_beide(*extra), {"--names": ergebnis, "--hashes": ergebnis})

    def test_inhalt(self):
        for i, schreibweise in enumerate(self.SCHREIBWEISEN):
            self.datei("v%d.gd" % i, "var x = %s\n" % schreibweise)
        self.erwarte(["v%d.gd:1" % i for i in range(len(self.SCHREIBWEISEN))])

    def test_pfade(self):
        for pfad in self.PFADE:
            self.datei(pfad, b"\0", binaer=True)
        self.erwarte(["%s: Name im Pfad" % pfad for pfad in self.PFADE])

    def test_ignore_unterdrueckt_alle_schreibweisen(self):
        for i, schreibweise in enumerate(self.SCHREIBWEISEN):
            self.datei("v%d.gd" % i, "var x = %s\n" % schreibweise)
        for pfad in self.PFADE:
            self.datei(pfad, b"\0", binaer=True)
        schreibe(self.erlaubt, self.LISTE)
        self.erwarte([], "--ignore", self.erlaubt)

    def test_nfd_und_grosses_eszett_in_der_liste(self):
        schreibe(self.namen, unicodedata.normalize("NFD", "Jörg Müller") + "\nWEI\u1e9eHAUPT\n")
        self.datei("a.gd", "joergmueller\nweisshaupt\n")
        self.erwarte(["a.gd:1", "a.gd:2"])

    def test_keine_umlautpunkte_entfernen(self):
        self.datei("a.gd", "Jorg Muller\n")
        self.erwarte([])

    def test_warnung_nennt_zeile_nur_einmal(self):
        schreibe(self.namen, "Jörg Weiß 007\n")
        code, _, err = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0)
        self.assertIn("Warnung: 1 Eintrag", err)
        self.assertTrue(err.splitlines()[0].endswith(": 1"), err)


class TestZusammenschreibung(Basis):
    """Mehrteilige Eintraege werden auch als ein Wort gefunden."""

    def setUp(self):
        super().setUp()
        schreibe(self.namen, "Max Mustermann\n")

    def pruefe_beide(self, erwartet, *extra):
        code, _, _ = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0)
        for liste in (["--names", self.namen], ["--hashes", self.hashes, "--salt", self.salt]):
            with self.subTest(liste[0]):
                code, out, _ = starte(leak_check, ["--root", self.root] + liste + list(extra))
                self.assertEqual((code, out.splitlines()), (1 if erwartet else 0, erwartet))

    def test_inhalt(self):
        self.datei("a.gd", "sauber\nmaxmustermann\nMAXMUSTERMANN\n")
        self.pruefe_beide(["a.gd:2", "a.gd:3"])

    def test_pfad(self):
        self.datei("maxmustermann.png", b"\0", binaer=True)
        self.pruefe_beide(["***: Name im Pfad"])

    def test_bindestrich_und_apostroph(self):
        schreibe(self.namen, "Jean-Luc\nO'Brien\nD\u2019Zorbo\n")
        self.datei("a.gd", "jeanluc\nobrien\ndzorbo\n")
        self.pruefe_beide(["a.gd:1", "a.gd:2", "a.gd:3"])

    def test_mehr_als_vier_woerter(self):
        schreibe(self.namen, "Zorbo Xan van der Quarz\n")
        self.datei("a.gd", "zorboxanvanderquarz\n")
        self.pruefe_beide(["a.gd:1"])

    def test_unter_mindestlaenge_nicht_ergaenzt(self):
        self.assertEqual(leak_common.MIN_ZUSAMMEN, 6)
        self.assertEqual(leak_common.mit_zusammenschreibung(["xo rbo", "xo-rbos"]),
                         {"xo rbo", "xo-rbos", "xorbos"})
        schreibe(self.namen, "Xo Rbo\n")
        self.datei("a.gd", "xorbo\n")
        self.pruefe_beide([])

    def test_ignore_mit_zusammenschreibung(self):
        self.datei("a.gd", "maxmustermann\nMax Mustermann\n")
        erlaubt = os.path.join(self.eingabe, "erlaubt.txt")
        schreibe(erlaubt, "maxmustermann\n")
        self.pruefe_beide(["a.gd:2"], "--ignore", erlaubt)

    def test_ignorierter_eintrag_erlaubt_auch_zusammenschreibung(self):
        self.datei("a.gd", "Max Mustermann\nMaxMustermann\nmaxmustermann\n")
        erlaubt = os.path.join(self.eingabe, "erlaubt.txt")
        schreibe(erlaubt, "Max Mustermann\n")
        self.pruefe_beide([], "--ignore", erlaubt)


class TestGenitiv(Basis):
    """Listeneintraege gelten auch mit deutschem Genitiv-s."""

    LISTE = "Max Mustermann\nZorbo\nJörg Müller\n"
    # Einzelname, voller Name, Umschrift, Zusammenschreibungen
    SCHREIBWEISEN = ("Zorbos Schwert", "Max Mustermanns Schwert", "Joerg Muellers Haus",
                     "maxmustermanns", "var x = JoergMuellersHaus", "Jörg Müllers")
    PFADE = ("zorbos.png", "max_mustermanns_schwert.png")

    def setUp(self):
        super().setUp()
        schreibe(self.namen, self.LISTE)
        self.erlaubt = os.path.join(self.eingabe, "erlaubt.txt")

    def pruefe_beide(self, erwartet, *extra):
        code, _, err = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0)
        self.assertNotIn("Warnung", err)
        for liste in (["--names", self.namen], ["--hashes", self.hashes, "--salt", self.salt]):
            with self.subTest(liste[0]):
                code, out, _ = starte(leak_check, ["--root", self.root] + liste + list(extra))
                self.assertEqual((code, sorted(out.splitlines())), (1 if erwartet else 0, sorted(erwartet)))

    def schreibe_genitive(self):
        for i, schreibweise in enumerate(self.SCHREIBWEISEN):
            self.datei("v%d.gd" % i, schreibweise + "\n")
        for pfad in self.PFADE:
            self.datei(pfad, b"\0", binaer=True)

    def test_genitiv_wird_gefunden(self):
        self.schreibe_genitive()
        # Zwei Pfade mit Treffer: beide werden maskiert ausgegeben.
        self.pruefe_beide(["v%d.gd:1" % i for i in range(len(self.SCHREIBWEISEN))]
                          + ["***: Name im Pfad"] * len(self.PFADE))

    def test_ignore_unterdrueckt_genitiv(self):
        self.schreibe_genitive()
        schreibe(self.erlaubt, self.LISTE)
        self.pruefe_beide([], "--ignore", self.erlaubt)

    def test_unter_mindestlaenge_ohne_genitiv(self):
        self.assertEqual((leak_common.MIN_GENITIV, leak_common.HASH_VERSION), (4, 3))
        schreibe(self.namen, "Han\nOtto\n")
        self.datei("a.gd", "Hans\nOttos\n")
        self.pruefe_beide(["a.gd:2"])

    def test_kein_genitiv_nach_s_laut(self):
        self.assertEqual(leak_common.mit_genitiv(["klaus", "weiß", "felix", "franz"]),
                         {"klaus", "weiß", "felix", "franz"})


class TestKodierungen(Basis):
    """UTF-16/32 mit BOM und Windows-1252, jeweils klein und ueber 5 MB."""

    TEXT = "erste Zeile\r\nHeld: Jean-Luc Pfeffermühl\r\n"
    KODIERUNGEN = {
        "utf16le": lambda t: codecs.BOM_UTF16_LE + t.encode("utf-16-le"),
        "utf16be": lambda t: codecs.BOM_UTF16_BE + t.encode("utf-16-be"),
        "utf32le": lambda t: codecs.BOM_UTF32_LE + t.encode("utf-32-le"),
        "utf32be": lambda t: codecs.BOM_UTF32_BE + t.encode("utf-32-be"),
        "cp1252": lambda t: t.encode("cp1252"),
    }

    # Ueber 5 MB nur eine UTF-Variante und cp1252, sonst dauert der Test zu lange.
    GROSS = ("utf16le", "cp1252")

    def schreibe_alle(self, fuellung="", kodierungen=tuple(KODIERUNGEN)):
        self.erwartete = sorted(k + ".txt:2" for k in kodierungen)
        for k in kodierungen:
            self.datei(k + ".txt", self.KODIERUNGEN[k](self.TEXT + fuellung), binaer=True)

    def pruefe_alle(self, *extra):
        code, out, _ = starte(leak_check, ["--root", self.root, "--names", self.namen] + list(extra))
        self.assertEqual(code, 1)
        self.assertEqual(sorted(out.splitlines()), self.erwartete)

    def grosse_fuellung(self):
        zeile = "lorem ipsum dolor sit amet\r\n"
        return zeile * (leak_check.MAX_GANZ_BYTES // len(zeile) + 1)

    def stage(self):
        for args in (["init", "-q"], ["add", "."]):
            subprocess.run(["git", "-C", self.root] + args, check=True, capture_output=True)

    def test_normal(self):
        self.schreibe_alle()
        self.pruefe_alle()

    def test_ueber_5_mb(self):
        self.schreibe_alle(self.grosse_fuellung(), self.GROSS)
        self.pruefe_alle()

    @unittest.skipUnless(shutil.which("git"), "git nicht installiert")
    def test_staged(self):
        self.schreibe_alle()
        self.stage()
        self.pruefe_alle("--staged")

    @unittest.skipUnless(shutil.which("git"), "git nicht installiert")
    def test_staged_ueber_5_mb(self):
        self.schreibe_alle(self.grosse_fuellung(), self.GROSS)
        self.stage()
        self.pruefe_alle("--staged")

    def test_einzelnes_fremdes_byte_in_utf8_datei(self):
        # Ein ungueltiges Byte darf die UTF-8-Umlaute im Rest nicht verfaelschen.
        inhalt = self.TEXT.encode("utf-8") + b"Stra\xdfe\r\n"
        self.datei("gemischt.txt", inhalt, binaer=True)
        self.datei("gemischt_gross.txt", inhalt + self.grosse_fuellung().encode("utf-8"), binaer=True)
        code, out, _ = starte(leak_check, ["--root", self.root, "--names", self.namen])
        self.assertEqual(code, 1)
        self.assertEqual(sorted(out.splitlines()), ["gemischt.txt:2", "gemischt_gross.txt:2"])


class EscapeBasis(Basis):
    NAMEN = ""

    def setUp(self):
        super().setUp()
        schreibe(self.namen, self.NAMEN)
        code, _, _ = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0)

    def pruefe_beide(self):
        """Laeuft mit --names und --hashes und liefert die gemeinsame Ausgabe."""
        a = starte(leak_check, ["--names", self.namen, "--root", self.root])
        b = starte(leak_check, ["--hashes", self.hashes, "--salt", self.salt, "--root", self.root])
        self.assertEqual(a[:2], b[:2])
        return a[0], a[1].splitlines()


class TestUnicodeEscapes(EscapeBasis):
    NAMEN = "J\u00f6rgo Bl\u00fcmquast\nZorbo\U00020000\nJean-Luc Pfefferm\u00fchl\n"

    def test_json_dump_meldet_richtige_zeile(self):
        inhalt = json.dumps({"a": 1, "name": "J\u00f6rgo Bl\u00fcmquast"}, indent=2)
        self.assertIn(r"J\u00f6rgo", inhalt)
        self.datei("daten.json", inhalt)
        self.assertEqual(self.pruefe_beide(), (1, ["daten.json:3"]))

    def test_surrogatpaar_und_grosse_hex_ziffern(self):
        self.datei("a.cs", 'x\n"Zorbo\\uD840\\uDC00"\n"J\\u00F6rgo Bl\\u00FCmquast"\n')
        self.assertEqual(self.pruefe_beide(), (1, ["a.cs:2", "a.cs:3"]))

    def test_nfd_und_typografischer_bindestrich_als_escape(self):
        self.datei("a.gd", '"Jo\\u0308rgo Blu\\u0308mquast"\n"Jean\\u2010Luc Pfefferm\\u00fchl"\n')
        self.assertEqual(self.pruefe_beide(), (1, ["a.gd:1", "a.gd:2"]))

    def test_escapter_zeilenumbruch_verschiebt_keine_zeile(self):
        self.datei("a.json", '"a\\u000ab\\u000a"\n"J\\u00f6rgo\\u000aBl\\u00fcmquast"\n')
        self.assertEqual(self.pruefe_beide(), (1, ["a.json:2"]))

    def test_einzelne_surrogate_brechen_nicht_ab(self):
        self.datei("a.json", '"\\udc00 \\ud800"\n"J\\u00f6rgo Bl\\u00fcmquast\\ud800"\n"\\ud800\\u0041"\n')
        self.assertEqual(self.pruefe_beide(), (1, ["a.json:2"]))


class TestZeichenreferenzen(EscapeBasis):
    NAMEN = "Zorbl\u00e4x\nO'Quarzen\nBrunhilde Quarzfeld\n"

    def test_dezimal(self):
        self.datei("a.svg", "<svg>\n<t>Zorbl&#228;x</t>\n<t>O&#39;Quarzen</t>\n<t>Brunhilde&#32;Quarzfeld</t>\n</svg>\n")
        self.assertEqual(self.pruefe_beide(), (1, ["a.svg:2", "a.svg:3", "a.svg:4"]))

    def test_hexadezimal(self):
        self.datei("a.xml", "<a>\nZorbl&#xE4;x\nZorbl&#X00e4;x\nO&#x2019;Quarzen\n</a>\n")
        self.assertEqual(self.pruefe_beide(), (1, ["a.xml:2", "a.xml:3", "a.xml:4"]))

    def test_benannt(self):
        self.datei("a.html", "<p>\nO&apos;Quarzen\nZorbl&auml;x\nBrunhilde&nbsp;Quarzfeld\n</p>\n")
        self.assertEqual(self.pruefe_beide(), (1, ["a.html:2", "a.html:3", "a.html:4"]))

    def test_kombinierendes_zeichen(self):
        self.datei("a.xml", "x\nZorbla&#776;x\n")
        self.assertEqual(self.pruefe_beide(), (1, ["a.xml:2"]))

    def test_zeilenumbruch_als_referenz_verschiebt_keine_zeile(self):
        self.datei("a.xml", "a&#10;b&#xA;c&NewLine;d\nBrunhilde&#10;Quarzfeld\nx\nZorbl&#228;x\n")
        self.assertEqual(self.pruefe_beide(), (1, ["a.xml:2", "a.xml:4"]))

    def test_referenz_mit_escaptem_und_zeichen(self):
        # Manche JSON-Serialisierer schreiben "&" als \u0026.
        self.datei("a.json", '{\n"a": "Zorbl\\u0026#228;x"\n}\n')
        self.assertEqual(self.pruefe_beide(), (1, ["a.json:2"]))

    def test_ungueltige_referenzen_brechen_nicht_ab(self):
        self.datei("a.xml", "&#xD800; &#0; &#x110000; &gibtesnicht; &#%s;\nZorbl&#228;x\n" % ("9" * 5000))
        self.assertEqual(self.pruefe_beide(), (1, ["a.xml:2"]))


class TestKurzeEscapes(EscapeBasis):
    NAMEN = "Max Mustermann\n"

    def liste(self, namen):
        schreibe(self.namen, namen)
        code, _, _ = starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        self.assertEqual(code, 0)

    def pruefe_zeile_2(self, schreibweise):
        self.datei("a.gd", 'x\n"%s"\n' % schreibweise)
        self.assertEqual(self.pruefe_beide(), (1, ["a.gd:2"]))

    def test_voller_name_ueber_den_escape(self):
        for schreibweise in (r"Max\nMustermann", r"Max\r\nMustermann", r"Max\tMustermann"):
            with self.subTest(schreibweise):
                self.pruefe_zeile_2(schreibweise)

    def test_kleingeschriebener_name_direkt_nach_escape(self):
        self.liste("Mustermann\n")
        self.pruefe_zeile_2(r"\nmustermann")

    def test_originaltext_wird_weiter_geprueft(self):
        self.liste("Nadja Tesla\n")
        self.datei("a.txt", "x\nC:\\nadja\\tesla\n")
        self.assertEqual(self.pruefe_beide(), (1, ["a.txt:2"]))

    def test_zusammen_mit_unicode_escapes_ohne_zeilenverschiebung(self):
        self.datei("a.json", '"a\\nb\\n"\n"M\\u0061x\\nMusterm\\u0061nn"\n')
        self.assertEqual(self.pruefe_beide(), (1, ["a.json:2"]))


class TestPfade(Basis):
    """Datei- und Verzeichnisnamen werden geprueft und in der Ausgabe maskiert."""

    def check(self, *extra):
        code, out, err = starte(leak_check, ["--root", self.root, "--names", self.namen] + list(extra))
        return code, out.splitlines(), err

    def pruefe_maskiert(self, erwartet, *extra):
        code, out, err = self.check(*extra)
        self.assertEqual((code, out), (1, erwartet))
        for wort in ("zorbo", "brunhilde", "quarzfeld"):
            self.assertNotIn(wort, ("\n".join(out) + err).lower())

    def test_textdatei(self):
        self.datei("art/npc_Zorbo.gd", "sauber\n")
        self.pruefe_maskiert(["art/***: Name im Pfad"])

    def test_binaerdatei_und_ungepruefte_endung(self):
        self.datei("art/Zorbo.png", b"\0\x01", binaer=True)
        self.datei("snd/zorbo_theme.ogg", b"\0", binaer=True)
        self.pruefe_maskiert(["art/***: Name im Pfad", "snd/***: Name im Pfad"])

    def test_verzeichnis(self):
        self.datei("art/Zorbo/icon.png", b"\0", binaer=True)
        self.pruefe_maskiert(["art/***/icon.png: Name im Pfad"])

    def test_name_ueber_mehrere_segmente(self):
        self.datei("x/brunhilde/123/quarzfeld/a.gd", "sauber\n")
        self.pruefe_maskiert(["x/***/***/***/a.gd: Name im Pfad"])

    def test_alle_teile_ueberlappender_namen_werden_maskiert(self):
        schreibe(self.namen, "Zorbo\nZorbo Quarzfeld\n")
        self.datei("zorbo/quarzfeld/a.gd", "sauber\n")
        self.pruefe_maskiert(["***/***/a.gd: Name im Pfad"])

    def test_inhaltstreffer_unter_solchem_pfad(self):
        self.datei("Zorbo/a.gd", "x\nZorbo\n")
        self.pruefe_maskiert(["***/a.gd: Name im Pfad", "***/a.gd:2"])

    def test_unlesbare_datei_unter_solchem_pfad(self):
        self.unlesbare_datei("Zorbo/kaputt.txt")
        code, out, err = self.check()
        self.assertEqual((code, out), (1, ["***/kaputt.txt: Name im Pfad"]))
        self.assertIn("***/kaputt.txt nicht lesbar", err)
        self.assertNotIn("zorbo", err.lower())

    def test_lesefehler_beim_blockweisen_lesen(self):
        self.datei("Zorbo/gross.txt", "x\n")

        def kaputt():
            raise OSError(5, "Fehler", os.path.join(self.root, "Zorbo", "gross.txt"))
            yield

        with mock.patch.object(leak_check, "lies_datei", lambda *a: kaputt()):
            code, out, err = self.check()
        self.assertEqual((code, out), (1, ["***/gross.txt: Name im Pfad"]))
        self.assertIn("***/gross.txt nicht lesbar", err)
        self.assertNotIn("zorbo", err.lower())

    def test_verzeichnis_symlink(self):
        self.datei("ziel/a.gd", "sauber\n")
        os.symlink("ziel", os.path.join(self.root, "Zorbo"))
        self.pruefe_maskiert(["***: Name im Pfad"])

    def test_zeige_woerter_zeigt_vollen_pfad(self):
        self.datei("art/Zorbo.gd", "Zorbo\n")
        code, out, _ = self.check("--zeige-woerter")
        self.assertEqual((code, out), (1, ["art/Zorbo.gd: Name im Pfad: zorbo", "art/Zorbo.gd:1: zorbo"]))

    def test_ignorierte_orte_und_erlaubte_woerter(self):
        self.datei("game/addons/Zorbo.gd", "sauber\n")
        self.datei("bin/Zorbo.dll", b"\0", binaer=True)
        self.datei("art/Xantippa.png", b"\0", binaer=True)
        erlaubt = os.path.join(self.eingabe, "erlaubt.txt")
        schreibe(erlaubt, "Xantippa\n")
        code, out, _ = self.check("--ignore", erlaubt)
        self.assertEqual((code, out), (0, []))

    def test_message_fehler_nennt_pfad_nicht(self):
        fehlt = os.path.join(self.tmp, "Zorbo", "Zorbo.txt")
        code, out, err = starte(leak_check, ["--message", fehlt, "--names", self.namen])
        self.assertEqual(code, 2)
        self.assertNotIn("zorbo", (out + err).lower())

    def test_auflisten_fehler_nennt_pfad_nicht(self):
        root = os.path.join(self.tmp, "Zorbo")
        code, out, err = starte(leak_check, ["--root", root, "--staged", "--names", self.namen])
        self.assertEqual(code, 2)
        self.assertNotIn("zorbo", (out + err).lower())


@unittest.skipUnless(shutil.which("git"), "git nicht installiert")
class TestPfadeStaged(TestPfade):
    """Dieselben Faelle gegen den Git-Index."""

    def check(self, *extra):
        for args in (["init", "-q"], ["add", "-A", "-f"]):
            subprocess.run(["git", "-C", self.root] + args, check=True, capture_output=True)
        return super().check("--staged", *extra)

    def test_ignorierte_orte_und_erlaubte_woerter(self):
        # Versionierte Dateien in bin/ werden in einem Git-Arbeitsbaum geprueft.
        self.datei("game/addons/Zorbo.gd", "sauber\n")
        self.datei("bin/Zorbo.dll", b"\0", binaer=True)
        self.pruefe_maskiert(["bin/***: Name im Pfad"])


@unittest.skipUnless(shutil.which("git"), "git nicht installiert")
class TestStaged(Basis):
    def git(self, *args):
        subprocess.run(["git", "-C", self.root] + list(args), check=True, capture_output=True)

    def test_nur_gestagter_inhalt(self):
        self.git("init", "-q")
        self.datei("a.gd", "Zorbo\n")          # gestagt mit Treffer
        self.datei("b.gd", "sauber\n")         # gestagt ohne Treffer, danach im Arbeitsbaum veraendert
        self.datei("c.gd", "Xantippa\n")       # nicht gestagt
        self.git("add", "a.gd", "b.gd")
        self.datei("b.gd", "jetzt Zorbo\n")
        code, out, _ = starte(leak_check, ["--root", self.root, "--staged", "--names", self.namen])
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["a.gd:1"])


@unittest.skipUnless(shutil.which("git") and os.name != "nt", "braucht git und Symlinks")
class TestStagedTypwechsel(Basis):
    def setUp(self):
        super().setUp()
        self.git("init", "-q")

    def git(self, *args):
        config = ["user.name=t", "user.email=t@example.invalid", "commit.gpgsign=false",
                  "core.hooksPath=" + os.devnull, "core.symlinks=true"]
        optionen = [o for c in config for o in ("-c", c)]
        return subprocess.run(["git", "-C", self.root] + optionen + list(args),
                              check=True, capture_output=True, text=True).stdout.strip()

    def committe(self, nachricht="start"):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", nachricht)

    def check(self):
        return starte(leak_check, ["--root", self.root, "--staged", "--names", self.namen])

    def wird_symlink(self, rel, ziel):
        os.remove(os.path.join(self.root, rel))
        os.symlink(ziel, os.path.join(self.root, rel))

    def wird_gitlink(self, rel, sha):
        self.git("update-index", "--cacheinfo", "160000,%s,%s" % (sha, rel))

    def test_symlink_wird_datei(self):
        os.symlink("ziel.gd", os.path.join(self.root, "a.gd"))
        self.committe()
        os.remove(os.path.join(self.root, "a.gd"))
        self.datei("a.gd", "Zorbo\n")
        self.git("add", "a.gd")
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["a.gd:1"])

    def test_datei_wird_symlink(self):
        self.datei("a.gd", "sauber\n")
        self.committe()
        self.wird_symlink("a.gd", "Zorbo")
        self.git("add", "a.gd")
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["a.gd:1"])

    def test_datei_wird_gitlink_commit_wird_nicht_als_inhalt_gelesen(self):
        # Der Commit liegt im Repo selbst: "git show" wuerde seine Nachricht liefern.
        self.datei("a.gd", "sauber\n")
        self.committe("Zorbo")
        self.wird_gitlink("a.gd", self.git("rev-parse", "HEAD"))
        self.assertEqual(self.check(), (0, "", ""))

    def test_datei_wird_gitlink_ohne_lokalen_commit(self):
        self.datei("a.gd", "sauber\n")
        self.committe()
        self.wird_gitlink("a.gd", "1" * 40)
        self.assertEqual(self.check(), (0, "", ""))

    def test_datei_wird_gitlink_pfad_wird_geprueft(self):
        self.datei("Zorbo", "sauber\n")
        self.committe()
        self.wird_gitlink("Zorbo", "1" * 40)
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["***: Name im Pfad"])


@unittest.skipUnless(shutil.which("git") and os.name != "nt", "braucht git und Symlinks")
class TestCommit(TestStagedTypwechsel):
    """Dieselben Typwechsel und weitere Faelle gegen einen Commit statt gegen den Index."""

    def check(self, *extra):
        self.git("commit", "-q", "--allow-empty", "-m", "geprueft")
        return self.check_commit("HEAD", *extra)

    def check_commit(self, commit, *extra):
        code, out, err = starte(
            leak_check, ["--root", self.root, "--commit", commit, "--names", self.namen] + list(extra))
        if code != 2:
            praefix = "commit-%s:" % self.git("rev-parse", commit)
            for zeile in out.splitlines():
                self.assertTrue(zeile.startswith(praefix), zeile)
            out = out.replace(praefix, "")
        return code, out, err

    def test_arbeitsbaum_und_index_zaehlen_nicht(self):
        self.datei("a.gd", "Zorbo\n")
        self.committe()
        self.datei("a.gd", "sauber\n")
        self.datei("b.gd", "Zorbo\n")
        self.git("add", "-A")
        self.assertEqual(self.check_commit("HEAD")[:2], (1, "a.gd:1\n"))

    def test_nur_geaenderte_dateien(self):
        self.datei("a.gd", "Zorbo\n")
        self.committe()
        self.datei("b.gd", "sauber\n")
        self.git("add", "-A")
        self.assertEqual(self.check(), (0, "", ""))

    def test_umbenannte_datei_wird_unter_neuem_pfad_geprueft(self):
        self.datei("a.gd", "sauber\n")
        self.committe()
        self.git("mv", "a.gd", "Zorbo.gd")
        self.assertEqual(self.check()[:2], (1, "***: Name im Pfad\n"))

    def test_ausnahmen_gelten_auch_hier(self):
        self.datei("game/addons/x/Zorbo.gd", "Zorbo\n")
        self.datei("a.uid", "Zorbo\n")
        self.datei("b.bin", b"\0Zorbo\n", binaer=True)
        self.git("add", "-A")
        self.assertEqual(self.check(), (0, "", ""))

    def test_zeige_woerter(self):
        self.datei("a.gd", "Zorbo\n")
        self.git("add", "-A")
        self.assertEqual(self.check("--zeige-woerter")[:2], (1, "a.gd:1: zorbo\n"))

    def test_fehlendes_objekt_ist_fehler_treffer_haben_vorrang(self):
        self.datei("a.gd", "sauber\n")
        self.committe()
        self.datei("a.gd", "auch sauber\n")
        self.datei("b.gd", "Zorbo\n")
        self.committe()
        for commit in ("HEAD~", "HEAD"):
            blob = self.git("rev-parse", commit + ":a.gd")
            os.remove(os.path.join(self.root, ".git", "objects", blob[:2], blob[2:]))
        self.assertEqual(self.check_commit("HEAD~")[0], 2)
        code, out, err = self.check_commit("HEAD")
        self.assertEqual((code, out), (1, "b.gd:1\n"))
        self.assertIn("a.gd nicht lesbar", err)

    def test_unbekannter_commit_ist_fehler(self):
        self.committe()
        for commit in ("1" * 40, "HEAD^{tree}", "--all", ""):
            with self.subTest(commit=commit):
                code, out, _ = starte(leak_check, [
                    "--root", self.root, "--commit=" + commit, "--names", self.namen])
                self.assertEqual((code, out), (2, ""))

    def test_nicht_zusammen_mit_staged_oder_message(self):
        for extra in (["--staged"], ["--message", self.namen]):
            with self.subTest(extra=extra), self.assertRaises(SystemExit) as e:
                self.check_commit("HEAD", *extra)
            self.assertEqual(e.exception.code, 2)


@unittest.skipUnless(shutil.which("git"), "git nicht installiert")
class TestGitBaum(Basis):
    def git(self, *args, root=None):
        subprocess.run(["git", "-C", root or self.root, "-c", "user.name=t",
                        "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + list(args),
                       check=True, capture_output=True)

    def setUp(self):
        super().setUp()
        self.git("init", "-q")

    def check(self, *extra, root=None):
        code, out, err = starte(leak_check, ["--root", root or self.root, "--names", self.namen] + list(extra))
        return code, out.splitlines(), err

    def test_versionierte_dateien_in_bin_und_obj_werden_geprueft(self):
        self.datei("docs/bin/notes.md", "Zorbo\n")
        self.datei("obj/a.txt", "Zorbo\n")
        self.git("add", ".")
        code, zeilen, _ = self.check()
        self.assertEqual((code, zeilen), (1, ["docs/bin/notes.md:1", "obj/a.txt:1"]))

    def test_versionierte_datei_in_tools_bin_mit_und_ohne_staged(self):
        self.datei("tools/bin/x.py", "# Zorbo\n")
        self.git("add", ".")
        for extra in ([], ["--staged"]):
            with self.subTest(extra=extra):
                self.assertEqual(self.check(*extra)[:2], (1, ["tools/bin/x.py:1"]))

    def test_name_im_pfad_unter_obj_mit_und_ohne_staged(self):
        self.datei("game/data/obj/Zorbo.json", "{}\n")
        self.git("add", ".")
        for extra in ([], ["--staged"]):
            with self.subTest(extra=extra):
                self.assertEqual(self.check(*extra)[:2], (1, ["game/data/obj/***: Name im Pfad"]))

    def test_unversionierte_build_ausgabe_wird_uebersprungen(self):
        # Ohne .gitignore; versionierte Dateien in denselben Ordnern zaehlen trotzdem.
        self.datei("tools/bin/x.py", "# Zorbo\n")
        self.git("add", ".")
        self.datei("tools/bin/out.txt", "Zorbo\n")
        self.datei("src/obj/Zorbo/a.json", "{}\n")
        self.datei("bin", "Zorbo\n")  # Datei, kein Ordner
        self.assertEqual(self.check()[:2], (1, ["bin:1", "tools/bin/x.py:1"]))

    def test_ignoriertes_wird_nicht_geprueft_unversioniertes_schon(self):
        self.datei(".gitignore", "build/\n*.log\n")
        self.datei("build/out.txt", "Zorbo\n")
        self.datei("lauf.log", "Zorbo\n")
        self.datei("neu.ts", "Zorbo\n")
        code, zeilen, _ = self.check()
        self.assertEqual((code, zeilen), (1, ["neu.ts:1"]))

    def test_addons_und_uid_bleiben_ausgenommen(self):
        self.datei("game/addons/plugin/x.gd", "Zorbo\n")
        self.datei("game/a.gd.uid", "uid://Zorbo\n")
        self.git("add", ".")
        self.assertEqual(self.check()[:2], (0, []))

    def test_root_als_unterverzeichnis(self):
        self.datei("oben.txt", "Zorbo\n")
        self.datei("sub/bin/a.txt", "Zorbo\n")
        self.git("add", ".")
        code, zeilen, _ = self.check(root=os.path.join(self.root, "sub"))
        self.assertEqual((code, zeilen), (1, ["bin/a.txt:1"]))

    def test_ignoriertes_root_wird_trotzdem_geprueft(self):
        self.datei(".gitignore", "export/\n")
        self.datei("export/a.txt", "Zorbo\n")
        code, zeilen, _ = self.check(root=os.path.join(self.root, "export"))
        self.assertEqual((code, zeilen), (1, ["a.txt:1"]))

    def test_geloeschte_versionierte_datei_ist_kein_fehler(self):
        self.datei("weg.txt", "sauber\n")
        self.datei("ordner/weg.txt", "sauber\n")
        self.git("add", ".")
        os.remove(os.path.join(self.root, "weg.txt"))
        shutil.rmtree(os.path.join(self.root, "ordner"))
        schreibe(os.path.join(self.root, "ordner"), "Zorbo\n")
        code, zeilen, err = self.check()
        self.assertEqual((code, zeilen), (1, ["ordner:1"]), err)

    def test_eingebettete_repos_und_submodule_werden_geprueft(self):
        for name in ("modul", "fremd"):
            pfad = os.path.join(self.root, name)
            self.datei(name + "/a.txt", "Zorbo\n")
            self.git("init", "-q", root=pfad)
            self.git("add", ".", root=pfad)
            self.git("commit", "-q", "-m", "x", root=pfad)
        self.git("add", "modul")  # Gitlink wie bei einem Submodul; "fremd" bleibt unversioniert
        code, zeilen, err = self.check()
        self.assertEqual((code, zeilen), (1, ["fremd/a.txt:1", "modul/a.txt:1"]), err)

    @unittest.skipIf(os.name == "nt", "braucht Symlinks")
    def test_symlink_auf_ordner_ist_kein_fehler(self):
        self.datei("ziel/a.txt", "sauber\n")
        os.symlink("ziel", os.path.join(self.root, "link"))
        self.git("add", ".")
        code, zeilen, err = self.check()
        self.assertEqual((code, zeilen), (0, []), err)

    def test_name_von_uid_datei_wird_geprueft(self):
        self.datei("game/Zorbo.gd.uid", "uid://abc\n")
        self.git("add", ".")
        self.assertEqual(self.check()[:2], (1, ["game/***: Name im Pfad"]))

    @unittest.skipIf(os.name == "nt", "braucht Symlinks")
    def test_name_von_symlink_auf_ordner_wird_geprueft(self):
        self.datei("ziel/a.txt", "sauber\n")
        os.symlink("ziel", os.path.join(self.root, "Zorbo"))
        self.git("add", ".")
        self.assertEqual(self.check()[:2], (1, ["***: Name im Pfad"]))

    def test_gestagte_datei_in_bin_wird_geprueft(self):
        self.datei("docs/bin/notes.md", "Zorbo\n")
        self.git("add", ".")
        self.assertEqual(self.check("--staged")[:2], (1, ["docs/bin/notes.md:1"]))


@unittest.skipIf(os.name == "nt", "braucht Symlinks")
class TestSymlinkZiele(Basis):
    """Git speichert einen Symlink als Zieltext; genau der wird geprueft, nicht das Ziel."""

    def link(self, rel, ziel):
        os.symlink(ziel, os.path.join(self.root, rel))

    def check(self, *extra):
        return starte(leak_check, ["--root", self.root, "--names", self.namen] + list(extra))

    def pruefe(self, erwartet):
        code, out, err = self.check()
        self.assertEqual((code, out.splitlines()), (1 if erwartet else 0, erwartet), err)
        self.assertNotIn("zorbo", (out + err).lower())

    def test_link_auf_datei(self):
        schreibe(os.path.join(self.tmp, "Zorbo", "a.txt"), "sauber\n")
        self.link("link.txt", "../Zorbo/a.txt")
        self.pruefe(["link.txt:1"])

    def test_link_auf_verzeichnis(self):
        schreibe(os.path.join(self.tmp, "Zorbo", "a.txt"), "sauber\n")
        self.link("link", "../Zorbo")
        self.pruefe(["link:1"])

    def test_kaputter_link(self):
        self.link("link.txt", "../Zorbo/fehlt.txt")
        self.pruefe(["link.txt:1"])

    def test_link_mit_nicht_gepruefter_endung(self):
        schreibe(os.path.join(self.tmp, "Zorbo", "a.uid"), "uid://abc\n")
        self.link("link.uid", "../Zorbo/a.uid")
        self.link("link.png", "../Zorbo/a.png")
        self.pruefe(["link.png:1", "link.uid:1"])

    def test_link_auf_eigene_eingabedatei(self):
        self.namen = os.path.join(self.tmp, "Zorbo", "namen.txt")
        schreibe(self.namen, ERFUNDENE_NAMEN)
        self.link("link.txt", "../Zorbo/namen.txt")
        self.pruefe(["link.txt:1"])

    def test_ziel_in_cp1252(self):
        self.link("link.txt", "../Pfeffermühl/Jean-Luc Pfeffermühl".encode("cp1252"))
        self.pruefe(["link.txt:1"])

    def test_link_wird_nicht_verfolgt(self):
        schreibe(os.path.join(self.tmp, "aussen", "a.txt"), "Zorbo\n")
        self.link("link.txt", "../aussen/a.txt")
        self.pruefe([])

    def test_kaputter_link_mit_sauberem_ziel_ist_kein_fehler(self):
        self.link("link.txt", "gibt-es-nicht")
        self.pruefe([])

    def test_zeige_woerter(self):
        self.link("link.txt", "../Zorbo/a.txt")
        self.assertEqual(self.check("--zeige-woerter")[:2], (1, "link.txt:1: zorbo\n"))


@unittest.skipUnless(shutil.which("git"), "git nicht installiert")
class TestSymlinkZieleGitBaum(TestSymlinkZiele):
    """Dieselben Faelle in einem Git-Arbeitsbaum."""

    def check(self, *extra):
        for args in (["init", "-q"], ["add", "-A", "-f"]):
            subprocess.run(["git", "-C", self.root] + args, check=True, capture_output=True)
        return super().check(*extra)


class TestSymlinkZieleStaged(TestSymlinkZieleGitBaum):
    """Dieselben Faelle gegen den Git-Index."""

    def check(self, *extra):
        return super().check("--staged", *extra)

    def test_index_zaehlt_nicht_der_arbeitsbaum(self):
        self.link("link.uid", "../Zorbo/a.uid")
        TestSymlinkZieleGitBaum.check(self)  # stagt den Link
        os.remove(os.path.join(self.root, "link.uid"))
        self.datei("link.uid", "uid://abc\n")
        code, out, _ = starte(leak_check, ["--root", self.root, "--staged", "--names", self.namen])
        self.assertEqual((code, out), (1, "link.uid:1\n"))


def glb(json_text, binaer=b"", json_laenge=None, gesamt=None, typ=b"JSON"):
    """Minimales GLB; json_laenge und gesamt ueberschreiben die Laengenangaben."""
    inhalt = json_text.encode("utf-8")
    inhalt += b" " * (-len(inhalt) % 4)
    rest = struct.pack("<I4s", len(inhalt) if json_laenge is None else json_laenge, typ) + inhalt
    if binaer:
        binaer += b"\0" * (-len(binaer) % 4)
        rest += struct.pack("<I4s", len(binaer), b"BIN\0") + binaer
    return struct.pack("<4sII", b"glTF", 2, 12 + len(rest) if gesamt is None else gesamt) + rest


class TestGlb(Basis):
    MIT_NAME = '{"nodes":[\n{"name":"Zorbo"}]}'
    SAUBER = '{"nodes":[{"name":"Kiste"}]}'
    GROSS = b"\x01" * (6 * 1024 * 1024)

    def check(self, *extra):
        return starte(leak_check, ["--root", self.root, "--names", self.namen] + list(extra))

    def pruefe(self, inhalt, code, zeilen=(), rel="art/modell.glb"):
        self.datei(rel, inhalt, binaer=True)
        ergebnis = self.check()
        self.assertEqual((ergebnis[0], ergebnis[1].splitlines()), (code, list(zeilen)))
        return ergebnis[2]

    def test_name_im_json_chunk(self):
        self.pruefe(glb(self.MIT_NAME, b"\0\x01"), 1, ["art/modell.glb:2"])

    def test_endung_ist_egal(self):
        self.pruefe(glb(self.MIT_NAME), 1, ["art/modell.dat:2"], rel="art/modell.dat")

    def test_ueber_5_mb_wird_nicht_ganz_geladen(self):
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        inhalt = glb(self.MIT_NAME, self.GROSS)
        self.datei("art/modell.glb", inhalt, binaer=True)
        del inhalt
        tracemalloc.reset_peak()
        vorher = tracemalloc.get_traced_memory()[0]
        code, out, _ = self.check()
        self.assertEqual((code, out), (1, "art/modell.glb:2\n"))
        self.assertLess(tracemalloc.get_traced_memory()[1] - vorher, 3 * 1024 * 1024)

    def test_name_nur_im_binaeren_chunk(self):
        self.pruefe(glb(self.SAUBER, b" Zorbo "), 0)
        self.pruefe(glb(self.SAUBER, b" Zorbo " + self.GROSS), 0)

    def test_ungueltiges_glb_ist_nicht_lesbar(self):
        ganz = glb(self.MIT_NAME)
        faelle = {
            "Kopf abgeschnitten": ganz[:10],
            "Chunk-Kopf abgeschnitten": ganz[:16],
            "JSON abgeschnitten": ganz[:-4],
            "JSON-Laenge zu gross": glb(self.MIT_NAME, json_laenge=0xFFFFFFFF),
            "JSON und Gesamtlaenge zu gross": glb(self.MIT_NAME, json_laenge=0xFFFFFF00, gesamt=0xFFFFFFFF),
            "falscher Chunk-Typ": glb(self.MIT_NAME, typ=b"BIN\0"),
            "Daten hinter dem Ende": ganz + b"mehr",
            "gross und abgeschnitten": glb(self.MIT_NAME, self.GROSS)[:-4],
        }
        for fall, inhalt in faelle.items():
            with self.subTest(fall):
                self.assertIn("Warnung: art/modell.glb nicht lesbar", self.pruefe(inhalt, 2))

    def test_text_der_mit_gltf_beginnt_bleibt_text(self):
        self.pruefe(b"glTF-Notizen\nZorbo\n", 1, ["notiz.txt:2"], rel="notiz.txt")

    def test_nicht_geladener_lfs_zeiger_ist_nicht_lesbar(self):
        self.assertIn("nicht lesbar", self.pruefe(LFS_ZEIGER, 2))

    def test_lfs_zeiger_anderer_formate_bleibt_erlaubt(self):
        self.pruefe(LFS_ZEIGER, 0, rel="art/bild.png")


LFS_ZEIGER = b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"0" * 64 + b"\nsize 1234\n"


@unittest.skipUnless(shutil.which("git"), "git nicht installiert")
class TestGlbStaged(TestGlb):
    def git(self, *args):
        subprocess.run(["git", "-C", self.root] + list(args), check=True, capture_output=True)

    def check(self, *extra):
        self.git("init", "-q")
        self.git("add", ".")
        return super().check("--staged", *extra)

    @unittest.skip("Inhalt aus dem Index wird ganz geladen")
    def test_ueber_5_mb_wird_nicht_ganz_geladen(self):
        pass

    def test_ueber_5_mb(self):
        self.pruefe(glb(self.MIT_NAME, self.GROSS), 1, ["art/modell.glb:2"])

    def lfs_filter(self, smudge):
        """Filter, der wie Git LFS den gestagten Zeiger durch den Inhalt ersetzt."""
        self.git("init", "-q")
        self.git("config", "filter.test.smudge", smudge)
        self.git("config", "filter.test.required", "true")
        self.git("config", "filter.test.clean", "cat")
        self.datei(".gitattributes", "*.glb filter=test\n")

    def test_lfs_inhalt_wird_geprueft(self):
        modell = os.path.join(self.eingabe, "modell")
        schreibe(modell, glb(self.MIT_NAME, b"\0\x01"), binaer=True)
        self.lfs_filter("cat >/dev/null; cat '%s'" % modell)
        self.pruefe(LFS_ZEIGER, 1, ["art/modell.glb:2"])

    def test_lfs_filter_schlaegt_fehl(self):
        self.lfs_filter("false")
        self.assertIn("nicht lesbar", self.pruefe(LFS_ZEIGER, 2))


@unittest.skipUnless(shutil.which("git"), "git nicht installiert")
class TestGlbCommit(TestGlbStaged):
    """Dieselben Faelle gegen einen Commit statt gegen den Index."""

    def check(self, *extra):
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                 "-c", "core.hooksPath=" + os.devnull, "commit", "-q", "-m", "geprueft")
        sha = subprocess.run(["git", "-C", self.root, "rev-parse", "HEAD"],
                             check=True, capture_output=True, text=True).stdout.strip()
        code, out, err = TestGlb.check(self, "--commit", sha, *extra)
        return code, out.replace("commit-%s:" % sha, ""), err.replace("commit-%s:" % sha, "")


class TestMessage(Basis):
    SCHERE = "# ------------------------ >8 ------------------------\n"

    def check(self, inhalt, *extra):
        self.msg = os.path.join(self.tmp, "COMMIT_EDITMSG")
        schreibe(self.msg, inhalt)
        return starte(leak_check, ["--message", self.msg, "--names", self.namen] + list(extra))

    def test_name_wird_nur_mit_zeile_gemeldet(self):
        code, out, err = self.check("fix: etwas\n\nGruss an Brunhilde Quarzfeld\n")
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["COMMIT_EDITMSG:3"])
        self.assertNotIn("quarzfeld", (out + err).lower())
        self.assertNotIn("brunhilde", (out + err).lower())

    def test_saubere_nachricht(self):
        code, out, _ = self.check("fix: etwas\n")
        self.assertEqual((code, out), (0, ""))

    def test_rautezeilen_werden_geprueft(self):
        # git commit -m behaelt Zeilen mit "#"
        code, out, _ = self.check("fix: etwas\n\n# Zorbo\n")
        self.assertEqual((code, out.splitlines()), (1, ["COMMIT_EDITMSG:3"]))

    def test_diff_von_commit_v_wird_nicht_geprueft(self):
        code, out, _ = self.check("fix: etwas\n" + self.SCHERE +
                                  "# nicht aendern\ndiff --git a/x b/x\n-Zorbo\n")
        self.assertEqual((code, out), (0, ""))

    def test_scherenzeile_ohne_diff_schneidet_nicht_ab(self):
        code, _, _ = self.check("fix: etwas\n" + self.SCHERE + "Zorbo\n")
        self.assertEqual(code, 1)

    def test_cp1252_nachricht(self):
        # z. B. "git commit -F datei" mit einer Datei aus einem Windows-Editor
        self.msg = os.path.join(self.tmp, "COMMIT_EDITMSG")
        schreibe(self.msg, "fix: etwas\n\nGruss an Jean-Luc Pfeffermühl\n".encode("cp1252"), binaer=True)
        code, out, _ = starte(leak_check, ["--message", self.msg, "--names", self.namen])
        self.assertEqual((code, out.splitlines()), (1, ["COMMIT_EDITMSG:3"]))

    def test_fehlende_datei_ist_fehler(self):
        fehlt = os.path.join(self.tmp, "gibt-es-nicht")
        code, _, _ = starte(leak_check, ["--message", fehlt, "--names", self.namen])
        self.assertEqual(code, 2)

    def test_nicht_zusammen_mit_staged(self):
        with self.assertRaises(SystemExit) as cm:
            self.check("fix\n", "--staged")
        self.assertEqual(cm.exception.code, 2)


@unittest.skipUnless(shutil.which("git") and shutil.which("bash") and shutil.which("python3")
                     and os.name != "nt", "braucht git, bash, python3")
class TestCommitMsgHook(Basis):
    def test_hook_lehnt_namen_ab(self):
        repo = os.path.dirname(TOOLS)
        shutil.copytree(TOOLS, os.path.join(self.root, "tools"),
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        starte(leak_hashes, ["--names", self.namen, "--salt", self.salt, "--out", self.hashes])
        env = dict(os.environ, LEAK_HASHES=self.hashes, LEAK_SALT=self.salt,
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                   GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")

        def git(*args):
            return subprocess.run(["git", "-C", self.root] + list(args), env=env,
                                  capture_output=True, text=True)

        git("init", "-q")
        shutil.copy(os.path.join(repo, "scripts", "commit-msg"),
                    os.path.join(self.root, ".git", "hooks", "commit-msg"))

        abgelehnt = git("commit", "--allow-empty", "-m", "Gruss an Zorbo")
        self.assertNotEqual(abgelehnt.returncode, 0)
        self.assertIn("COMMIT_EDITMSG:1", abgelehnt.stdout + abgelehnt.stderr)
        self.assertNotIn("zorbo", (abgelehnt.stdout + abgelehnt.stderr).lower())
        sauber = git("commit", "--allow-empty", "-m", "sauber")
        self.assertEqual(sauber.returncode, 0, sauber.stderr)


class TestSpeicher(Basis):
    """Begrenzter Speicher: blockweise Pruefung und gedeckelter Cache."""

    def test_cache_ueberschreitet_die_grenze_nie(self):
        class Messend(dict):
            groesste = 0

            def __setitem__(self, schluessel, wert):
                super().__setitem__(schluessel, wert)
                self.groesste = max(self.groesste, len(self))

        pruefer = leak_check.Pruefer(namen=["zorbo"])
        pruefer._cache = Messend()
        with mock.patch.object(leak_check, "MAX_CACHE", 10):
            treffer = pruefer.pruefe_text("eins zwei drei vier fuenf sechs\nZorbo sieben acht\nZorbo\n")
        self.assertEqual(treffer, [(2, "zorbo"), (3, "zorbo")])
        self.assertEqual(pruefer._cache.groesste, 10)

    def test_text_ueber_1_mb_wird_blockweise_geprueft(self):
        zeile = "lorem ipsum dolor sit amet\n"
        self.datei("a.txt", zeile * (3 * leak_check.BLOCK_BYTES // len(zeile)) + "Zorbo\n")
        laengen = []
        original = leak_check.Pruefer.pruefe_text

        def pruefe_text(pruefer, text, *args):
            laengen.append(len(text))
            return original(pruefer, text, *args)

        with mock.patch.object(leak_check.Pruefer, "pruefe_text", pruefe_text):
            code, out, _ = starte(leak_check, ["--root", self.root, "--names", self.namen])
        self.assertEqual((code, out), (1, "a.txt:%d\n" % (3 * leak_check.BLOCK_BYTES // len(zeile) + 1)))
        self.assertLess(max(laengen), leak_check.BLOCK_BYTES + 1000)

    @unittest.skipUnless(shutil.which("git"), "git nicht installiert")
    def test_staged_ueber_5_mb_zaehlt_nur_lf_als_zeilenende(self):
        zeile = "lorem ipsum dolor sit amet\n"
        anzahl = leak_check.MAX_GANZ_BYTES // len(zeile) + 1
        inhalt = "a\fb\u0085c\u2028d\re\n" + zeile * anzahl + "Zorbo\n"
        self.datei("a.txt", inhalt.encode("utf-8"), binaer=True)
        for args in (["init", "-q"], ["add", "."]):
            subprocess.run(["git", "-C", self.root] + args, check=True, capture_output=True)
        code, out, _ = starte(leak_check, ["--root", self.root, "--names", self.namen, "--staged"])
        self.assertEqual((code, out), (1, "a.txt:%d\n" % (anzahl + 2)))

    def pruefe_an_blockgrenze(self, vorher, nachher):
        """vorher endet den ersten Block, nachher steht im naechsten."""
        pruefer = leak_check.Pruefer(namen=["brunhilde quarzfeld"])
        text = "a\n" * 3 + "x" * 100 + "\n" + vorher + nachher
        grenze = len(text) - len(nachher)
        with mock.patch.object(leak_check, "BLOCK_BYTES", grenze):
            return leak_check.pruefe_gross(pruefer, text), pruefer.pruefe_text(text)

    def test_name_ueber_zeilenumbruch_an_blockgrenze(self):
        blockweise, ganz = self.pruefe_an_blockgrenze("Brunhilde\n", "Quarzfeld\n")
        self.assertEqual(blockweise, [(5, "brunhilde quarzfeld")])
        self.assertEqual(blockweise, ganz)

    def test_leerzeilen_und_zahlen_an_blockgrenze(self):
        # Zeilen ohne Woerter trennen einen Namen nicht, auch nicht mehr als drei.
        blockweise, ganz = self.pruefe_an_blockgrenze("Brunhilde\n" + "\n12\n&#32;\n\n", "\n\nQuarzfeld\n")
        self.assertEqual(blockweise, [(5, "brunhilde quarzfeld")])
        self.assertEqual(blockweise, ganz)

    def test_lange_folge_von_referenzzeilen_bleibt_begrenzt(self):
        # "&nbsp;" ist nur in der Originalschreibweise ein Wort.
        pruefer = leak_check.Pruefer(namen=["brunhilde quarzfeld"])
        text = "Brunhilde\n" + "&nbsp;\n" * 1000 + "Quarzfeld\n"
        laengen = []
        original = pruefer.pruefe_text

        def pruefe_text(block, *args):
            laengen.append(len(block))
            return original(block, *args)

        with mock.patch.object(leak_check, "BLOCK_BYTES", 100), \
                mock.patch.object(pruefer, "pruefe_text", pruefe_text):
            treffer = leak_check.pruefe_gross(pruefer, text)
        self.assertEqual(treffer, [(1, "brunhilde quarzfeld")])
        self.assertLess(max(laengen), 110)

    def test_blockweise_ohne_zusaetzliche_treffer(self):
        # In der Originalschreibweise steht "nbsp" zwischen den Namensteilen.
        pruefer = leak_check.Pruefer(namen=["brunhilde quarzfeld"])
        text = "Brunhilde &#x41;\n" + "&nbsp;\n" * 5 + "eins zwei drei\nQuarzfeld\n"
        with mock.patch.object(leak_check, "BLOCK_BYTES", 10):
            self.assertEqual(leak_check.pruefe_gross(pruefer, text), pruefer.pruefe_text(text))


if __name__ == "__main__":
    unittest.main()
