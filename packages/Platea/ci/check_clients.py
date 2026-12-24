# Copyright © 2026 Victor Kudelin
# SPDX-License-Identifier: MIT

"""Compile the portable PlateaPaging examples using both client isolation defaults."""
from pathlib import Path
import re
import subprocess
import sys

compiler, products = sys.argv[1:]
sdk = subprocess.check_output(["xcrun", "--sdk", "macosx", "--show-sdk-path"], text=True).strip()
sources = [Path("Documentation/Paging.md"), Path("Sources/PlateaPaging/PlateaPaging.docc/LoadingSections.md")]
for source in sources:
    blocks = re.findall(r"```swift\n(import PlateaPaging\n.*?)\n```", source.read_text(), re.DOTALL)
    expected = 2 if source.name == "Paging.md" else 1
    if len(blocks) != expected:
        sys.exit(f"Expected {expected} PlateaPaging examples in {source}, found {len(blocks)}")
    for isolation in ("nonisolated", "MainActor"):
        command = [
            compiler, "-sdk", sdk, "-typecheck", "-swift-version", "6", "-strict-concurrency=complete",
            "-warnings-as-errors", "-default-isolation", isolation,
            "-I", products, "-I", str(Path(products) / "Modules"), "-"
        ]
        for block in blocks:
            subprocess.run(command, input=block, text=True, check=True)
        print(f"{source} passed {len(blocks)} PlateaPaging examples with {isolation} isolation")
