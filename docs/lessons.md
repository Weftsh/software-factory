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

**Settle conflicts before you test.** Testing and reviewing a commit that conflicts with main means doing both twice.

**Nobody writes the changelog but the release.** Every pull request added its line at the same spot, so each merge made a
conflict in all the others. Now the line is in a commit message, and the release collects them.

## Trust

**A label is not proof.** It stays on when somebody pushes again. A verdict is a comment that names a commit, and the merge
script compares.

**Agents that start late undo the work of others.** One began on an old commit, finished after a newer one had passed, and
took the label off. Before its last step every agent now asks whether its commit is still the newest.

**A start can get lost.** A trigger may never arrive, and then everything waits politely forever. Nearly every
agent that a label starts puts an "eyes" reaction on its item first. No reaction after 15 minutes, and the coordinator starts it again.

**Two agents take the same thing.** GitHub answers `201` to the one that adds a reaction first and `200` to everyone after
it, so the reaction is also the lock. See [`claim.py`](../scripts/claim.py).

**A repeated finding should become a check.** Prose in a rules file is forgotten. The gardener reads what reviews keep
finding and writes a test, a lint or a type that makes the mistake impossible.

## Cost

**What code can decide, code should decide.** Merging was a long prompt that read everything again. Now it is a script, and
the agent is there for conflicts and red CI. The same went for the coordinator, for claiming work and for the numbers.

**Let agents find out early that there is nothing to do.** Most hourly runs should end after one or two calls.

**Ask for a scripted walk through the product.** QA spent most of its time finding out how to start things and click
through what had not changed. A script does that, and QA looks at what is new.

## People

**Nothing waits for a person before a merge**, or that person becomes the queue. We ask for a decision, never for a look.

**Questions go where you already are.** An agent's question comes to Slack as one message, and the answer there goes back to
the issue. Before, they sat in comments nobody read.

**One message a day, not one a run.** We had a notification for every finished run. It took an evening to switch them all off.
