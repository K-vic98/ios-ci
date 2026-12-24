# iOS CI

Reusable GitHub-hosted checks for Swift packages and Xcode apps. Each project has a profile in `packages/<repository>/project.json`. The workflow checks out the caller and its own pinned scripts separately. It needs only read access to repository contents.

Run `bash tests/run.sh` for the portable checks. Create a package profile with `python3 add.py MyKit --scheme MyKit`. For an app use `python3 add.py MyApp --container MyApp.xcodeproj --scheme MyApp`. Review platforms, suites and destinations. Commit the checks first, then pin their full commit in the reusable workflow and pin the workflow commit in the SDK.

Available checks include SwiftPM build and test, standalone Swift, Thread Sanitizer, SwiftLint, iOS build and simulator tests, and DocC. Project-specific example compilation, coverage budgets and mutation policy live with the corresponding profile. The API baseline lives in the SDK. Tests for a new project should use its own fixture data.

Pull requests into main and pull requests involving release/ or hotfix/ branches include extended checks. Release and hotfix pushes, manual runs and scheduled runs also select the full profile. The caller determines which events trigger a run.

Profiles can define both package and mutation checks. They share a Mac and run sequentially in separate worktrees at the same commit. Mutation runs even if package tests fail. Each suite keeps its own log, summary and artifact for seven days. DocC archives are compressed to preserve Swift method names. The minimum toolchain and extended checks each use their own Mac.

Use the final gate job as the required check in the caller. It requires a successful plan and every selected matrix job. Verify its name on an actual pull request before enabling branch protection.
