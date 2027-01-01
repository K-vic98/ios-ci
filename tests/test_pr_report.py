import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reports import pr


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.cfg = pr.load("Platea")
        self.pull = {"state": "open", "user": {"login": "maintainer"},
                     "head": {"sha": "a"*40, "ref": "feature/check", "repo": {"full_name": self.cfg["repository"]}},
                     "base": {"sha": "b"*40, "ref": "develop"}}
        self.event = {"number": 2, "pull_request": self.pull}

    def test_release_rows_and_failed_tests(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / "xcode").mkdir()
            (root / "xcode/junit.xml").write_text(
                '<testsuite><testcase time="68.28"/><testcase><skipped/></testcase>'
                '<testcase><failure/></testcase></testsuite>')
            (root / "test-ios").mkdir()
            (root / "test-ios/Marketplace.json").write_text(json.dumps(dict(
                totalTestCount=5, passedTests=5, failedTests=0, skippedTests=0, startTime=2, finishTime=5)))
            (root / "test-ios/BeansSwiftUI.json").write_text("broken")
            output = {"package": pr.collect(self.cfg, "package", root, "456")}
        text = pr.render(self.cfg, self.pull, "123", output, "failure")
        self.assertIn("3 | 1 | 1 | 1 | 1m 8.28s", text)
        self.assertIn("5 | 5 | 0 | 0 | 3.00s", text)
        self.assertIn("runs/123/artifacts/456", text)
        self.assertIn("Invalid report", text)
        self.assertNotIn("BeansTV", text)
        self.pull["base"]["ref"] = "main"
        text = pr.render(self.cfg, self.pull, "123", output, "failure")
        self.assertIn("BeansTV", text)
        self.assertEqual(text.count("Report unavailable"), 6)
        self.assertIn("CI failed", text)

    def test_prose_only_replaces_the_table_instead_of_showing_missing_results(self):
        text = pr.render(self.cfg, self.pull, 123, {"docs_only": "true"}, "success")
        self.assertIn(pr.MARKER, text)
        self.assertIn("No Swift tests scheduled", text)
        self.assertNotIn("Report unavailable", text)
        self.assertIn("Report unavailable", pr.render(self.cfg, self.pull, 123, {"docs_only": "false"}, "failure"))

    def test_mac_summary_uses_only_known_statuses(self):
        for value, expected in (("failure", "failed"), ("success", "passed"), ("@bad", "incomplete")):
            text = pr.render(self.cfg, self.pull, "123", {"mac": "true", "mutation": value}, "failure")
            self.assertIn("Mac mini · Mutation tests " + expected, text)
            self.assertNotIn("@bad", text)

    def test_generic_swiftpm(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / "test").mkdir()
            cfg = dict(directory=root, suites={"package": ["build", "test"]}, repository="owner/Lib", xcode="27.3")
            out = pr.collect(cfg, "package", root, "")
            self.assertIn("No JUnit file", out)
            (root / "test/junit.xml").write_text('<testsuite><testcase time="0.1"/></testsuite>')
            out = pr.collect(cfg, "package", root, "")
            text = pr.render(cfg, self.pull, "12", {"package": out}, "success")
            self.assertIn("SwiftPM (test) | 1 | 1 | 0 | 0 | 0.10s", text)

    def test_never_copy_untrusted_text_or_impossible_counts(self):
        data = {"rows": [[1, 5, 0, 0, 1], [5, 5, 0, 0, -1], "@here"], "artifact": "34) @here"}
        text = pr.render(self.cfg, self.pull, 123, {"package": json.dumps(data)}, "success")
        self.assertEqual(text.count("Invalid report"), 3)
        self.assertNotIn("@here", text)
        for value in ("null", "[]", "@here", '{"rows": 42}'):
            self.assertIn("Report unavailable", pr.render(self.cfg, self.pull, 123, {"package": value}, "failure"))

    @patch.object(pr, "api")
    def test_one_comment_on_later_page_and_no_duplicate(self, api):
        bot = {"id": 9, "user": {"login": pr.BOT}, "body": pr.MARKER + "old"}
        stranger = dict(bot, user={"login": "other"})
        pages = [[stranger, dict(bot, body="unrelated")], [bot]]
        api.side_effect = [pages, self.pull, {}, pages, self.pull]
        pr.publish(self.cfg, self.event, "updated")
        api.assert_called_with("repos/K-vic98/Platea/issues/comments/9", "-X", "PATCH", "-f", "body=updated")
        pr.publish(self.cfg, self.event, bot["body"])
        self.assertEqual(api.call_count, 5)

    @patch.object(pr, "api")
    def test_new_comment(self, api):
        api.side_effect = [[[]], self.pull, {}]
        pr.publish(self.cfg, self.event, "new")
        api.assert_called_with("repos/K-vic98/Platea/issues/2/comments", "-X", "POST", "-f", "body=new")

    @patch.object(pr, "api")
    def test_skip_stale_closed_fork_and_dependabot(self, api):
        for live in (dict(self.pull, state="closed"), dict(self.pull, head={"sha": "new"}),
                     dict(self.pull, base={"sha": "new"})):
            api.side_effect = [[[]], live]
            pr.publish(self.cfg, self.event, "body")
        self.pull["user"]["login"] = "dependabot[bot]"
        pr.publish(self.cfg, self.event, "body")
        self.pull["user"]["login"] = "other"
        self.pull["head"]["repo"]["full_name"] = "other/fork"
        pr.publish(self.cfg, self.event, "body")
        self.assertEqual(api.call_count, 6)
