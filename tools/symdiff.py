#!/usr/bin/env python3
"""Check that supplied libraries export all named dynamic imports of a binary."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__:
    from .elfsyms import read_symbols
else:
    from elfsyms import read_symbols


def missing_exports(binary: Path, libraries: list[Path]) -> list[str]:
    imports = {symbol.name for symbol in read_symbols(binary) if not symbol.defined}
    exports = {symbol.name for library in libraries for symbol in read_symbols(library)
               if symbol.exported}
    return sorted(imports - exports)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("libraries", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        missing = missing_exports(args.binary, args.libraries)
    except (OSError, ValueError) as error:
        print(f"symdiff: {error}", file=sys.stderr)
        return 2
    for name in missing:
        print(f"MISSING {name}")
    print(f"symdiff: {len(missing)} missing export(s)")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
