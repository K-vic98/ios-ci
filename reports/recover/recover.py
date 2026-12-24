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


def restore(cfg, outputs, run, attempt, merge, head):
    root = f"repos/{cfg['repository']}/actions"
    path = f"{root}/runs/{int(run)}"
    jobs = pr.api(f"{path}/jobs?filter=latest&per_page=100")["jobs"]
    artifacts = pr.api(f"{path}/artifacts?per_page=100")["artifacts"]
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
                     int(env["GITHUB_RUN_ATTEMPT"]), env["GITHUB_SHA"], event["pull_request"]["head"]["sha"])
    with open(env["GITHUB_OUTPUT"], "a") as out:
        print("reports=" + json.dumps(result), file=out)
