# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import hosted
import summary


class Reports(unittest.TestCase):
    def test_failure_exports_junit_and_summary_before_validation(self):
        xml = b'<testsuite><testcase name="broken"><failure/></testcase></testsuite>'
        failed = b'{"result":"Failed","passedTests":0,"totalTestCount":1,"failedTests":1,"skippedTests":0,"startTime":3,"finishTime":5}'
        with tempfile.TemporaryDirectory() as folder, patch("hosted.shutil.which", return_value="parser"), \
                patch("hosted.subprocess.check_output", side_effect=[xml, failed, b'{"testNodes":[]}']):
            with self.assertRaisesRegex(SystemExit, "complete"):
                hosted.main(folder, "App", "current.xcresult", "build", "Tests")
            self.assertEqual((Path(folder) / "App.xml").read_bytes(), xml)
            self.assertEqual(summary.counts(Path(folder), "App"), (1, 0, 0, 1, 2))
            self.assertEqual(summary.counts(Path(folder), "Other"), "Scheme not started")
            (Path(folder) / "Other.started").touch()
            self.assertEqual(summary.counts(Path(folder), "Other"), "No Xcode summary")

    def test_multiple_junit_files_and_skips(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "swift"
            output.mkdir()
            self.assertEqual(summary.counts(output, "Swift.org"), "No JUnit file")
            (output / "junit.xml").write_text('<testsuite><testcase time="1"/><testcase><skipped/></testcase></testsuite>')
            (output / "junit2.xml").write_text('<testsuite><testcase time="2"><error/></testcase></testsuite>')
            self.assertEqual(summary.counts(output, "Swift.org"), (3, 1, 1, 1, 3))


class SimulatorExitStatus(unittest.TestCase):
    def test_original_exit_code_and_current_bundle_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ci = root / "ci"
            ci.mkdir()
            (root / "Examples/Marketplace").mkdir(parents=True)
            script = Path(__file__).resolve().parents[1] / "check.sh"
            shutil.copy(script if script.exists() else script.parent / "ci/check.sh", ci)
            (root / ".xcode-version").write_text("27.2")
            (ci / "tools.env").write_text("XCODE_BUILD=A\nUI_XCODE_VERSION=27.3\nUI_XCODE_BUILD=B\nXCODEGEN_VERSION=2\n")
            (ci / "hosted.py").write_text(
                'from pathlib import Path\nimport sys\n'
                'assert Path(sys.argv[3]).is_dir()\n'
                'Path("reports/test-ios/exported").write_text(sys.argv[3])\nsys.exit(17)\n'
            )
            commands = {
                "xcrun": 'echo "$PWD/swift"',
                "swiftc": "echo help",
                "xcodegen": "echo 'Version: 2'",
                "xcodebuild": """
if [[ $1 == -version ]]; then printf 'Xcode 27.2\\nBuild version A\\n'; exit 0; fi
while [[ $# -gt 0 ]]; do
    if [[ $1 == -resultBundlePath && $BUNDLE == yes ]]; then mkdir "$2"; fi
    shift
done
exit "$CODE"
""",
            }
            for name, body in commands.items():
                (root / name).write_text("#!/bin/bash\n" + body)
                (root / name).chmod(0o700)
            exported = root / "reports/test-ios/exported"
            for bundle, code, expected in [("yes", 65, 65), ("no", 66, 66), ("yes", 0, 17), ("no", 0, 1)]:
                env = dict(os.environ, BUNDLE=bundle, CODE=str(code), IOS_DESTINATION="test", PATH=f"{root}:{os.environ['PATH']}")
                run = subprocess.run(["bash", "ci/check.sh", "test-ios"], cwd=root, env=env, capture_output=True)
                self.assertEqual(run.returncode, expected, run.stderr)
                self.assertEqual(exported.exists(), bundle == "yes")
                if exported.exists():
                    self.assertEqual(Path(exported.read_text()).name, "Marketplace.xcresult")
