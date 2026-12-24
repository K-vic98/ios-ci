#!/bin/bash
# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

# Install into the ephemeral runner directory only.
set -euo pipefail
cd "$(dirname "$0")/.."
script_dir="$PWD/checks"
source "$script_dir/tools.env"
: "${RUNNER_TEMP:?Missing runner temporary directory}"
tools=$(mktemp -d "$RUNNER_TEMP/ios-tools.XXXXXX")
mkdir "$tools/bin"
download() {
    curl -fsSL --retry 3 --proto '=https' --proto-redir '=https' "$1" -o "$tools/$2"
    printf '%s  %s\n' "$3" "$tools/$2" | shasum -a 256 -c -
}
case "$1" in
    checks)
        download "https://github.com/a7ex/xcresultparser/releases/download/$XCRESULTPARSER_VERSION/xcresultparser" \
          bin/xcresultparser 83f60f088f316e3f02019264b291b2d945892fe350e1b04d0623428e31cde9fa
        chmod +x "$tools/bin/xcresultparser"
        download "https://github.com/realm/SwiftLint/releases/download/$SWIFTLINT_VERSION/portable_swiftlint.zip" \
          lint.zip c1e429b0599cf1b516f369a2d9ec04eaf0e436f3c12b637df8851fa52ff694d0
        unzip -q "$tools/lint.zip" swiftlint -d "$tools/bin"
        download "https://github.com/yonaskolb/XcodeGen/releases/download/$XCODEGEN_VERSION/xcodegen.zip" \
          project.zip a760b4bf97460341316a2c00d8c87b2946c6c2729eb57e9a72abb3ef7bc0ef82
        unzip -q "$tools/project.zip" -d "$tools"
        test -f "$tools/xcodegen/share/xcodegen/SettingPresets/Platforms/iOS.yml"
        echo "$tools/xcodegen/bin" >> "$GITHUB_PATH"
        ;;
    mutation)
        archive="xcmutate-$XCMUTATE_VERSION-macos-universal"
        download "https://github.com/RyoHirota68/xcmutate/releases/download/v$XCMUTATE_VERSION/$archive.tar.gz" \
          mutation.tar.gz 5a3e127863a710ba1efeb0043e50da5f9f4d6403d3038e0e674e3c95115fcbfc
        tar -xzf "$tools/mutation.tar.gz" -C "$tools/bin" --strip-components 1 "$archive/xcmutate"
        ;;
    swift)
        version=$(cat "$script_dir/.swift-version")
        url="https://download.swift.org/swift-$version-release/xcode/swift-$version-RELEASE"
        curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 \
          "$url/swift-$version-RELEASE-osx.pkg" -o "$tools/swift.pkg"
        pkgutil --check-signature "$tools/swift.pkg" > "$tools/signature.txt"
        grep -Fq 'Developer ID Installer: Swift Open Source (V9AUD2URP3)' "$tools/signature.txt"
        pkgutil --expand-full "$tools/swift.pkg" "$tools/swift"
        driver=$(find "$tools/swift" -path '*/usr/bin/swift-driver' -type f -print -quit)
        test -n "$driver"
        echo "SWIFT_BIN=$(dirname "$driver")/swift" >> "$GITHUB_ENV"
        ;;
    *) exit 2 ;;
esac
echo "$tools/bin" >> "$GITHUB_PATH"
