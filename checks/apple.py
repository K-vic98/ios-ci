"""Shared Apple toolchain checks for profiles with no custom scripts."""
from pathlib import Path
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET


def check(cfg, action):
    swift = cfg["type"] == "swift-package"
    scheme = cfg.get("scheme")
    container = cfg.get("container", "")
    project = [] if swift else ["-workspace" if container.endswith(".xcworkspace") else "-project", container]
    reports = Path("reports") / action
    reports.mkdir(parents=True)
    if action == "lint":
        subprocess.run(["swiftlint", "lint", "--strict", "--no-cache"], check=True)
        return
    if swift and action in {"build", "test", "test-swift", "isolation"}:
        compiler = os.environ["SWIFT_BIN"] if action == "test-swift" else "swift"
        cmd = [compiler, "build" if action == "build" else "test", "--scratch-path", ".build/" + action]
        if action != "build":
            cmd += ["--enable-code-coverage", "--xunit-output", reports / "junit.xml"]
        if action == "isolation":
            cmd += ["--sanitize", "thread"]
        subprocess.run(cmd + ["-Xswiftc", "-warnings-as-errors"], check=True)
        if action != "build":
            cases = [c for f in reports.glob("junit*.xml") for c in ET.parse(f).iter("testcase")]
            if not cases or any(c.find(tag) is not None for c in cases for tag in ("skipped", "failure", "error")):
                sys.exit("Expected nonempty passing tests without skips")
        return
    if action not in ("build-ios", "test-ios", "docs") or not scheme:
        sys.exit(f"{action} requires a compatible project and scheme")
    test = action == "test-ios"
    bundle = (reports / "tests.xcresult").resolve()
    destination = os.environ["IOS_DESTINATION"] if test else "generic/platform=iOS"
    args = ["xcodebuild", *project, "-scheme", scheme, "-destination", destination,
            "-derivedDataPath", ".build/" + action, "SWIFT_TREAT_WARNINGS_AS_ERRORS=YES"]
    if test:
        args += ["-parallel-testing-enabled", "NO", "-resultBundlePath", bundle, "test"]
    elif action == "docs":
        args += ["CODE_SIGNING_ALLOWED=NO", "OTHER_DOCC_FLAGS=--warnings-as-errors", "docbuild"]
    else:
        args += ["CODE_SIGNING_ALLOWED=NO", "-configuration", "Release", "build"]
    status = subprocess.run(args).returncode
    if test and bundle.is_dir():
        try:
            data = subprocess.check_output(["xcrun", "xcresulttool", "get", "test-results", "summary", "--path", bundle])
            (reports / "summary.json").write_bytes(data)
            with (reports / "junit.xml").open("wb") as out:
                subprocess.run(["xcresultparser", "-o", "junit", bundle], stdout=out, check=True)
            summary = json.loads(data)
            if not summary["passedTests"] or summary["result"] != "Passed" or summary["skippedTests"]:
                status = status or 1
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
            print(exc, file=sys.stderr)
            status = status or 1
    elif test:
        status = status or 1
    return status


if __name__ == "__main__":
    try:
        sys.exit(check(json.loads(Path(sys.argv[1]).read_text()), sys.argv[2]))
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
