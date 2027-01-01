"""Pass numbers from read-only test jobs to an isolated PR comment job."""
import importlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "checks")]
from hosted_run import plan
from profiles import load

MARKER = "<!-- ios-ci:test-report -->"
BOT = "github-actions[bot]"
MISSING = {"No runner assigned", "Step not started", "Scheme not started", "No JUnit file", "No Xcode summary",
           "No tests", "No tests started", "Invalid report", "Report unavailable"}


def suites(cfg, job):
    if (cfg["directory"] / "ci/summary.py").is_file():
        profile = importlib.import_module(f"packages.{cfg['name']}.ci.summary")
        return profile.JOBS.get(job, []), profile.counts
    labels = {"test": "SwiftPM", "test-ios": cfg.get("scheme", "iOS"),
              "test-swift": "Swift.org", "isolation": "Thread Sanitizer"}
    return [(key, labels[key]) for key in cfg["suites"][job] if key in labels], junit


def junit(folder, _name):
    if not folder.exists():
        return "Step not started"
    files = sorted(folder.glob("junit*.xml"))
    if not files:
        return "No JUnit file"
    cases = [case for path in files for case in ET.parse(path).iter("testcase")]
    if not cases:
        return "No tests"
    skipped = sum(case.find("skipped") is not None for case in cases)
    failed = sum(any(case.find(t) is not None for t in ("failure", "error")) for case in cases)
    return len(cases), len(cases) - skipped - failed, skipped, failed, sum(float(c.get("time", 0)) for c in cases)


def validate(row):
    if isinstance(row, str) and row in MISSING:
        return row
    if isinstance(row, (list, tuple)) and len(row) == 5:
        total, passed, skipped, failed, seconds = row
        if (all(type(n) is int and 0 <= n <= 10**8 for n in row[:4])
                and total == passed + skipped + failed and total > 0
                and type(seconds) in (int, float) and 0 <= seconds < 10**8 and math.isfinite(seconds)):
            return row
    return "Invalid report"


def collect(cfg, job, folder, artifact):
    labels, counts = suites(cfg, job)
    rows = []
    for action, name in labels:
        try:
            rows.append(validate(counts(folder / action, name)))
        except (OSError, KeyError, ET.ParseError, ValueError, TypeError, AttributeError):
            rows.append("Invalid report")
    return json.dumps({"rows": rows, "artifact": int(artifact or 0)}, allow_nan=False)


def render(cfg, pr, run, outputs, result):
    url = f"https://github.com/{cfg['repository']}/actions/runs/{int(run)}"
    status = {"success": "passed ✅", "failure": "failed ❌"}.get(result, "incomplete")
    if outputs.get("docs_only") == "true":
        return (f"{MARKER}\n### Documentation checks for `{pr['head']['sha'][:7]}`\n\n"
                f"[Whitespace and local links]({url}) — CI {status}. No Swift tests scheduled.")
    lines = [MARKER, f"### Test report · `{pr['head']['sha'][:7]}`", "",
             "| Suite | Tests | Passed ✅ | Skipped | Failed | Time | Report |",
             "| :--- | ---: | ---: | ---: | ---: | ---: | :--- |"]
    if outputs.get("mac") == "true":
        mutation = {"success": "passed", "failure": "failed"}.get(outputs.get("mutation"), "incomplete")
        lines[2:2] = ["", f"Mac mini · Mutation tests {mutation} · Xcode 16 on GitHub Actions"]
    jobs = plan(cfg, "pull_request", base=pr["base"]["ref"], head=pr["head"]["ref"])
    for item in jobs["include"]:
        job = item["suite"]
        if job not in ("package", "extended"):
            continue
        labels, _ = suites(cfg, job)
        # Only numbers and fixed status strings can cross the job boundary.
        try:
            data = json.loads(outputs.get(job) or "{}")
            rows, artifact = data["rows"], data["artifact"]
            if not isinstance(rows, list) or len(rows) != len(labels):
                raise ValueError("Unexpected report shape")
        except (KeyError, TypeError, ValueError, RecursionError):
            rows, artifact = ["Report unavailable"] * len(labels), 0
        link = (f"[Download]({url}/artifacts/{artifact})" if type(artifact) is int
                and 0 < artifact < 10**20 else f"[Log]({url})")
        for (action, name), row in zip(labels, rows):
            values = validate(row)
            if isinstance(values, str):
                fields = f"— | — | — | — | — | {values}"
            else:
                total, passed, skipped, failed, seconds = values
                minutes, seconds = divmod(round(seconds, 2), 60)
                duration = (f"{int(minutes)}m " if minutes else "") + f"{seconds:.2f}s"
                fields = f"{total} | {passed} | {skipped} | {failed} | {duration} | {link}"
            lines.append(f"| {name} ({action}) | {fields} |")
    lines.extend(["", f"[View test report]({url}) · CI {status}"])
    return "\n".join(lines)


def api(path, *args):
    return json.loads(subprocess.check_output(["gh", "api", path, *args], text=True))


def publish(cfg, event, body):
    repo = cfg["repository"]
    pr = event["pull_request"]
    if pr["head"]["repo"]["full_name"] != repo or pr["user"]["login"] == "dependabot[bot]":
        return
    number = int(event["number"])
    root = f"repos/{repo}"
    pages = api(f"{root}/issues/{number}/comments?per_page=100", "--paginate", "--slurp")
    previous = next((c for page in pages for c in page if c["user"]["login"] == BOT
                     and c["body"].startswith(MARKER)), None)
    live = api(f"{root}/pulls/{number}")
    if live["state"] != "open" or any(live[k]["sha"] != pr[k]["sha"] for k in ("head", "base")):
        print("Skipping closed or outdated pull request")
        return
    if previous:
        if previous["body"] != body:
            api(f"{root}/issues/comments/{previous['id']}", "-X", "PATCH", "-f", f"body={body}")
    else:
        api(f"{root}/issues/{number}/comments", "-X", "POST", "-f", f"body={body}")


if __name__ == "__main__":
    env = os.environ
    config = load(env["GITHUB_REPOSITORY"].split("/")[1])
    if config["repository"] != env["GITHUB_REPOSITORY"] or env["GITHUB_EVENT_NAME"] != "pull_request":
        sys.exit("Expected a registered pull request repository")
    if sys.argv[1] == "collect":
        job = env["SUITE"]
        value = collect(config, job, Path("sdk/reports"), env.get("ARTIFACT_ID"))
        with open(env["GITHUB_OUTPUT"], "a") as out:
            print(f"{job}={value}", file=out)
    elif sys.argv[1] == "publish":
        event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())
        body = render(config, event["pull_request"], env["GITHUB_RUN_ID"],
                      json.loads(env["TEST_OUTPUTS"]), env["VERIFY_RESULT"])
        publish(config, event, body)
