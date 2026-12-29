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

    def datei(self, rel, inhalt):
        pfad = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(pfad), exist_ok=True)
        with open(pfad, "w", encoding="utf-8") as f:
            f.write(inhalt)
        self.git("add", "-A")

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

    def test_pr_branch(self):
        for branch in ("feat/zorblat-quenx-model", "zorblat_quenx", "fix/ZorblatQuenx"):
            with self.subTest(branch=branch):
                ergebnis = self.pruefe(self.base, self.base, PR_BRANCH=branch)
                self.assert_treffer(ergebnis)
                self.assertEqual(ergebnis.stdout.splitlines(), ["pr-branch:1"])

    def test_pr_branch_sauber_oder_nicht_gesetzt(self):
        for env in ({}, {"PR_BRANCH": ""}, {"PR_BRANCH": "feat/model"}):
            with self.subTest(env=env):
                ergebnis = self.pruefe(self.base, self.base, **env)
                self.assertEqual((ergebnis.returncode, ergebnis.stdout), (0, ""), ergebnis.stderr)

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

    def test_spaeter_entfernter_name_im_inhalt(self):
        self.datei("docs/a.md", "eins\n%s\n" % NAME)
        schlecht = self.commit("eins")
        self.datei("docs/a.md", "eins\n")
        head = self.commit("zwei")
        ergebnis = self.pruefe(self.base, head)
        self.assert_treffer(ergebnis)
        self.assertEqual(ergebnis.stdout.splitlines(), ["commit-%s:docs/a.md:2" % schlecht])

    def test_spaeter_entfernter_name_im_pfad(self):
        self.datei("art/zorblat_quenx/icon.txt", "%s\n" % NAME)
        schlecht = self.commit("eins")
        self.git("rm", "-q", "-r", "art")
        head = self.commit("zwei")
        ergebnis = self.pruefe(self.base, head)
        self.assert_treffer(ergebnis)
        self.assertEqual(ergebnis.stdout.splitlines(), [
            "commit-%s:art/***/icon.txt: Name im Pfad" % schlecht,
            "commit-%s:art/***/icon.txt:1" % schlecht])

    def test_wurzel_commit_mit_name_im_inhalt(self):
        self.git("checkout", "-q", "--orphan", "neu")
        self.datei("a.md", NAME + "\n")
        wurzel = self.commit("start")
        self.git("rm", "-q", "a.md")
        head = self.commit("weg")
        ergebnis = self.pruefe(NULL_SHA, head)
        self.assert_treffer(ergebnis)
        self.assertEqual(ergebnis.stdout.splitlines(), ["commit-%s:a.md:1" % wurzel])

    def test_merge_meldet_nicht_was_schon_auf_main_ist(self):
        self.git("checkout", "-q", "-b", "thema")
        self.datei("b.md", "sauber\n")
        self.commit("thema")
        self.git("checkout", "-q", "-b", "haupt", self.base)
        self.datei("a.md", NAME + "\n")
        haupt = self.commit("haupt")
        self.git("checkout", "-q", "thema")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "haupt")
        head = self.git("rev-parse", "HEAD")
        ergebnis = self.pruefe(haupt, head)
        self.assertEqual((ergebnis.returncode, ergebnis.stdout), (0, ""), ergebnis.stderr)

    def test_eigene_aenderung_im_merge_commit(self):
        self.git("checkout", "-q", "-b", "thema")
        self.datei("b.md", "sauber\n")
        self.commit("thema")
        self.git("checkout", "-q", "-b", "haupt", self.base)
        self.datei("a.md", "sauber\n")
        self.commit("haupt")
        self.git("merge", "-q", "--no-commit", "--no-ff", "thema")
        self.datei("b.md", NAME + "\n")   # weicht von beiden Eltern ab
        self.datei("neu.md", NAME + "\n")  # gibt es bei keinem Elternteil
        schlecht = self.commit("merge")
        self.git("rm", "-q", "b.md", "neu.md")
        head = self.commit("weg")
        ergebnis = self.pruefe(self.base, head)
        self.assert_treffer(ergebnis)
        self.assertEqual(ergebnis.stdout.splitlines(), [
            "commit-%s:b.md:1" % schlecht, "commit-%s:neu.md:1" % schlecht])

    def test_aufruf_im_unterordner_prueft_ganzen_commit(self):
        self.datei("a.md", NAME + "\n")
        self.datei("unter/b.md", "sauber\n")
        head = self.commit("eins")
        self.assert_treffer(self.pruefe(self.base, head, repo=os.path.join(self.repo, "unter")))

    def test_sauberer_bereich_mit_dateien(self):
        self.datei("a.md", "eins\n")
        self.commit("eins")
        self.datei("b.md", "zwei\n")
        head = self.commit("zwei")
        ergebnis = self.pruefe(self.base, head)
        self.assertEqual((ergebnis.returncode, ergebnis.stdout, ergebnis.stderr), (0, "", ""))

    def test_workflow_gibt_pr_texte_nicht_aus(self):
        # Actions schreibt env-Werte und eingesetzte Ausdruecke im Klartext ins Log.
        with open(os.path.join(ROOT, ".github", "workflows", "leak-check.yml"),
                  encoding="utf-8") as f:
            workflow = f.read()
        self.assertNotRegex(workflow, r"\$\{\{[^}]*(\.(title|body|head\.ref|head_ref|ref_name)\b)")
        self.assertIn("""PR_BRANCH="$(jq -r '.pull_request.head.ref // ""' "$GITHUB_EVENT_PATH")\"""",
                      workflow)
        self.assertIn('PR_BRANCH="$PR_BRANCH" scripts/check-messages', workflow)
        self.assertNotIn("GITHUB_ENV", workflow)
        self.assertNotRegex(workflow, r"set -\w*x")


if __name__ == "__main__":
    unittest.main()
