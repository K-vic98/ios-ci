# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

"""Require a completed, test-attributed xcmutate run for every portable source."""
import json
from pathlib import Path
import sys

from verify import CORE, CORE_DECLARATIONS, PAGING, portable_sources

# These files currently generate no mutations. Still pass them to xcmutate
# and require every future mutation in them to be reached and killed.
NO_MUTATIONS = CORE_DECLARATIONS | {
    CORE / "Models/GridSection.swift",
    CORE / "Snapshot/CellID.swift",
    PAGING / "Sections/SectionState+Request.swift",
}


def verify(report, sources):
    if (not sources or sorted(report["files"]) != sorted(sources)
            or report["skippedFiles"] or report["excluded"]["files"]):
        sys.exit("The mutation source list differs from the portable library")
    baseline, results = report["baseline"], report["results"]
    if (not baseline["testCount"] or baseline["passedTests"] != baseline["testCount"]
            or baseline["skippedTests"] or report["interrupted"] or report["unevaluatedCount"]
            or report["pendingKeys"] or report["declarationsIncomplete"]):
        sys.exit("Incomplete mutation test run")
    if not results or len(results) != baseline["reachedCount"] or len(results) != report["counts"].get("Killed"):
        sys.exit("Every generated mutation must be reached and killed")
    counts = {key: value for key, value in report["counts"].items() if value and key != "Ignored"}
    if counts != {"Killed": len(results)} or report["counts"].get("Ignored", 0) != len(report["ignored"]):
        sys.exit("Inconsistent mutation summary")
    if report["score"] != 1 or any(row["status"] != "Killed" for row in results):
        sys.exit("Crashes, timeouts and survivors do not count as kills")
    mutated = {row["mutant"]["file"] for row in results}
    if not mutated <= set(sources):
        sys.exit("Mutation result outside the portable library")
    missing = set(sources) - mutated - {str(path) for path in NO_MUTATIONS}
    if missing:
        sys.exit(f"Missing per-file mutation results: {sorted(missing)}")
    if len({row["mutant"]["key"] for row in results}) != len(results):
        sys.exit("Duplicate mutation keys")
    for row in results:
        tests = row.get("killedBy")
        if not isinstance(tests, list) or not any(isinstance(name, str) and name.strip() for name in tests):
            sys.exit(f"Missing failing test for {row['mutant']['key']}")
    print(f"{len(results)} mutations killed with named tests, {len(report['ignored'])} ignored by the generator")


if __name__ == "__main__":
    sources = [str(path) for path in portable_sources()]
    if sys.argv[1:] == ["--list"]:
        print(*sources, sep="\n")
    else:
        verify(json.loads(Path(sys.argv[1]).read_text()), sources)
