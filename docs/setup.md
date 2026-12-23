# Setting it up

What we use: two GitHub repositories, [scheduled tasks in Claude](https://claude.ai/code/routines), which run in the
cloud with nobody's laptop on, and a Slack workspace. The limits and settings below are as we found them in December 2026.
Check them in the product before you rely on them.

## 1. Two repositories

- **The product**: your code, its issues and its pull requests.
- **The board**: where product documents, plans, the release log and private questions live. Keep it private if the
  product is public. If your product is private you can use one repository for both.

Make the labels: `scripts/labels.sh you/app you/board`.

## 2. What the product repository needs

The agents are only as good as what tells them they are wrong. Before you start you want:

- **One command that runs every check**, the same one as CI. This is `GATES`.
- **One command that starts the real programs together** on an empty machine. This is `STACK_UP`. QA is worth little without it.
- **A `CLAUDE.md`** with where things are and the rules every change follows. All agents share it. It is their memory.
- **Clear modules.** The coordinator lets one piece of work at a time into a place in the code. If everything lives in
  one folder, only one thing can be built at once.

Then copy `scripts/merge.py` to `tools/factory/merge.py`, and change the part marked CHANGE THESE FOR YOUR REPOSITORY. Do
the same in `scripts/coordinator.py`, which goes into the coordinator's prompt.

## 3. Fill in the prompts

```sh
cp factory.example.json factory.json
python3 render.py factory.json
```

| Name | What it is |
| --- | --- |
| `PRODUCT`, `HUMAN` | What you build, and the name the agents call you by |
| `ACCOUNT` | The GitHub login the agents act as. Only its verdicts count |
| `REPO`, `BOARD` | The two repositories, as `owner/name` |
| `REPO_DIR`, `BOARD_DIR` | Where the cloud environment checks them out |
| `GATES`, `STACK_UP`, `WALK` | Your commands: every check, the programs together, the end-to-end tests |
| `ERRORS` | Your error tracker, and how to ask it |
| `MERGE_SCRIPT` | Where `merge.py` is on main |
| `MERGER_FILES` | Files whose conflicts take back no verdict. The same list is in `merge.py` and `coordinator.py` |

## 4. Make the scheduled tasks

One for each file in `out/`. The head of each file in `agents/` says when it starts, which repositories it needs, which
connectors, and what kind of model. Some things that matter:

- **Set these in the cloud environment**: `FACTORY_REPO`, `FACTORY_BOARD`, `FACTORY_ACCOUNT`, and `FACTORY_CHECKS` with the
  names of the CI checks that must be green, such as `test,lint`.
- **Connectors**: give each agent only the ones in its head. A new task may come with all of yours attached.
- **Turn off automatic fixing of pull requests** for the tasks that open them. The fixer does that work, and two agents on
  one branch undo each other.
- **Turn off the notification at the end of each run.** With this many runs your phone never stops.

### Triggers

An agent that starts on a label has a GitHub trigger: the event `labeled`, on issues or on pull requests, with a filter on
the labels.

- **The filter looks at all labels the item has, not at the one just added.** So take the old state off first and add the
  new one last, by itself. Give filters a "does not have" part: the QA tester starts on `needs-qa` without `needs-fix`.
- **Adding a label that is already there starts nothing.** To start an agent again, take the label off and add it.
- **Starts are capped by the hour.** Above the cap they are dropped without a word. That is why the coordinator starts at
  most 8 issues an hour (one takes about 9 starts until it is merged), and why it looks for work whose start got lost.
- **Each start is its own run**, so 10 pull requests on `needs-qa` have 10 testers side by side.

## 5. Protect main

- Require your CI checks in a ruleset on main.
- Copy `examples/github/factory.yml` to `.github/workflows/` and `examples/github/factory-check.sh` to `tools/`, and change
  the marked line. The check `factory` turns green only when both verdicts name the newest commit. Watch it be right on a
  few pull requests, and then require it as well.
- The check counts a verdict that was written through the Claude GitHub App by somebody with write access. If all your
  agents act as you, GitHub cannot tell one agent from another. Keep that in mind.

## 6. Switch it on, a few at a time

1. **Reviewer and QA tester**, on pull requests you open yourself. Read what they say until you trust it.
2. **Fixer and merger.** Now a pull request finishes by itself.
3. **Issue checker, builder and coordinator.** Run `coordinator.py` without `--apply` first and read its plan.
4. **Planner**, with one small product document.
5. **The rest.** Take the releaser last.

To stop everything, open an issue with the label `stop-all`. To go on, close it.
