"""What examples/github/factory-check.sh answers, with a made-up `gh` that prints files. No network."""

import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
A, B = "a" * 40, "b" * 40
# Prints the file named after the path it is asked for, and fails when there is none.
GH = """#!/bin/sh
for path; do case $path in repos/*) break ;; esac; done
cat "$ANSWERS/$(echo "${path%%\\?*}" | tr / _).json"
"""


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Check(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.at = pathlib.Path(folder.name)
        for name in ("answers", "bin", "tools/factory"):
            (self.at / name).mkdir(parents=True)
        shutil.copy(ROOT / "scripts/merge.py", self.at / "tools/factory")
        (self.at / "bin/gh").write_text(GH)
        (self.at / "bin/gh").chmod(0o755)
        self.say("collaborators_factory_permission", {"permission": "write", "user": {"login": "factory"}})
        self.pull(["README.md"])
        self.verdicts(A)

    def say(self, name, what):
        (self.at / f"answers/repos_acme_app_{name}.json").write_text(json.dumps(what))

    def pull(self, files, labels=("review-pass",), count=None):
        rows = [{"filename": f, "status": "added"} for f in files]
        self.say("pulls_7_files", [rows])
        head = {"sha": A, "ref": "claude/x"}
        self.say("pulls_7", {"head": head, "labels": [{"name": x} for x in labels], "changed_files": count or len(rows)})

    def verdicts(self, sha, *lines, word="PASS", app="claude"):
        who = {"user": {"login": "factory", "type": "User"}, "performed_via_github_app": {"slug": app}}
        body = lambda first: "\n".join([f"{first}: {word}", f"Commit `{sha}`", *lines])
        self.say("issues_7_comments", [[who | {"body": body(first)} for first in ("TEST VERDICT", "VERDICT")]])

    def ask(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "FACTORY_"))}
        env |= {"PATH": f"{self.at}/bin:{env['PATH']}", "ANSWERS": f"{self.at}/answers", "GITHUB_REPOSITORY": "acme/app"}
        script = ["sh", ROOT / "examples/github/factory-check.sh", "7", self.at / "out"]
        ran = subprocess.run(script, cwd=self.at, env=env, capture_output=True, text=True, check=False)
        self.assertEqual(ran.returncode == 0, "May merge:" in ran.stdout, ran.stdout + ran.stderr)
        return ran.stdout

    def test_both_verdicts_on_the_newest_commit(self):
        self.assertIn("May merge: QA and the reviewer passed", self.ask())

    def test_what_is_missing_is_named(self):
        self.pull(["README.md"], labels=())
        self.assertIn("no review-pass label yet", self.ask())
        self.pull(["README.md"])
        self.verdicts(A, word="BLOCK")
        self.assertIn("QA found something to fix, and the reviewer found", self.ask())
        self.verdicts(A, app="somebody-else")
        self.assertIn("QA has not looked at it yet", self.ask())

    def test_an_older_commit_whose_history_cannot_be_read(self):
        self.verdicts(B)
        self.assertIn("QA looked at an older commit", self.ask())
        self.say("commits_main", {"sha": B})
        self.assertIn("could not be found out", self.ask())

    def test_what_the_merger_wants_called_sound(self):
        for files, count in ((["CLAUDE.md"], None), (["src/billing/new.py"], None), (["README.md"], 3001)):
            with self.subTest(files=files):
                self.pull(files, count=count)
                self.verdicts(A)
                self.assertIn("did not write `Architecture: sound`", self.ask())
                self.verdicts(A, "Architecture: sound")
                self.assertIn("May merge:", self.ask())

    def test_no_answer_merges_nothing(self):
        (self.at / "answers/repos_acme_app_collaborators_factory_permission.json").unlink()
        self.ask()
        self.setUp()
        (self.at / "tools/factory/merge.py").write_text("raise SystemExit('broken')")
        self.assertIn("could not be found out", self.ask())


if __name__ == "__main__":
    unittest.main()
