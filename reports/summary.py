"""Render only the current runner's metadata and actual test reports."""
from pathlib import Path
import json
import sys
import xml.etree.ElementTree as ET


def render(folder):
    data = json.loads((folder / "run.json").read_text())
    print(f"### {data['repository']} · {data['suite']}\n")
    print(f"SDK `{data['sha']}` · checks `{data['checks']}`\n")
    print("| Check | Exit | Seconds |\n|---|---:|---:|")
    for action, row in data["results"].items():
        print(f"| {action} | {row['status']} | {row['seconds']:.2f} |")
    print()
    if (folder.parent / "ci/summary.py").is_file() and (folder / "project-summary.md").is_file():
        print((folder / "project-summary.md").read_text())
        return
    for path in sorted(folder.glob("*/*.xml")):
        cases = list(ET.parse(path).iter("testcase"))
        skipped = sum(c.find("skipped") is not None for c in cases)
        bad = sum(c.find("failure") is not None or c.find("error") is not None for c in cases)
        print(f"- {path.parent.name}/{path.name} · {len(cases)} tests, {skipped} skipped, {bad} failed")


if __name__ == "__main__":
    render(Path(sys.argv[1]))
