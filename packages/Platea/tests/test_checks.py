# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

"""Negative controls for release checks. No simulator or SDK is needed."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest

import hosted
import mutation
import public_api
import verify


class Checks(unittest.TestCase):
    def setUp(self):
        quiet = redirect_stdout(StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def test_optional_products(self):
        names = ["Platea", "PlateaPaging", "PlateaSwiftUI"]
        manifest = {
            "products": [{"name": name, "targets": [name], "type": {"library": ["automatic"]}} for name in names],
            "targets": [
                {"name": "Platea", "dependencies": []},
                {"name": "PlateaPaging", "dependencies": []},
                {"name": "PlateaSwiftUI", "dependencies": [{"byName": ["Platea", None]}]},
            ],
        }
        verify.check_products(manifest)
        for target in manifest["targets"]:
            extra = "Platea" if target["name"] == "PlateaPaging" else "PlateaPaging"
            target["dependencies"].append({"byName": [extra, None]})
            with self.subTest(target=target["name"]), self.assertRaises(SystemExit):
                verify.check_products(manifest)
            target["dependencies"].pop()
        manifest["products"][0]["targets"].append("BeansModel")
        with self.assertRaises(SystemExit):
            verify.check_products(manifest)

    def test_junit(self):
        cases = [f'<testcase classname="Module.{suite}" name="test"></testcase>' for suite in verify.SUITES]
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            with self.assertRaises(SystemExit):
                verify.check_junit(output)

            def write(rows):
                xml = f'<testsuite tests="{len(rows)}">{"".join(rows)}</testsuite>'
                (output / "junit.xml").write_text(xml)

            write(cases)
            verify.check_junit(output)
            for invalid in [[], cases[:-1], cases + cases[:1]]:
                write(invalid)
                with self.assertRaises(SystemExit):
                    verify.check_junit(output)
            for tag in ("skipped", "failure", "error"):
                write([cases[0].replace("</testcase>", f"<{tag}/></testcase>"), *cases[1:]])
                with self.assertRaises(SystemExit):
                    verify.check_junit(output)

    def test_integer_coverage(self):
        source = Path("Example.swift")

        def check(values, exact=True):
            files = [{"filename": str(source), "summary": {"lines": {"count": 10000, "covered": n}}}
                     for n in values]
            verify.coverage({"data": [{"files": files}]}, [source], exact=exact)

        check([10000])
        check([9999], exact=False)
        for values in ([], [9999], [-1], [10001], [10000, 10000], [10000.0]):
            with self.subTest(values=values), self.assertRaises(SystemExit):
                check(values)

    def test_coverage_after_splitting_declarations(self):
        source = verify.CORE / "Snapshot/GridSnapshot.swift"
        declaration = verify.CORE / "Models/GridError.swift"
        files = [{"filename": str(source), "summary": {"lines": {"count": 1, "covered": 1}}}]
        data = {"data": [{"files": files}]}
        verify.coverage(data, [source, declaration], exact=True)
        with self.assertRaisesRegex(SystemExit, "Missing library sources"):
            verify.coverage(data, [source, declaration, Path("New.swift")], exact=True)
        files.append({"filename": str(declaration), "summary": {"lines": {"count": 1, "covered": 0}}})
        with self.assertRaisesRegex(SystemExit, "Uncovered"):
            verify.coverage(data, [source, declaration], exact=True)

    def test_grid_coverage_by_file_and_runtime(self):
        def check(name, missing, version):
            counts = {f"Sources/Platea/UIKit/{name}.swift": {"count": 10000, "covered": 10000 - missing},
                      "Sources/PlateaSwiftUI/PlateaView.swift": {"count": 10000, "covered": 10000}}
            hosted.check_grid_coverage(counts, version)

        for name, limit, version in [
            ("GridEnvironment", 30, "17.5"), ("GridEnvironment", 2, "26.0"),
            ("GridEnvironment", 2, "27.2"), ("GridCarouselCell", 1, "27.2"),
            ("RailDriver", 1, "17.5"), ("PlateaGrid", 0, "27.2"),
            ("PlateaGridView+Interaction", 3, "27.2"), ("PlateaGridView", 0, "27.2"),
            ("GridLoopingRailCell", 0, "17.5"), ("PlateaController", 0, "27.2"),
            ("GridVisibility", 0, "27.2"), ("FutureSource", 0, "27.2")
        ]:
            with self.subTest(source=name, os=version):
                check(name, limit, version)
                with self.assertRaises(SystemExit):
                    check(name, limit + 1, version)
        with self.assertRaises(SystemExit):
            hosted.check_grid_coverage({"PlateaView.swift": {"count": 10000, "covered": 9999}}, "27.2")

    def test_hosted(self):
        summary = dict(passedTests=1, totalTestCount=1, result="Passed", failedTests=0, skippedTests=0)
        tree = {"testNodes": [dict(nodeType="Test Case", result="Passed", nodeIdentifierURL="test://app/Shop/test()")]}
        hosted.verify(summary, tree, ["Shop"])
        for change in (dict(passedTests=0, totalTestCount=0), dict(skippedTests=1),
                       dict(passedTests=2, totalTestCount=2), dict(failedTests=1), dict(expectedFailures=1), dict(result="Failed")):
            with self.assertRaises(SystemExit):
                hosted.verify({**summary, **change}, tree, ["Shop"])
        with self.assertRaisesRegex(SystemExit, "Invalid scene"):
            warning = {"runtimeWarnings": [{"message": "Invalid scene"}]}
            hosted.verify({**summary, **warning}, tree, ["Shop"])
        with self.assertRaises(SystemExit):
            hosted.verify(summary, tree, ["Shop", "Remote"])
        with self.assertRaises(SystemExit):
            hosted.verify(summary, {"testNodes": []}, ["Shop"])

    def test_shop_combinations(self):
        names = ("false, false", "false, true", "true, false", "true, true")
        runs = [dict(nodeType="Arguments", name=name, result="Passed") for name in names]
        case = dict(nodeIdentifier="MarketAccessibilityTests/textAndAppearance(largeText:dark:)", children=runs)
        hosted.check_journeys([case])
        for bad in ([], runs[:-1], runs + runs[:1], runs[:-1] + runs[:1],
                    [*runs[:-1], dict(runs[-1], result="Skipped")]):
            with self.assertRaises(SystemExit):
                hosted.check_journeys([dict(case, children=bad)])
        for missing in ([], [case, case]):
            with self.assertRaises(SystemExit):
                hosted.check_journeys(missing)

    def test_availability(self):
        first = {"domain": "iOS", "introduced": {"major": 16}}
        second = {"domain": "tvOS", "introduced": {"major": 16}}

        def metadata(*items):
            return public_api.availability({"availability": items})

        self.assertEqual(metadata(first, second), metadata(second, first))
        self.assertNotEqual(metadata(first), metadata(dict(first, introduced={"major": 17})))
        self.assertNotEqual(metadata(), metadata(first))

    def test_mutation(self):
        files = ["Sources/Kit/Value.swift"]
        row = dict(status="Killed", killedBy=["Suite/test()"], mutant=dict(file=files[0], key="one"))
        baseline = dict(testCount=1, passedTests=1, skippedTests=0, reachedCount=1)
        report = dict(files=files, skippedFiles={}, excluded=dict(files=[]), baseline=baseline,
                      results=[row], interrupted=False, unevaluatedCount=0, pendingKeys=[],
                      declarationsIncomplete=False, score=1, counts=dict(Killed=1), ignored=[])
        mutation.verify(report, files)
        with_declaration = [*files, str(verify.CORE / "Models/GridError.swift")]
        mutation.verify(dict(report, files=with_declaration), with_declaration)
        with_new_source = [*files, "Sources/Kit/New.swift"]
        with self.assertRaisesRegex(SystemExit, "Missing per-file"):
            mutation.verify(dict(report, files=with_new_source), with_new_source)
        for change in (dict(files=[]), dict(skippedFiles=files), dict(excluded=dict(files=files)),
                       dict(interrupted=True), dict(unevaluatedCount=1), dict(pendingKeys=["next"]),
                       dict(declarationsIncomplete=True), dict(baseline=dict(baseline, skippedTests=1)),
                       dict(results=[]), dict(score=0.99999), dict(counts=dict(Killed=2)),
                       dict(counts=dict(Killed=1, Crash=1)), dict(counts=dict(Killed=1, Ignored=1)),
                       dict(results=[dict(row, killedBy=[])]), dict(results=[dict(row, killedBy=[" "])]),
                       *(dict(results=[dict(row, status=state)]) for state in ("Timeout", "Crash", "Survived"))):
            with self.subTest(change=change), self.assertRaises(SystemExit):
                mutation.verify({**report, **change}, files)
