import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reports.recover import recover
from reports import pr


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.cfg = pr.load("Platea")
        self.pull = dict(base=dict(ref="develop"), head=dict(sha="head", ref="feature/test"))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("run.json", json.dumps(dict(repository=self.cfg["repository"],
                                                         suite="extended", sha="merge")))
            archive.writestr("swift/junit.xml", '<testsuite><testcase time="1"/></testsuite>')
            archive.writestr("test-accessibility/Marketplace.json", json.dumps(dict(
                totalTestCount=10, passedTests=9, skippedTests=0, failedTests=1, startTime=3, finishTime=5)))
            archive.writestr("test-accessibility/BeansSwiftUI.started", "")
            archive.writestr("swift/junit/../../invalid.xml", "<testcase/>")
        self.archive = buffer.getvalue()
        self.jobs = {"jobs": [dict(name="verify / package", conclusion="cancelled", runner_name="", run_attempt=2),
                             dict(name="verify / extended", conclusion="failure", runner_name="host", run_attempt=1)]}
        self.artifact = dict(name="extended-1", id=456, workflow_run={"id": 123, "head_sha": "head"},
                             expired=False, size_in_bytes=len(self.archive))

    def test_recover_mac_for_cancelled_or_retried_minimum(self):
        merge = "a"*40
        checks = "b"*40
        step = dict(name=f"Reserve Mac PR 8 {merge} {checks}", started_at="01", completed_at="05",
                    conclusion="success")
        jobs = [dict(name="verify / plan", steps=[step]), dict(name="verify / Mac mini", conclusion="success")]
        payload = dict(state="success", suites={"package": "success", "mutation": "success"},
                       rows={"package": [[3, 3, 0, 0, 1]] * 3})
        key = recover.owner.request(8, 123, 2, merge, checks)
        receipt = dict(id=555, user={"id": recover.owner.OWNER}, commit_id=merge, created_at="03",
                       body=f"<!-- {key} {json.dumps(payload)} -->")
        for override in ({"created_at":"00"}, {"user": {"id": 0}}, {"commit_id":"c"*40},
                         {"body":receipt["body"].replace("123 2", "123 4")}, {"body": "bad"}):
            with patch.object(recover.owner, "comments", return_value=[dict(receipt, **override)]):
                outputs = {}
                recover.restore_mac(self.cfg, jobs, outputs, 123, 3, merge, self.pull)
                self.assertEqual(outputs, {})
        for attempt in (2, 3):
            with patch.object(recover.owner, "comments", return_value=[receipt]):
                outputs = {}
                recover.restore_mac(self.cfg, jobs, outputs, 123, attempt, merge, self.pull)
                self.assertEqual(json.loads(outputs["package"])["rows"], payload["rows"]["package"])
                self.assertEqual(outputs["mutation"], "success")
                self.assertEqual(outputs["mac"], "true")

    def test_restore_uses_the_pr_plan_and_recovers_independent_suites(self):
        merge, checks = "a"*40, "b"*40
        step = dict(name=f"Reserve Mac PR 8 {merge} {checks}", started_at="01", completed_at="05",
                    conclusion="success")
        jobs = [dict(name="verify / plan", steps=[step]), dict(name="verify / Mac mini", conclusion="failure")]
        key = recover.owner.request(8, 123, 2, merge, checks)
        self.pull["base"]["ref"] = "main"
        def restore(suites, rows, **outputs):
            report = dict(suites=suites, rows=rows, state="failure")
            receipt = dict(id=1, user=dict(id=recover.owner.OWNER), commit_id=merge, created_at="03",
                           body=f"<!-- {key} {json.dumps(report)} -->")
            with patch.object(recover.owner, "comments", return_value=[receipt]):
                recover.restore_mac(self.cfg, jobs, outputs, 123, 3, merge, self.pull)
            return outputs
        package = [[3, 3, 0, 0, 1]] * len(pr.suites(self.cfg, "package")[0])
        extended = [[3, 3, 0, 0, 1]] * len(pr.suites(self.cfg, "extended")[0])
        self.assertEqual(restore(dict(package="success", mutation="failure"), dict(package=package)), {})
        suites = dict(extended="failure", package="success", mutation="success")
        for rows in (dict(package=package), dict(package=package, extended=[]), dict(package=package, extended=None)):
            result = restore(suites, rows)
            self.assertEqual(json.loads(result["package"])["rows"], package)
            self.assertEqual(result["mutation"], "success")
            self.assertEqual(result["mac"], "true")
            self.assertNotIn("extended", result)
        result = restore(suites, dict(extended=extended), package="from original job")
        self.assertEqual(result["package"], "from original job")
        self.assertEqual(json.loads(result["extended"])["rows"], extended)
        self.assertEqual(restore(suites, None), dict(mac="true", mutation="success"))
        self.pull["base"]["ref"] = "develop"
        self.assertEqual(restore(suites, dict(package=package, extended=extended)), {})

    def test_mac_timeout_preserves_existing_counts_and_recovers_other_artifacts(self):
        merge = "a"*40
        step = dict(name=f"Reserve Mac PR 8 {merge} {'b'*40}", conclusion="success")
        self.jobs["jobs"].extend([dict(name="verify / plan", steps=[step]),
                                  dict(name="verify / Mac mini", conclusion="failure")])
        outputs = {"package":"original package"}
        with patch.object(pr, "api", side_effect=[self.jobs, {"artifacts":[self.artifact]}]), \
                patch.object(recover.owner, "comments", side_effect=subprocess.TimeoutExpired("gh", 30)) as read, \
                patch.object(recover, "read_counts", return_value="artifact counts"), \
                patch("subprocess.check_output", return_value=self.archive):
            result = recover.restore(self.cfg, outputs, 123, 2, merge, self.pull)
        read.assert_called_once_with(merge)
        self.assertEqual(result, {"package":"original package", "extended":"artifact counts"})

    def test_partial_matrix_and_earlier_attempt(self):
        with patch.object(pr, "api", side_effect=[self.jobs, {"artifacts": [self.artifact]}]), \
                patch("subprocess.check_output", return_value=self.archive):
            result = recover.restore(self.cfg, {}, 123, 2, "merge", self.pull)
        self.assertIn("No runner assigned", result["package"])
        report = json.loads(result["extended"])
        self.assertEqual(report["artifact"], 456)
        self.assertEqual(report["rows"][0], [1, 1, 0, 0, 1])
        self.assertEqual(report["rows"][3], [10, 9, 0, 1, 2])
        self.assertEqual(report["rows"][4:], ["No Xcode summary", "Step not started"])

    def test_reject_wrong_merge_or_large_entry(self):
        with self.assertRaises(ValueError):
            recover.read_counts(self.cfg, "extended", "different", 123, self.archive)
        with patch.object(recover, "MAX_FILE", 8), self.assertRaises(ValueError):
            recover.read_counts(self.cfg, "extended", "merge", 123, self.archive)

    def test_wrong_attempt_run_head_expiry_and_size_are_ignored(self):
        for attrs in ({"name": "extended-2"}, {"workflow_run": {"id": 999, "head_sha": "head"}},
                      {"workflow_run": {"id": 123, "head_sha": "old"}}, {"expired": True},
                      {"size_in_bytes": recover.MAX_ZIP + 1}):
            artifacts = {"artifacts": [dict(self.artifact, **attrs)]}
            with patch.object(pr, "api", side_effect=[self.jobs, artifacts]), patch("subprocess.check_output") as get:
                result = recover.restore(self.cfg, {}, 123, 2, "merge", self.pull)
                self.assertNotIn("extended", result)
                get.assert_not_called()
