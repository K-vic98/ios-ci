# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

"""Review declarations emitted by the compiler, including cross-module extensions."""
import argparse
import difflib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("Platea", "PlateaSwiftUI", "PlateaPaging")
BASELINE = ROOT / "Documentation" / "PublicAPI.txt"
if not BASELINE.exists():
    BASELINE = ROOT / "ci" / "PublicAPI.txt"
TARGETS = {"ios": "iphoneos", "tvos": "appletvos"}


def extract(platform, folder):
    sdk = TARGETS[platform]
    products = ROOT / ".build" / ("build-" + platform) / "Build" / "Products" / ("Release-" + sdk)
    path = subprocess.check_output(["xcrun", "--sdk", sdk, "--show-sdk-path"], text=True).strip()
    folder.mkdir()
    for module in MODULES:
        if not (products / (module + ".swiftmodule")).is_dir():
            sys.exit(f"Build {platform} first with bash ci/check.sh build-{platform}")
        subprocess.run([
            "xcrun", "swift-symbolgraph-extract", "-module-name", module,
            "-target", f"arm64-apple-{platform}16.0", "-sdk", path, "-I", str(products),
            "-minimum-access-level", "public", "-skip-synthesized-members",
            "-output-dir", str(folder)
        ], check=True)


def availability(symbol):
    # Preserve new availability keys and messages as emitted by the pinned compiler.
    constraints = sorted(json.dumps(item, sort_keys=True, separators=(",", ":"))
                         for item in symbol.get("availability", []))
    return " | availability " + ", ".join(constraints) if constraints else ""


def inventory(folder):
    lines = set()
    for module in MODULES:
        files = [folder / (module + ".symbols.json"), *sorted(folder.glob(module + "@*.symbols.json"))]
        for file in files:
            graph = json.loads(file.read_text())
            names = {}
            for symbol in graph["symbols"]:
                name = ".".join(symbol["pathComponents"])
                names[symbol["identifier"]["precise"]] = name
                if not any(line["text"].strip() for line in symbol.get("docComment", {}).get("lines", [])):
                    sys.exit(f"Missing documentation in {module}.{name}")
                declaration = "".join(f["spelling"] for f in symbol["declarationFragments"])
                lines.add(f"{module}.{name} | {symbol['accessLevel']} {declaration}{availability(symbol)}")
            for edge in graph["relationships"]:
                if edge["kind"] not in ("conformsTo", "inheritsFrom") or edge["source"] not in names:
                    continue
                target = edge.get("targetFallback") or names.get(edge["target"], edge["target"])
                lines.add(f"{module}.{names[edge['source']]} | {edge['kind']} {target}")
    if not lines:
        sys.exit("Empty public symbol graph")
    return lines


def render(root):
    ios = inventory(root / "ios")
    tv = inventory(root / "tvos")
    sections = (("iOS and tvOS", ios & tv), ("iOS only", ios - tv), ("tvOS only", tv - ios))
    return "\n".join(f"[{title}]\n" + "\n".join(sorted(items)) + "\n" for title, items in sections)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--record", action="store_true", help="Replace the local review baseline")
    parser.add_argument("--report", action="store_true", help="Emit the inventory without comparing toolchains")
    options = parser.parse_args()
    if options.record and options.report:
        parser.error("Choose either --record or --report")
    with tempfile.TemporaryDirectory() as work:
        for platform in TARGETS:
            extract(platform, Path(work) / platform)
        current = render(Path(work))
    report = ROOT / "reports" / "PublicAPI.txt"
    report.parent.mkdir(exist_ok=True)
    report.write_text(current)
    if options.record:
        BASELINE.write_text(current)
    elif not options.report:
        previous = BASELINE.read_text()
        if previous != current:
            sys.stdout.writelines(difflib.unified_diff(previous.splitlines(True), current.splitlines(True),
                                                       fromfile="reviewed", tofile="current"))
            sys.exit("Review the API diff and update the migration guide before recording a new baseline.")
    print("Public declarations and docs verified for", ", ".join(MODULES))


if __name__ == "__main__":
    main()
