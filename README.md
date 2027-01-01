# iOS CI

Reusable GitHub-hosted checks for Swift packages and Xcode apps. Each project has a profile in `packages/<repository>/project.json`. The workflow checks out the caller and its own pinned scripts separately. It needs only read access to repository contents.

Run `bash tests/run.sh` for the portable checks. Create a package profile with `python3 add.py MyKit --scheme MyKit`. For an app use `python3 add.py MyApp --container MyApp.xcodeproj --scheme MyApp`. Review platforms, suites and destinations. Commit the checks first, then pin their full commit in the reusable workflow and pin the workflow commit in the SDK.

Available checks include SwiftPM build and test, standalone Swift, Thread Sanitizer, SwiftLint, iOS build and simulator tests, and DocC. Project-specific example compilation, coverage budgets and mutation policy live with the corresponding profile. The API baseline lives in the SDK. Tests for a new project should use its own fixture data.

Pull requests into main and pull requests involving release/ or hotfix/ branches include extended checks. Release and hotfix pushes, manual runs and scheduled runs also select the full profile. The caller determines which events trigger a run.

Profiles can define both package and mutation checks. They share a Mac and run sequentially in separate worktrees at the same commit. Mutation runs even if package tests fail. Each suite keeps its own log, summary and artifact for seven days. DocC archives are compressed to preserve Swift method names. The minimum toolchain and extended checks each use their own Mac.

Use the final gate job as the required check in the caller. It requires a successful plan and every selected matrix job. Verify its name on an actual pull request before enabling branch protection.

## Pull request test reports

To update one bot comment on same-repository pull requests, add this job alongside `verify`. Replace `PIN` with the same full ios-ci commit as the reusable workflow. Leave `verify` with `contents: read`.

```yaml
  recover:
    needs: verify
    if: >-
      ${{ !cancelled() && github.event_name == 'pull_request' &&
          github.event.pull_request.head.repo.full_name == github.repository &&
          github.event.pull_request.user.login != 'dependabot[bot]' &&
          needs.verify.outputs.docs_only != 'true' &&
          (needs.verify.result != 'success' || github.run_attempt > 1) }}
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      actions: read
    outputs:
      reports: ${{ steps.collect.outputs.reports }}
    steps:
      - id: collect
        uses: K-vic98/ios-ci/reports/recover@PIN
        with:
          outputs: ${{ toJSON(needs.verify.outputs) }}
  report:
    needs: [verify, recover]
    if: >-
      ${{ !cancelled() && github.event_name == 'pull_request' &&
          github.event.pull_request.head.repo.full_name == github.repository &&
          github.event.pull_request.user.login != 'dependabot[bot]' }}
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      pull-requests: write
    steps:
      - uses: K-vic98/ios-ci/reports@PIN
        with:
          outputs: ${{ needs.recover.outputs.reports || toJSON(needs.verify.outputs) }}
          result: ${{ needs.verify.result }}
```

The read-only jobs export counts and an artifact ID per suite. On incomplete runs and retries, a separate read-only job can recover missing counts from this run’s artifacts. It checks the attempt, source revisions and suite, and reads only the expected report files. The publisher runs on a fresh Linux host, uses the pinned profile for labels, and builds links from the current run. It checks the live base and head before writing. Forks and Dependabot keep the Actions summary. The required check remains `verify / gate`.

## Documentation checks

A profile can opt in with `prose_files`, a list of exact Markdown paths. The Linux plan compares the checked-out merge commit with its first parent and verifies both parent IDs against the pull request. Only edits to existing, non-executable files in the list can skip the Apple jobs. The pull request must come from a `feature/` or `bugfix/` branch into `develop`.

The plan checks whitespace and local file links against the Git tree. It never requests external links. A broken local path or an empty document fails the gate. Changes to fenced code or indented examples, file moves, unknown paths and uncertain comparisons keep the usual Apple jobs. Releases, hotfixes, pushes to main, scheduled runs and manual runs keep their existing suites.

Keep `verify / gate` required. A skipped Apple matrix is accepted only when the documentation plan explicitly selected it and passed.

## Optional owner Mac

Platea opts in with the boolean workflow input `owner_mac`. Only an owner-triggered, owner-authored pull request from the original repository is eligible. A Linux step advertises the tested merge and the pinned checks revision for 65 seconds. A separately managed Mac can claim the run by posting a receipt to that merge commit. The public workflow never selects a self-hosted runner and holds no credentials for another repository.

The plan keeps the original hosted matrix unless a receipt matches the owner account ID, merge, PR, workflow run, attempt and checks revision. A claim moves package, mutation and any planned extended checks together. Xcode 16 stays hosted. The gate requires both paths. A missing final result after a claim fails the gate. Use **Re-run all jobs** for a fresh reservation. Ordinary prose-only checks skip reservation and run on Linux.
