from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from documentation import check, code, eligible, git, select


class DocumentationTests(unittest.TestCase):
    def test_limited_to_feature_and_bugfix_prs_to_develop(self):
        for head in ["feature/badge", "bugfix/typo"]:
            self.assertTrue(eligible("pull_request", "develop", head))
        for head in ["release/0.1.1", "hotfix/safety", "main", "unknown"]:
            self.assertFalse(eligible("pull_request", "develop", head))
        self.assertFalse(eligible("pull_request", "main", "feature/docs"))
        for event in ["push", "workflow_dispatch", "schedule", "pull_request_target"]:
            self.assertFalse(eligible(event, "develop", "feature/typo"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        env = patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        git(self.repo, "init", "-b", "develop")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test@example.com")
        self.readme = self.repo / "README.md"
        self.start = "# Project\n\n```swift\nlet x = 1\n```\n"
        self.readme.write_text(self.start)
        (self.repo / "Code.swift").write_text("let a = 1\n")
        (self.repo / "file 1.md").write_text("Text\n")
        self.base = self.commit()
        git(self.repo, "switch", "-c", "feature/docs")

    def commit(self):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "test")
        return git(self.repo, "rev-parse", "HEAD").decode().strip()

    def merge(self):
        self.head = self.commit()
        git(self.repo, "switch", "develop")
        git(self.repo, "merge", "--no-ff", "-m", "merge", self.head)
        self.merge_sha = git(self.repo, "rev-parse", "HEAD").decode().strip()
        return select(self.repo, ["README.md"], self.base, self.head, self.merge_sha)

    def test_real_shallow_merge_and_badges(self):
        self.readme.write_text(self.start + "[![build](https://img.badge/a)](file%201.md#intro)\n")
        docs = self.merge()
        self.assertEqual(docs, {"README.md": self.readme.read_text()})
        check(self.repo, docs, self.base, self.merge_sha)
        with tempfile.TemporaryDirectory() as dest:
            git(self.repo, "clone", "--depth=2", self.repo.as_uri(), dest)
            self.assertEqual(select(dest, ["README.md"], self.base, self.head, self.merge_sha), docs)
            self.assertFalse(select(dest, [], self.base, self.head, self.merge_sha))
            self.assertFalse(select(dest, ["README.md"], self.head, self.base, self.merge_sha))
            self.assertFalse(select(dest, ["README.md"], self.base, self.head, self.head))

    def test_code_changes_require_macos(self):
        self.readme.write_text(self.start.replace("1", "2"))
        self.assertFalse(self.merge())
        self.assertNotEqual(code("~~~swift\nx\n~~~\n"), code("~~~swift\ny\n~~~\n"))
        with self.assertRaises(ValueError):
            code("```swift\nlet a = 1\n")

    def test_mixed_edits_never_skip_apple_jobs(self):
        self.readme.write_text(self.start + "Prose\n")
        (self.repo / "Code.swift").write_text("let a = 2\n")
        self.assertFalse(self.merge())

    def test_symlink_and_deletion_use_macos(self):
        self.readme.unlink()
        self.readme.symlink_to("file 1.md")
        self.assertFalse(self.merge())

    def test_move_to_unknown_path(self):
        self.readme.rename(self.repo / "new.md")
        self.assertFalse(self.merge())

    def test_missing_link_and_whitespace_fail(self):
        self.readme.write_text(self.start + "Change\n")
        docs = self.merge()
        for text in ("", "[missing](file.md)", '<img src="../outside.gif">'):
            with self.assertRaises(ValueError):
                check(self.repo, {"README.md": text}, self.base, self.merge_sha)
        self.readme.write_text("Text   \n")
        with self.assertRaises(subprocess.CalledProcessError):
            check(self.repo, docs, self.base, self.commit())
