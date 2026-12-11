#!/usr/bin/env python3
"""Generate the site's QNX cards from docs/QNX-MAP.md."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "docs/QNX-MAP.md"
OUTPUT = ROOT / "web/site/src/qnx-map.json"
# The second column's heading may be reworded; the other four are fixed.
HEADER = re.compile(r"\| QNX feature \| [^|]+ \| What the engineer sees \| Status \| Commit and log \|")
STATUSES = {"PLANNED", "WIRED", "CUT"}


def render(markdown: str) -> bytes:
    lines = markdown.splitlines()
    headers = [index for index, line in enumerate(lines) if HEADER.fullmatch(line)]
    if len(headers) != 1:
        raise ValueError("QNX map table header is missing")
    separator = headers[0] + 1
    if separator == len(lines) or not re.fullmatch(r"\|(?:\s*:?-{3,}:?\s*\|){5}", lines[separator]):
        raise ValueError("QNX map table separator is missing")

    pieces = []
    for line in lines[separator + 1:]:
        if not line.startswith("|"):
            break
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line[1:-1])]
        if not line.endswith("|") or len(cells) != 5:
            raise ValueError(f"Expected five columns in QNX map row: {line}")
        name, _, sentence, status, _ = cells
        if not name or not sentence or status not in STATUSES:
            raise ValueError(f"Incomplete QNX map row or unknown status: {line}")
        # Backticks stay: the site draws them as code, so a command such as `on -R` reads as one.
        name = name.replace(r"\|", "|")
        sentence = sentence.replace(r"\|", "|")
        if name.count("`") % 2 or sentence.count("`") % 2:
            raise ValueError(f"Unpaired backtick in QNX map row: {line}")
        pieces.append({"name": name, "sentence": sentence, "status": status})
    if not pieces:
        raise ValueError("QNX map table is empty")
    return (json.dumps(pieces, indent=2) + "\n").encode("utf-8")


if __name__ == "__main__":
    OUTPUT.write_bytes(render(SOURCE.read_text(encoding="utf-8")))
