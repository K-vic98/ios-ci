# iOS CI

Reusable GitHub-hosted checks for Swift packages and Xcode apps. Each project has a profile in `packages/<repository>/project.json`. The workflow checks out the caller and its own pinned scripts separately. It needs only read access to repository contents.

Run `bash tests/run.sh` for the portable checks. Create a package profile with `python3 add.py MyKit --scheme MyKit`. For an app use `python3 add.py MyApp --container MyApp.xcodeproj --scheme MyApp`. Review platforms, suites and destinations. Commit the checks first, then pin their full commit in the reusable workflow and pin the workflow commit in the SDK.

Available checks include SwiftPM build and test, standalone Swift, Thread Sanitizer, SwiftLint, iOS build and simulator tests, and DocC. Project-specific example compilation, coverage budgets and mutation policy live with the corresponding profile. The API baseline lives in the SDK. Tests for a new project should use its own fixture data.

Pull requests get the package's regular suites. Pushes to `release/**`, manual runs and scheduled runs also include extended checks. A release push needs no second manual run. Each job uploads results for seven days, including test failures. DocC archives are compressed to preserve Swift method names on all filesystems.
