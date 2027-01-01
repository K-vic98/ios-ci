"""Manage profile checks on hosted machines. No local-runner inputs or approvals."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "checks"))
from profiles import load, overlay


def plan(cfg, event, ref="", base="", head="", claimed=False):
    release = ("release/", "hotfix/")
    extended = (
        event in ("schedule", "workflow_dispatch")
        or (event == "push" and ref.startswith(tuple("refs/heads/" + name for name in release)))
        or (event == "pull_request" and (base == "main" or base.startswith(release) or head.startswith(release)))
    )
    rows = []
    for name in cfg["suites"]:
        if name == "mutation" or (name == "extended" and not extended):
            continue
        minimum = name == "minimum"
        if claimed and not minimum:
            continue
        # Every profile has a package suite. Mutation gets its own clean tree on that machine.
        mutation = name == "package" and "mutation" in cfg["suites"]
        timeout = 75 if name == "extended" else (90 if mutation else 45)
        rows.append(dict(suite=name, runner="macos-15" if minimum else "xcode-27",
                         xcode="16.0" if minimum else cfg["xcode"], timeout=timeout, mutation=mutation))
    return {"include": rows}


def run(cfg, suite):
    sdk = Path.cwd()
    custom = (cfg["directory"] / "ci/check.sh").exists()
    actions = cfg["suites"][suite]
    overlay(cfg, sdk)
    info = dict(repository=cfg["repository"], suite=suite, sha=os.environ["GITHUB_SHA"],
                checks=os.environ["CHECKS_SHA"], xcode=subprocess.check_output(["xcodebuild", "-version"], text=True),
                swift=subprocess.check_output(["swift", "--version"], text=True), results={})
    for platform, destination in cfg.get("hosted_destinations", cfg.get("destinations", {})).items():
        os.environ[platform.upper() + "_DESTINATION"] = destination
    info["destinations"] = {k: v for k, v in os.environ.items() if k.endswith("_DESTINATION")}
    if suite != "minimum" and not info["xcode"].strip() == f"Xcode {cfg['xcode']}\nBuild version {cfg['build']}":
        sys.exit("Unexpected Xcode build")
    for action in actions:
        start = time.monotonic()
        cmd = (["bash", "ci/check.sh", action] if custom else
               [sys.executable, ROOT / "checks/apple.py", cfg["directory"] / "project.json", action])
        code = subprocess.run(cmd).returncode
        info["results"][action] = dict(status=code, seconds=round(time.monotonic()-start, 2))
        Path("reports/run.json").write_text(json.dumps(info, indent=2))
        if code:
            sys.exit(code)


if __name__ == "__main__":
    project = load(os.environ["GITHUB_REPOSITORY"].split("/")[1])
    if sys.argv[1] == "plan":
        print(json.dumps(plan(project, os.environ["GITHUB_EVENT_NAME"], os.environ["GITHUB_REF"],
                              os.getenv("GITHUB_BASE_REF", ""), os.getenv("GITHUB_HEAD_REF", ""), bool(os.getenv("MAC_CLAIM")))))
    else:
        run(project, sys.argv[1])
