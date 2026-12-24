"""Tests fuer scripts/check-messages mit einem temporaeren Git-Repo (erfundene Namen)."""

import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKRIPT = os.path.join(ROOT, "scripts", "check-messages")
NAME = "Zorblat Quenx"
NULL_SHA = "0" * 40
SCHERE = "# ------------------------ >8 ------------------------"


class CheckMessagesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.repo = os.path.join(tmp, "repo")
        os.mkdir(self.repo)
        self.namen = os.path.join(tmp, "namen.txt")
        with open(self.namen, "w", encoding="utf-8") as f:
            f.write(NAME + "\n")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("GIT_", "PR_"))}
        self.env.update(
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
        )
        self.git("init", "-q")
        self.base = self.commit("start")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo] + list(args), env=self.env,
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, nachricht):
        self.git("commit", "-q", "--allow-empty", "--cleanup=verbatim", "-m", nachricht)
        return self.git("rev-parse", "HEAD")

    def pruefe(self, base, head, repo=None, **env):
        return subprocess.run([SKRIPT, base, head, "--names", self.namen], cwd=repo or self.repo,
                              env=dict(self.env, **env), capture_output=True, text=True)

    def assert_treffer(self, ergebnis):
        self.assertEqual(ergebnis.returncode, 1, ergebnis.stderr)
        ausgabe = (ergebnis.stdout + ergebnis.stderr).lower()
        for wort in NAME.lower().split():
            self.assertNotIn(wort, ausgabe)

    def test_sauberer_bereich(self):
        self.commit("eins")
        head = self.commit("zwei")
        ergebnis = self.pruefe(self.base, head, PR_TITLE="Titel", PR_BODY="Text")
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)

    def test_treffer_in_frueherem_commit(self):
        schlecht = self.commit("eins\n\nvon %s" % NAME)
        self.commit("zwei")
        head = self.commit("drei")
        ergebnis = self.pruefe(self.base, head)
        self.assert_treffer(ergebnis)
        self.assertIn("commit-%s:3" % schlecht, ergebnis.stdout)

    def test_commit_vor_base_zaehlt_nicht(self):
        base = self.commit(NAME)
        head = self.commit("sauber")
        self.assertEqual(self.pruefe(base, head).returncode, 0)

    def test_scherenzeile_verdeckt_nichts(self):
        head = self.commit("x\n%s\ndiff --git a b\n%s" % (SCHERE, NAME))
        self.assert_treffer(self.pruefe(self.base, head))

    def test_pr_titel(self):
        self.assert_treffer(self.pruefe(self.base, self.base, PR_TITLE="fix: " + NAME))

    def test_pr_text(self):
        self.assert_treffer(self.pruefe(self.base, self.base, PR_BODY="a\r\n%s\r\n" % NAME))

    def test_null_oder_unbekannte_base_prueft_ganze_historie(self):
        self.commit(NAME)
        head = self.commit("sauber")
        for base in (NULL_SHA, "1" * 40):
            with self.subTest(base=base):
                self.assert_treffer(self.pruefe(base, head))

    def test_unaufloesbarer_bereich(self):
        for base, head in ((self.base, "1" * 40), (self.base, NULL_SHA),
                           (self.base, ""), ("", self.base)):
            with self.subTest(base=base, head=head):
                self.assertEqual(self.pruefe(base, head).returncode, 2)

    def test_flacher_klon(self):
        head = self.commit("sauber")
        klon = self.repo + "-flach"
        self.git("clone", "-q", "--depth", "1", "file://" + self.repo, klon)
        self.assertEqual(self.pruefe(NULL_SHA, head, repo=klon).returncode, 2)

    def test_fehler_von_leak_check(self):
        open(self.namen, "w").close()
        self.assertEqual(self.pruefe(NULL_SHA, self.base).returncode, 2)

    def test_workflow_gibt_pr_texte_nicht_aus(self):
        # Actions schreibt env-Werte und eingesetzte Ausdruecke im Klartext ins Log.
        with open(os.path.join(ROOT, ".github", "workflows", "leak-check.yml"),
                  encoding="utf-8") as f:
            workflow = f.read()
        self.assertNotRegex(workflow, r"\$\{\{[^}]*\.(title|body)\b")
        self.assertNotIn("GITHUB_ENV", workflow)
        self.assertNotRegex(workflow, r"set -\w*x")


if __name__ == "__main__":
    unittest.main()
