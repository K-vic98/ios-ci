"""Read a revision-bound reply from the repository owner. No credentials for the private repo."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from hosted_run import plan
from profiles import load, require

REPO = "K-vic98/Platea"
OWNER = 58315363
REPO_ID = 1506422177
PROTOCOL = "platea-mac-v1"


def eligible(env, event):
    pr = event.get("pull_request") or {}
    return (env.get("GITHUB_EVENT_NAME") == "pull_request" and env.get("GITHUB_REPOSITORY") == REPO
            and env.get("GITHUB_ACTOR_ID") == str(OWNER) and env.get("GITHUB_TRIGGERING_ACTOR") == "K-vic98"
            and pr.get("user", {}).get("id") == OWNER
            and all((pr.get(side, {}).get("repo") or {}).get("id") == REPO_ID for side in ("base", "head")))


def request(number, run, attempt, merge, checks):
    require(all(type(x) is int and x > 0 for x in (number, run, attempt)), "Bad request ID")
    require(all(re.fullmatch("[0-9a-f]{40}", x) for x in (merge, checks)), "Bad revision")
    return f"{PROTOCOL} {number} {run} {attempt} {merge} {checks}"


def suites(cfg, pr):
    rows = plan(cfg, "pull_request", base=pr["base"]["ref"], head=pr["head"]["ref"])["include"]
    return ["package", "mutation"] + (["extended"] if any(r["suite"] == "extended" for r in rows) else [])


def read_reply(items, key, merge, comment=None):
    for item in items:
        if ((item.get("user") or {}).get("id") != OWNER or item.get("commit_id") != merge
                or (comment and item.get("id") != comment)):
            continue
        first = (item.get("body") or "").split("\n", 1)[0]
        if first.startswith(f"<!-- {key} ") and first.endswith(" -->"):
            return item["id"], json.loads(first[len(key)+6:-4])
    return None, None


def comments(merge):
    """Fetch every page, including the last reservation on a frequently retried commit."""
    url = f"repos/{REPO}/commits/{merge}/comments?per_page=100"
    pages = subprocess.check_output(["gh", "api", url, "--paginate", "--slurp"], text=True, timeout=30)
    return (item for page in json.loads(pages) for item in page)


def poll(key, merge, comment=None):
    deadline = time.monotonic() + (90 * 60 if comment else 65)
    while True:
        final = time.monotonic() >= deadline
        try:
            if comment:
                url = f"repos/{REPO}/comments/{comment}"
                items = [json.loads(subprocess.check_output(["gh", "api", url], text=True, timeout=15))]
            else:
                items = comments(merge)
            ident, reply = read_reply(items, key, merge, comment)
            if reply and (not comment or reply["state"] != "running"):
                return ident, reply
        except subprocess.SubprocessError:
            print("Could not read the Mac result. Retrying.", flush=True)
        if final:
            break
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(10 if comment else 5, remaining))
    if comment:
        raise TimeoutError("The Mac claimed this run but did not finish. Check the Mac and re-run all jobs.")
    return None, None


def verify(reply, expected):
    require(reply["state"] in ("success", "failure"), "Unexpected build state")
    require(isinstance(reply["suites"], dict) and reply["suites"].keys() == set(expected), "Wrong Mac suites")
    for value in reply["suites"].values():
        require(value in ("success", "failure"), "Invalid suite status")
    require((reply["state"] == "success") == all(x == "success" for x in reply["suites"].values()),
            "Inconsistent build result")


def main():
    env = os.environ
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())
    require(eligible(env, event), "Not an owner pull request")
    merge = env["GITHUB_SHA"]
    attempt = int(env["GITHUB_RUN_ATTEMPT"])
    cfg = load("Platea")
    expected = suites(cfg, event["pull_request"])
    waiting = sys.argv[1] == "wait"
    if waiting:
        attempt, comment = map(int, env["CLAIM"].split("-"))
    key = request(event["number"], int(env["GITHUB_RUN_ID"]), attempt, merge, env["CHECKS_SHA"])
    with open(env["GITHUB_OUTPUT"], "a") as out:
        if not waiting:
            ident, reply = poll(key, merge)
            if ident:
                require(reply["state"] in ("running", "success", "failure"), "Invalid Mac claim")
                print(f"claim={attempt}-{int(ident)}", file=out)
                print("Owner Mac accepted " + ", ".join(expected))
            else:
                print("No Mac claimed this revision. Running the full hosted matrix.")
            return
        _, reply = poll(key, merge, comment)
        verify(reply, expected)
        with open(env["GITHUB_STEP_SUMMARY"], "a") as summary:
            print("### Mac mini\n", file=summary)
            for name, result in reply["suites"].items():
                print(f"- {name} — {result}", file=summary)
        for name in ("package", "extended"):
            if name in expected:
                data = {"rows": reply.get("rows", {}).get(name, []), "artifact": 0}
                print(f"{name}=" + json.dumps(data, allow_nan=False), file=out)
        print("mutation=" + reply["suites"]["mutation"], file=out)
        if reply["state"] != "success":
            sys.exit("Mac mini checks failed")


if __name__ == "__main__":
    main()
