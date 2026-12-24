#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
PYTHONPATH=checks python3 -m unittest discover -s tests
for profile in packages/*; do
    if [[ -d "$profile/tests" ]]; then
        PYTHONPATH="$profile/ci:checks" python3 -m unittest discover -s "$profile/tests"
    fi
done
