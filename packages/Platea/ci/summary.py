# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

"""Summarize each compiler and destination separately, even after a failed step."""
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

JOBS = {
    "package": [("xcode", "Apple Swift"), ("test-ios", "Marketplace"), ("test-ios", "BeansSwiftUI")],
    "extended": [("swift", "Swift.org"), ("isolation-ios", "Marketplace"), ("isolation-ios", "BeansSwiftUI"),
                 ("test-accessibility", "Marketplace"), ("test-accessibility", "BeansSwiftUI"),
                 ("test-tvos", "BeansTV")],
}


def counts(folder, name):
    if not folder.exists():
        return "Step not started"
    if folder.name in ("swift", "xcode"):
        files = sorted(folder.glob("junit*.xml"))
        if not files:
            return "No JUnit file"
        cases = [case for file in files for case in ET.parse(file).iter("testcase")]
        if not cases:
            return "No tests"
        skipped = sum(c.find("skipped") is not None for c in cases)
        failed = sum(c.find("failure") is not None or c.find("error") is not None for c in cases)
        return len(cases), len(cases) - skipped - failed, skipped, failed, sum(float(c.get("time", 0)) for c in cases)
    path = folder / f"{name}.json"
    if not path.exists():
        return "No Xcode summary" if (folder / f"{name}.started").exists() else "Scheme not started"
    # Parameterized cases can expand to multiple JUnit rows.
    data = json.loads(path.read_text())
    if not data["totalTestCount"]:
        return "No tests started"
    return (data["totalTestCount"], data["passedTests"], data["skippedTests"], data["failedTests"],
            data["finishTime"] - data["startTime"])


def summary(job, url):
    print("| Suite | Total | Passed | Skipped | Failed | Seconds | Report |")
    print("|---|---:|---:|---:|---:|---:|---|")
    for action, name in JOBS[job]:
        folder = Path("reports") / action
        try:
            result = counts(folder, name)
        except (OSError, KeyError, ET.ParseError, ValueError, TypeError):
            result = "Invalid report"
        if isinstance(result, str):
            row = f"— | — | — | — | — | {result}"
        else:
            total, passed, skipped, failed, seconds = result
            link = f"[Artifact]({url})" if url else "Artifact unavailable"
            if action not in ("swift", "xcode") and not (folder / f"{name}.xml").is_file():
                link += " (JUnit missing)"
            row = f"{total} | {passed} | {skipped} | {failed} | {seconds:.2f} | {link}"
        print(f"| {name} ({action}) | {row} |")


if __name__ == "__main__":
    summary(*sys.argv[1:])
