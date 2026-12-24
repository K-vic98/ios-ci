"""An opt-in Linux path for prose edits. Compare the complete tested merge tree."""
import json
import os
from pathlib import Path
import posixpath
import re
import subprocess
from urllib.parse import unquote, urlsplit

from profiles import load

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
LINK = re.compile(r"""\]\(<?([^\s)>]+)|<img\b[^>]*?\bsrc=["']([^"']+)""", re.I)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.PIPE)


def code(text):
    # Conservatively include every fenced block, even if it is not tagged Swift.
    lines = []
    fence = None
    for line in text.splitlines(keepends=True):
        if fence:
            lines.append(line)
            if line.strip() == fence:
                fence = None
        elif match := FENCE.match(line):
            fence = match[1]
            lines.append(line)
        elif line.startswith(("    ", "\t")):
            lines.append(line)
    if fence:
        raise ValueError("Unclosed code fence")
    return lines


def select(repo, allow, base, head, merge):
    """Only edits to existing, regular, explicitly listed Markdown files qualify."""
    if not allow or not all(re.fullmatch("[0-9a-f]{40}", sha) for sha in (base, head, merge)):
        return {}
    if git(repo, "rev-list", "--parents", "-1", "HEAD").decode().split() != [merge, base, head]:
        return {}
    raw = git(repo, "diff", "--raw", "-z", "--no-renames", "--no-ext-diff", base, merge, "--")
    parts = raw.split(b"\0")
    if len(parts) % 2 != 1 or parts[-1]:
        return {}
    docs = {}
    for meta, raw_name in zip(parts[::2], parts[1::2]):
        name = raw_name.decode()
        fields = meta.split()
        if (name not in allow or not name.endswith(".md") or len(fields) != 5 or
                fields[:2] != [b":100644", b"100644"] or fields[-1] != b"M"):
            return {}
        before, after = (git(repo, "show", f"{sha}:{name}").decode() for sha in (base, merge))
        if "\0" in after or "\0" in before or code(before) != code(after):
            return {}
        docs[name] = after
    return docs


def check(repo, docs, base, merge):
    # Resolve links against Git's tree, never the host filesystem or an external URL.
    git(repo, "diff", "--check", base, merge, "--")
    entries = set(git(repo, "ls-tree", "-r", "-t", "-z", "--name-only", merge).split(b"\0"))
    for name, text in docs.items():
        if not text.strip():
            raise ValueError(f"{name} is empty")
        for match in LINK.finditer(text):
            url = urlsplit(match[1] or match[2])
            if url.scheme or url.netloc or not url.path:
                continue
            path = unquote(url.path)
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), path))
            if target not in (".", "/") and target.lstrip("/").encode() not in entries:
                raise ValueError(f"Broken local link in {name} at line {text.count(chr(10), 0, match.start()) + 1}")


def eligible(event, base, head):
    return event == "pull_request" and base == "develop" and head.startswith(("feature/", "bugfix/"))


def main():
    env = os.environ
    repo = Path("sdk")
    docs = {}
    if eligible(env["GITHUB_EVENT_NAME"], env.get("GITHUB_BASE_REF", ""), env.get("GITHUB_HEAD_REF", "")):
        cfg = load(env["GITHUB_REPOSITORY"].split("/")[1])
        try:
            pr = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())["pull_request"]
            base = pr["base"]["sha"]
            docs = select(repo, cfg.get("prose_files", []), base, pr["head"]["sha"], env["GITHUB_SHA"])
        except (KeyError, OSError, subprocess.CalledProcessError, ValueError, TypeError):
            print("Cannot prove a prose-only change. Keeping the Apple checks.")
    with open(env["GITHUB_OUTPUT"], "a") as out:
        print("docs_only=" + ("true" if docs else "false"), file=out)
    if docs:
        check(repo, docs, base, env["GITHUB_SHA"])
        with open(env["GITHUB_STEP_SUMMARY"], "a") as out:
            print("### Documentation checks\n\nChecked whitespace and local file links. "
                  "Code examples are unchanged. No Apple jobs scheduled.\n", file=out)
            for name in sorted(docs):
                print(f"- `{name}`", file=out)


if __name__ == "__main__":
    main()
