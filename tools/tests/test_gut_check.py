"""Tests fuer die GUT-Berichtspruefung in scripts/test.sh - mit Attrappen statt Godot."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TEST_SH = Path(__file__).resolve().parents[2] / "scripts" / "test.sh"

# Ersetzt Godot: schreibt $STUB_REPORT in die mit -gjunit_xml_file genannte Datei.
GODOT_STUB = """#!/usr/bin/env bash
for arg in "$@"; do
  case "$arg" in -gjunit_xml_file=*) printf '%s' "$STUB_REPORT" > "${arg#*=}" ;; esac
done
"""

# Ersetzt dotnet: schreibt $STUB_TRX als TRX-Bericht, bei leerem Wert keinen.
DOTNET_STUB = """#!/bin/sh
while [ $# -gt 0 ]; do
  [ "$1" = --results-directory ] && [ -n "$STUB_TRX" ] && printf '%s' "$STUB_TRX" > "$2/dotnet.trx"
  shift
done
"""


def trx(executed):
    return f'<Counters total="{executed}" executed="{executed}" />'


def report(*suites):
    body = "".join(f'<testsuite name="{s}" tests="1" >\n</testsuite>\n' for s in suites)
    return f'<testsuites name="GutTests" tests="{len(suites)}" >\n{body}</testsuites>'


class GutReportCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "scripts").mkdir()
        shutil.copy(TEST_SH, self.root / "scripts" / "test.sh")
        self.add_file("game/.godot/global_script_class_cache.cfg")
        for name, content in (("godot", GODOT_STUB), ("dotnet", DOTNET_STUB), ("python3", "#!/bin/sh\n")):
            stub = self.add_file(f"bin/{name}", content)
            stub.chmod(0o755)

    def add_file(self, relative, content=""):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def run_test_sh(self, stub_report, stub_trx=trx(1)):
        env = dict(os.environ)
        env.pop("GITHUB_ACTIONS", None)
        env["PATH"] = f"{self.root / 'bin'}{os.pathsep}{env['PATH']}"
        env["GODOT"] = str(self.root / "bin" / "godot")
        env["STUB_REPORT"] = stub_report
        env["STUB_TRX"] = stub_trx
        env["TMPDIR"] = str(self.root / "tmp")
        (self.root / "tmp").mkdir()
        return subprocess.run(
            ["bash", str(self.root / "scripts" / "test.sh")], env=env, capture_output=True, text=True
        )

    def test_passes_when_every_script_is_in_the_report(self):
        self.add_file("game/tests/test_a.gd")
        self.add_file("game/tests/sub dir/test_b.gd")
        self.add_file("game/tests/helper.gd")
        result = self.run_test_sh(report("tests/test_a.gd", "tests/sub dir/test_b.gd"))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_fails_and_names_every_script_missing_from_the_report(self):
        self.add_file("game/tests/test_a.gd")
        self.add_file("game/tests/test_broken.gd")
        self.add_file("game/tests/sub/test_a.gd")
        result = self.run_test_sh(report("tests/test_a.gd"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("game/tests/test_broken.gd", result.stderr)
        self.assertIn("game/tests/sub/test_a.gd", result.stderr)
        self.assertNotIn("game/tests/test_a.gd", result.stderr)

    def test_inner_class_suite_does_not_count_for_the_script(self):
        self.add_file("game/tests/test_a.gd")
        self.add_file("game/tests/test_b.gd")
        result = self.run_test_sh(report("tests/test_a.gd", "tests/test_b.gd.TestInner"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("game/tests/test_b.gd", result.stderr)

    def assert_dotnet_gate_fails(self, stub_trx):
        self.add_file("game/tests/test_a.gd")
        result = self.run_test_sh(report("tests/test_a.gd"), stub_trx)
        self.assertEqual(result.returncode, 1)
        self.assertIn("dotnet test hat keine Tests", result.stderr)
        self.assertIn("Fehlgeschlagen: dotnet test\n", result.stderr)

    def test_fails_when_dotnet_writes_no_trx_report(self):
        self.assert_dotnet_gate_fails("")

    def test_fails_when_dotnet_executed_no_tests(self):
        self.assert_dotnet_gate_fails(trx(0))

    def test_removes_the_dotnet_results_directory(self):
        self.add_file("game/tests/test_a.gd")
        result = self.run_test_sh(report("tests/test_a.gd"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list((self.root / "tmp").rglob("*.trx")), [])


if __name__ == "__main__":
    unittest.main()
