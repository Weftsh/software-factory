"""What merge.py answers, over a made-up GitHub in place of the `gh` program. No network.

A verdict that a merge of main came after needs real git histories: those tests are in merge_history_test.py."""

import contextlib
import io
import json
import re
import subprocess
import sys
import unittest
from unittest import mock
from urllib.parse import unquote

import os

sys.dont_write_bytecode = True
os.environ.update(FACTORY_REPO="acme/app", FACTORY_CHECKS="test,lint")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import merge

A, B, C, MAIN, BEFORE = "a" * 40, "b" * 40, "c" * 40, "e" * 40, "f" * 40
# What GitHub answers when a pull request in a stack is merged by its commit.
STACKED = "Merging stacked PRs via this endpoint is not supported. Use the asynchronous merge endpoint instead."
ITEM, PULL = f"{merge.REPO}/issues/7", f"{merge.REPO}/pulls/7"


def said(word, sha, *lines, login="factory", app="claude"):
    body = "\n".join([word, f"Commit `{sha}`", *lines])
    return {"user": {"login": login}, "performed_via_github_app": app and {"slug": app}, "body": body}


def made(at):
    return {"commit": {"committer": {"date": at}}}


def passed(sha, *review):
    return [said("TEST VERDICT: PASS", sha), said("VERDICT: PASS", sha, *review)]


MERGED = "2026-12-24T10:00:00Z"


class GitHub:
    """One pull request, #7, that may merge, asked as `gh api -i -X <method> <path>` asks."""

    def __init__(self):
        self.pull = {
            "state": "open", "draft": False, "merged": False, "mergeable": True, "author_association": "MEMBER",
            "base": {"ref": "main"}, "head": {"sha": A, "ref": "claude/x", "repo": {"full_name": "acme/app"}},
            "labels": [{"name": "review-pass"}],
        }  # fmt: skip
        self.comments, self.files, self.stops = passed(A), [], []
        self.runs = [self.check("test"), self.check("lint"), self.check("factory")]
        self.status = {"state": "pending", "total_count": 0}
        self.commits = {"main": {"sha": MAIN, "parents": [{"sha": BEFORE}, {"sha": B}], **made("2026-01-01T10:00:00Z")}}
        self.ci = [{"id": 1, "conclusion": "success", "created_at": "2026-01-01T11:00:00Z"}]
        self.asked, self.before, self.fails, self.git = [], {}, None, None
        self.runs_of = {}  # The checks of a commit that has others than `runs`.
        self.others = []  # Other pull requests. #7 stands on the one whose branch is its base.
        self.events = []
        self.others_events = []  # Of their labels, by whom and when, as GitHub lists them.
        self.left = "behind"  # How main stands to the newest commit that #7 has of that branch.
        self.at = {}  # What somebody else does once that many seconds were waited.
        self.changes("README.md")

    def check(self, name, conclusion="success", status="completed", id=1):
        return {"id": id, "name": name, "conclusion": conclusion, "status": status}

    def changes(self, *files, status="modified"):
        self.files = [f if isinstance(f, dict) else {"filename": f, "status": status} for f in files]

    def push(self, sha):
        self.pull["head"]["sha"] = sha

    def labels(self):
        return [label["name"] for label in self.pull["labels"]]

    def run(self, argv, **how):
        if argv[0] == "git":
            assert self.git, argv
            return self.git(argv, **how)
        assert argv[:4] == ["gh", "api", "-i", "-X"], argv
        method, path, fields = argv[4], argv[5], argv[7::2]
        self.asked.append(f"{method} {path}")
        for call in [call for call in self.before if re.search(call, self.asked[-1])]:
            self.before.pop(call)()  # What somebody else does just before this call, once.
        if self.fails and re.search(self.fails, self.asked[-1]):
            return subprocess.CompletedProcess(argv, 1, "", "error connecting to api.github.com")
        code, body = self.answer(method, path, fields)
        said = "" if code == 204 else json.dumps(body)
        printed = f"HTTP/2.0 {code} Said\r\nContent-Type: application/json\r\n\r\n{said}"
        return subprocess.CompletedProcess(argv, 0 if code < 300 else 1, printed, "" if code < 300 else f"gh: {body.get('message')} (HTTP {code})")

    def answer(self, method, path, fields):
        path, _, query = path.partition("?")
        page = int((re.search(r"\bpage=(\d+)", query) or [0, 1])[1]) - 1
        cut = lambda rows: rows[page * 100 : page * 100 + 100]
        if (method, path) == ("GET", PULL):
            return 200, {"changed_files": len(self.files), **self.pull}
        if (method, path) == ("GET", f"{PULL}/files"):
            return 200, cut(self.files)
        if (method, path) == ("GET", f"{ITEM}/comments"):
            return 200, cut(self.comments)
        if (method, path) == ("GET", f"{merge.REPO}/issues"):
            return 200, self.stops
        if method == "GET" and path.endswith("/check-runs"):
            runs = [r for r in self.runs if "check_name=" not in query or r["name"] == "factory"]
            return 200, {"total_count": len(runs), "check_runs": cut(runs)}
        if (method, path) == ("GET", f"{merge.REPO}/actions/workflows/ci.yml/runs"):
            return 200, {"total_count": len(self.ci), "workflow_runs": cut(self.ci)}
        if method == "GET" and path.endswith("/status"):
            return 200, self.status
        if method == "GET" and path.startswith(f"{merge.REPO}/commits/"):
            return 200, self.commits[path.rpartition("/")[2]]
        if (method, path) == ("GET", f"{ITEM}/events"):
            return 200, cut(self.events)
        if (method, path) == ("GET", f"{merge.REPO}/pulls"):
            asked = dict(part.split("=") for part in query.split("&"))
            head, base = (unquote(asked.get(end, "")).removeprefix("acme:") for end in ("head", "base"))
            of = [o for o in self.others if o["state"] == asked["state"]]
            return 200, cut([o for o in of if head in ("", o["head"]["ref"]) and base in ("", o["base"]["ref"])])
        if other := re.fullmatch(rf"{merge.REPO}/(?:pulls/(\d+)|issues/(\d+)/events)", path) if method == "GET" else None:
            if other[2]:
                return 200, cut([event for number, event in self.others_events if number == int(other[2])])
            return 200, next(o for o in self.others if o["number"] == int(other[1]))
        if method == "GET" and path.startswith(f"{merge.REPO}/compare/"):
            two = unquote(path.rpartition("/")[2])
            if two == f"{self.pull['base']['ref']}...{self.pull['head']['sha']}":
                return 200, {"status": "ahead", "merge_base_commit": {"sha": C}}
            assert two == f"main...{C}", two
            return 200, {"status": self.left, "merge_base_commit": {"sha": C}}
        if (method, path) == ("POST", f"{merge.REPO}/stacks/3/unstack"):
            if not self.pull.get("stack"):
                return 404, {"message": "Not Found"}
            self.pull["stack"] = None
            return 204, None
        if (method, path) == ("PATCH", PULL):
            self.pull["base"] = {"ref": fields[0].removeprefix("base=")}
            return 200, self.pull
        if other := re.fullmatch(rf"{merge.REPO}/issues/(\d+)/labels(/review-pass)?", path) if "/7/" not in path else None:
            [one] = [o for o in self.others if o["number"] == int(other[1])]
            assert method == ("DELETE" if other[2] else "POST"), method
            one["labels"] = [] if other[2] else [{"name": fields[0].removeprefix("labels[]=")}]
            self.labeled(one["number"], "unlabeled" if other[2] else "labeled", "review-pass")
            return 200, one["labels"]
        if (method, path) == ("PUT", f"{PULL}/merge") and self.pull.get("stack"):
            return 403, {"message": STACKED}
        if (method, path) == ("PUT", f"{PULL}/merge"):
            if f"sha={self.pull['head']['sha']}" not in fields:
                return 409, {"message": "Head branch was modified. Review and try the merge again."}
            assert "merge_method=merge" in fields, fields
            self.pull |= {"state": "closed", "merged": True, "merged_at": MERGED}
            return 200, {"merged": True}
        if (method, path) == ("POST", f"{ITEM}/comments"):
            self.comments.append(said(fields[0].removeprefix("body="), A))
            return 201, {}
        if (method, path) == ("DELETE", f"{ITEM}/labels/review-pass"):
            if "review-pass" not in self.labels():
                return 404, {"message": "Label does not exist"}
            self.pull["labels"] = [x for x in self.pull["labels"] if x["name"] != "review-pass"]
            return 200, self.pull["labels"]
        if (method, path) == ("POST", f"{ITEM}/labels"):
            self.pull["labels"].append({"name": fields[0].removeprefix("labels[]=")})
            return 200, self.pull["labels"]
        raise AssertionError(f"nobody expected {method} {path}")

    def labeled(self, number, event, label, by="factory", at="2026-12-24T10:00:01Z"):
        self.others_events.append((number, {"event": event, "label": {"name": label}, "actor": by and {"login": by}, "created_at": at}))

    def changed(self):
        return [asked for asked in self.asked if not asked.startswith("GET ")]


class Asked(unittest.TestCase):
    def setUp(self):
        self.hub = GitHub()
        self.slept = []
        for patch in (
            mock.patch.object(merge.subprocess, "run", lambda argv, **how: self.hub.run(argv, **how)),
            mock.patch.object(merge.time, "sleep", self.sleep),
            mock.patch.dict(merge.os.environ, {"FACTORY_ACCOUNT": "factory"}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def sleep(self, seconds):
        self.slept.append(seconds)
        for due in sorted(at for at in self.hub.at if at <= sum(self.slept)):
            self.hub.at.pop(due)()

    def ask(self, *how):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = merge.main(["7", *how])
        *self.reasons, last = out.getvalue().strip().split("\n")
        self.assertEqual(code, 1 if last.startswith("error") else 0)
        return last

    def refused(self, reason, turn=None):
        """A look says no for that reason, says whose turn it is, and changes nothing."""
        self.hub.asked = []
        last = self.ask()
        self.assertRegex(last, "^no 7: ")
        self.assertRegex("\n".join(self.reasons), reason)
        self.assertIn(f"hand it on as {turn}" if turn else "would", last)
        self.assertEqual(self.hub.changed(), [])


class Merging(Asked):
    def test_a_look_says_yes_and_changes_nothing(self):
        self.assertRegex(self.ask(), f"^yes 7: commit {A} may merge.*--act")
        self.assertEqual(self.hub.changed(), [])

    def test_with_act_the_commit_it_looked_at_is_merged(self):
        self.assertRegex(self.ask("--act"), f"^merged 7: commit {A} is on main. Stop")
        self.assertEqual(self.hub.changed(), [f"PUT {PULL}/merge"])

    def test_a_push_between_the_look_and_the_merge_is_not_merged(self):
        # At every call of the look, and right before the merge.
        for call in ("check-runs", "/comments", "/files", "PUT"):
            for may in (False, True):
                with self.subTest(call=call, may=may):
                    self.hub = GitHub()

                    def push():
                        self.hub.push(B)
                        self.hub.comments = passed(B) if may else [said("TEST VERDICT: BLOCK", B)]

                    self.hub.git = lambda argv, **_: subprocess.CompletedProcess(argv, 0, f"{B} {MAIN}\n", "")
                    self.hub.before = {call: push}
                    last = self.ask("--act")
                    self.assertNotIn(A, last)
                    # The newer one is looked at anew, and goes in only when it may.
                    self.assertEqual(self.hub.pull["merged"], may and last.startswith(f"merged 7: commit {B}"))
                    if call == "PUT":
                        self.assertRegex(last, "^merged" if may else "^handed")

    def test_a_merge_whose_answer_got_lost_is_seen_at_the_next_look(self):
        def merged():
            self.hub.pull |= {"state": "closed", "merged": True}
            self.hub.fails = "PUT"

        self.hub.before = {"PUT": merged}
        self.assertRegex(self.ask("--act"), f"^merged 7: commit {A}")
        self.hub = GitHub()
        self.hub.before = {"PUT": lambda: setattr(self.hub, "fails", ".")}
        self.assertRegex(self.ask("--act"), f"^error 7: GitHub was asked to merge {A} and may have")

    def test_what_is_not_finished_is_waited_for_and_then_it_says_so(self):
        self.hub.runs[0] = self.hub.check("test", None, "in_progress")
        self.assertRegex(self.ask("--act"), "^wait 7: .*Run this again")
        self.assertEqual((self.hub.changed(), self.slept), ([], [60] * 8))
        self.hub, self.slept[:] = GitHub(), []
        self.hub.pull["mergeable"] = None
        self.assertRegex(self.ask("--act"), "^wait 7: .*Run this again")
        self.assertEqual((self.hub.changed(), self.slept.count(20)), ([], 24))

    def test_ci_that_ends_during_the_wait(self):
        for how, answer in (("success", "^merged 7: "), ("failure", "^repair 7: ")):
            self.hub, self.slept[:] = GitHub(), []
            self.hub.runs[0] = self.hub.check("test", None, "in_progress")
            ends = lambda how=how: self.hub.runs.__setitem__(0, self.hub.check("test", how))
            with mock.patch.object(merge.time, "sleep", lambda s, ends=ends: (self.slept.append(s), ends())):
                self.assertRegex(self.ask("--act"), answer)
            self.assertEqual(self.slept, [60])


class Refusing(Asked):
    def test_labels(self):
        for other in ("needs-qa", "needs-review", "needs-fix", "needs-human", "hold"):
            self.hub.pull["labels"] = [{"name": "review-pass"}, {"name": other}]
            self.refused(f"another agent has it: {other}")
            self.assertRegex(self.ask("--act"), "^gone 7: ")
        self.hub.pull["labels"] = []
        self.refused("no review-pass label")
        for how in (["--act"], ["--to-fixer", "it broke"]):
            self.assertRegex(self.ask(*how), "^gone 7: ")
        self.assertEqual(self.hub.changed(), [])

    def test_one_that_is_closed_a_draft_or_not_to_main(self):
        for other in ({"state": "closed"}, {"draft": True}, {"base": {"ref": "release"}}):
            self.hub = GitHub()
            self.hub.pull |= other
            self.refused("not an open, ready pull request to main")
            self.assertRegex(self.ask("--act"), "^gone 7: ")
            self.assertEqual(self.hub.changed(), [])

    def test_a_strangers_fork(self):
        for repo in ({"full_name": "someone/app"}, None):
            self.hub.pull["head"]["repo"] = repo
            for who in ("NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR"):
                self.hub.pull["author_association"] = who
                self.refused("a stranger's code from a fork", "needs-human")
        self.hub.pull["author_association"] = "MEMBER"
        self.assertRegex(self.ask(), "^yes")

    def test_stop_all(self):
        self.hub.stops = [{"number": 1}]
        self.hub.comments = []
        self.assertRegex(self.ask("--act"), "^stopped 7: ")
        self.assertEqual(self.hub.changed(), [])

    def test_conflicts_and_red_ci_are_its_own_to_repair(self):
        red = [{"runs": [self.hub.check(name, how)]} for name in ("gates", "e2e") for how in ("failure", "cancelled")]
        red += [{"status": {"state": state, "total_count": 1}} for state in ("failure", "error")]
        for change in red:
            self.hub = GitHub()
            self.hub.runs += change.get("runs", [])
            self.hub.status = change.get("status", self.hub.status)
            self.assertRegex(self.ask("--act"), "^repair 7: ")
            self.assertEqual((self.reasons, self.hub.changed()), (["- CI failed"], []))
        self.hub = GitHub()
        self.hub.pull["mergeable"] = False
        self.assertRegex(self.ask("--act"), "^repair 7: ")
        self.assertEqual((self.reasons, self.hub.changed()), (["- conflicts with main"], []))

    def test_unfinished_ci_and_what_github_has_not_worked_out(self):
        self.hub.runs.append(self.hub.check("e2e", None, "queued"))
        self.refused("CI is not finished")
        for missing in (0, 1):
            self.hub = GitHub()
            self.hub.runs.pop(missing)
            self.refused("CI is not finished")
        self.hub = GitHub()
        self.hub.status = {"state": "pending", "total_count": 1}
        self.refused("CI is not finished")
        self.hub = GitHub()
        self.hub.pull["mergeable"] = None
        self.refused("not worked out whether it merges")
        self.hub = GitHub()
        self.hub.runs[2] = self.hub.check("factory", "failure")
        self.refused("factory check is not green")

    def test_a_check_no_machine_took_holds_up_nothing_and_one_that_ran_counts(self):
        for conclusion, status, answer in (
            (None, "queued", "yes"), ("cancelled", "completed", "yes"), ("success", "completed", "yes"),
            (None, "in_progress", "no"), ("failure", "completed", "no"),
        ):  # fmt: skip
            with self.subTest(conclusion=conclusion, status=status):
                self.hub.runs[3:] = [self.hub.check("mac", conclusion, status)]
                self.assertRegex(self.ask(), f"^{answer} 7: ")

    def test_the_walk_is_not_ci(self):
        for conclusion, status in (("failure", "completed"), (None, "queued")):
            self.hub.runs[3:] = [self.hub.check("walk (2)", conclusion, status)]
            self.assertRegex(self.ask(), "^yes 7: ")

    def test_a_cancelled_run_counts_until_a_newer_one_of_its_name_is_there(self):
        e2e = lambda id, how, status="completed": self.hub.check("e2e", how, status, id)
        cancelled = e2e(2, "cancelled")
        for runs, reason in (
            ([cancelled, e2e(3, "success")], None), ([e2e(3, "success"), cancelled], None),
            ([cancelled, e2e(3, None, "in_progress")], "CI is not finished"), ([cancelled, e2e(3, "failure")], "CI failed"),
            ([e2e(1, "success"), cancelled], "CI failed"), ([e2e(2, "failure"), e2e(3, "success")], "CI failed"),
        ):  # fmt: skip
            with self.subTest(runs=runs):
                self.hub.runs[3:] = runs
                self.refused(reason) if reason else self.assertRegex(self.ask(), "^yes 7: ")

    def test_a_red_check_past_the_first_hundred(self):
        self.hub.runs += [self.hub.check(f"e2e {n}") for n in range(120)] + [self.hub.check("last", "failure")]
        self.refused("CI failed")


class Verdicts(Asked):
    def test_a_missing_one_and_a_block(self):
        qa, review = passed(A)
        self.hub.comments = [review]
        self.refused("^- no TEST VERDICT that covers", "needs-qa")
        self.hub.comments = [qa]
        self.refused("^- no VERDICT that covers", "needs-review")
        self.hub.comments = [qa, review, said("VERDICT: BLOCK", A)]
        self.refused("^- VERDICT is BLOCK", "needs-fix")
        self.hub.comments = [qa, review, said("TEST VERDICT: BLOCK", A)]
        self.refused("^- TEST VERDICT is BLOCK", "needs-fix")

    def test_the_newest_counts_also_past_a_hundred_comments(self):
        self.hub.comments += [said("Hello", A)] * 120 + [said("VERDICT: BLOCK", A)]
        self.refused("^- VERDICT is BLOCK", "needs-fix")

    def test_only_the_factorys_own_agents_write_one(self):
        for other in ({"login": "someone"}, {"app": None}, {"app": "other"}):
            self.hub.comments = [said("TEST VERDICT: PASS", A), said("VERDICT: PASS", A, **other)]
            self.refused("^- no VERDICT that covers", "needs-review")
        self.hub.comments[1] = {"user": None, "body": None}
        self.refused("^- no VERDICT that covers", "needs-review")

    def test_something_left_open(self):
        for left, reason in (("- None.", None), ("- Is this the right price?", "left something open")):
            self.hub.comments = passed(A, "### Needs human check", left, "", "— Reviewer")
            if reason:
                self.refused(reason, "needs-fix")
            else:
                self.assertRegex(self.ask(), "^yes")

    def test_what_needs_the_reviewers_architecture_sound(self):
        changed = ["CLAUDE.md", "REVIEW.md", ".github/workflows/ci.yml", ".githooks/pre-commit", ".pre-commit-config.yaml",
                   "eslint.config.mjs", "tools/factory-check.sh", "tools/factory/claim.py", "bins/cli/src/auth.rs",
                   "src/billing/invoice.py"]  # fmt: skip
        added = ["tools/factory/new.py", ".github/workflows/new.yml", ".githooks/new"]
        moved = {"filename": "old/claim.py", "previous_filename": "tools/factory/claim.py", "status": "renamed"}
        every = [(f, "modified") for f in changed] + [(f, "added") for f in added] + [(moved, "")]
        for file, status in every:
            with self.subTest(file=file):
                self.hub.changes("README.md", file, status=status)
                self.hub.comments = passed(A)
                self.refused("no line `Architecture: sound`", "needs-review")
                self.hub.comments = passed(A, "Architecture: sound")
                self.assertRegex(self.ask(), "^yes")
        self.hub.comments = passed(A, "Architecture: sound", "Architecture: unsound")
        self.hub.changes("CLAUDE.md")
        self.refused("another `Architecture:` line", "needs-review")
        self.hub.comments = passed(A)
        self.hub.changes("docs/auth.md", "src/session_test.py", status="added")
        self.assertRegex(self.ask(), "^yes")

    def test_a_migration_needs_qas_word_and_is_never_edited(self):
        file = "db/migrations/0200_x.sql"
        self.hub.changes(file, status="added")
        self.refused("a data migration that QA has not tested", "needs-qa")
        self.hub.comments[0] = said("TEST VERDICT: PASS", A, "Migration tested: yes, on a stack with data")
        self.assertRegex(self.ask(), "^yes")
        self.hub.changes("docs/old_migrations/x.sql")
        self.hub.comments = passed(A)
        self.assertRegex(self.ask(), "^yes")
        self.hub.comments[0] = said("TEST VERDICT: PASS", A, "Migration tested: yes")
        self.hub.changes({"filename": "x.sql", "previous_filename": file, "status": "renamed"})
        self.refused("edits or takes away a migration", "needs-fix")
        for status in ("modified", "removed"):
            self.hub.changes(file, status=status)
            self.refused("edits or takes away a migration", "needs-fix")

    def test_a_folder_kept_out_and_a_list_of_files_that_is_cut_short(self):
        self.hub.changes("deploy/live/main.tf")
        with mock.patch.object(merge, "HANDS_OFF", ("deploy/live/",)):
            self.refused("touches a folder that is kept out", "needs-fix")
        self.hub.changes("README.md")
        self.hub.pull["changed_files"] = 3001
        self.refused("3001 changed files and only 1 could be read", "needs-fix")


class Reverts(Asked):
    def setUp(self):
        super().setUp()
        self.hub.pull["head"]["ref"] = "claude/revert-6"
        self.hub.comments = []
        self.hub.commits |= {sha: {"commit": {"tree": {"sha": "1" * 40}}} for sha in (A, BEFORE)}

    def test_one_of_the_newest_merge_and_nothing_else_needs_no_verdicts(self):
        self.hub.changes(".github/workflows/ci.yml")
        self.assertRegex(self.ask("--act"), "^merged 7: ")

    def test_any_other_needs_them(self):
        self.hub.commits[A] = {"commit": {"tree": {"sha": "2" * 40}}}
        self.refused("no TEST VERDICT", "needs-qa")
        self.hub.commits[A] = self.hub.commits[BEFORE]
        self.hub.commits["main"]["parents"].pop()
        self.refused("no TEST VERDICT", "needs-qa")
        self.hub.commits["main"]["parents"].append({"sha": B})
        self.hub.pull["head"]["ref"] = "claude/undo-6"
        self.refused("no TEST VERDICT", "needs-qa")

    def test_one_that_takes_a_migration_away_is_refused(self):
        self.hub.changes("db/migrations/0200_x.sql", status="removed")
        self.refused("edits or takes away a migration", "needs-fix")


class HandingOn(Asked):
    def test_the_next_label_goes_on_last_and_the_comment_says_why(self):
        self.hub.comments = []
        self.assertRegex(self.ask("--act"), "^handed 7: the label is needs-qa now.*Stop")
        self.assertEqual(self.hub.labels(), ["needs-qa"])
        steps = [f"POST {ITEM}/comments", f"DELETE {ITEM}/labels/review-pass", f"POST {ITEM}/labels"]
        self.assertEqual(self.hub.changed(), steps)
        self.assertRegex(self.hub.comments[0]["body"], rf"Not merged. Commit `{A}`\n\n- no TEST VERDICT[^`]*Next: `needs-qa`")

    def test_to_the_fixer(self):
        self.assertRegex(self.ask("--to-fixer", "it cannot be repaired"), "^handed 7: the label is needs-fix now")
        self.assertEqual(self.hub.labels(), ["needs-fix"])
        self.assertIn("- it cannot be repaired", self.hub.comments[-1]["body"])

    def test_one_that_somebody_took_on_meanwhile_gets_no_second_label(self):
        self.hub.comments = []
        self.hub.before = {"DELETE": lambda: self.hub.pull.update(labels=[{"name": "needs-fix"}])}
        self.assertRegex(self.ask("--act"), "^gone 7: ")
        self.assertEqual(self.hub.labels(), ["needs-fix"])

    def test_a_label_that_could_not_be_moved_is_named(self):
        for fails, told in (("DELETE", "review-pass may be off"), ("POST .*/labels", "needs-qa is still to be added")):
            self.hub = GitHub()
            self.hub.comments, self.hub.fails = [], fails
            self.assertRegex(self.ask("--act"), f"^error 7: .*{told}")


class WithoutAnAnswer(Asked):
    def test_any_call_that_is_not_answered_is_an_error_and_merges_nothing(self):
        self.hub.pull["head"]["ref"] = "claude/revert-6"
        self.hub.commits |= {A: {"commit": {"tree": {"sha": "2" * 40}}}, BEFORE: {"commit": {"tree": {"sha": "3" * 40}}}}
        self.assertRegex(self.ask(), "^yes")
        looked = sorted({call.partition("?")[0] for call in self.hub.asked})
        self.assertEqual(len(looked), 9)
        for call in [*looked, "check_name=factory"]:
            with self.subTest(call=call):
                self.hub.asked, self.hub.fails = [], re.escape(call) + r"($|[?&])"
                self.assertRegex(self.ask("--act"), "^error 7: GitHub did not say yes to GET .*run this again")
                self.assertEqual(self.hub.changed(), [])

    def test_an_answer_that_is_cut_off_or_has_another_form(self):
        ok = "HTTP/2.0 200 OK\r\n\r\n"
        for printed, code in [("", 0), ("{}", 0), (ok + '{"state": "op', 0), (ok + "{}", 1), (ok + "[]", 0), (ok + "{}", 0)]:
            ran = subprocess.CompletedProcess([], code, printed, "")
            with self.subTest(printed=printed), mock.patch.object(merge.subprocess, "run", return_value=ran):
                self.assertRegex(self.ask("--act"), "^error 7: ")

    def test_checks_that_are_counted_and_not_shown(self):
        whole = self.hub.answer
        short = lambda *asked: (200, {"total_count": 9, "check_runs": []}) if "check-runs" in asked[1] else whole(*asked)
        with mock.patch.object(self.hub, "answer", short):
            self.assertRegex(self.ask("--act"), "^error 7: GitHub gave 0 of 9 rows")

    def test_no_gh_one_that_hangs_and_no_account(self):
        for raised in (FileNotFoundError("gh"), subprocess.TimeoutExpired("gh", 60)):
            with mock.patch.object(merge.subprocess, "run", side_effect=raised):
                self.assertRegex(self.ask("--act"), "^error 7: GitHub did not say yes")
        merge.os.environ["FACTORY_ACCOUNT"] = " "
        self.assertRegex(self.ask("--act"), "^error 7: FACTORY_ACCOUNT is not set")


class Help(unittest.TestCase):
    def test_it_names_every_answer(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            merge.main(["--help"])
        for answer in (*merge.NEXT, "error", "FACTORY_ACCOUNT"):
            self.assertRegex(out.getvalue(), rf"\b{answer}\b")


if __name__ == "__main__":
    unittest.main()
