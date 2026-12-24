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

    def test_mutation_runs_exactly_once_on_the_package_host(self):
        cfg = load("Platea")
        for event, ref, base, head in [
            ("push", "refs/heads/main", "", ""),
            ("pull_request", "refs/pull/3/merge", "develop", "feature/abc"),
        ]:
            jobs = plan(cfg, event, ref, base, head)["include"]
            self.assertCountEqual([r["suite"] for r in jobs], ["minimum", "package"])
            self.assertEqual([r["suite"] for r in jobs if r["mutation"]], ["package"])
            self.assertEqual(sum(r["runner"] == "xcode-27" for r in jobs), 1)
            self.assertEqual(next(r["xcode"] for r in jobs if r["suite"] == "minimum"), "16.0")

    def test_release_and_hotfix_coverage(self):
        cfg = load("Platea")
        for event, ref, base, head in [
            ("schedule", "refs/heads/main", "", ""),
            ("workflow_dispatch", "refs/heads/develop", "", ""),
            ("pull_request", "refs/pull/2/merge", "main", "fix"),
        ] + [
            case for prefix in ("release/0.2.0", "hotfix/0.1.1") for case in (
                ("push", "refs/heads/" + prefix, "", ""),
                ("pull_request", "refs/pull/2/merge", "develop", prefix),
                ("pull_request", "refs/pull/3/merge", prefix, "bugfix/abc"),
            )
        ]:
            with self.subTest(event=event, ref=ref, base=base, head=head):
                jobs = plan(cfg, event, ref, base, head)["include"]
                suites = [r["suite"] for r in jobs] + ["mutation" for r in jobs if r["mutation"]]
                self.assertCountEqual(suites, cfg["suites"].keys())
                self.assertEqual(sum(r["runner"] == "xcode-27" for r in jobs), 2)

    def test_simple_package_needs_no_mutation_tools(self):
        cfg = {"xcode": "27.3", "suites": {"package": ["test"]}}
        jobs = plan(cfg, "pull_request", base="main")["include"]
        self.assertEqual(len(jobs), 1)
        self.assertFalse(jobs[0]["mutation"])

    def test_pull_requests_never_use_personal_runner(self):
        cfg = {"xcode": "27.3", "suites": {"package": [], "extended": [], "minimum": []}}
        matrix = plan(cfg, "pull_request")["include"]
        self.assertEqual([r["suite"] for r in matrix], ["package", "minimum"])
        self.assertEqual({r["runner"] for r in matrix}, {"xcode-27", "macos-15"})
        self.assertEqual(len(plan(cfg, "workflow_dispatch")["include"]), 3)
        with self.assertRaises(ValueError):
            load("../ci")
