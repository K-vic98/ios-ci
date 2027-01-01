"""Recover a missing matrix output from this run in a read-only Linux job."""
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from reports import pr
import owner

MAX_ZIP = 64 * 1024 * 1024
MAX_FILE = 4 * 1024 * 1024


def read_counts(cfg, suite, merge, artifact_id, archive):
    # Never unpack an artifact as a tree. Copy only the expected small report files.
    with zipfile.ZipFile(io.BytesIO(archive)) as z, tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        def read(name):
            info = z.getinfo(name)
            if info.file_size > MAX_FILE or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError("Invalid report entry")
            return z.read(info)
        meta = json.loads(read("run.json"))
        if (meta["sha"], meta["suite"], meta["repository"]) != (merge, suite, cfg["repository"]):
            raise ValueError("Unexpected report provenance")
        labels, count = pr.suites(cfg, suite)
        for action, name in labels:
            dest = root / action
            if action in ("swift", "xcode") or count == pr.junit:
                paths = [p for p in z.namelist() if re.fullmatch(re.escape(action) + r"/junit[\w.-]*\.xml", p)]
                if len(paths) > 16:
                    raise ValueError("Too many reports")
            else:
                paths = [f"{action}/{name}.json", f"{action}/{name}.started"]
            if any(p.startswith(action + "/") for p in z.namelist()):
                dest.mkdir(exist_ok=True)
            for path in paths:
                if path in z.namelist():
                    (dest / Path(path).name).write_bytes(read(path))
        return pr.collect(cfg, suite, root, artifact_id)


def restore_mac(cfg, jobs, outputs, run, attempt, merge, pull):
    # A cancelled matrix member can erase all reusable workflow outputs. When only
    # minimum is retried GitHub also relabels reused jobs with the latest attempt.
    # Match the receipt to the original reservation step's actual time interval.
    if cfg["repository"] != owner.REPO:
        return
    mac = next((job for job in jobs if job["name"] == "verify / Mac mini"), {})
    if mac.get("conclusion") not in ("success", "failure"):
        return
    expected = owner.suites(cfg, pull)
    if outputs.get("mac") == "true" and all(outputs.get(suite) for suite in expected):
        return
    for job in jobs:
        if job["name"] != "verify / plan":
            continue
        for step in job.get("steps", []):
            found = re.fullmatch(r"Reserve Mac PR ([1-9][0-9]*) ([a-f0-9]{40}) ([a-f0-9]{40})", step["name"])
            if not found or found[2] != merge or step["conclusion"] != "success":
                continue
            try:
                replies = owner.comments(merge)
            except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
                print("Could not read Mac receipts. Keeping existing results.")
                return
            for item in replies:
                if not step["started_at"] <= item["created_at"] <= step["completed_at"]:
                    continue
                if (item.get("user") or {}).get("id") != owner.OWNER:
                    continue
                try:
                    number = int(item["body"].split(maxsplit=6)[4])
                    if not 0 < number <= attempt:
                        continue
                    key = owner.request(int(found[1]), run, number, merge, found[3])
                    _, data = owner.read_reply([item], key, merge)
                    if not data or data["state"] != mac["conclusion"]:
                        continue
                    owner.verify(data, expected)
                except (KeyError, IndexError, TypeError, ValueError):
                    continue
                outputs.update(mac="true", mutation=data["suites"]["mutation"])
                reports = data.get("rows")
                if isinstance(reports, dict):
                    for suite in ("package", "extended"):
                        if suite not in expected or outputs.get(suite):
                            continue
                        rows = reports.get(suite)
                        if isinstance(rows, list) and len(rows) == len(pr.suites(cfg, suite)[0]):
                            outputs[suite] = json.dumps(dict(rows=[pr.validate(row) for row in rows], artifact=0))
                return


def restore(cfg, outputs, run, attempt, merge, pull):
    head = pull["head"]["sha"]
    root = f"repos/{cfg['repository']}/actions"
    path = f"{root}/runs/{int(run)}"
    jobs = pr.api(f"{path}/jobs?filter=latest&per_page=100")["jobs"]
    artifacts = pr.api(f"{path}/artifacts?per_page=100")["artifacts"]
    restore_mac(cfg, jobs, outputs, run, attempt, merge, pull)
    for job in jobs:
        suite = job["name"].split(" / ")[-1]
        if suite not in ("package", "extended") or outputs.get(suite):
            continue
        number = job["run_attempt"]
        if not 0 < number <= attempt:
            continue
        if job["conclusion"] == "cancelled" and not job["runner_name"]:
            rows = ["No runner assigned"] * len(pr.suites(cfg, suite)[0])
            outputs[suite] = json.dumps(dict(rows=rows, artifact=0))
            continue
        for artifact in artifacts:
            origin = artifact.get("workflow_run") or {}
            if (artifact["name"] != f"{suite}-{number}" or artifact["expired"]
                    or origin.get("id") != run or origin.get("head_sha") != head
                    or not 0 < artifact["size_in_bytes"] <= MAX_ZIP):
                continue
            try:
                key = int(artifact["id"])
                archive = subprocess.check_output(["gh", "api", f"{root}/artifacts/{key}/zip",
                                                   "--allow-escape-sequences"], timeout=60)
                outputs[suite] = read_counts(cfg, suite, merge, key, archive)
            except (KeyError, TypeError, ValueError, OSError, zipfile.BadZipFile, subprocess.SubprocessError):
                print(f"Could not recover {suite} counts")
            break
    return outputs


if __name__ == "__main__":
    env = os.environ
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())
    cfg = pr.load(env["GITHUB_REPOSITORY"].split("/")[1])
    if (env["GITHUB_EVENT_NAME"] != "pull_request" or cfg["repository"] != env["GITHUB_REPOSITORY"]
            or event["pull_request"]["head"]["repo"]["full_name"] != cfg["repository"]):
        sys.exit("Expected a same-repository pull request")
    result = restore(cfg, json.loads(env["TEST_OUTPUTS"]), int(env["GITHUB_RUN_ID"]),
                     int(env["GITHUB_RUN_ATTEMPT"]), env["GITHUB_SHA"], event["pull_request"])
    with open(env["GITHUB_OUTPUT"], "a") as out:
        print("reports=" + json.dumps(result), file=out)
