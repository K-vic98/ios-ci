#!/bin/bash
# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

# Run from the package root after both Release device builds.
# Uses device module output only. No signing, package edits or simulator.
set -euo pipefail
export LC_ALL=C

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
python3 - "$tmp" <<'PY'
from pathlib import Path
import re, sys

out = Path(sys.argv[1])
def examples(path, expected):
    blocks = re.findall(r"^```swift\n(.*?)\n```$", Path(path).read_text(), re.M | re.S)
    if len(blocks) != expected:
        raise SystemExit(f"{path}: expected {expected} Swift blocks, found {len(blocks)}. Update the client fixtures.")
    return blocks

catalog = '\n\n'.join(examples('README.md', 2))
swiftui, = examples('Documentation/SwiftUI.md', 1)
embed, measure, animate, scroll, impressions = examples('Documentation/Collections.md', 5)
page, boundary, shelves = examples('Documentation/Paging.md', 3)
refresh, append = examples('Documentation/Loading.md', 2)
store, adapter = examples('Documentation/ExistingStore.md', 2)
loops = examples('Documentation/Repetition.md', 2)
layout, zoom = examples('Documentation/Layouts.md', 2)
update, = examples('Sources/Platea/Platea.docc/UpdatingContent.md', 1)
loading, = examples('Sources/PlateaPaging/PlateaPaging.docc/LoadingSections.md', 1)

# Compile short fragments inside the client context shown in the guide.
fragments = '\n'.join([measure, animate, scroll])
body = """@MainActor
func updateCatalog(_ grid: any PlateaGrid, products: [Product], sections: [GridSection]) throws {
""" + fragments + """
    _ = (found, width, section)
    let effect: PlateaController.VisibleItemsHandler? = nil
    grid.onVisibleItemsChange(in: "coffee", perform: effect)
    grid.resetImpressions()
    grid.prefetch(Product.self, perform: nil)
    grid.onNearEnd(of: "coffee", perform: nil)
}
"""
common = '\n\n'.join([catalog, embed, shelves, impressions, boundary, body, loops[0], update, loading, layout, append])
(out / 'common.swift').write_text(common)
(out / 'ios.swift').write_text(common + '\n' + loops[1] + '\n' + zoom + '\n' + refresh + '\n')
(out / 'store.swift').write_text(store)
(out / 'adapter.swift').write_text(adapter)
(out / 'page.swift').write_text(page)
(out / 'swiftui.swift').write_text(swiftui)
(out / 'catalog.swift').write_text(catalog)
(out / 'readonly.swift').write_text("""import UIKit
import Platea
@MainActor func replace(_ grid: PlateaController, with view: UICollectionView) {
    grid.collectionView = view
}
""")
PY
for platform in ios tvos; do
    sdk=iphoneos
    file=ios
    if [[ "$platform" == tvos ]]; then sdk=appletvos; file=common; fi
    modules=".build/build-$platform/Build/Products/Release-$sdk"
    if [[ ! -d "$modules/Platea.swiftmodule" ]]; then
        echo "Run bash ci/check.sh api first" >&2
        exit 1
    fi
    flags=(-typecheck -swift-version 6 -warnings-as-errors -strict-concurrency=complete
           -target "arm64-apple-${platform}16.0" -sdk "$(xcrun --sdk "$sdk" --show-sdk-path)" -I "$modules")
    for mode in nonisolated MainActor; do
        for client in "$file" catalog swiftui page store adapter; do
            xcrun swiftc "${flags[@]}" -default-isolation "$mode" "$tmp/$client.swift"
        done
        echo "$platform 16 / $mode examples passed"
    done
    if xcrun swiftc "${flags[@]}" "$tmp/readonly.swift" >"$tmp/setter.log" 2>&1; then
        echo "A client can overwrite the controller's collectionView" >&2
        exit 1
    fi
    grep -Eq "'collectionView' (setter is inaccessible|is a get-only property)" "$tmp/setter.log" || { cat "$tmp/setter.log"; exit 1; }
    echo "$platform 16 / read-only collectionView passed"
done
