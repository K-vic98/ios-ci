"""Project metadata loaded from the checks repository, never the PR."""
import json
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "packages"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
ACTIONS = {"build", "test", "test-swift", "build-ios", "test-ios", "docs", "lint", "isolation"}
DEFAULTS = {"xcode": "27.3", "build": "27C47"}


def output(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(name):
    require(ID.fullmatch(name), "Invalid project ID")
    directory = REGISTRY / name
    require(directory.is_dir() and directory.resolve() == directory and directory.resolve().name == name,
            "Unknown project")
    cfg = json.loads((directory / "project.json").read_text())
    require(cfg["repository"] == "K-vic98/" + name, "Expected the owner's matching GitHub repository")
    require(cfg["type"] in ("swift-package", "xcode"), "Unsupported project type")
    if cfg["type"] == "xcode":
        require(ID.fullmatch(cfg["scheme"].replace(" ", "_")), "Invalid scheme")
        require(ID.fullmatch(cfg["container"].replace(" ", "_")) and
                cfg["container"].endswith((".xcworkspace", ".xcodeproj")), "Invalid Xcode container")
    require(isinstance(cfg["suites"], dict) and "package" in cfg["suites"], "Missing package suite")
    for suite, actions in cfg["suites"].items():
        require(ID.fullmatch(suite) and isinstance(actions, list) and actions, "Invalid suite")
        for action in actions:
            require(ID.fullmatch(action) and ((directory / "ci/check.sh").exists() or action in ACTIONS),
                    "Unknown check")
    return {**DEFAULTS, **cfg, "name": name, "directory": directory}


def overlay(cfg, dest):
    for name in ("ci", "reports", ".xcode-version"):
        if (dest / name).is_symlink():
            raise ValueError("Refusing a symlink in the staging area")
    if (dest / "ci").exists() and any(path.is_symlink() for path in (dest / "ci").rglob("*")):
        raise ValueError("Refusing links inside ci")
    profile = cfg["directory"]
    if (profile / "ci/check.sh").exists():
        # Preserve reviewed product data alongside the trusted project checks.
        shutil.copytree(profile / "ci", dest / "ci", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(profile / "tests", dest / "ci/tests", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(profile / "tools.env", dest / "ci/tools.env")
        (dest / ".xcode-version").write_text(cfg["xcode"] + "\n")
    (dest / "reports").mkdir()
