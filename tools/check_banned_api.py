#!/usr/bin/env python3
"""Check for unsupported APIs and private timing fields."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Every folder of C or C++ that runs on the guest. tools/ is left out: it
# holds the patterns themselves, and its Python never runs on the guest.
SOURCE_DIRS = {"src", "libwarp", "tests", "engine", "ventd", "probes"}
EVIDENCE_DIRS = {"docs", "evidence"}
BANNED = {
    "APS": re.compile(r"\bSchedCtl\s*\(\s*SCHED_APS\w*\b"),
    "PPS": re.compile(r"/pps/"),
    "HAM": re.compile(r"\bham_\w+\s*\("),
    "io-pkt": re.compile(r"\bio-pkt\b"),
    "Qnet": re.compile(r"\bqnet\b", re.IGNORECASE),
    "syslogd": re.compile(r"\bsyslogd\b"),
    "InterruptAttach": re.compile(r"\bInterruptAttach\w*\s*\("),
    "std::format": re.compile(r"\bstd\s*::\s*format\b"),
    "std::jthread": re.compile(r"\bstd\s*::\s*jthread\b"),
    "<expected>": re.compile(r"<\s*expected\s*>"),
    "std::print": re.compile(r"\bstd\s*::\s*print\b"),
}
BUILD_FLAG = re.compile(r"(?<![\w-])-std=gnu\+\+20(?![\w+])")
PRIVATE_FIELDS = {"per_wake", "wake_cost", "ns_per_wake"}
FIELD = re.compile(r"""("(?:[^"\\]|\\.)*"|'[^'\n]*'|\b[a-zA-Z_]\w*)\s*[:=]""")


def is_build_file(path: Path) -> bool:
    return (path.name.lower() in {"makefile", "gnumakefile", "cmakelists.txt", "meson.build",
                                  "build", "build.bazel", "configure", "configure.ac"}
            or path.suffix.lower() in {".mk", ".mak", ".cmake", ".ninja", ".sh", ".yml", ".yaml"})


def private_fields(text: str):
    for match in FIELD.finditer(text):
        key = match[1]
        if key.startswith('"'):
            try:
                key = json.loads(key)
            except ValueError:
                continue
        elif key.startswith("'"):
            key = key[1:-1]
        if key in PRIVATE_FIELDS:
            yield key, match.start()


def scan(root: Path) -> list[str]:
    findings = []

    def report(rule: str, offset: int) -> None:
        line = text.count("\n", 0, offset) + 1
        findings.append(f"{path.relative_to(root)}:{line}: {rule}")

    for directory, dirs, files in os.walk(root):
        relative = Path(directory).relative_to(root)
        if not relative.parts or relative.parts[0] not in EVIDENCE_DIRS:
            dirs[:] = sorted(d for d in dirs if (d == ".github" or not d.startswith((".", "build-")))
                             and d not in {"__pycache__", "build", "dist", "node_modules", "out", "venv"})
        for filename in sorted(files):
            path = Path(directory) / filename
            top = path.relative_to(root).parts[0]
            build = is_build_file(path)
            if top not in SOURCE_DIRS | EVIDENCE_DIRS and not build:
                continue
            if path.is_symlink():
                continue
            raw = path.read_bytes()
            if b"\0" in raw:
                continue
            text = raw.decode("utf-8", errors="replace")
            if top in SOURCE_DIRS:
                for name, pattern in BANNED.items():
                    for match in pattern.finditer(text):
                        report(name, match.start())
            if build:
                for match in BUILD_FLAG.finditer(text):
                    report("-std=gnu++20", match.start())
            if top in EVIDENCE_DIRS:
                for key, offset in private_fields(text):
                    report(f"private timing field {key}", offset)
    return findings


def main() -> int:
    try:
        findings = scan(ROOT)
    except OSError as error:
        print(f"check_banned_api: {error}", file=sys.stderr)
        return 1
    for finding in findings:
        print(f"FAIL {finding}")
    print(f"check_banned_api: {len(findings)} violation(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
