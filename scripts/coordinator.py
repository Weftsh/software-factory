# python3 coordinator.py          shows the plan
# python3 coordinator.py --apply  sets the labels
import json, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
# The product's repository, the private board, and the account the agents work as.
W = os.environ.get("FACTORY_REPO", "{{REPO}}")
B = os.environ.get("FACTORY_BOARD", "{{BOARD}}")
OWNER = os.environ.get("FACTORY_ACCOUNT", "{{ACCOUNT}}")
REPO = os.environ.get("FACTORY_REPO_DIR", "{{REPO_DIR}}")
# CHANGE THESE FIVE FOR YOUR REPOSITORY.
# The top folders that hold code: an issue names its modules as paths below one of them.
FOLDERS = r"(?:src|app|lib|packages|services|web|tools|tests|\.github)"
# Files that nearly every change adds a line to: git merges those, so they are nobody's module.
SHARED = re.compile(r"^docs(/|$)|(^|/)(index|main|mod|lib|routes)\.\w+$|(^|/)(package|Cargo|go|pnpm-lock|package-lock|yarn|uv)\b[^/]*$|(^|/)__snapshots__/|^[A-Z][\w-]*\.md$")
# Conflicts in these take back no verdict: CI makes or checks them again, and the merger settles them itself.
SETTLED = {"CHANGELOG.md"}
# Checks that say nothing about whether a pull request may go on: the merge gate itself, and a walk through the product.
NOT_CI = "^(factory$|walk)"
# Checks that wait for a rare machine, such as a Mac: a cancelled one means that no machine took it, not that it failed.
RARE = {"mac"}
# Optional: the API path of one comment of your own on the board, as repos/you/board/issues/comments/123. The script keeps the
# time of its newest run there, so that a burst of merges makes two runs and not ten. Empty: every run goes ahead.
CLOCK = os.environ.get("FACTORY_CLOCK", "")
MAX_FIX, MAX_QA, MAX_PLANS, MAX_WAITING = 20, 20, 5, 20
# Openings in the code decide what starts: one piece of work at a time in a module, and no number of open ones.
# Only the pace has a limit: claude.ai drops starts above 100 an hour, and one issue takes about 9 until it is merged.
STARTS_PER_HOUR = 10
# An issue that waits this long keeps its modules free for itself. Too low is worse than too high: after a stop of a day all
# of them are older, and they keep each other out while nobody works there.
KEEPS_PLACE = 7 * 24  # hours
LONG_CHAIN = 2  # an issue with this many behind it, each waiting for the one before, starts ahead of bugs and keeps its place
# claude.ai also limits how many agents work at once. Past that, a pull request that is nearly done waits for a machine behind
# new work. So when this many wait this long for their agent, only urgent work starts.
LATE_AFTER, LATE_ONES = 8 / 60, 2  # hours, pull requests
STUCK_HOURS, STUCK_BLOCKS = 3, 2
# These agents put a fresh "eyes" reaction on their item when they start. No reaction means that no agent started.
MARKED = {"needs-qa", "needs-fix", "building", "needs-plan", "prd", "plan-approved", "review-pass", "needs-check", "needs-design"}
# claude.ai drops starts above an hourly limit. A checker takes further free issues by itself, so a few starts clear any number.
MAX_CHECKERS = 3
PR_STATES = ["needs-qa", "needs-review", "needs-fix", "review-pass", "needs-human"]
ISSUE_STATES = ["needs-check", "needs-plan", "needs-design", "agent-ready", "building", "needs-human"]
NOT_WORK = {"roadmap", "epic", "question", "wontfix", "duplicate", "invalid", "documentation"}
BOARD_NOT = {"idea", "waiting", "parked", "working", "asking", "discussion", "needs-human", "needs-plan", "planned", "prd"}
INSIDE = {"OWNER", "MEMBER", "COLLABORATOR"}
APPLY = "--apply" in sys.argv; plan, notes = [], []
def run(*a):
    # A lost connection is tried again where a second try does no harm: a label is on or off, however often it is set.
    for last in (False, False, True):
        r = subprocess.run(["gh", "api", *a], capture_output=True, text=True)
        if not r.returncode or last or "HTTP " in r.stderr or ("-X" in a and "/labels" not in " ".join(a)): break
        time.sleep(3)
    if r.returncode: raise RuntimeError(" ".join(a)[:120] + ": " + r.stderr.strip()[:200])
    return r.stdout
def get(path): return json.loads(run(path))
def rows(path, jq): return [json.loads(l) for l in run("--paginate", path, "--jq", jq).splitlines() if l.strip()]
# GitHub allows 5,000 calls an hour for all agents together: what one run needs twice, it asks once.
KEPT = {}
def kept(path, jq):
    if path not in KEPT: KEPT[path] = rows(path, jq)
    return KEPT[path]
def comments(repo, n): return kept(f"repos/{repo}/issues/{n}/comments?per_page=100", '.[]|{user:.user.login,app:(.performed_via_github_app.slug // ""),at:.created_at,new:.updated_at,body}')
def events(repo, n): return kept(f"repos/{repo}/issues/{n}/events?per_page=100", '.[]|select(.event=="labeled" or .event=="ready_for_review")|[.event,(.label.name // ""),.created_at]')
def hours(t): return (datetime.now(timezone.utc) - datetime.fromisoformat(t.replace("Z", "+00:00"))).total_seconds() / 3600
def names(x): return {l["name"] for l in x["labels"]}
def module(path):
    path = re.sub(r"[.:,;)]+$", "", path).split("*")[0].rstrip("/")
    if re.search(r"/migrations?(/|$)|/migrate\.\w+$", path): return "migrations"  # two at once always collide on the number
    if SHARED.search(path): return None
    if path.endswith(".sh"): return path  # `a.py` goes with the folder `a/`, but tools/walk.sh is not all of tools/walk
    named = re.search(r"\.\w+$", path)
    path = re.sub(r"(_tests?)?\.\w+$", "", path) if named else re.sub(r"/src$", "", path)
    return path if named or "/" in path else None  # a whole top folder says nothing
def modules(paths): return {m for m in map(module, paths) if m}
def named(i):
    body = i["body"] or ""
    # A second list replaces the first: whoever corrects an issue writes a new one below it.
    where = re.findall(r"(?ms)^#+ Where\b(.*?)(?=^#+ |\Z)", body) or [body]
    paths = [re.findall(r"(?<![\w/])" + FOLDERS + r"/[\w./*-]+", w) for w in where]
    return modules(next((p for p in reversed(paths) if p), []))
def taken(mine, claims):
    for m in sorted(mine):
        for who, theirs in claims.items():
            if any(m == t or m.startswith(t + "/") or t.startswith(m + "/") for t in theirs): return f"{who} is in {m}"
def set_state(repo, n, new, states, why, again=""):
    plan.append(f"{repo.split('/')[1]}#{n} -> {new}: {why}")
    if not APPLY: return
    have = names(get(f"repos/{repo}/issues/{n}")) & set(states)
    KEPT.pop(f"repos/{repo}/issues/{n}/events?per_page=100", None)
    # Somebody set it since we looked, and that started the agent.
    if new in have and (not again or labeled(repo, n, new, again)): return
    for l in have: run("-X", "DELETE", f"repos/{repo}/issues/{n}/labels/{l}")
    run("-X", "POST", f"repos/{repo}/issues/{n}/labels", "-f", f"labels[]={new}")
def labeled(repo, n, label, since=""):
    return [t for what, name, t in events(repo, n) if what == "labeled" and name == label and t > since]
def verdict(said, word, sha):
    head = re.compile(r"^" + word + r": (PASS|BLOCK)\s*$", re.M)
    for c in reversed(said):
        m = c["user"] == OWNER and c["app"] == "claude" and head.match(c["body"].lstrip())
        if m: return m.group(1) if f"`{sha}`" in c["body"] else "old"
def passed(said):
    # The newest verdict of each kind is a PASS, whatever commit it names: the merger works out whether it still holds.
    for word in ("TEST VERDICT", "VERDICT"):
        mine = [m.group(1) for x in said if x["user"] == OWNER and x["app"] == "claude" and (m := re.match(word + r": (PASS|BLOCK)\s*$", x["body"].lstrip(), re.M))]
        if not mine or mine[-1] != "PASS": return False
    return True
def git(*a): return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, env={**os.environ, "TZ": "UTC"})
def fresh():
    if git("rev-parse", "--is-shallow-repository").stdout.strip() == "true": git("fetch", "-q", "--unshallow", "origin")
    git("fetch", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*")
def clash(sha):
    # The files in which a branch conflicts with main and a person has to choose. None: git could not say.
    m = git("merge-tree", "--write-tree", "--name-only", "--no-messages", "origin/main", sha)
    return sorted(set(m.stdout.splitlines()[1:]) - SETTLED) if m.returncode in (0, 1) else None
def failed(r):
    return r["status"] == "completed" and r["conclusion"] not in ("success", "neutral", "skipped") and not (r["name"] in RARE and r["conclusion"] == "cancelled")
def facts(p):
    # What git knows (conflicts, dates, files) is asked of git, which has no hourly limit.
    n, sha = p["number"], p["head"]["sha"]
    if p["fork"]: git("fetch", "-q", "origin", f"refs/pull/{n}/head")
    files = clash(sha)
    stops = get(f"repos/{W}/pulls/{n}")["mergeable"] is False if files is None else bool(files)
    runs = rows(f"repos/{W}/commits/{sha}/check-runs?per_page=100", '.check_runs[]|select(.name|test("NOT_CI")|not)|{name,status,conclusion}'.replace("NOT_CI", NOT_CI))
    bad = any(map(failed, runs))
    said = comments(W, n)
    pushed = git("show", "-s", "--date=format-local:%Y-%m-%dT%H:%M:%SZ", "--format=%cd", sha).stdout.strip() or get(f"repos/{W}/commits/{sha}")["commit"]["committer"]["date"]
    d = git("diff", "--name-only", f"origin/main...{sha}")
    paths = d.stdout.splitlines() if d.returncode == 0 else [x for [x] in rows(f"repos/{W}/pulls/{n}/files?per_page=100", ".[]|[.filename]")]
    qa, rev = verdict(said, "TEST VERDICT", sha), verdict(said, "VERDICT", sha)
    if p["head"]["ref"].startswith("claude/revert-") and not names(p) & set(PR_STATES) and not bad and not stops: nxt, why = "review-pass", "a revert, which the merger checks"
    elif names(p) & set(PR_STATES) <= {"review-pass"} and qa in ("PASS", "old") and rev in ("PASS", "old") and passed(said):
        # Both passed: from here on it is the merger's, who also resolves conflicts and gets CI green.
        nxt, why = "review-pass", "both verdicts pass, the merger sees it through"
    elif stops: nxt, why = "needs-fix", "conflicts with main" + (" in " + ", ".join(files[:4]) if files else "")
    elif bad: nxt, why = "needs-fix", "CI failed"
    elif "BLOCK" in (qa, rev): nxt, why = "needs-fix", "a BLOCK on this commit"
    elif qa != "PASS": nxt, why = "needs-qa", "no TEST VERDICT for this commit"
    elif rev != "PASS": nxt, why = "needs-review", "no VERDICT for this commit"
    else: nxt, why = "review-pass", "both verdicts pass"
    state = [s for s in PR_STATES if s in names(p)]
    blocks = max(sum(1 for c in said if c["user"] == OWNER and c["app"] == "claude" and re.match(w + r": BLOCK\s*$", c["body"].lstrip(), re.M)) for w in ("TEST VERDICT", "VERDICT"))
    began = max((t for what, _, t in events(W, n) if what == "ready_for_review"), default=p["created_at"])
    at = {s: max(labeled(W, n, s), default="") for s in state}
    red = {r["name"] for r in runs if r["conclusion"] in ("failure", "timed_out")} - {"gates"}
    return {"n": n, "p": p, "red": red, "sha": sha, "next": nxt, "why": why, "state": state, "at": at, "pushed": pushed,
            "last": max([pushed] + [c["at"] for c in said if c["app"] == "claude"]), "size": len(paths), "paths": paths, "blocks": blocks, "open": hours(began)}
def at_work(n, since):
    # A fixer renews its note at least every hour while it works. While the note is fresh nobody starts a second one, for at most 12 hours.
    at = max((c["new"] for c in comments(W, n) if c["app"] == "claude" and c["body"].startswith("Fixer at work")), default="")
    if not at or at < since or hours(at) > 1.5 or hours(since) > 12: return False
    notes.append(f"#{n} has a fixer at work, who last said so at {at[11:16]} UTC")
    return True
WAITS = re.compile(r"^(?:Waits for|This(?: pull request)? waits for|Blocked by) #([0-9]+)", re.M)
BLOCK = re.compile(r"^\W*(?:TEST )?VERDICT: BLOCK", re.M)
BODIES = {}  # what each open pull request says of itself
def waits_for(n, since):
    # What a pull request waits for, by the same rule as claim.py: something open, or something closed since the time given.
    # The newest word counts, and a BLOCK after the wait gives the fixer something to do.
    asked = []
    for at, body in reversed([("", BODIES.get(n) or "")] + [(c["at"], c["body"]) for c in comments(W, n) if c["user"] == OWNER]):
        if BLOCK.search(body): break
        asked += [(at, w, *kept(f"repos/{W}/issues/{w}", "[.state,.closed_at]")[0]) for w in WAITS.findall(body)]
    waits = [w for _, w, state, _ in asked if state == "open"] or [w for at, w, _, closed in asked if max(at, closed) > since]
    return int(waits[0]) if waits else 0
def shared_fault(every):
    # Fixers are through with two pull requests, and CI still stops both at the same job: the cause is likely in neither.
    stops = {}
    for f in every:
        since = f["at"].get("needs-fix")
        if not since or not f["red"]: continue
        over = [c["new"] for c in comments(W, f["n"]) if c["app"] == "claude" and c["body"].startswith("This fixer's round is over")]
        if any(t > since for t in over) and not waits_for(f["n"], since):
            for job in f["red"]: stops.setdefault(job, []).append(f["n"])
    for job, who in sorted(stops.items(), key=lambda s: -len(s[1])):
        if len(who) < 2: continue
        title, which = f'CI stops at "{job}" on pull requests whose own work is done', ", ".join(f"#{n}" for n in who)
        if any(i["title"] == title and hours(i["created_at"]) < 12 for i in get(f"repos/{W}/issues?state=all&sort=created&direction=desc&per_page=100")): continue
        plan.append(f"new urgent issue: {title} ({which})")
        if not APPLY: return
        body = f"## Goal\n\nCI fails at the job `{job}` on {which}, and their fixers are through. Find the one cause and fix it on main by itself. If each fails for a reason of its own, say so and close this.\n\n## Done when\n\n- [ ] The cause is named, with the commit that brought it\n- [ ] A branch that merged the newest main gets past `{job}`\n- [ ] A test or check fails if it comes back\n\n## Where\n\n`.github/workflows/` and what the job `{job}` runs\n\n— Coordinator"
        new = json.loads(run("-X", "POST", f"repos/{W}/issues", "-f", f"title={title}", "-f", f"body={body}", "-f", "labels[]=bug", "-f", "labels[]=urgent"))["number"]
        for n in who: run("-X", "POST", f"repos/{W}/issues/{n}/comments", "-f", f"body=Waits for #{new}\n\nCI stops here at `{job}`, as on {which}. A fixer starts here again once that is closed.\n\n— Coordinator")
        time.sleep(10); run("-X", "POST", f"repos/{W}/issues/{new}/labels", "-f", "labels[]=building")
        return
def sooner(label, limit):
    # How long a stuck one waits for the agent that has it. A tester's walk can take over an hour.
    return 1.5 if label == "needs-qa" else max(limit / 2, 0.75)
def again(repo, n, label, since, states, limit=2, most=12):
    every = labeled(repo, n, label)
    if not every: return
    last = put = max(every)
    if label == "needs-fix" and (w := waits_for(n, last)):
        if at_work(n, last): return
        if get(f"repos/{W}/issues/{w}")["state"] == "closed": set_state(repo, n, label, states, f"#{w}, which it waited for, is closed", put); return
        if hours(last) < 8: notes.append(f"#{n} waits for #{w}"); return
    # The label counts from when it was set, also when somebody pushed after it.
    seen = [t for t in every if t > since] or [last]
    # An agent can wait half an hour for its machine: started again sooner, two of them do the same work. Builders and fixers
    # claim theirs first, so a second one ends at once, and a start that got lost is not waited for.
    if label in MARKED and hours(last) > (0.33 if (claimed := label in ("building", "needs-fix")) else 0.75):
        eyes = [t for [t] in rows(f"repos/{repo}/issues/{n}/reactions?per_page=100", '.[]|select(.content=="eyes")|[.created_at]') if t > last]
        if not eyes and len(seen) <= (3 if claimed else 1) and hours(last) < limit: set_state(repo, n, label, states, "no agent started on it", put); return
        last = max(eyes, default=last)  # its time counts from when it started, not from the label
    if hours(last) < limit or (label == "needs-fix" and at_work(n, last)): return
    # Started again for as long as it takes, waiting longer each time and at most half a day: nothing is given up on.
    if hours(last) < min(limit * len(seen), most): notes.append(f"#{n} was started {len(seen)} times as {label} and is tried again later"); return
    set_state(repo, n, label, states, f"no progress for {limit * len(seen)} hours, start {len(seen) + 1}", put)
GAP = 4 * 60
def my_turn(now=time.time, sleep=time.sleep):
    # Merges come in bursts, and every run costs about 70 of GitHub's calls. Within 4 minutes of a run's start one more waits, and looks
    # for all who come meanwhile; the others stop here. The waiting one looks later than they came, so nothing they came for is missed.
    if not CLOCK: return True
    try:
        clock = json.loads(re.search(r'\{"began".*?\}', get(CLOCK)["body"])[0])  # the cloud adds a line of its own below it
        if now() - clock["began"] < GAP:
            if clock["waits"] > clock["began"] and now() - clock["waits"] < GAP + 120: return False
            run("-X", "PATCH", CLOCK, "-f", "body=" + CLOCK_SAYS + json.dumps({**clock, "waits": int(now())}))
            sleep(max(0, min(GAP, clock["began"] + GAP - now())))
        run("-X", "PATCH", CLOCK, "-f", "body=" + CLOCK_SAYS + json.dumps({"began": int(now()), "waits": 0}))
    except Exception as e: notes.append(f"the clock did not work, so this run went ahead: {str(e)[:150]}")
    return True
CLOCK_SAYS = "The Coordinator's clock: when its newest run began, and since when the next one waits. Its script writes this.\n\n"
def main():
    if APPLY and not my_turn(): print("DONE\nNothing to do: a run that waits already looks in a few minutes, for this one too"); sys.exit()
    if any(get(f"repos/{r}/issues?state=open&labels=stop-all") for r in (W, B)):
        print("STOPPED: an open issue has the stop-all label"); sys.exit()
    pulls = rows(f"repos/{W}/pulls?state=open&per_page=100", ".[]|{number,draft,body,created_at,head:{ref:.head.ref,sha:.head.sha},base:.base.ref,fork:(.head.repo.full_name != .base.repo.full_name),who:.author_association,updated_at,labels:[.labels[]|{name}]}")
    BODIES.update({p["number"]: p["body"] for p in pulls})
    ready, moved = [p for p in pulls if not p["draft"]], set()
    for p in pulls:
        if p["draft"] and "hold" in names(p): notes.append(f"#{p['number']} is a draft on hold")
        if p["draft"] or p["base"] == "main": continue
        under = get(f"repos/{W}/pulls?state=all&head={W.split('/')[0]}:{p['base']}")
        if under and all(u["merged_at"] for u in under):
            plan.append(f"#{p['number']} now goes to main: the one under it merged")
            if APPLY: run("-X", "PATCH", f"repos/{W}/pulls/{p['number']}", "-f", "base=main")
            p["base"] = "main"; moved.add(p["number"])
        else: notes.append(f"#{p['number']} waits for the pull request it is stacked on ({p['base']})")
    todo = []
    for p in ready:
        if p["base"] != "main": continue
        if p["fork"] and p["who"] not in INSIDE:
            if "needs-human" not in names(p): set_state(W, p["number"], "needs-human", PR_STATES, "a stranger's code from a fork, which no agent runs")
        else: todo.append(p)
    fresh()
    with ThreadPoolExecutor(6) as ex: fs = list(ex.map(facts, todo))
    # A draft that nobody works on any more goes to the fixer. The label `hold` keeps one as it is.
    drafts = [p for p in pulls if p["draft"] and p["base"] == "main" and "hold" not in names(p) and (not p["fork"] or p["who"] in INSIDE)]
    with ThreadPoolExecutor(6) as ex: ds = list(ex.map(facts, drafts))
    shared_fault(fs + ds)
    busy = {s: sum(1 for f in fs if f["state"] == [s]) for s in PR_STATES}
    rank = {"review-pass": 1, "needs-review": 2, "needs-qa": 3, "needs-fix": 4}
    # A stuck pull request goes before everything else, and is started again sooner.
    for f in fs: f["stuck"] = f["state"] != ["needs-human"] and (f["open"] > STUCK_HOURS or f["blocks"] >= STUCK_BLOCKS)
    for f in sorted(fs, key=lambda f: (not f["stuck"], rank[f["next"]], f["size"])):
        n, st, nxt = f["n"], f["state"], f["next"]
        if f["stuck"]: notes.append(f"STUCK #{n}: open {f['open']:.1f} hours, {f['blocks']} BLOCKs, now {nxt} ({f['why']})")
        if n in moved and st == [nxt] == ["review-pass"]: set_state(W, n, nxt, PR_STATES, "its base is main now", f["at"][nxt] or "9"); continue
        if st == [nxt]:
            limit = {"review-pass": 1, "needs-review": 0.75, "needs-fix": 4}.get(nxt, 2)
            again(W, n, nxt, f["pushed"], PR_STATES, *((sooner(nxt, limit), 2) if f["stuck"] else (limit,))); continue
        elif st == ["needs-fix"] and at_work(n, f["at"]["needs-fix"]): continue
        # Testing or reviewing what still conflicts would have to be done all over again: that one moves at once.
        elif st and st != ["needs-human"] and not f["why"].startswith("conflicts with main in") and hours(max([*f["at"].values()] + ([f["last"]] if st == ["needs-fix"] else []))) < 0.75: continue
        if not st and nxt == "needs-fix" and hours(f["pushed"]) < 1: notes.append(f"#{n} was pushed within the hour, left to whoever is on it"); continue
        if nxt in ("needs-fix", "needs-qa"):
            if busy[nxt] >= {"needs-fix": MAX_FIX, "needs-qa": MAX_QA}[nxt]: notes.append(f"#{n} queued for {nxt}: {f['why']}"); continue
            busy[nxt] += 1
        set_state(W, n, nxt, PR_STATES, f["why"])
    for f in ds:
        if f["state"] == ["needs-fix"]: again(W, f["n"], "needs-fix", f["pushed"], PR_STATES, 4)
        elif hours(max([f["last"], *f["at"].values()])) < 3: notes.append(f"#{f['n']} is a draft somebody worked on in the last 3 hours")
        elif busy["needs-fix"] >= MAX_FIX: notes.append(f"#{f['n']} queued for needs-fix: a draft nobody works on")
        else: busy["needs-fix"] += 1; set_state(W, f["n"], "needs-fix", PR_STATES, "a draft nobody works on")
    issues = [i for i in rows(f"repos/{W}/issues?state=open&per_page=100", '.[]|select(.pull_request==null)|{number,who:.author_association,created_at,body,sub:.sub_issues_summary,labels:[.labels[]|{name}]}')]
    building, checkers = [], 0
    for i in sorted(issues, key=lambda i: i["created_at"]):
        n, l = i["number"], names(i)
        if "epic" in l and i["sub"] and i["sub"]["total"] and i["sub"]["total"] == i["sub"]["completed"]:
            plan.append(f"epic #{n} closed: every child is done")
            if APPLY: run("-X", "PATCH", f"repos/{W}/issues/{n}", "-f", "state=closed")
            continue
        if not l & set(ISSUE_STATES) and not l & NOT_WORK:
            if i["who"] in INSIDE: set_state(W, n, "needs-check", ISSUE_STATES, "new issue with no state")
            else: notes.append(f"issue #{n} is from outside the team")
        if "building" in l:
            building.append(n)
            linked = any(re.search(rf"#{n}\b", p["body"] or "") for p in pulls)
            if not linked: again(W, n, "building", "", ISSUE_STATES, 3)
        for s in ("needs-check", "needs-plan", "needs-design"):
            if s not in l or (s == "needs-check" and checkers >= MAX_CHECKERS): continue
            before = len(plan); again(W, n, s, "", ISSUE_STATES, 3 if s == "needs-design" else 2)
            if s == "needs-check": checkers += len(plan) - before
    still_open = {i["number"] for i in issues} | {p["number"] for p in pulls}
    def blocked(i): return {int(x) for line in re.findall(r"(?im)^\W*blocked by:?(.*)$", i["body"] or "") for x in re.findall(r"#(\d+)", line)} & still_open
    holds = {i["number"]: blocked(i) for i in issues}
    def frees(n):
        out, new = set(), {n}
        while new: new = {m for m, by in holds.items() if by & new} - out - {n}; out |= new
        return len(out)
    def chain(n, seen=()):
        # How many issues must be built one after another once this one is merged.
        return max((1 + chain(m, (*seen, n)) for m, by in holds.items() if n in by and m not in (*seen, n)), default=0)
    # Urgent ones first, then what a long chain waits for (more agents cannot shorten it), then bugs, then what the most others wait for, then the oldest.
    waiting = sorted([i for i in issues if "agent-ready" in names(i)], key=lambda i: ("urgent" not in names(i), -chain(i["number"]) if chain(i["number"]) >= LONG_CHAIN else 0, "bug" not in names(i), -frees(i["number"]), i["created_at"]))
    CLOSES = r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):? #(\d+)\b"
    def closes(p): return {int(x) for x in re.findall(CLOSES, p["body"] or "") + re.findall(r"^claude/issue-(\d+)-", p["head"]["ref"])}
    # An issue holds the modules it names until its pull request is ready; then the pull request holds what it changes.
    done = {x for f in fs for x in closes(f["p"])}
    def touched(f): return f"#{f['n']}", modules(f["paths"])
    with ThreadPoolExecutor(6) as ex: claims = dict(ex.map(touched, fs + ds))
    claims.update({f"#{i['number']}": named(i) for i in issues if i["number"] in building and i["number"] not in done})
    with ThreadPoolExecutor(4) as ex: lately = [e for page in ex.map(lambda k: get(f"repos/{W}/issues/events?per_page=100&page={k}"), range(1, 5)) for e in page]
    started = sum(1 for e in lately if e["event"] == "labeled" and e["label"]["name"] == "building" and hours(e["created_at"]) < 1)
    def placed(i): return re.search(r"(?<![\w/])(?:docs|" + FOLDERS + r")/[\w.*-]|\b[\w-]+\.(?:md|toml|json|yml)\b", i["body"] or "")
    nowhere = next((f"#{i['number']}" for i in issues if i["number"] in building and i["number"] not in done and not placed(i)), None)
    def late(f):
        # Its label is on for a while and no agent took it. After an hour the start was lost, which again() sees to: that holds nothing up.
        at = f["at"].get(f["state"][0], "") if len(f["state"]) == 1 and f["state"][0] in ("needs-qa", "needs-fix", "review-pass") else ""
        if not at or not LATE_AFTER < hours(at) < 1 or (f["state"] == ["needs-fix"] and waits_for(f["n"], at)): return False
        return not any(t > at for [t] in rows(f"repos/{W}/issues/{f['n']}/reactions?per_page=100", '.[]|select(.content=="eyes")|[.created_at]'))
    with ThreadPoolExecutor(6) as ex: behind = [f"#{f['n']}" for f, is_late in zip(fs, ex.map(late, fs)) if is_late]
    full = len(behind) >= LATE_ONES
    # A pull request that waits for an issue does not hold that issue up, or the two wait for each other.
    parked = {f"#{f['n']}": waits_for(f["n"], f["at"].get("needs-fix", "")) for f in fs if "needs-fix" in f["state"]}
    soon, shut, held = [], [], []
    for i in waiting:
        n, mine = i["number"], named(i)
        if holds[n]: held.append(n); continue
        who = taken(mine, {k: v for k, v in claims.items() if parked.get(k) != n}) or (not placed(i) and nowhere and f"{nowhere} says no place either")
        if who:
            shut.append(f"#{n} ({who})")
            # One that waits long, or that a long chain waits for, keeps its place: nothing after it takes its modules, or small changes would pass a wide one for ever.
            if hours(i["created_at"]) > KEEPS_PLACE or chain(n) >= LONG_CHAIN: claims.setdefault(f"#{n}, which waits longer,", mine)
            continue
        claims[f"#{n}"] = mine  # also when it starts next hour, so that nothing after it takes its opening
        if not placed(i): nowhere = f"#{n}"
        if started >= STARTS_PER_HOUR or (full and "urgent" not in names(i)): soon.append(n); continue
        set_state(W, n, "building", ISSUE_STATES, f"an opening in the code, {frees(n)} others wait for it"); started += 1
    notes.append(f"{started} started in the last hour, at most {STARTS_PER_HOUR}; {len(soon)} more fit side by side and start next{': ' + ', '.join(f'#{n}' for n in soon[:8]) if soon else ''}")
    if full: notes.append(f"only urgent work starts: {len(behind)} pull requests wait for a machine ({', '.join(behind[:8])})")
    if held: notes.append(f"{len(held)} wait for another issue or pull request (Blocked by)")
    if shut: notes.append(f"{len(shut)} wait for their module: " + "; ".join(shut[:5]))
    # Private board: an item that is ready goes to the planner, who opens it here; it closes when all it was opened as is closed.
    board = rows(f"repos/{B}/issues?state=open&per_page=100", '.[]|select(.pull_request==null)|{number,created_at,labels:[.labels[]|{name}]}')
    for i in [i for i in board if "planned" in names(i)]:
        said = rows(f"repos/{B}/issues/{i['number']}/comments?per_page=100", '.[]|{app:(.performed_via_github_app.slug // ""),body}')
        ids = {x for c in said if c["app"] == "claude" for l in re.findall(r"(?m)^Opened as:(.*)$", c["body"]) for x in re.findall(r"#(\d+)", l)}
        if ids and all(get(f"repos/{W}/issues/{x}")["state"] == "closed" for x in ids):
            plan.append(f"board#{i['number']} closed: all it was opened as is closed")
            if APPLY: run("-X", "PATCH", f"repos/{B}/issues/{i['number']}", "-f", "state=closed")
    planning = sum("needs-plan" in names(i) for i in board)
    for i in sorted(board, key=lambda i: ("urgent" not in names(i), i["created_at"])):
        l = names(i)
        if "ready" not in l or l & BOARD_NOT: continue
        if planning >= MAX_PLANS or (len(waiting) >= MAX_WAITING and "urgent" not in l): notes.append(f"board#{i['number']} and later ones wait for the planner"); break
        set_state(B, i["number"], "needs-plan", ["ready"], "a board item that is ready"); planning += 1
    for s in ("prd", "plan-approved", "needs-design", "needs-plan"):
        for i in rows(f"repos/{B}/issues?state=open&labels={s}&per_page=100", ".[]|{number}"): again(B, i["number"], s, "", [s], 3 if s == "needs-design" else 2)
    print("\n".join(["DONE" if APPLY else "PLAN"] + (plan or ["nothing to change"]) + ["", "NOTES"] + (notes or ["none"])))
if __name__ == "__main__": main()
