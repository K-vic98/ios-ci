"""Create a portable project profile."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'checks'))
from profiles import ID, REGISTRY, require, load

parser = argparse.ArgumentParser()
parser.add_argument("project")
parser.add_argument("--container", help="Root-level .xcodeproj or .xcworkspace")
parser.add_argument("--scheme", help="Shared scheme for Xcode builds")
args = parser.parse_args()
require(ID.fullmatch(args.project), "Expected a repository name")
cfg = dict(repository="K-vic98/" + args.project, type="swift-package", suites={"package": ["build", "test"]})
if args.scheme:
    cfg["scheme"] = args.scheme
    cfg["suites"]["extended"] = ["build-ios", "docs"]
if args.container:
    require(args.scheme, "Pass --scheme with --container")
    cfg.update(type="xcode", container=args.container, suites={"package": ["build-ios", "test-ios"]},
               destinations={"ios": "platform=iOS Simulator,name=iPhone 17,OS=27.3"})
path = REGISTRY / args.project
path.mkdir()
(path / "project.json").write_text(json.dumps(cfg, indent=2) + "\n")
load(args.project)
print(f"Created {path}. Review the generated configuration before committing.")
