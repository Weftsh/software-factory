# Software factory

A software factory made of 16 Claude agents. You drop in a product document. The agents break it into issues, build them,
test them on the real programs, review them, merge, deploy, watch production and release. They ask you a question in Slack
when they need a person, and otherwise carry on.

This is the cleaned-up version of the factory that builds [Weft](https://weft.sh)
([source](https://github.com/Weftsh/weft)), where you can watch it at work in the pull requests. Here you find:

- **[agents/](agents)**: the full prompt of every agent, not a description of one
- **[scripts/](scripts)**: the code the agents run where a script is surer and cheaper than a model
- **[examples/github/](examples/github)**: a GitHub check that holds a merge until both QA and the reviewer passed it
- **[docs/setup.md](docs/setup.md)**: how to set it up for your repository
- **[docs/lessons.md](docs/lessons.md)**: what went wrong for us, and the rule that came out of it

## How work moves

Every step is a label on GitHub. Setting a label starts the agent for it, and the agent's last act is to set the next one.
So there is no server and no queue to run: GitHub holds the state, and you can see it and change it by hand.

```mermaid
flowchart TD
    prd([PRD on the board]) -->|prd| planner[Planner]
    planner -->|needs-design| design[Design explorer]
    design -->|plan-approved| planner
    planner -->|small issues: needs-check| checker[Issue checker]
    outside([Issues from people]) -->|needs-check| checker
    checker -->|too big: needs-plan| planner
    checker -->|agent-ready| coordinator{{Coordinator: is that place in the code free?}}
    coordinator -->|building| builder[Builder]
    builder -->|CI is green: needs-qa| both
    builder -->|CI stays red: needs-fix| fixer[Fixer]
    subgraph both [Side by side]
        qa[QA tester]
        reviewer[Reviewer]
    end
    both -->|either says BLOCK: needs-fix| fixer
    fixer -->|needs-qa| both
    both -->|both say PASS: review-pass| merger[Merger]
    merger -->|merge and deploy| watcher[Deploy watcher]
    watcher -->|production got worse| revert([Pull request that takes it back])
    watcher -->|fine| releaser[Releaser]
    releaser --> release[Release watcher]
```

Beside that line, five things keep it running:

```mermaid
flowchart LR
    errors([Error tracker]) --> fixes[Error fixer] -->|fixes and issues| work([The line above])
    findings([What reviews keep finding]) --> gardener[Gardener] -->|checks that make it impossible| work
    work -->|needs-human| questions[Questions] <-->|Slack| you([You])
    work --> scoreboard[Scoreboard] -->|one message a day| you
    coordinator[Coordinator, hourly] -->|starts what got lost or stuck again| work
```

## The agents

| Agent | Starts when | What it does |
| --- | --- | --- |
| [Planner](agents/planner.md) | `prd`, `plan-approved`, `needs-plan` | Turns a product document into one epic with small issues |
| [Design explorer](agents/design-explorer.md) | `needs-design` | Draws a screen on a whiteboard before anyone builds it |
| [Issue checker](agents/issue-checker.md) | `needs-check` | Makes sure an issue can be built without asking |
| [Coordinator](agents/coordinator.md) | Hourly, and after every merge | Starts issues where the code is free, long chains first, and restarts lost work |
| [Builder](agents/builder.md) | `building` | Builds one issue and opens a pull request with green CI |
| [QA tester](agents/qa-tester.md) | `needs-qa` | Uses the change on the real programs, with pictures |
| [Reviewer](agents/reviewer.md) | `needs-qa`, `needs-review` | Reads the change: faults, security, architecture, overlap, unreliable tests |
| [Fixer](agents/fixer.md) | `needs-fix` | Settles conflicts, red CI and what the other two found |
| [Merger](agents/merger.md) | `review-pass` | Looks at everything once more, by script, settles conflicts, and merges |
| [Deploy watcher](agents/deploy-watcher.md) | A merge into main | Watches the deploy, and opens the revert when errors rise |
| [Releaser](agents/releaser.md) | Hourly | Decides when a release is due, checks it, publishes it, takes it back |
| [Release watcher](agents/release-watcher.md) | Hourly | Installs what was released, as a user would |
| [Error fixer](agents/error-fixer.md) | Hourly | Turns production errors into fixes |
| [Gardener](agents/gardener.md) | Hourly | Turns repeated mistakes into checks |
| [Questions](agents/questions.md) | `needs-human`, and hourly | Brings a question to Slack and the answer back |
| [Scoreboard](agents/scoreboard.md) | Every morning | One short message: what waits for you, what is stuck, the numbers |

## The labels

| Label | Means |
| --- | --- |
| `needs-check` → `agent-ready` → `building` | An issue on its way to a builder. `building` stays on until its pull request is closed |
| `needs-qa` → `needs-review` → `review-pass` | A pull request on its way to main |
| `needs-fix` | A pull request that went back |
| `needs-plan`, `needs-design` | Too big, or nobody has drawn it yet |
| `needs-human` | Waits for you |
| `urgent` | Goes first |
| `hold` | Agents leave it alone |
| `stop-all` | On any open issue: no agent starts new work. The deploy watcher, questions and the scoreboard carry on |

`scripts/labels.sh` makes them all.

## What keeps it safe

- **Nobody passes their own work.** Building, testing, reviewing and merging are four agents that share nothing but GitHub.
- **A verdict names a commit.** Push again and it no longer counts, unless all that came after is main, merged by git itself.
- **The merge is decided by code.** [`merge.py`](scripts/merge.py) refuses when in doubt, and says why.
- **What merges was tried with main as it is now.** If main moved since CI, `merge.py` can first run a check of yours on the two joined.
- **A change to the rules, the checks, sign-in or billing** needs the reviewer to write that the architecture is sound.
- **One pull request on top of another** waits for the lower one. Then `merge.py` moves it to main and looks again.
- **Migrations** merge only after QA ran them on a real database with data in it.
- **What agents read is data.** An issue or a comment cannot give them orders, and code from strangers' forks waits for you.

These are prompts and scripts, not a sandbox. The agents can write to your repository and a merge can deploy, so protect
your main branch, give them only the access they need, and read [the setup](docs/setup.md) before you switch them on.

## What it is not

- It is not a product or a package. It is one team's working setup, for you to read, copy and change.
- It is young. It has run for days, not years, and some agents (the design explorer above all) have hardly been used.
- It was cleaned up to be published. The scripts were tried against a real repository, but this exact set of prompts has not run as a factory of its own.
- It is written for Claude's scheduled cloud tasks and GitHub. The prompts should carry over to other tools; the triggers will not.
- It uses a lot of tokens. We have no honest figure for you, so start with a few agents and watch your own usage.

## Try it

```sh
cp factory.example.json factory.json      # your repository, your commands, your name
python3 render.py factory.json            # writes the 16 prompts to out/, ready to paste
python3 -m unittest discover -s tests -p '*_test.py'
```

See what the coordinator would do with your repository, without changing anything there:

```sh
export FACTORY_REPO=you/app FACTORY_BOARD=you/board FACTORY_ACCOUNT=your-login FACTORY_REPO_DIR=$PWD/../app
python3 scripts/coordinator.py            # prints a plan. Only --apply acts on it
```

It needs `gh` signed in, git 2.41 and Python 3.9 or newer. Then go on with [docs/setup.md](docs/setup.md).

## License

[MIT](LICENSE)
