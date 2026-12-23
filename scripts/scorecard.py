"""The factory in numbers, from GitHub only. Reads, never writes there. Usage: python3 scorecard.py OUT_DIR"""
import json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

W, B = os.environ.get("FACTORY_REPO", "{{REPO}}"), os.environ.get("FACTORY_BOARD", "{{BOARD}}")
TZ = ZoneInfo(os.environ.get("FACTORY_TZ", "UTC"))
NOW = datetime.now(timezone.utc)
STATES = {"needs-qa", "needs-review", "needs-fix", "review-pass"}

def rows(path, jq):
    for _ in range(3):
        r = subprocess.run(["gh", "api", "--paginate", path, "--jq", jq], capture_output=True, text=True)
        if r.returncode == 0: return [json.loads(x) for x in r.stdout.splitlines() if x.strip()]
    raise SystemExit(f"GitHub did not answer {path}: {r.stderr[:200]}")

def at(t): return datetime.fromisoformat(t.replace("Z", "+00:00"))
def age(t): return (NOW - at(t)).total_seconds() / 3600
def gap(a, b): return round((at(b) - at(a)).total_seconds() / 3600, 2) if a and b else None
def day(t): return at(t).astimezone(TZ).strftime("%Y-%m-%d")
def mid(v): v = [x for x in v if x is not None]; return round(median(v), 2) if v else None
def mean(v): v = [x for x in v if x is not None]; return round(sum(v) / len(v), 2) if v else None
def share(v): v = list(v); return round(100 * sum(v) / len(v), 1) if v else None

pulls = rows(f"repos/{W}/pulls?state=all&per_page=100", ".[]|{number,title,draft,state,created_at,merged_at,closed_at,updated_at,base:.base.ref,sha:.head.sha,labels:[.labels[].name],body:(.body//\"\")}")
issues = {i["number"]: i for i in rows(f"repos/{W}/issues?state=all&per_page=100", ".[]|select(.pull_request|not)|{number,title,state,created_at,closed_at,labels:[.labels[].name],by:[(.body//\"\")|scan(\"(?im)^\\\\W*blocked by:?(.*)$\")|.[0]]}")}
for i in issues.values(): i["blocked"] = {int(x) for l in i["by"] for x in re.findall(r"#(\d+)", l)}

still = {n for n, i in issues.items() if i["state"] == "open"} | {p["number"] for p in pulls if p["state"] == "open"}
for i in issues.values(): i["blocked"] &= still

def detail(p):
    e = rows(f"repos/{W}/issues/{p['number']}/timeline?per_page=100", ".[]|{event,at:(.created_at//.submitted_at),label:.label.name,app:(.performed_via_github_app.slug),body:((.body//\"\")[0:400])}")
    said = [x for x in e if x["event"] == "commented"]
    review = [x for x in said if x["body"].startswith("VERDICT:")]
    test = [x for x in said if x["body"].startswith("TEST VERDICT:")]
    looks = sorted(x["at"] for x in review + test)
    states = [x for x in e if x["event"] == "labeled" and x["label"] in STATES]
    spent, since = {}, {}  # hours in each state; a label still on counts until now or the end
    for x in sorted((x for x in e if x["event"] in ("labeled", "unlabeled") and x["label"] in STATES), key=lambda x: x["at"]):
        if x["event"] == "labeled": since.setdefault(x["label"], x["at"])
        elif x["label"] in since: spent[x["label"]] = spent.get(x["label"], 0) + gap(since.pop(x["label"]), x["at"])
    for l, t in since.items(): spent[l] = spent.get(l, 0) + max(0, gap(t, p["merged_at"] or p["closed_at"] or NOW.isoformat()))
    # GitHub names the app only on comments and labels: a merge or a close by an agent looks like one by a person.
    hand = [x for x in e if x["event"] in ("commented", "labeled", "reopened") and not x["app"]]
    done = p["merged_at"] or p["closed_at"]
    hand = [x for x in hand if not done or x["at"] <= done]
    link = re.search(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):? #(\d+)\b", p["body"])
    issue = issues.get(int(link[1])) if link else None
    passed = lambda v: any(x["body"].split("\n")[0].endswith("PASS") and p["sha"] in x["body"] for x in v)
    return {"pr": f"#{p['number']}", "title": p["title"], "url": f"https://github.com/{W}/pull/{p['number']}",
        "state": "merged" if p["merged_at"] else p["state"], "opened": p["created_at"], "merged": p["merged_at"],
        "day": day(p["merged_at"]) if p["merged_at"] else None,
        "qa_h": round(spent.get("needs-qa", 0) + spent.get("needs-review", 0), 2), "fix_h": round(spent.get("needs-fix", 0), 2), "pass_h": round(spent.get("review-pass", 0), 2),
        "size": sum(f["n"] for f in rows(f"repos/{W}/pulls/{p['number']}/files?per_page=100", ".[]|{f:.filename,n:.changes}") if not re.search(r"lock|snapshots?/", f["f"])),
        "factory": "yes" if states else "no", "rounds": len(review), "blocks": sum("BLOCK" in x["body"][:30] for x in review + test),
        "fixes": sum(x["label"] == "needs-fix" for x in states), "handoffs": len(states), "hand": len(hand),
        "first_look_h": gap(p["created_at"], looks[0]) if looks else None,
        "look_to_merge_h": gap(looks[0], p["merged_at"]) if looks and p["merged_at"] and looks[0] < p["merged_at"] else None,
        "open_to_merge_h": gap(p["created_at"], p["merged_at"]), "issue_to_merge_h": gap(issue["created_at"], p["merged_at"]) if issue and p["merged_at"] else None,
        "passed": "yes" if passed(review) and passed(test) else "no",
        "revert": "yes" if re.match(r'(?i)revert\b|back to \d', p["title"]) else "no",
        "last": max([x["at"] for x in e if x["at"]] + [p["created_at"]])}

recent = [p for p in pulls if p["state"] == "open" or age(p["closed_at"]) <= 168]
with ThreadPoolExecutor(8) as ex: prs = list(ex.map(detail, recent))

def window(lo, hi):
    inside = lambda t: t and lo <= age(t) < hi
    return {"merged": sum(bool(inside(p["merged_at"])) for p in pulls), "opened": sum(bool(inside(p["created_at"])) for p in pulls),
        "abandoned": sum(bool(p["state"] == "closed" and not p["merged_at"] and inside(p["closed_at"])) for p in pulls),
        "issues_closed": sum(bool(inside(i["closed_at"])) for i in issues.values()), "issues_opened": sum(bool(inside(i["created_at"])) for i in issues.values())}

def health(lo, hi):
    m = [p for p in prs if p["merged"] and lo <= age(p["merged"]) < hi]; f = [p for p in m if p["factory"] == "yes"]
    return {"merged_seen": len(m), "factory_share": share(p["factory"] == "yes" for p in m), "hands_free": share(p["hand"] == 0 for p in f),
        "hand_per_pr": mean([p["hand"] for p in f]), "rounds": mean([p["rounds"] for p in f]), "first_time": share(p["blocks"] == 0 for p in f),
        "handoffs": mean([p["handoffs"] for p in f]), "reverts": share(p["revert"] == "yes" for p in m), "no_pass": sum(p["passed"] == "no" for p in f),
        "first_look_h": mid([p["first_look_h"] for p in f]), "look_to_merge_h": mid([p["look_to_merge_h"] for p in f]),
        "open_to_merge_h": mid([p["open_to_merge_h"] for p in f]), "issue_to_merge_h": mid([p["issue_to_merge_h"] for p in f]),
        "qa_h": mid([p["qa_h"] for p in f]), "fix_h": mean([p["fix_h"] for p in f]), "pass_h": mid([p["pass_h"] for p in f]), "size": mid([p["size"] for p in f])}

ready = [p for p in pulls if p["state"] == "open" and not p["draft"]]
by = {p["pr"]: p for p in prs}
stuck = [p for p in ready if age(by[f"#{p['number']}"]["last"]) > 4 and "needs-human" not in p["labels"]]
board = rows(f"repos/{B}/issues?state=open&labels=needs-human&per_page=100", ".[]|{number,title,created_at}")
ask = [(W, i) for i in issues.values() if i["state"] == "open" and "needs-human" in i["labels"]] + [(W, p) for p in pulls if p["state"] == "open" and "needs-human" in p["labels"]] + [(B, i) for i in board]
open_issues = [i for i in issues.values() if i["state"] == "open"]
bugs = {i["number"] for i in open_issues if "bug" in i["labels"]}
link = lambda p: {int(x) for x in re.findall(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):? #(\d+)\b", p["body"])}
is_bug = lambda p: "error-fix" in p["labels"] or bool(link(p) & bugs)
main = [p for p in ready if p["base"] == "main"]
done = set().union(*map(link, main)) if main else set()
work = [i for i in open_issues if "building" in i["labels"] and i["number"] not in done]
used_bugs = sum(map(is_bug, main)) + sum(i["number"] in bugs for i in work); used_features = len(main) + len(work) - used_bugs
oldest = max(ready, key=lambda p: age(p["created_at"]), default=None)
now = {"features": used_features, "bugs": used_bugs, "places": f"{used_features} features, {used_bugs} bugs",
    "oldest": f"#{oldest['number']}" if oldest else "", "oldest_h": round(age(oldest["created_at"]), 1) if oldest else None,
    "blocked": sum("agent-ready" in i["labels"] and bool(i["blocked"]) for i in open_issues), "open_ready": len(ready), "stuck": len(stuck), "needs_you": len(ask), "building": sum("building" in i["labels"] for i in open_issues),
    "waiting": sum("agent-ready" in i["labels"] for i in open_issues), "stop_all": sum("stop-all" in i["labels"] for i in open_issues)}
summary = [{"window": w, **window(0, h), **{f"{k}_before": v for k, v in window(h, 2 * h).items()}, **health(0, h), **({f"{k}_before": v for k, v in health(h, 2 * h).items()} if h == 24 else {}),
    "compared": "yes" if age(min(p["created_at"] for p in pulls)) >= 2 * h else "no", **now} for w, h in (("24h", 24), ("7d", 168))]

start = min(at(p["created_at"]) for p in pulls).astimezone(TZ).date(); today = NOW.astimezone(TZ).date(); daily = []
d = max(start, today - timedelta(days=29))
while d <= today:
    k = d.isoformat(); m = [p for p in prs if p["day"] == k]; f = [p for p in m if p["factory"] == "yes"]
    merged = sum(bool(p["merged_at"]) and day(p["merged_at"]) == k for p in pulls)
    daily.append({"day": k, "merged": merged, "factory": len(f), "other": merged - len(f), "opened": sum(day(p["created_at"]) == k for p in pulls),
        "open_to_merge_h": mid([p["open_to_merge_h"] for p in f]), "rounds": mean([p["rounds"] for p in f]), "hand_per_pr": mean([p["hand"] for p in f])})
    d += timedelta(days=1)

todo = [{"kind": "Needs you", "item": f"#{i['number']}" + (" (board)" if r == B else ""), "title": i["title"], "url": f"https://github.com/{r}/issues/{i['number']}", "hours": round(age(i["created_at"]), 1)} for r, i in ask]
todo += [{"kind": "Stuck", "item": f"#{p['number']}", "title": p["title"], "url": f"https://github.com/{W}/pull/{p['number']}", "hours": round(age(by[f"#{p['number']}"]["last"]), 1)} for p in stuck]

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True); code = Path(__file__).read_text()
meta = [{"label": "scorecard.py", "value": code, "type": "code", "lang": "python"}, {"label": "Read from", "value": f"GitHub: {W}, {B}"}, {"label": "Counted at", "value": NOW.isoformat(timespec="seconds")}]
for name, r in (("summary", summary), ("daily", daily), ("prs", sorted(prs, key=lambda p: -int(p["pr"][1:]))), ("todo", todo)):
    (out / f"{name}.json").write_text(json.dumps({"rows": r, "meta": meta}))
print(json.dumps({"at": NOW.isoformat(timespec="seconds"), "24h": summary[0], "7d": summary[1], "todo": todo}, indent=1))
