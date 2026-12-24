from pathlib import Path
import tarfile
import tempfile
import unittest
from archive import pack
from hosted_run import plan
from profiles import load


class Portable(unittest.TestCase):
    def test_private_files_are_absent(self):
        root = Path(__file__).resolve().parents[1]
        for path in ("runners", "review", "approved.txt", ".env"):
            self.assertFalse(any(root.rglob(path)))

    def test_compress_docc(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pages = root / "Kit.doccarchive"
            pages.mkdir()
            (pages / "method(_:).json").write_text("{}")
            pack(root)
            with tarfile.open(root / "Kit.doccarchive.tar.gz") as archive:
                self.assertIn("Kit.doccarchive/method(_:).json", archive.getnames())

    def test_release_push_runs_all_checks_once(self):
        cfg = {"xcode": "27.3", "suites": {"package": [], "extended": [], "mutation": [], "minimum": []}}
        def suites(event, ref):
            return [row["suite"] for row in plan(cfg, event, ref)["include"]]
        release = "refs/heads/release/0.1.0"
        self.assertEqual(suites("push", release), list(cfg["suites"]))
        self.assertNotIn("extended", suites("push", "refs/heads/develop"))
        self.assertNotIn("extended", suites("pull_request", release))
        self.assertIn("extended", suites("schedule", "refs/heads/main"))

    def test_pull_requests_never_use_personal_runner(self):
        cfg = {"xcode": "27.3", "suites": {"package": [], "extended": [], "minimum": []}}
        matrix = plan(cfg, "pull_request")["include"]
        self.assertEqual([r["suite"] for r in matrix], ["package", "minimum"])
        self.assertEqual({r["runner"] for r in matrix}, {"xcode-27", "macos-15"})
        self.assertEqual(len(plan(cfg, "workflow_dispatch")["include"]), 3)
        with self.assertRaises(ValueError):
            load("../ci")
