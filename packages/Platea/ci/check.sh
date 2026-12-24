#!/bin/bash
# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

set -euo pipefail
cd "$(dirname "$0")/.."
source ci/tools.env
unset TOOLCHAINS
compiler=$(xcrun --find swift)
# Keep compiler policy in CI. SwiftPM clients inherit no unsafe compiler flags.
swift_flags=(-Xswiftc -warnings-as-errors -Xswiftc -strict-concurrency=complete -Xswiftc -warn-concurrency)
xcode_flags=(SWIFT_STRICT_CONCURRENCY=complete SWIFT_TREAT_WARNINGS_AS_ERRORS=YES
    SWIFT_SUPPRESS_WARNINGS=NO GCC_TREAT_WARNINGS_AS_ERRORS=YES)
# These two frontend diagnostics are optional on older hosted toolchains.
configure_checks() {
    local help option
    help=$("${compiler}c" -frontend -help-hidden)
    local extra='$(inherited) -warn-concurrency'
    for option in -require-explicit-sendable -warn-soft-deprecated; do
        if [[ "$help" == *"$option"* ]]; then
            swift_flags+=(-Xswiftc -Xfrontend -Xswiftc "$option")
            extra+=" -Xfrontend $option"
        fi
    done
    if [[ "${1:-}" == runtime ]]; then extra+=" -enable-actor-data-race-checks"; fi
    xcode_flags+=("OTHER_SWIFT_FLAGS=$extra")
}
expect() {
    if [[ "$1" != "$2" ]]; then
        printf 'Expected %s, got %s\n' "$2" "$1" >&2
        exit 1
    fi
}
pinned_xcode() {
    expect "$(xcodebuild -version)" "$(printf 'Xcode %s\nBuild version %s' "$(cat .xcode-version)" "$XCODE_BUILD")"
}
# Keep an earlier invocation out of the current run, including on early failure.
fresh_reports() {
    mkdir -p .build reports
    if [[ -e "reports/$1" ]]; then
        mv "reports/$1" "$(mktemp -d .build/previous.XXXXXX)/"
    fi
    mkdir "reports/$1"
}
test_mac() {
    fresh_reports "$1"
    configure_checks
    local output="reports/$1"
    local scratch=".build/$1"
    SPI_PROCESSING=1 "$compiler" package dump-package > "$output/package.json"
    python3 -m json.tool "$output/package.json" > /dev/null
    "$compiler" test --scratch-path "$scratch" --disable-xctest --enable-code-coverage --xunit-output "$output/junit.xml" \
        "${swift_flags[@]}" -Xswiftc -enable-actor-data-race-checks
    local products coverage
    products=$("$compiler" build --scratch-path "$scratch" --show-bin-path)
    coverage=$("$compiler" test --scratch-path "$scratch" --show-codecov-path)
    python3 ci/verify.py "$output" "$products" "$(dirname "$coverage")/default.profdata" "$compiler"
    "$compiler" run --scratch-path "$scratch" "${swift_flags[@]}" GridExample
}
case "${1:-}" in
    lint)
        pinned_xcode
        PYTHONPATH=ci python3 -m unittest discover -s ci/tests
        expect "$(swiftlint version)" "$SWIFTLINT_VERSION"
        xcrun swift-format lint --strict --recursive --configuration .swift-format Package.swift Sources Tests Examples
        swiftlint lint --quiet --strict --no-cache --config .swiftlint.yml
        ;;
    api|record-api|report-api)
        if [[ "$1" != report-api ]]; then pinned_xcode; fi
        for platform in ios tvos; do bash ci/check.sh "build-$platform"; done
        if [[ "$1" != report-api ]]; then bash ci/check-clients.sh; fi
        case "$1" in
            api) python3 ci/public_api.py ;;
            record-api) python3 ci/public_api.py --record ;;
            report-api) python3 ci/public_api.py --report ;;
        esac
        ;;
    test-xcode)
        pinned_xcode
        test_mac xcode
        ;;
    test-swift)
        version=$(cat .swift-version)
        compiler=${SWIFT_BIN:-"$HOME/Library/Developer/Toolchains/swift-$version-RELEASE.xctoolchain/usr/bin/swift"}
        expect "$("$compiler" --version | sed -nE '1s/.*Swift version ([0-9.]+).*/\1/p')" "$version"
        test_mac swift
        ;;
    minimum)
        expect "$(xcodebuild -version | head -1)" "Xcode 16.0"
        "$compiler" --version | grep -E 'Swift version 6\.0([. ]|$)'
        "$compiler" test --scratch-path .build/minimum --disable-xctest "${swift_flags[@]}"
        "$compiler" run --scratch-path .build/minimum "${swift_flags[@]}" GridExample
        # Xcode 16 destination discovery can reject an installed device SDK
        # when the corresponding simulator runtime is missing on the host.
        "$compiler" build --scratch-path .build/minimum-ios --configuration release \
            --sdk "$(xcrun --sdk iphoneos --show-sdk-path)" --triple arm64-apple-ios16.0 "${swift_flags[@]}"
        "$compiler" build --scratch-path .build/minimum-tv --configuration release \
            --sdk "$(xcrun --sdk appletvos --show-sdk-path)" --triple arm64-apple-tvos16.0 "${swift_flags[@]}"
        ;;
    test-hosted)
        xcodebuild -version
        "$compiler" --version
        test_mac hosted
        ;;
    generate-doc-snippets|docs)
        pinned_xcode
        mkdir -p reports .build/Snippets
        cp Examples/CLI/main.swift .build/Snippets/main.swift
        for product in Platea PlateaPaging; do
            graph="Sources/$product/$product.docc/GridExample.symbols.json"
            xcrun snippet-extract --output ".build/$product.raw.json" --module-name "$product" "$PWD/.build/Snippets/main.swift"
            python3 -m json.tool --sort-keys --no-ensure-ascii ".build/$product.raw.json" ".build/$product.snippets.json"
            if [[ "$1" == generate-doc-snippets ]]; then
                cp ".build/$product.snippets.json" "$graph"
            elif ! cmp -s ".build/$product.snippets.json" "$graph"; then
                echo "Refresh the $product example with bash ci/check.sh generate-doc-snippets" >&2
                exit 1
            fi
        done
        if [[ "$1" == generate-doc-snippets ]]; then exit 0; fi
        configure_checks
        "$compiler" run --scratch-path .build/cli "${swift_flags[@]}" GridExample
        for product in Platea PlateaPaging PlateaSwiftUI; do
            xcodebuild docbuild -scheme "$product" -destination 'generic/platform=iOS' \
              -derivedDataPath .build/docs CODE_SIGNING_ALLOWED=NO OTHER_DOCC_FLAGS=--warnings-as-errors "${xcode_flags[@]}" \
              "DOCC_ARCHIVE_PATH=$PWD/reports/\$(PRODUCT_MODULE_NAME).doccarchive"
            archive="reports/$product.doccarchive"
            test -s "$archive/index.html"
            case "$product" in
                Platea) page=platea/updatingcontent ;;
                PlateaPaging) page=plateapaging/loadingsections ;;
                PlateaSwiftUI) page=plateaswiftui ;;
            esac
            test -s "$archive/data/documentation/$page.json" || { echo "Missing DocC page $page" >&2; exit 1; }
        done
        ;;
    build-ios|build-tvos|build-catalyst|build-visionos)
        configure_checks
        case "$1" in
            build-ios) destination='generic/platform=iOS' ;;
            build-tvos) destination='generic/platform=tvOS' ;;
            build-catalyst) destination='generic/platform=macOS,variant=Mac Catalyst' ;;
            build-visionos) destination='generic/platform=visionOS' ;;
        esac
        xcodebuild -scheme Platea-Package -destination "$destination" -derivedDataPath ".build/$1" \
          -configuration Release CODE_SIGNING_ALLOWED=NO "${xcode_flags[@]}" build
        ;;
    test-tvos|test-accessibility|test-voiceover|test-duo|test-ios|isolation-ios)
        fresh_reports "$1"
        spec=project.yml
        ui_version=$(printf 'Xcode %s\nBuild version %s' "$UI_XCODE_VERSION" "$UI_XCODE_BUILD")
        case "$1" in
            test-voiceover|test-duo)
                expect "$(xcodebuild -version)" "$ui_version"
                spec=devices.yml
                ;;
            test-accessibility)
                if [[ "$(xcodebuild -version)" != "$ui_version" ]]; then pinned_xcode; fi
                ;;
            *) pinned_xcode ;;
        esac
        expect "$(xcodegen --version)" "Version: $XCODEGEN_VERSION"
        configure_checks runtime
        (cd Examples/Marketplace && xcodegen generate --spec "$spec")
        mkdir -p .build
        results=$(mktemp -d "$PWD/.build/$1.XXXXXX")
        test_flags=(-parallel-testing-enabled NO)
        if [[ "$1" == test-tvos ]]; then
            schemes=(BeansTV)
            destination=${TVOS_DESTINATION:?Set TVOS_DESTINATION to one installed simulator}
            derived=.build/hosted-tvos
        elif [[ "$1" == test-duo || "$1" == test-voiceover ]]; then
            schemes=(DeviceChecks)
            derived=.build/hosted-ios
            if [[ "$1" == test-duo ]]; then
                destination=${DUO_DESTINATION:?Set DUO_DESTINATION to one iPhone Duo simulator}
            else
                destination=${IOS_DESTINATION:?Set IOS_DESTINATION to one iPhone simulator}
            fi
            if [[ "$destination" != "platform=iOS Simulator,"* ]]; then
                echo "Device checks require an iOS Simulator destination" >&2
                exit 2
            fi
        else
            schemes=(Marketplace BeansSwiftUI)
            destination=${IOS_DESTINATION:?Set IOS_DESTINATION to one installed simulator}
            derived=.build/hosted-ios
        fi
        case "$1" in
            isolation-ios) test_flags+=(-enableThreadSanitizer YES ENABLE_DEBUG_DYLIB=NO) ;;
            test-ios) test_flags+=(-enableCodeCoverage YES) ;;
        esac
        # Export the current profile before another host replaces it.
        for scheme in "${schemes[@]}"; do
            case "$1/$scheme" in
                test-duo/*) suites=(DeviceUITests/DuoTests) ;;
                test-voiceover/*) suites=(DeviceUITests/VoiceOverTests) ;;
                test-tvos/*) suites=(BeansTVTests BeansTVUITests) ;;
                test-accessibility/Marketplace) suites=(MarketplaceUITests) ;;
                test-accessibility/BeansSwiftUI) suites=(CatalogUITests) ;;
                */Marketplace) suites=(MarketplaceTests/ShopScreenTests) ;;
                */BeansSwiftUI) suites=(GridScreenTests) ;;
            esac
            bundle="$results/$scheme.xcresult"
            status=0
            export_status=0
            touch "reports/$1/$scheme.started"
            xcodebuild -project Examples/Marketplace/Marketplace.xcodeproj -scheme "$scheme" \
              -destination "$destination" -derivedDataPath "$derived" -resultBundlePath "$bundle" \
              "${suites[@]/#/-only-testing:}" "${test_flags[@]}" "${xcode_flags[@]}" test || status=$?
            if [[ -d "$bundle" ]]; then
                python3 ci/hosted.py "$1" "$scheme" "$bundle" "$derived" "${suites[@]%%/*}" || export_status=$?
            else
                echo "No result bundle for $scheme" >&2
                export_status=1
            fi
            case "$1/$scheme" in
                test-accessibility/Marketplace|test-duo/*)
                    if [[ -d "$bundle" ]]; then
                        images=$(mktemp -d "reports/$1/$scheme.XXXXXX") &&
                            xcrun xcresulttool export attachments --path "$bundle" --output-path "$images" --filter '*.png' ||
                            export_status=$?
                    fi
                    ;;
            esac
            if ((status)); then exit "$status"; fi
            if ((export_status)); then exit "$export_status"; fi
        done
        ;;
    isolation)
        pinned_xcode
        configure_checks
        "$compiler" test --scratch-path .build/isolation --configuration release --disable-xctest \
          "${swift_flags[@]}" -Xswiftc -enable-actor-data-race-checks
        products=$("$compiler" build --scratch-path .build/isolation --configuration release --show-bin-path)
        python3 ci/check_clients.py "${compiler}c" "$products"
        "$compiler" test --scratch-path .build/isolation-tsan --sanitize thread --disable-xctest \
          "${swift_flags[@]}" -Xswiftc -enable-actor-data-race-checks
        ;;
    mutation)
        pinned_xcode
        expect "$(xcmutate --version)" "$XCMUTATE_VERSION"
        export PATH="$(dirname "$compiler"):$PATH"
        mkdir -p reports
        run=$(mktemp -d reports/mutation.XXXXXX)
        python3 ci/mutation.py --list > "$run/sources.txt"
        sources=()
        while IFS= read -r file; do sources+=("$file"); done < "$run/sources.txt"
        # Run in the shell's architecture even if the user's Python runs under Rosetta.
        status=0
        xcmutate run --runner swiftpm --package . --workers 1 --shared-process --timeout-constant 5 \
          --fail-on-survived --report "json:$run/mutation.json" --report "html:$run/mutation.html" \
          "${sources[@]}" || status=$?
        test -s "$run/mutation.html" && test -s "$run/mutation.json" || { echo "Missing reports in $run"; exit 1; }
        mv "$run/mutation.html" "$run/mutation.json" reports/
        if ((status)); then exit "$status"; fi
        python3 ci/mutation.py reports/mutation.json
        ;;
    *)
        echo 'Usage: bash ci/check.sh {lint|api|record-api|report-api|test-xcode|test-swift|test-hosted|minimum|docs|generate-doc-snippets|build-ios|build-tvos|build-catalyst|build-visionos|test-ios|test-tvos|test-accessibility|test-voiceover|test-duo|isolation|isolation-ios|mutation}' >&2
        exit 2
        ;;
esac
