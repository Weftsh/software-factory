# What we learned

Each of these went wrong for us first.

## Speed

**Small pull requests are the biggest lever.** The median time from opening to merged, over 79 pull requests in one day:

| Lines changed | Pull requests | Minutes until merged |
| --- | --- | --- |
| under 150 | 7 | 25 |
| 150 to 400 | 17 | 41 |
| 400 to 1,000 | 29 | 47 |
| over 1,000 | 26 | 150 |

So the builder sends an issue back to be broken down when it sees more than about 400 lines coming.

**Do not cap how much is open. Cap how much is open in one place.** We began with a fixed number of open pull requests. It
left agents idle while most of the code was free, and it did not stop two of them from meeting in one file. Now each issue
says under `## Where` which modules it touches, and the coordinator starts it once nobody else is there.

**Stuck work goes before new work.** One old pull request holds its place in the code and everything that waits for it. After
three hours or two BLOCKs the fixer is told to change its approach. After four rounds the work goes back to the planner.

**What a long chain waits for goes first.** When five issues must be built one after another, more agents do not make that
shorter. Only starting its first one early does. It also keeps its place in the code while it waits, or small changes pass
it forever.

**A place that is kept can lock everything.** Two waiting issues once kept places the other needed, and nothing started.
Another time nine issues stood in line for one test file that each only added a line to. Only the ones that must not be passed keep a
place now, and files that everybody adds to belong to nobody.

**More starts are not more merges.** We went from 10 starts an hour to 15, and pull requests that were nearly done waited for
a machine behind new work. We went back to 10, and now
only urgent work starts while finished work waits for its agent.

**Settle conflicts before you test.** Testing and reviewing a commit that conflicts with main means doing both twice.

**Nobody writes the changelog but the release.** Every pull request added its line at the same spot, so each merge made a
conflict in all the others. Now the line is in a commit message, and the release collects them.

**Test what you changed, and let CI test the rest.** Builders ran the whole suite before each push, and then CI ran it again.

**Let the machines start warm.** Every agent gets an empty machine. A build of main saved in the environment turned the
first compile from many minutes into a short one.

## Red CI

**Most repair time was not about the pull request.** On one day about four fifths of the fixers' time went to a red main and
to tests that fail now and then. A test that sometimes fails costs more than the fault it looks for. So the reviewer runs new
tests many times under load, and says no to one that is not reliable.

**One cause, one issue.** When main breaks, every open pull request turns red, and ten fixers look for the same fault. Now
the cause gets one urgent issue. The others write `Waits for #N` and stop, and the coordinator wakes them when it is closed.

**A rule that two scripts need lives once.** One script knew that a pull request was waiting and the other did not, so a
fixer was started again and again to find out that it had nothing to do.

**Cancelled is not failed.** When GitHub has no Mac free, it ends the job as cancelled. We sent healthy pull requests to the
fixer for that.

**GitHub does not promise the order of runs.** We saw the runs of two events start the other way round. A `concurrency` group
keeps the run that came last, so an older push can take the newest commit's CI run or its deploy, and nothing replaces it.
Group the runs of a pull request by commit. On main, ask again when the newest commit's run was cancelled before it began.

**Run a red main again once, by code.** A failed run on main holds back every deploy. A small workflow runs the failed jobs
again a single time, and the deploy watcher still opens its issue for the first failure. So nothing stands still, and the
unreliable test is mended all the same.

**Two changes that are right alone can be wrong together.** Each has green CI, and main breaks once both are
in. The merger can now try the pull request joined with main as it is at that moment.

## Trust

**A label is not proof.** It stays on when somebody pushes again. A verdict is a comment that names a commit, and the merge
script compares.

**Agents that start late undo the work of others.** One began on an old commit, finished after a newer one had passed, and
took the label off. Before its last step every agent now asks whether its commit is still the newest.

**A start can get lost.** A trigger may never arrive, and then everything waits politely forever. Nearly every
agent that a label starts puts an "eyes" reaction on its item first. If there is none, the coordinator starts it again: after 20
minutes where a second one ends at once by itself, and after 45 for the others, which may still wait for a machine.

**Two agents take the same thing.** GitHub answers `201` to the one that adds a reaction first and `200` to everyone after
it, so the reaction is also the lock. See [`claim.py`](../scripts/claim.py).

**A pass can still leave work behind.** A reviewer passes a change with a few smaller findings, it merges, and they are gone.
Open one issue for what nobody answered. Read the summary too: a finding about a file outside the diff can only stand there.

**A pull request can stand on another one.** GitHub refuses to merge one that it holds in a stack the ordinary way, and ours was
asked for again and again. When the lower one is merged, the upper one also needs main as its base and a new look, because
its CI never saw main. [`merge.py`](../scripts/merge.py) does both, and hands it to the fixer if commits came in that nobody passed.

**Labels in an event are old.** The run that said "not through yet" started after the one that said "through". GitHub
believed the last one and refused a merge that was ready. The check [`factory`](../examples/github/factory.yml) now asks
for the labels as they are.

**A refusal is not a hiccup.** Trying again helps when GitHub is busy. It never helps when GitHub says no. Tell the two
apart, or an agent spends its whole run on the same call.

**Commit or stage before you break code on purpose.** To see a test fail, an agent takes the fix out for a moment.
If it then puts the file back with git, everything it had not staged is gone. `git add` first, and only the breakage goes.

**A repeated finding should become a check.** Prose in a rules file is forgotten. The gardener reads what reviews keep
finding and writes a test, a lint or a type that makes the mistake impossible.

## Cost

**What code can decide, code should decide.** Merging was a long prompt that read everything again. Now it is a script, and
the agent is there for conflicts and red CI. The same went for the coordinator, for claiming work and for the numbers.

**Let agents find out early that there is nothing to do.** Most hourly runs should end after one or two calls.

**Ask for a scripted walk through the product.** QA spent most of its time finding out how to start things and click
through what had not changed. A script does that, and QA looks at what is new. If the walk is red in the very part a change
touches, send it back before QA begins.

**Know when it stops.** Our plan's weekly limit ran out, every run ended within seconds, and nobody noticed for more than a day.
A factory that stands still sends no errors. Watch for the merges that do not come.

**Fold only what is one edit.** Two issues for the same few lines cost two builds, two tests and two reviews. But folding
because the topic is the same makes big pull requests again, so the issue checker does it only for the same function.

## People

**Nothing waits for a person before a merge**, or that person becomes the queue. We ask for a decision, never for a look.

**Questions go where you already are.** An agent's question comes to Slack as one message, and the answer there goes back to
the issue. Before, they sat in comments nobody read.

**One message a day, not one a run.** We had a notification for every finished run. It took an evening to switch them all off.
