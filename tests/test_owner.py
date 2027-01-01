import json
import unittest
from unittest.mock import patch

import owner


class OwnerChecks(unittest.TestCase):
    def setUp(self):
        self.env = dict(GITHUB_REPOSITORY=owner.REPO, GITHUB_EVENT_NAME="pull_request",
                        GITHUB_ACTOR_ID=str(owner.OWNER), GITHUB_TRIGGERING_ACTOR="K-vic98")
        self.pr = dict(user=dict(id=owner.OWNER), head=dict(repo=dict(id=owner.REPO_ID), ref="feature/test"),
                       base=dict(repo=dict(id=owner.REPO_ID), ref="develop"))
        self.key = owner.request(1, 2, 3, "a"*40, "b"*40)

    def test_xcode_16_remains_hosted_even_for_release(self):
        for base in ("main", "develop"):
            jobs = owner.plan(owner.load("Platea"), "pull_request", base=base, claimed=True)["include"]
            self.assertEqual([(job["suite"], job["runner"]) for job in jobs], [("minimum", "macos-15")])

    def test_owner_only(self):
        event = dict(pull_request=self.pr)
        self.assertTrue(owner.eligible(self.env, event))
        for key in self.env:
            self.assertFalse(owner.eligible({**self.env, key: "other"}, event))
        for field in ("user", "head", "base"):
            self.assertFalse(owner.eligible(self.env, dict(pull_request={**self.pr, field: dict(id=0, repo=None)})))
        self.assertFalse(owner.eligible(self.env, {}))

    def test_match_author_attempt_merge_checks_and_comment(self):
        status = {"state": "running"}
        item = dict(user=dict(id=owner.OWNER), commit_id="a"*40, id=6,
                    body=f"<!-- {self.key} {json.dumps(status)} -->\nMac mini")
        self.assertEqual(owner.read_reply([item], self.key, "a"*40), (6, status))
        for field in ("id", "user", "body", "commit_id"):
            self.assertEqual(owner.read_reply([{**item, field: None}], self.key, "a"*40, 6), (None, None))
        for key in [self.key.replace(" 3 ", " 4 "), self.key.replace("b"*40, "c"*40)]:
            self.assertEqual(owner.read_reply([item], key, "a"*40), (None, None))

    def test_required_jobs_and_partial_failure(self):
        cfg = owner.load("Platea")
        jobs = owner.suites(cfg, self.pr)
        self.assertEqual(jobs, ["package", "mutation"])
        self.pr["base"]["ref"] = "main"
        extended = owner.suites(cfg, self.pr)
        self.assertEqual(extended, jobs + ["extended"])
        report = dict(state="success", suites=dict.fromkeys(jobs, "success"))
        owner.verify(report, jobs)
        with self.assertRaises(ValueError):
            owner.verify(report, extended)
        report["suites"]["mutation"] = "failure"
        with self.assertRaises(ValueError):
            owner.verify(report, jobs)
        owner.verify(dict(report, state="failure"), jobs)

    def test_require_exact_suite_keys_in_any_order(self):
        expected = ["package", "mutation"]
        report = {"state": "success", "suites": {"mutation": "success", "package": "success"}}
        owner.verify(report, expected)
        for invalid in (expected, {"mutation": "success"}, dict(report["suites"], extra="success")):
            with self.assertRaises(ValueError):
                owner.verify(dict(report, suites=invalid), expected)

    @patch("owner.subprocess.check_output")
    def test_reservation_on_page_two(self, read):
        reply = dict(state="running")
        item = dict(id=101, user=dict(id=owner.OWNER), commit_id="a"*40,
                    body=f"<!-- {self.key} {json.dumps(reply)} -->")
        read.return_value = json.dumps([[{}]*100, [item]])
        self.assertEqual(owner.poll(self.key, "a"*40), (101, reply))
        self.assertEqual(read.call_args.args[0][-2:], ["--paginate", "--slurp"])

    @patch("owner.subprocess.check_output")
    def test_final_read_catches_last_interval_for_both_phases(self, read):
        for comment, limit in ((None, 65), (101, 5400)):
            clock = [0]
            def result(*args, **kwargs):
                state = "success" if clock[0] >= limit-2 else "running"
                item = dict(id=101, user=dict(id=owner.OWNER), commit_id="a"*40,
                            body=f"<!-- {self.key} {json.dumps(dict(state=state))} -->")
                if comment:
                    return json.dumps(item)
                return json.dumps([[item]] if clock[0] >= limit-2 else [[]])
            def sleep(seconds):
                clock[0] += seconds
                self.assertLessEqual(clock[0], limit)
            read.side_effect = result
            with patch("owner.time.monotonic", side_effect=lambda: clock[0]), patch("owner.time.sleep", sleep):
                self.assertEqual(owner.poll(self.key, "a"*40, comment), (101, {"state":"success"}))
            self.assertEqual(clock[0], limit)

    @patch("owner.subprocess.check_output")
    def test_wait_reads_one_commit_comment(self, read):
        status = {"state": "success"}
        read.return_value = json.dumps(dict(id=7, user=dict(id=owner.OWNER), commit_id="a"*40,
                                            body=f"<!-- {self.key} {json.dumps(status)} -->"))
        self.assertEqual(owner.poll(self.key, "a"*40, 7), (7, status))
        self.assertEqual(read.call_args.args[0][-1], "repos/K-vic98/Platea/comments/7")

    @patch("owner.time.sleep")
    @patch("owner.subprocess.check_output", return_value="[]")
    def test_only_unclaimed_work_can_fall_back(self, read, sleep):
        for comment in (None, 42):
            read.return_value = "{}" if comment else "[]"
            with patch("owner.time.monotonic", side_effect=[0, 0, 6000, 6000]):
                if comment:
                    with self.assertRaises(TimeoutError):
                        owner.poll(self.key, "a"*40, comment)
                else:
                    self.assertEqual(owner.poll(self.key, "a"*40), (None, None))
