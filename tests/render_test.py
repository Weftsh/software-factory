"""That every prompt can be filled in, and that the coordinator's checksum is the one its shell will count."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import render

VALUES = json.loads((ROOT / "factory.example.json").read_text())


class Render(unittest.TestCase):
    def test_every_agent_is_filled_in(self):
        agents = sorted((ROOT / "agents").glob("*.md"))
        self.assertEqual(len(agents), 16)
        for agent in agents:
            with self.subTest(agent.stem):
                text = render.prompt(agent, VALUES)
                self.assertNotRegex(text, r"\{\{[A-Za-z]")
                self.assertFalse(text.startswith("---"))

    def test_the_example_has_no_value_that_nothing_uses(self):
        used = "".join(f.read_text() for d in ("agents", "scripts") for f in (ROOT / d).iterdir() if f.is_file())
        for name in VALUES:
            self.assertIn("{{" + name + "}}", used)

    def test_a_value_that_is_missing_is_an_error(self):
        with self.assertRaisesRegex(KeyError, "HUMAN"):
            render.fill("Ask {{HUMAN}}", {})

    def test_the_checksum_is_that_of_the_script_as_a_heredoc_writes_it(self):
        text = render.prompt(ROOT / "agents/coordinator.md", VALUES)
        script = text.split("THE SCRIPT\n\n")[1].rstrip("\n")
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "c.py"
            subprocess.run(["bash", "-c", f"cat > {file} <<'COORDINATOR_PY'\n{script}\nCOORDINATOR_PY"], check=True)
            self.assertIn(hashlib.sha256(file.read_bytes()).hexdigest() + "  $HOME/coordinator.py", text)
            compile(file.read_text(), "coordinator.py", "exec")

    def test_the_other_scripts_compile(self):
        for name in ("claim.py", "scorecard.py"):
            compile(render.fill((ROOT / "scripts" / name).read_text(), VALUES), name, "exec")
        for name in ("start-mark.sh", "progress.sh", "labels.sh"):
            subprocess.run(["bash", "-n", ROOT / "scripts" / name], check=True)


if __name__ == "__main__":
    unittest.main()
