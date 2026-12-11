#!/usr/bin/env python3
"""No AI co-author trailer or "Generated with" attribution line in any commit message.

Stephen's repos take no AI attribution. A trailer is a line of its own, so the
check matches lines that start with "Co-authored-by:" or with "Generated with"
(optionally after an emoji or a bullet), in any letter case. A sentence that
merely contains the words, such as "the map is regenerated with the script",
is not an attribution line and passes.

Usage: python3 tools/check_trailers.py [git log revision range]
Exit status: 0 clean, 1 if any commit carries such a line, 2 if git failed.
"""
from __future__ import annotations

import re
import subprocess
import sys

TRAILER = re.compile(r"^[^\w\n]*(co-authored-by\s*:|generated with\b)", re.IGNORECASE | re.MULTILINE)


def offending(messages: list[tuple[str, str]]) -> list[str]:
    """The SHAs whose message has an attribution line."""
    return [sha for sha, body in messages if TRAILER.search(body)]


def main(argv: list[str]) -> int:
    try:
        log = subprocess.run(["git", "log", "--format=%H%x00%B%x01", *argv],
                             capture_output=True, text=True, check=True).stdout
    except subprocess.CalledProcessError as error:
        print(f"check_trailers: git log failed: {error.stderr.strip()}")
        return 2
    messages = [tuple(c.strip("\n").split("\0", 1)) for c in log.split("\x01") if "\0" in c]
    if not messages:
        print("check_trailers: git log returned no commits")
        return 2
    bad = offending(messages)
    print(f"check_trailers: {len(messages)} commits, {len(bad)} with AI attribution lines {[s[:12] for s in bad[:5]]}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
