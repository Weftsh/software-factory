"""What merge.py does once main moved since CI: the pull request joined with main, checked in a tree of its own. Over real
git histories and the made-up GitHub of merge_test.py."""

import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
from merge_history_test import LINES, History
from merge_test import made, merge, passed, said

OLD, NEW = "2026-01-01T10:00:00Z", "2026-01-01T12:00:00Z"  # CI ran at 11:00.
SOUND = "Architecture: sound"


class Joined(History):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = pathlib.Path(folder.name, "out")
        for patch in (mock.patch.dict(os.environ, {"XDG_CACHE_HOME": folder.name, "GH_TOKEN": "made-up"}),):
            patch.start()
            self.addCleanup(patch.stop)
        self.runs("true")

    def runs(self, script):
        patch = mock.patch.object(merge, "JOINED", ["sh", "-c", script])
        patch.start()
        self.addCleanup(patch.stop)

    def go(self, *how, main=NEW):
        """The real answer, with main's newest commit made at that time."""
        self.hub.commits["main"] |= made(main)
        self.look()
        return self.ask(*how)

    def nothing_left(self):
        self.assertFalse(merge.kept(7).exists())
        self.assertEqual(self.hub.git(["git", "worktree", "list"], capture_output=True, text=True).stdout.count("\n"), 1)


class TheCheck(Joined):
    def test_not_while_main_is_where_ci_saw_it_or_when_none_is_set(self):
        self.runs("exit 1")
        self.assertRegex(self.go("--act", main=OLD), "^merged 7: ")
        self.hub.__init__()
        self.hub.git = lambda *_, **__: self.fail("git was asked")
        self.hub.commits["main"] |= made(NEW)
        with mock.patch.object(merge, "JOINED", []):
            self.assertRegex(self.ask("--act"), "^merged 7: ")

    def test_what_ci_saw_is_main_a_minute_before_its_newest_run(self):
        self.assertNotIn("--act first runs", self.go(main="2026-01-01T10:59:00Z"))
        self.assertIn("--act first runs `sh -c true`", self.go(main="2026-01-01T10:59:01Z"))
        self.hub.ci = []
        self.assertIn("--act first runs", self.go(main=OLD))

    def test_both_joined_in_a_tree_of_its_own_and_no_token(self):
        self.on_main({"b.rs": LINES + "main\n"})
        self.runs(f"(pwd; env; cat a.rs b.rs) > {self.out}")
        self.assertRegex(self.go("--act"), "^merged 7: ")
        said = self.out.read_text()
        self.assertIn(str(merge.kept(7)), said)
        self.assertIn("ours\n", said)
        self.assertIn("main\n", said)
        self.assertNotIn("made-up", said)
        self.nothing_left()

    def test_one_that_fails_is_repaired(self):
        self.runs("echo the two do not fit; exit 3")
        self.assertRegex(self.go("--act"), "^repair 7: ")
        self.assertIn("  | the two do not fit", self.reasons)
        self.assertEqual(self.hub.changed(), [])
        self.nothing_left()

    def test_one_that_hangs_is_an_error_and_all_it_started_is_stopped(self):
        self.runs(f"sleep 60 & echo $! > {self.out}; wait")
        with mock.patch.object(merge, "JOINED_TIME", 1):
            self.assertRegex(self.go("--act"), "^error 7: .*did not end in 1 seconds")
        with self.assertRaises(ProcessLookupError):
            os.kill(int(self.out.read_text()), 0)
        self.assertEqual(self.hub.changed(), [])
        self.nothing_left()

    def test_only_while_its_time_still_fits(self):
        with mock.patch.object(merge, "WHOLE", 200):
            self.assertRegex(self.go("--act"), "^wait 7: ")
        self.assertRegex("\n".join(self.reasons), "no longer fits")

    def test_a_command_that_is_not_there(self):
        with mock.patch.object(merge, "JOINED", ["no-such-command"]):
            self.assertRegex(self.go("--act"), "^error 7: .*no-such-command is not there")

    def test_everything_is_looked_at_again_before_the_merge(self):
        real = merge.check

        def meanwhile(*args):
            self.hub.stops = [{"number": 1}]
            return real(*args)

        with mock.patch.object(merge, "check", meanwhile):
            self.assertRegex(self.go("--act"), "^stopped 7: ")
        self.assertEqual(self.hub.changed(), [])

    def test_main_that_moves_twice_is_waited_for(self):
        ran = []

        def moves(*_):
            ran.append(1)
            self.on_main({"b.rs": f"{len(ran)}\n{LINES}"})
            self.hub.commits["main"]["sha"] = self.git("rev-parse", "main")

        with mock.patch.object(merge, "check", moves):
            self.assertRegex(self.go("--act"), "^wait 7: ")
        self.assertEqual((len(ran), self.hub.changed()), (2, []))


class Migrations(Joined):
    def both(self, here, there):
        """The branch adds these and main those, and QA tested the branch."""
        self.tested = self.commit(here)
        self.on_main(there)
        self.hub.changes(*here, status="added")
        self.hub.comments = [said("TEST VERDICT: PASS", self.tested, "Migration tested: yes"), passed(self.tested)[1]]
        return self.go("--act")

    def test_when_both_added_one_ci_has_to_run_on_the_two(self):
        # Also where no command is set for the two joined.
        with mock.patch.object(merge, "JOINED", []):
            self.assertRegex(self.both({"migrations/2.sql": "a"}, {"migrations/3.sql": "b"}), "^repair 7: ")
        self.assertRegex("\n".join(self.reasons), r"did not see \(migrations/3.sql\), and this one adds migrations/2.sql")

    def test_when_one_side_alone_added_one(self):
        self.assertRegex(self.both({"migrations/2.sql": "a"}, {"b.rs": "main\n"}), "^merged 7: ")

    def test_when_main_alone_added_one(self):
        self.on_main({"migrations/3.sql": "b"})
        self.assertRegex(self.go("--act"), "^merged 7: ")


if __name__ == "__main__":
    unittest.main()
