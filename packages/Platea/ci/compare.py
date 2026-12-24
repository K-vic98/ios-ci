"""Compare successful pilot results in two independent SDK snapshots."""
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET


def read(path):
    return json.loads(path.read_text())


def junit(folder):
    files = sorted(folder.glob("junit*.xml"))
    return sorted((c.attrib["classname"], c.attrib["name"], c.find("skipped") is not None)
                  for f in files for c in ET.parse(f).iter("testcase"))


def coverage(folder):
    files = {}
    for unit in read(folder / "coverage.json")["data"]:
        for row in unit["files"]:
            if "/Sources/" in row["filename"]:
                files[row["filename"].split("/Sources/")[-1]] = row["summary"]["lines"]
    return files


def tests(nodes):
    for node in nodes:
        if node["nodeType"] in ("Test Case", "Arguments"):
            yield (node.get("nodeIdentifier", node["name"]), node["result"])
        yield from tests(node.get("children", []))


def simulator(root, action, scheme):
    folder = root / "reports" / action
    if read(folder / (scheme + ".json"))["result"] != "Passed":
        sys.exit(f"Failed {action} {scheme}")
    path = folder / (scheme + "-tests.json")
    if path.exists():
        tree = read(path)
    else:
        # The original CI only stored the summary. Require a unique bundle.
        bundle, = (root / ".build").glob(f"{action}.*/{scheme}.xcresult")
        tree = json.loads(subprocess.check_output(["xcrun", "xcresulttool", "get", "test-results",
                                                  "tests", "--path", bundle]))
    return sorted(tests(tree["testNodes"]))


def mutations(folder):
    data = read(folder / "mutation.json")
    if any(row["status"] != "Killed" or not row["killedBy"] for row in data["results"]):
        sys.exit("Unattributed or surviving mutation")
    return sorted(row["mutant"]["key"] for row in data["results"])


def compare(one, two):
    def same(label, a, b):
        if not a or a != b:
            sys.exit(f"Missing or different {label}")
        print(f"OK {label} ({len(a)})")

    reports = [root / "reports" for root in (one, two)]
    for name in ("xcode", "swift"):
        same(name + " tests and skips", *(junit(r / name) for r in reports))
        same(name + " per-file lines", *(coverage(r / name) for r in reports))
    same("API", *((r / "PublicAPI.txt").read_text().splitlines() for r in reports))
    for product in ["Platea", "PlateaPaging", "PlateaSwiftUI"]:
        same(product + " DocC pages", *(sorted(str(p.relative_to(r)) for p in
            (r / (product + ".doccarchive") / "data").rglob("*.json")) for r in reports))
    same("mutation identities", *(mutations(r) for r in reports))
    for action in ("test-ios", "isolation-ios", "test-accessibility", "test-tvos"):
        for scheme in (["BeansTV"] if action == "test-tvos" else ["Marketplace", "BeansSwiftUI"]):
            same(action + " " + scheme, *(simulator(root, action, scheme) for root in (one, two)))
            if action == "test-ios":
                same(scheme + " lines", *(read(r / action / (scheme + "-coverage.json")) for r in reports))


if __name__ == "__main__":
    compare(*(Path(arg) for arg in sys.argv[1:]))
