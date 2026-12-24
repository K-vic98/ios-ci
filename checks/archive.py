"""Store DocC pages with colons inside a portable archive."""
from pathlib import Path
import sys
import tarfile


def pack(reports):
    for directory in reports.glob("*.doccarchive"):
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError("Unexpected DocC directory")
        with tarfile.open(directory.with_suffix(".doccarchive.tar.gz"), "w:gz") as archive:
            archive.add(directory, arcname=directory.name)


if __name__ == "__main__":
    pack(Path(sys.argv[1]))
