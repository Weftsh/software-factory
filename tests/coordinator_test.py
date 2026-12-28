"""What counts as the same place in the code, what starts first, and who wins an issue that several ask for. No network."""

import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import claim
import coordinator as c


class Places(unittest.TestCase):
    def test_a_file_its_test_and_its_folder_are_one_place(self):
        self.assertEqual(c.module("src/billing/invoice_test.py"), "src/billing/invoice")
        self.assertTrue(c.taken({"src/billing/invoice"}, {"#7": {"src/billing"}}))
        self.assertTrue(c.taken({"src/billing"}, {"#7": {"src/billing/invoice"}}))
        self.assertIsNone(c.taken({"src/billing"}, {"#7": {"src/billing_export", "web/pay"}}))

    def test_what_every_change_touches_is_nobodys_place(self):
        for path in ("CHANGELOG.md", "docs/api.md", "package.json", "pnpm-lock.yaml", "src/index.ts"):
            self.assertIsNone(c.module(path), path)

    def test_two_migrations_never_run_side_by_side(self):
        self.assertEqual(c.modules(["db/migrations/7_a.sql", "db/migrations/8_b.sql"]), {"migrations"})

    def test_an_issue_names_its_places_under_where(self):
        body = "## Goal\nLike src/old/thing.py\n\n## Where\n- `src/billing/`\n- `web/pay/form.tsx`\n\n## Notes\nsrc/other/x.py"
        self.assertEqual(c.named({"body": body}), {"src/billing", "web/pay/form"})

    def test_a_later_list_replaces_the_first_and_a_script_is_its_own_place(self):
        body = "## Where\n- `src/billing/`\n\n## Where\n- `tools/walk.sh`\n- `tools/walk/`\n\n## Where\nnothing named here\n"
        self.assertEqual(c.named({"body": body}), {"tools/walk.sh", "tools/walk"})
        self.assertIsNone(c.taken({"tools/walk.sh"}, {"#7": {"tools/walk"}}))


class Checks(unittest.TestCase):
    def test_a_check_no_machine_took_did_not_fail(self):
        ran = lambda name, conclusion, status="completed": c.failed({"name": name, "status": status, "conclusion": conclusion})
        self.assertFalse(ran("mac", "cancelled"))
        self.assertFalse(ran("test", "success"))
        self.assertFalse(ran("test", None, "in_progress"))
        self.assertTrue(ran("mac", "failure"))
        self.assertTrue(ran("test", "cancelled"))


class Waiting(unittest.TestCase):
    """`Waits for #N`, as the coordinator reads it."""

    def ask(self, *bodies, state="open", closed="", since="2026-01-01T10"):
        said = [{"user": c.OWNER, "at": f"2026-01-01T0{at}", "body": body} for at, body in enumerate(bodies)]
        with (
            mock.patch.object(c, "comments", lambda *_: said),
            mock.patch.object(c, "kept", lambda *_: [[state, closed]]),
        ):
            return c.waits_for(7, since)

    def test_it_waits_while_the_other_is_open(self):
        self.assertEqual(self.ask("Waits for #9\n\nCI stops there too."), 9)
        self.assertEqual(self.ask("Waits for #9", state="closed", closed="2026-01-01T09"), 0)
        self.assertEqual(self.ask("This sentence says that it waits for #9."), 0)

    def test_one_that_closed_since_is_told_so_that_a_fixer_starts(self):
        self.assertEqual(self.ask("Waits for #9", state="closed", closed="2026-01-01T11"), 9)

    def test_a_block_after_it_gives_the_fixer_something_to_do(self):
        self.assertEqual(self.ask("Waits for #9", "VERDICT: BLOCK\nthis is wrong"), 0)
        self.assertEqual(self.ask("VERDICT: BLOCK\nthis is wrong", "Waits for #9"), 9)


class Starts(unittest.TestCase):
    """The whole plan, for made-up issues and no pull requests."""

    def plan(self, *issues, already=0):
        """Each issue is its number, its labels, its text and how many hours old it is."""
        ago = lambda h: f"{c.datetime.fromtimestamp(c.time.time() - h * 3600, c.timezone.utc):%Y-%m-%dT%H:%M:%SZ}"
        made = [
            {"number": n, "who": "MEMBER", "created_at": ago(old), "body": body, "sub": None, "labels": [{"name": x} for x in l]}
            for n, l, body, old in issues
        ]
        start = {"event": "labeled", "label": {"name": "building"}, "created_at": ago(0.5)}

        def rows(path, _):
            return made if path == f"repos/{c.W}/issues?state=open&per_page=100" else []

        def get(path):
            return [start] * already if path.endswith("events?per_page=100&page=1") else []

        out = io.StringIO()
        with (
            mock.patch.multiple(c, W="acme/app", B="acme/board", rows=rows, get=get, fresh=lambda: None, plan=[], notes=[], KEPT={}, BODIES={}),
            contextlib.redirect_stdout(out),
        ):
            c.main()
        started = [int(n) for n in c.re.findall(r"#(\d+) -> building", out.getvalue())]
        return started, out.getvalue()

    def ready(self, n, body="", *labels, old=1.0):
        return n, ("agent-ready", *labels), body or f"## Where\n- `src/place{n}/`", old

    def test_side_by_side_and_one_at_a_time_in_a_place(self):
        same = "## Where\n- `src/billing/`"
        started, said = self.plan(self.ready(1, same, old=3), self.ready(2, same), self.ready(3))
        self.assertEqual(started, [1, 3])
        self.assertIn("1 wait for their module: #2 (#1 is in src/billing)", said)

    def test_urgent_then_long_chains_then_bugs_then_the_oldest(self):
        behind = lambda n: f"Blocked by #{n}\n\n## Where\n- `src/place9/`"
        started, _ = self.plan(
            self.ready(1, old=9), self.ready(2, "", "bug"), self.ready(3), self.ready(4, "", "urgent"), self.ready(5, old=2),
            self.ready(6, behind(3)), self.ready(7, behind(6)),
        )  # fmt: skip
        self.assertEqual(started, [4, 3, 2, 1, 5])

    def test_what_a_long_chain_waits_for_keeps_its_place_and_others_do_not(self):
        both, web = "## Where\n- `src/billing/`\n- `web/pay/`", "## Where\n- `web/pay/`"
        busy = (8, ("building",), "## Where\n- `src/billing/`", 1.0)
        chain = (self.ready(6, "Blocked by #1"), self.ready(7, "Blocked by #6"))
        self.assertEqual(self.plan(busy, self.ready(1, both, old=2), self.ready(2, web))[0], [2])
        self.assertEqual(self.plan(busy, self.ready(1, both, old=2), self.ready(2, web), *chain)[0], [])
        self.assertEqual(self.plan(busy, self.ready(1, both, old=c.KEEPS_PLACE + 1), self.ready(2, web))[0], [])

    def test_the_pace_has_a_limit(self):
        many = [self.ready(n) for n in range(1, 6)]
        started, said = self.plan(*many, already=c.STARTS_PER_HOUR - 2)
        self.assertEqual(len(started), 2)
        self.assertIn("3 more fit side by side", said)


class Claim(unittest.TestCase):
    def ask(self, status, labels=("needs-check",), state="open", label="needs-check", said=(), other="open", **more):
        answers = {
            ("repos/acme/app/issues/7",): {"state": state, "labels": [{"name": n} for n in labels], "body": None, **more},
            ("repos/acme/app/issues/9",): {"state": other},
        }

        def gh(*args):
            out = json.dumps(answers[args]) if args in answers else ""
            if "/comments?" in str(args):
                out = "\n".join(json.dumps([body]) for body in said)
            return subprocess.CompletedProcess(args, 0, f"HTTP/2.0 {status} X" if "POST" in args else out, "")

        with mock.patch.object(claim, "gh", gh):
            return claim.claim("acme/app", label, "7")

    def test_only_the_one_who_made_the_mark_has_it(self):
        self.assertEqual(self.ask(201), "mine")
        self.assertEqual(self.ask(200), "taken")
        self.assertEqual(self.ask(502), "error")

    def test_what_is_closed_or_lost_its_label_is_gone(self):
        self.assertEqual(self.ask(201, state="closed"), "gone")
        self.assertEqual(self.ask(201, labels=("agent-ready",)), "gone")

    def test_a_pull_request_that_waits_for_another_gives_a_fixer_nothing_to_do(self):
        fix = lambda **more: self.ask(201, labels=("needs-fix",), label="needs-fix", pull_request={}, **more)
        self.assertEqual(fix(said=["Waits for #9"]), "waits")
        self.assertEqual(fix(body="Blocked by #9"), "waits")
        self.assertEqual(fix(said=["Waits for #9"], other="closed"), "mine")
        self.assertEqual(fix(said=["Waits for #9", "TEST VERDICT: BLOCK\nno"]), "mine")


if __name__ == "__main__":
    unittest.main()
