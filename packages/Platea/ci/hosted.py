# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

"""Check the current xcresult and export only the UI files linked by this app."""
import json
import os
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
import subprocess
import sys

from verify import SWIFTUI, UIKIT, coverage, swift_sources


def cases(nodes):
    for node in nodes:
        if node["nodeType"] == "Test Case":
            yield node
        yield from cases(node.get("children", []))


def check_journeys(tests):
    """Xcode counts a parameterized test only once, even if a combination is missing."""
    expected = {"false, false", "false, true", "true, false", "true, true"}
    name = "MarketAccessibilityTests/textAndAppearance(largeText:dark:)"
    matrix = [test for test in tests if test.get("nodeIdentifier") == name]
    if len(matrix) != 1:
        sys.exit("Missing or duplicate shop appearance test")
    runs = [child for child in matrix[0].get("children", []) if child["nodeType"] == "Arguments"]
    if (len(runs) != len(expected) or {run["name"] for run in runs} != expected
            or any(run.get("result") != "Passed" for run in runs)):
        sys.exit("Expected all four shop appearance and Dynamic Type combinations to pass")


def verify(summary, tree, targets):
    count = summary["passedTests"]
    if (summary["result"] != "Passed" or count < 1 or count != summary["totalTestCount"]
            or summary["failedTests"] or summary["skippedTests"] or summary.get("expectedFailures", 0)):
        sys.exit("Expected a complete, nonempty test run with no failures or skips")
    warnings = summary.get("runtimeWarnings", [])
    if warnings:
        sys.exit("Xcode runtime warnings:\n" + "\n".join(item["message"] for item in warnings))
    tests = list(cases(tree["testNodes"]))
    if len(tests) != count or any(test["result"] != "Passed" for test in tests):
        sys.exit("Missing or non-passing test cases")
    if "MarketplaceUITests" in targets:
        check_journeys(tests)
    for target in targets:
        if not any(f"/{target}/" in test["nodeIdentifierURL"] for test in tests):
            sys.exit(f"No passing tests from {target}")
    print(f"{', '.join(targets)}: {count} passed")


def check_grid_coverage(counts, os_version):
    """Cap missed lines per file on the pinned Xcode build. Never round percentages."""
    major = int(os_version.split(".")[0])
    limits = {
        "GridEnvironment.swift": 2 if major >= 26 else 30,  # Mutually exclusive UIKit APIs.
        # UIKit delivers the focus update to the grid on tvOS.
        "PlateaGridView+Interaction.swift": 3,
        "GridCarouselCell.swift": 1,  # Invalid data source call before configuration.
        "RailDriver.swift": 1,  # Same invariant for horizontal rails.
    }
    for path, lines in counts.items():
        name = Path(path).name
        missed = lines["count"] - lines["covered"]
        limit = limits.get(name, 0)
        if missed > limit:
            sys.exit(f"{name} on iOS {os_version}: {missed} uncovered lines, maximum {limit}")


def main(action, scheme, result, derived, *targets):
    def read(kind):
        return json.loads(subprocess.check_output([
            "xcrun", "xcresulttool", "get", "test-results", kind, "--path", result
        ]))

    output = Path("reports") / action
    output.mkdir(parents=True, exist_ok=True)
    # Export before validation, also for failed or incomplete runs.
    parser = shutil.which("xcresultparser")
    export_error = None
    if parser:
        try:
            data = subprocess.check_output([parser, "-o", "junit", result])
            if not list(ET.fromstring(data).iter("testcase")):
                raise ValueError("Empty JUnit report")
            (output / f"{scheme}.xml").write_bytes(data)
        except (subprocess.CalledProcessError, ET.ParseError, ValueError) as error:
            export_error = error
            print(f"JUnit export failed for {scheme}: {error}", file=sys.stderr)
    elif os.getenv("GITHUB_ACTIONS"):
        export_error = "Missing xcresultparser"
    summary = read("summary")
    (output / f"{scheme}.json").write_text(json.dumps(summary, indent=2))
    tree = read("tests")
    (output / f"{scheme}-tests.json").write_text(json.dumps(tree, indent=2))
    verify(summary, tree, targets)
    if export_error:
        sys.exit(str(export_error))
    if action != "test-ios":
        return
    device, = tree["devices"]
    build = Path(derived) / "Build"
    profile = build / "ProfileData" / device["deviceId"] / "Coverage.profdata"
    if profile.stat().st_mtime < summary["startTime"]:
        sys.exit("Coverage profile predates this run")
    app = build / "Products" / "Debug-iphonesimulator" / (scheme + ".app")
    binary = app / (scheme + ".debug.dylib")
    command = ["xcrun", "llvm-cov", "export", "-summary-only", binary if binary.exists() else app / scheme,
               "-instr-profile", profile]
    # Xcode can link the package statically or embed it as separate frameworks.
    for framework in sorted((app / "Frameworks").glob("Platea*.framework")):
        command.extend(["-object", framework / framework.stem])
    data = subprocess.check_output(command)
    sources = swift_sources(UIKIT)
    if scheme == "BeansSwiftUI":
        sources.update(swift_sources(SWIFTUI))
    counts = coverage(json.loads(data), sources, exact=False)
    (output / f"{scheme}-coverage.json").write_text(json.dumps(counts, indent=2))
    if scheme == "BeansSwiftUI":
        check_grid_coverage(counts, device["osVersion"])


if __name__ == "__main__":
    main(*sys.argv[1:])
