# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

"""Validate test results and export line counts for the library sources."""
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

CORE = Path("Sources/Platea/Core")
UIKIT = Path("Sources/Platea/UIKit")
PAGING = Path("Sources/PlateaPaging")
SWIFTUI = Path("Sources/PlateaSwiftUI")

# LLVM can omit declarations and constants that have no instrumented lines.
# If an entry does appear in the report, check its counts like any other file.
CORE_DECLARATIONS = {
    CORE / "Impressions/GridImpression.swift",
    CORE / "Impressions/ImpressionMeter+Placement.swift",
    CORE / "Layout/GridGeometry.swift",
    CORE / "Layout/GridRailScrolling.swift",
    CORE / "Models/GridError.swift",
}
UI_DECLARATIONS = {
    UIKIT / "Controller/GridSelection.swift",
    UIKIT / "Environment/GridObservation.swift",
    UIKIT / "Environment/TypedObservation.swift",
    UIKIT / "Layout/GridLayoutContext.swift",
    UIKIT / "Layout/GridLayouts+Boundary.swift",
    UIKIT / "Prefetching/GridPaginationHints+Boundary.swift",
    UIKIT / "Prefetching/GridPaginationTrigger.swift",
    UIKIT / "Prefetching/GridPrefetchContext.swift",
    UIKIT / "Transitions/GridTransitionSourceProviding.swift",
}
SUITES = {"PlateaTests", "ImpressionTests", "PageStateTests", "SectionStateTests", "SectionLoadingTests", "MarketTests"}


def swift_sources(root):
    files = set(root.rglob("*.swift"))
    if not files:
        sys.exit(f"No library sources under {root}")
    return files


def portable_sources():
    files = swift_sources(CORE) | swift_sources(PAGING)
    hosted = swift_sources(UIKIT) | swift_sources(SWIFTUI)
    if files | hosted != swift_sources(Path("Sources")):
        sys.exit("Unclassified library source outside the module folders")
    if not CORE_DECLARATIONS <= files or not UI_DECLARATIONS <= hosted:
        sys.exit("Stale coverage declaration list")
    return sorted(files)


def check_products(manifest):
    """Keep the two standalone products independent and paging optional for SwiftUI."""
    expected = {"Platea": [], "PlateaPaging": [], "PlateaSwiftUI": ["Platea"]}
    libraries = {p["name"]: p["targets"] for p in manifest["products"] if "library" in p["type"]}
    if libraries != {name: [name] for name in expected}:
        sys.exit(f"Unexpected SwiftPM library products: {libraries}")
    targets = {target["name"]: target for target in manifest["targets"]}
    for name, allowed in expected.items():
        dependencies = targets[name]["dependencies"]
        actual = [dep.get("byName", dep.get("target", [None]))[0] for dep in dependencies]
        if actual != allowed:
            sys.exit(f"{name} must depend on {allowed}, found {actual}")


def check_junit(output):
    cases = set()
    for xml in output.glob("junit*.xml"):
        root = ET.parse(xml)
        for suite in root.iter("testsuite"):
            if any(int(suite.get(key, 0)) for key in ("errors", "failures", "skipped")):
                sys.exit("Non-passing JUnit suite")
            if int(suite.get("tests", -1)) != len(list(suite.iter("testcase"))):
                sys.exit("Incomplete JUnit suite")
        for case in root.iter("testcase"):
            identity = (case.get("classname"), case.get("name"))
            if not all(identity) or identity in cases:
                sys.exit(f"Invalid or duplicate test: {identity}")
            if any(case.find(tag) is not None for tag in ("failure", "error", "skipped")):
                sys.exit(f"Non-passing test: {identity}")
            cases.add(identity)
    missing = SUITES - {name.split(".")[-1] for name, _ in cases}
    if missing:
        sys.exit(f"Missing test suites: {sorted(missing)}")
    print(f"{len(cases)} Swift Testing cases in JUnit")


def coverage(data, sources, *, exact):
    expected = {p.resolve() for p in sources}
    actual = {}
    for unit in data["data"]:
        for entry in unit["files"]:
            path = Path(entry["filename"]).resolve()
            if path not in expected:
                continue
            if path in actual:
                sys.exit(f"Duplicate library coverage entry: {path}")
            lines = entry["summary"]["lines"]
            count, covered = lines["count"], lines["covered"]
            if type(count) is not int or type(covered) is not int or not (count > 0 and 0 <= covered <= count):
                sys.exit(f"Invalid line coverage for {path}: {lines}")
            actual[path] = lines
    missing = expected - actual.keys() - {p.resolve() for p in CORE_DECLARATIONS | UI_DECLARATIONS}
    if not actual or missing:
        sys.exit(f"Missing library sources in coverage report: {missing}")
    total = sum(item["count"] for item in actual.values())
    covered = sum(item["covered"] for item in actual.values())
    for file in sorted(actual):
        lines = actual[file]
        print(f"{file.name}: {lines['covered']}/{lines['count']}")
    print(f"Library line coverage: {covered / total:.1%} ({covered}/{total})")
    if exact and covered != total:
        sys.exit(f"Uncovered macOS library lines: {total - covered}")
    return {str(path.relative_to(Path.cwd())): actual[path] for path in sorted(actual)}


def verify_mac(output, products, profile, compiler):
    check_products(json.loads((output / "package.json").read_text()))
    check_junit(output)
    # SwiftPM can export just one of several test bundles. Merge all bundles explicitly.
    binaries = sorted(products.glob("*.xctest/Contents/MacOS/*"))
    if not binaries:
        sys.exit("No macOS test binaries found")
    tool = Path(compiler).with_name("llvm-cov")
    if not tool.exists():
        tool = subprocess.check_output(["xcrun", "--find", "llvm-cov"], text=True).strip()
    command = [tool, "export", "-instr-profile", profile, binaries[0]]
    for binary in binaries[1:]:
        command.extend(["-object", binary])
    data = subprocess.check_output(command)
    (output / "coverage.json").write_bytes(data)
    coverage(json.loads(data), portable_sources(), exact=True)


if __name__ == "__main__":
    verify_mac(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])
