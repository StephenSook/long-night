#!/usr/bin/env python3
"""Check for unsupported APIs and private timing fields.

The scan also counts the C and C++ files it read under the guest source
folders and fails below a floor (--min-sources, default MIN_SOURCES), so a
scan that walked nothing, or far less than the repo holds, cannot pass.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Every folder of C or C++ that runs on the guest. tools/ is left out: it
# holds the patterns themselves, and its Python never runs on the guest.
SOURCE_DIRS = {"src", "libwarp", "tests", "engine", "ventd", "probes",
               "realprog/coremqtt/glue", "docs/codelab/src"}
EVIDENCE_DIRS = {"docs", "evidence"}
BANNED = {
    "APS": re.compile(r"\bSchedCtl\s*\(\s*SCHED_APS\w*\b"),
    "PPS": re.compile(r"/pps/"),
    "HAM": re.compile(r"\bham_\w+\s*\("),
    "io-pkt": re.compile(r"\bio-pkt\b"),
    "Qnet": re.compile(r"\bqnet\b", re.IGNORECASE),
    "syslogd": re.compile(r"\bsyslogd\b"),
    # Exactly InterruptAttach(): InterruptAttachThread() and InterruptAttachEvent()
    # are supported on QNX 8.0.
    "InterruptAttach": re.compile(r"\bInterruptAttach\s*\("),
    "std::format": re.compile(r"\bstd\s*::\s*format\b"),
    "std::jthread": re.compile(r"\bstd\s*::\s*jthread\b"),
    "<expected>": re.compile(r"<\s*expected\s*>"),
    "std::print": re.compile(r"\bstd\s*::\s*print\b"),
}
C_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp"}
# 38 C/C++ files under the guest source folders on 2026-12-11, less a margin.
MIN_SOURCES = 30
BUILD_FLAG = re.compile(r"(?<![\w-])-std=gnu\+\+20(?![\w+])")
# Field names that would carry a QNX timing or performance number (licence
# 4.6(i)): scanned in evidence, docs, every guest source folder, config/ and
# web/, prose included.
PRIVATE_FIELDS = {"per_wake", "wake_cost", "ns_per_wake"}
# Field names for a comparison of the two twins' clocks: a ratio, a speed-up,
# "x faster", a rate of wakes or of virtual days per real minute. The panel
# may show both clocks side by side; nothing may compute or name one from
# the other. Scanned in the same places, in code and data files only (prose
# like "contrast ratio: 13.38" in a README is not a field), and never as part
# of a hyphenated name (CSS aspect-ratio).
CLOCK_FIELDS = {"ratio", "time_ratio", "clock_ratio", "speedup", "speed_up", "x_faster", "acceleration",
                "wake_rate", "wakes_per_second", "days_per_minute", "days_per_real_minute",
                "virtual_days_per_minute", "virtual_days_per_real_minute", "virtual_per_real"}
PROSE_SUFFIXES = {".md", ".markdown", ".txt", ".rst"}
# warpd's scan and poll counts with a value: polls come at a real-time
# interval, so either count gives a run's real duration. "[removed]" passes.
REAL_TIME_COUNT = re.compile(r"\b(polls|scans)\s*[=:]\s*\"?\d")
FIELD_DIRS = {"config", "web"}
FIELD = re.compile(r"""("(?:[^"\\]|\\.)*"|'[^'\n]*'|\b[a-zA-Z_]\w*)\s*[:=]""")
ESCAPED_FIELD = re.compile(r'\\"([a-zA-Z_]\w*)\\"\s*:')
# Keys that are not written as `key:` or `key =`: a subscript read or write
# (payload["speedup"] = 3, j["ratio"]), a computed object key ({["ratio"]: 1}),
# a setter call (m.set("ratio", 1), setattr(o, "ratio", 1)).
QUOTED = r"""("(?:[^"\\]|\\.)*"|'[^'\n]*'|`[^`\n]*`)"""
KEY_FORMS = [re.compile(r"\[\s*" + QUOTED + r"\s*\]"),
             re.compile(r"\.(?:set|setdefault|put|insert)\s*\(\s*" + QUOTED),
             # the receiver may itself be a call: getPayload(), make(a, b)
             re.compile(r"(?:setattr|Reflect\.set)\s*\(\s*(?:[^,()]|\([^()]*\))+,\s*" + QUOTED)]
# Known limit: a key built at run time (string concatenation, a variable, a
# template with a substitution) is not seen. This guard catches names written
# out; review catches the rest.


def is_build_file(path: Path) -> bool:
    return (path.name.lower() in {"makefile", "gnumakefile", "cmakelists.txt", "meson.build",
                                  "build", "build.bazel", "configure", "configure.ac"}
            or path.suffix.lower() in {".mk", ".mak", ".cmake", ".ninja", ".sh", ".yml", ".yaml"})


def private_fields(text: str, prose: bool = False):
    names = PRIVATE_FIELDS if prose else PRIVATE_FIELDS | CLOCK_FIELDS
    for match in FIELD.finditer(text):
        key = match[1]
        if key.startswith('"'):
            try:
                key = json.loads(key)
            except ValueError:
                continue
        elif key.startswith("'"):
            key = key[1:-1]
        elif match.start() > 0 and text[match.start() - 1] == "-" and key not in PRIVATE_FIELDS:
            continue  # part of a hyphenated name, such as CSS aspect-ratio
        if key in names:
            yield key, match.start()
    for match in ESCAPED_FIELD.finditer(text):
        if match[1] in names:
            yield match[1], match.start()
    if prose:
        return
    for form in KEY_FORMS:
        for match in form.finditer(text):
            key = match[1]
            try:
                key = json.loads(key) if key.startswith('"') else key[1:-1]
            except ValueError:
                continue
            if key in names:
                yield key, match.start()


def scan(root: Path) -> list[str]:
    return scan_counted(root)[0]


def scan_counted(root: Path) -> tuple[list[str], int]:
    """The findings, and how many C/C++ files under the guest source folders were read."""
    findings = []
    sources = 0

    def report(rule: str, offset: int) -> None:
        line = text.count("\n", 0, offset) + 1
        findings.append(f"{path.relative_to(root)}:{line}: {rule}")

    for directory, dirs, files in os.walk(root):
        relative = Path(directory).relative_to(root)
        source = any(relative.is_relative_to(folder) for folder in SOURCE_DIRS)
        if not relative.parts or relative.parts[0] not in EVIDENCE_DIRS:
            dirs[:] = sorted(d for d in dirs if (d == ".github" or not d.startswith((".", "build-")))
                             and d not in {"__pycache__", "build", "dist", "node_modules", "out", "venv"})
        for filename in sorted(files):
            path = Path(directory) / filename
            top = path.relative_to(root).parts[0]
            build = is_build_file(path)
            if not source and top not in EVIDENCE_DIRS | FIELD_DIRS and not build:
                continue
            if path.is_symlink():
                continue
            raw = path.read_bytes()
            if b"\0" in raw:
                continue
            text = raw.decode("utf-8", errors="replace")
            if source:
                sources += path.suffix.lower() in C_SUFFIXES
                for name, pattern in BANNED.items():
                    for match in pattern.finditer(text):
                        report(name, match.start())
            if build:
                for match in BUILD_FLAG.finditer(text):
                    report("-std=gnu++20", match.start())
            if source or top in EVIDENCE_DIRS | FIELD_DIRS:
                for match in REAL_TIME_COUNT.finditer(text):
                    report(f"real-time count {match[1]} with a value", match.start())
                for key, offset in private_fields(text, path.suffix.lower() in PROSE_SUFFIXES):
                    report(f"private timing field {key}", offset)
    return findings, sources


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--min-sources", type=int, default=MIN_SOURCES,
                    help="fail if fewer C/C++ files are scanned (default %(default)s)")
    args = ap.parse_args(argv)
    try:
        findings, sources = scan_counted(ROOT)
    except OSError as error:
        print(f"check_banned_api: {error}", file=sys.stderr)
        return 1
    for finding in findings:
        print(f"FAIL {finding}")
    floor_ok = sources >= args.min_sources
    if not floor_ok:
        print(f"FAIL scanned {sources} C/C++ file(s) under {', '.join(sorted(SOURCE_DIRS))}; "
              f"want at least {args.min_sources}")
    print(f"check_banned_api: {len(findings)} violation(s), {sources} C/C++ file(s) scanned")
    return 1 if findings or not floor_ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
