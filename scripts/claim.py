# claim.py REPO LABEL NUMBER   claims that issue or pull request for the agent its label starts
# claim.py REPO LABEL next     claims the next free issue, urgent ones first, then the oldest
# It answers one word: mine | taken (another agent has it) | gone (closed, or the label moved on) |
# waits (a pull request that says "Waits for #N" while #N is open) | none (nothing is free) | error
import json, os, re, subprocess, sys
from datetime import datetime, timezone
ACCOUNT = os.environ.get("FACTORY_ACCOUNT", "{{ACCOUNT}}")
WAITS = re.compile(r"^(?:Waits for|This(?: pull request)? waits for|Blocked by) #([0-9]+)", re.M)
BLOCK = re.compile(r"^\W*(?:TEST )?VERDICT: BLOCK", re.M)
def gh(*a): return subprocess.run(["gh", "api", *a], capture_output=True, text=True)
def rows(path, jq): return [json.loads(l) for l in gh("--paginate", path, "--jq", jq).stdout.splitlines() if l.strip()]
def age(t): return (datetime.now(timezone.utc) - datetime.fromisoformat(t.replace("Z", "+00:00"))).total_seconds() / 3600
def waits(repo, n, text):
    # The newest word counts: a BLOCK after the wait gives the fixer something to do.
    said = [text or ""] + [b for [b] in rows(f"repos/{repo}/issues/{n}/comments?per_page=100", f'.[]|select(.user.login=="{ACCOUNT}")|[.body]')]
    for body in reversed(said):
        if BLOCK.search(body): return None
        for other in WAITS.findall(body):
            if json.loads(gh(f"repos/{repo}/issues/{other}").stdout or "{}").get("state") == "open": return other
def claim(repo, label, n):
    i = json.loads(gh(f"repos/{repo}/issues/{n}").stdout or "{}")
    if "labels" not in i: return "error"
    l = {x["name"] for x in i["labels"]}
    if i["state"] != "open" or label not in l or "epic" in l: return "gone"
    if label == "needs-fix" and "pull_request" in i and waits(repo, n, i["body"]): return "waits"
    since = max((t for [t] in rows(f"repos/{repo}/issues/{n}/events?per_page=100", f'.[]|select(.event=="labeled" and .label.name=="{label}")|[.created_at]')), default="")
    for id, t in rows(f"repos/{repo}/issues/{n}/reactions?per_page=100", f'.[]|select(.content=="eyes" and .user.login=="{ACCOUNT}")|[.id,.created_at]'):
        if t >= since and age(t) < 1: return "taken"
        gh("-X", "DELETE", f"repos/{repo}/issues/{n}/reactions/{id}")
    r = gh("-i", "-X", "POST", f"repos/{repo}/issues/{n}/reactions", "-f", "content=eyes")
    # GitHub answers 201 to exactly one of several who ask at once, and 200 to the others.
    return "mine" if " 201 " in r.stdout[:20] else "taken" if " 200 " in r.stdout[:20] else "error"
def main(repo, label, which):
    if which != "next": return print(claim(repo, label, which), which)
    waiting = rows(f"repos/{repo}/issues?state=open&labels={label}&per_page=100", '.[]|select(.pull_request==null)|[.number,.created_at,([.labels[].name]|index("urgent")!=null)]')
    for n, *_ in sorted(waiting, key=lambda x: (not x[2], x[1])):
        got = claim(repo, label, n)
        if got in ("mine", "error"): return print(got, n)
    print("none")
if __name__ == "__main__": main(*sys.argv[1:4])
