#!/usr/bin/env python3
"""Fills in the agents' prompts for your repository, ready to paste into a scheduled task.

  render.py CONFIG.json [OUT_DIR]     writes OUT_DIR/<agent>.txt (default: out)

In a prompt, {{NAME}} is a value of the config, {{include FILE}} a file of this repository with its own values filled
in, and {{sha256 FILE}} the checksum of that same filled-in file. A name without a value is an error.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MARK = re.compile(r"\{\{(include |sha256 )?([^{}]+)\}\}")


def fill(text, values):
    def one(match):
        what, name = (match[1] or "").strip(), match[2].strip()
        if what:
            # One newline at the end, as a heredoc writes it.
            file = fill((ROOT / name).read_text(), values).rstrip("\n") + "\n"
            return hashlib.sha256(file.encode()).hexdigest() if what == "sha256" else file.rstrip("\n")
        if not values.get(name):
            raise KeyError(f"{name} has no value in the config")
        return values[name]

    return MARK.sub(one, text)


def prompt(agent, values):
    """The agent's prompt without the front matter, which is for people."""
    _, _, body = agent.read_text().split("---\n", 2)
    return fill(body, values).strip() + "\n"


def main(config, out="out"):
    values = json.loads(Path(config).read_text())
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    for agent in sorted((ROOT / "agents").glob("*.md")):
        (folder / f"{agent.stem}.txt").write_text(prompt(agent, values))
        print(folder / f"{agent.stem}.txt")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    try:
        main(*sys.argv[1:])
    except KeyError as missing:
        sys.exit(f"render.py: {missing.args[0]}")
