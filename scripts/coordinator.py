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
# CHANGE THESE THREE FOR YOUR REPOSITORY.
# The top folders that hold code: an issue names its modules as paths below one of them.
FOLDERS = r"(?:src|app|lib|packages|services|web|tools|tests|\.github)"
# Files that nearly every change adds a line to: git merges those, so they are nobody's module.
SHARED = re.compile(r"^docs(/|$)|(^|/)(index|main|mod|lib|routes)\.\w+$|(^|/)(package|Cargo|go|pnpm-lock|package-lock|yarn|uv)\b[^/]*$|(^|/)__snapshots__/|^[A-Z][\w-]*\.md$")
# Conflicts in these take back no verdict: CI makes or checks them again, and the merger settles them itself.
SETTLED = {"CHANGELOG.md"}
MAX_FIX, MAX_QA, MAX_PLANS, MAX_WAITING = 20, 20, 5, 20
# Openings in the code decide what starts: one piece of work at a time in a module, and no number of open ones.
# Only the pace has a limit: claude.ai drops starts above 100 an hour, and one issue takes about 9 until it is merged.
STARTS_PER_HOUR = 8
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
    r = subprocess.run(["gh", "api", *a], capture_output=True, text=True)
    if r.returncode: raise RuntimeError(" ".join(a)[:120] + ": " + r.stderr.strip()[:200])
    return r.stdout
def get(path): return json.loads(run(path))
def rows(path, jq): return [json.loads(l) for l in run("--paginate", path, "--jq", jq).splitlines() if l.strip()]
def hours(t): return (datetime.now(timezone.utc) - datetime.fromisoformat(t.replace("Z", "+00:00"))).total_seconds() / 3600
def names(x): return {l["name"] for l in x["labels"]}
def module(path):
    path = re.sub(r"[.:,;)]+$", "", path).split("*")[0].rstrip("/")
    if re.search(r"/migrations?(/|$)|/migrate\.rs$", path): return "migrations"  # two at once always collide on the number
    if SHARED.search(path): return None
    named = re.search(r"\.\w+$", path)
    path = re.sub(r"(_tests?)?\.\w+$", "", path) if named else re.sub(r"/src$", "", path)
    return path if named or "/" in path else None  # a whole top folder says nothing
def modules(paths): return {m for m in map(module, paths) if m}
def named(i):
    body = i["body"] or ""
    where = re.search(r"(?ms)^#+ Where\b(.*?)(?=^#+ |\Z)", body)
    return modules(re.findall(r"(?<![\w/])" + FOLDERS + r"/[\w./*-]+", where.group(1) if where else body))
def taken(mine, claims):
    for m in sorted(mine):
        for who, theirs in claims.items():
            if any(m == t or m.startswith(t + "/") or t.startswith(m + "/") for t in theirs): return f"{who} is in {m}"
def set_state(repo, n, new, states, why, again=False):
    plan.append(f"{repo.split('/')[1]}#{n} -> {new}: {why}")
    if not APPLY: return
    have = names(get(f"repos/{repo}/issues/{n}")) & set(states)
    if new in have and not again: return  # somebody set it since we looked, and that started the agent
    for l in have: run("-X", "DELETE", f"repos/{repo}/issues/{n}/labels/{l}")
    run("-X", "POST", f"repos/{repo}/issues/{n}/labels", "-f", f"labels[]={new}")
def labeled(repo, n, label, since=""):
    return [t for [t] in rows(f"repos/{repo}/issues/{n}/events?per_page=100", f'.[]|select(.event=="labeled" and .label.name=="{label}")|[.created_at]') if t > since]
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
def git(*a): return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True)
def fresh():
    if git("rev-parse", "--is-shallow-repository").stdout.strip() == "true": git("fetch", "-q", "--unshallow", "origin")
    git("fetch", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*")
def clash(sha):
    # The files in which a branch conflicts with main and a person has to choose. None: git could not say.
    m = git("merge-tree", "--write-tree", "--name-only", "--no-messages", "origin/main", sha)
    return sorted(set(m.stdout.splitlines()[1:]) - SETTLED) if m.returncode in (0, 1) else None
def facts(n):
    for _ in range(5):
        p = get(f"repos/{W}/pulls/{n}")
        if p["mergeable"] is not None: break
        time.sleep(3)
    sha = p["head"]["sha"]
    runs = rows(f"repos/{W}/commits/{sha}/check-runs?per_page=100", '.check_runs[]|select(.name!="factory")|{name,status,conclusion}')
    bad = any(r["status"] == "completed" and r["conclusion"] not in ("success", "neutral", "skipped") for r in runs)
    said = rows(f"repos/{W}/issues/{n}/comments?per_page=100", '.[]|{user:.user.login,app:(.performed_via_github_app.slug // ""),at:.created_at,body}')
    pushed = get(f"repos/{W}/commits/{sha}")["commit"]["committer"]["date"]
    qa, rev = verdict(said, "TEST VERDICT", sha), verdict(said, "VERDICT", sha)
    if p["head"]["ref"].startswith("claude/revert-") and not names(p) & set(PR_STATES) and not bad and p["mergeable"]: nxt, why = "review-pass", "a revert, which the merger checks"
    elif names(p) & set(PR_STATES) <= {"review-pass"} and qa in ("PASS", "old") and rev in ("PASS", "old") and passed(said):
        # Both passed: from here on it is the merger's, who also resolves conflicts and gets CI green.
        nxt, why = "review-pass", "both verdicts pass, the merger sees it through"
    elif p["mergeable"] is False and (files := clash(sha)) != []: nxt, why = "needs-fix", "conflicts with main" + (" in " + ", ".join(files[:4]) if files else "")
    elif bad: nxt, why = "needs-fix", "CI failed"
    elif "BLOCK" in (qa, rev): nxt, why = "needs-fix", "a BLOCK on this commit"
    elif qa != "PASS": nxt, why = "needs-qa", "no TEST VERDICT for this commit"
    elif rev != "PASS": nxt, why = "needs-review", "no VERDICT for this commit"
    else: nxt, why = "review-pass", "both verdicts pass"
    state = [s for s in PR_STATES if s in names(p)]
    blocks = max(sum(1 for c in said if c["user"] == OWNER and c["app"] == "claude" and re.match(w + r": BLOCK\s*$", c["body"].lstrip(), re.M)) for w in ("TEST VERDICT", "VERDICT"))
    began = max((t for [t] in rows(f"repos/{W}/issues/{n}/events?per_page=100", '.[]|select(.event=="ready_for_review")|[.created_at]')), default=p["created_at"])
    at = {s: max(labeled(W, n, s), default="") for s in state}
    return {"n": n, "p": p, "sha": sha, "next": nxt, "why": why, "state": state, "at": at, "pushed": pushed,
            "last": max([pushed] + [c["at"] for c in said if c["app"] == "claude"]), "size": p["changed_files"], "blocks": blocks, "open": hours(began)}
def at_work(n, since):
    # A fixer renews its note at least every hour while it works. While the note is fresh nobody starts a second one, for at most 12 hours.
    at = max((t for [t] in rows(f"repos/{W}/issues/{n}/comments?per_page=100", '.[]|select(.performed_via_github_app.slug=="claude" and (.body|startswith("Fixer at work")))|[.updated_at]')), default="")
    if not at or at < since or hours(at) > 1.5 or hours(since) > 12: return False
    notes.append(f"#{n} has a fixer at work, who last said so at {at[11:16]} UTC")
    return True
def again(repo, n, label, since, states, limit=2, most=12):
    every = labeled(repo, n, label)
    if not every: return
    last = max(every)
    # The label counts from when it was set, also when somebody pushed after it.
    seen = [t for t in every if t > since] or [last]
    if label in MARKED and len(seen) == 1 and 0.25 < hours(last) < limit:
        eyes = rows(f"repos/{repo}/issues/{n}/reactions?per_page=100", '.[]|select(.content=="eyes")|[.created_at]')
        if not any(t > last for [t] in eyes): set_state(repo, n, label, states, "no agent started on it", True)
        return
    if hours(last) < limit or (label == "needs-fix" and at_work(n, last)): return
    # Started again for as long as it takes, waiting longer each time and at most half a day: nothing is given up on.
    if hours(last) < min(limit * len(seen), most): notes.append(f"#{n} was started {len(seen)} times as {label} and is tried again later"); return
    set_state(repo, n, label, states, f"no progress for {limit * len(seen)} hours, start {len(seen) + 1}", True)
def main():
    if any(get(f"repos/{r}/issues?state=open&labels=stop-all") for r in (W, B)):
        print("STOPPED: an open issue has the stop-all label"); sys.exit()
    pulls = rows(f"repos/{W}/pulls?state=open&per_page=100", ".[]|{number,draft,base:.base.ref,fork:(.head.repo.full_name != .base.repo.full_name),who:.author_association,updated_at,labels:[.labels[]|{name}]}")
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
        else: todo.append(p["number"])
    fresh()
    with ThreadPoolExecutor(6) as ex: fs = list(ex.map(facts, todo))
    # A draft that nobody works on any more goes to the fixer. The label `hold` keeps one as it is.
    drafts = [p["number"] for p in pulls if p["draft"] and p["base"] == "main" and "hold" not in names(p) and (not p["fork"] or p["who"] in INSIDE)]
    with ThreadPoolExecutor(6) as ex: ds = list(ex.map(facts, drafts))
    busy = {s: sum(1 for f in fs if f["state"] == [s]) for s in PR_STATES}
    rank = {"review-pass": 1, "needs-review": 2, "needs-qa": 3, "needs-fix": 4}
    # A stuck pull request goes before everything else, and is started again sooner.
    for f in fs: f["stuck"] = f["state"] != ["needs-human"] and (f["open"] > STUCK_HOURS or f["blocks"] >= STUCK_BLOCKS)
    for f in sorted(fs, key=lambda f: (not f["stuck"], rank[f["next"]], f["size"])):
        n, st, nxt = f["n"], f["state"], f["next"]
        if f["stuck"]: notes.append(f"STUCK #{n}: open {f['open']:.1f} hours, {f['blocks']} BLOCKs, now {nxt} ({f['why']})")
        if n in moved and st == [nxt] == ["review-pass"]: set_state(W, n, nxt, PR_STATES, "its base is main now", True); continue
        if st == [nxt]:
            limit = {"review-pass": 1, "needs-review": 0.75, "needs-fix": 4}.get(nxt, 2)
            again(W, n, nxt, f["pushed"], PR_STATES, *((max(limit / 2, 0.75), 2) if f["stuck"] else (limit,))); continue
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
            linked = get(f"search/issues?q=repo:{W}+is:pr+is:open+%22%23{n}%22+in:body")["total_count"]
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
    # Urgent ones first, then bugs, then what the most others wait for, then the oldest.
    waiting = sorted([i for i in issues if "agent-ready" in names(i)], key=lambda i: ("urgent" not in names(i), "bug" not in names(i), -frees(i["number"]), i["created_at"]))
    CLOSES = r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):? #(\d+)\b"
    def closes(p): return {int(x) for x in re.findall(CLOSES, p["body"] or "") + re.findall(r"^claude/issue-(\d+)-", p["head"]["ref"])}
    # An issue holds the modules it names until its pull request is ready; then the pull request holds what it changes.
    done = {x for f in fs for x in closes(f["p"])}
    def touched(f): return f"#{f['n']}", modules(x for [x] in rows(f"repos/{W}/pulls/{f['n']}/files?per_page=100", ".[]|[.filename]"))
    with ThreadPoolExecutor(6) as ex: claims = dict(ex.map(touched, fs + ds))
    claims.update({f"#{i['number']}": named(i) for i in issues if i["number"] in building and i["number"] not in done})
    with ThreadPoolExecutor(4) as ex: lately = [e for page in ex.map(lambda k: get(f"repos/{W}/issues/events?per_page=100&page={k}"), range(1, 5)) for e in page]
    started = sum(1 for e in lately if e["event"] == "labeled" and e["label"]["name"] == "building" and hours(e["created_at"]) < 1)
    def placed(i): return re.search(r"(?<![\w/])(?:docs|" + FOLDERS + r")/[\w.*-]|\b[\w-]+\.(?:md|toml|json|yml)\b", i["body"] or "")
    nowhere = next((f"#{i['number']}" for i in issues if i["number"] in building and i["number"] not in done and not placed(i)), None)
    soon, shut, held = [], [], []
    for i in waiting:
        n, mine = i["number"], named(i)
        if holds[n]: held.append(n); continue
        who = taken(mine, claims) or (not placed(i) and nowhere and f"{nowhere} says no place either")
        if who: shut.append(f"#{n} ({who})"); continue
        claims[f"#{n}"] = mine  # also when it starts next hour, so that nothing after it takes its opening
        if not placed(i): nowhere = f"#{n}"
        if started >= STARTS_PER_HOUR: soon.append(n); continue
        set_state(W, n, "building", ISSUE_STATES, f"an opening in the code, {frees(n)} others wait for it"); started += 1
    notes.append(f"{started} started in the last hour, at most {STARTS_PER_HOUR}; {len(soon)} more fit side by side and start next{': ' + ', '.join(f'#{n}' for n in soon[:8]) if soon else ''}")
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
        if not "ready" in l or l & BOARD_NOT: continue
        if planning >= MAX_PLANS or (len(waiting) >= MAX_WAITING and "urgent" not in l): notes.append(f"board#{i['number']} and later ones wait for the planner"); break
        set_state(B, i["number"], "needs-plan", ["ready"], "a board item that is ready"); planning += 1
    for s in ("prd", "plan-approved", "needs-design", "needs-plan"):
        for i in rows(f"repos/{B}/issues?state=open&labels={s}&per_page=100", ".[]|{number}"): again(B, i["number"], s, "", [s], 3 if s == "needs-design" else 2)
    print("\n".join(["DONE" if APPLY else "PLAN"] + (plan or ["nothing to change"]) + ["", "NOTES"] + (notes or ["none"])))
if __name__ == "__main__": main()
