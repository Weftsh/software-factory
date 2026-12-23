"""What counts as the same place in the code, and who wins an issue that several ask for. No network."""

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


class Claim(unittest.TestCase):
    def ask(self, status, labels=("needs-check",), state="open"):
        import json

        issue = {"state": state, "labels": [{"name": n} for n in labels]}

        def gh(*args):
            out = json.dumps(issue) if args == ("repos/acme/app/issues/7",) else ""
            return subprocess.CompletedProcess(args, 0, f"HTTP/2.0 {status} X" if "POST" in args else out, "")

        with mock.patch.object(claim, "gh", gh):
            return claim.claim("acme/app", "needs-check", "7")

    def test_only_the_one_who_made_the_mark_has_it(self):
        self.assertEqual(self.ask(201), "mine")
        self.assertEqual(self.ask(200), "taken")
        self.assertEqual(self.ask(502), "error")

    def test_what_is_closed_or_lost_its_label_is_gone(self):
        self.assertEqual(self.ask(201, state="closed"), "gone")
        self.assertEqual(self.ask(201, labels=("agent-ready",)), "gone")


if __name__ == "__main__":
    unittest.main()
