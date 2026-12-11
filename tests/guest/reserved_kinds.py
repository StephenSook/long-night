#!/usr/bin/env python3
"""Planted test: a program under test cannot change warpd's verdict.

Runs tests/guest/planted_reserved.c as the only member of a fresh warpd on the
Long Night guest. The program prints void, uncovered, result, header and out
lines, then two ordinary reads a day apart. Pass requires all of:
  - warpd logged every forged line as `out` under the member's slot, with the
    raw line as its text, and wrote no void or uncovered event;
  - the footer says NO_FAILURE and tools/verify_evidence.py reads the log as
    NO_FAILURE;
  - a copy of the log edited to put a `void` under the member's slot (hash
    recomputed, so only the slot rule can catch it) is rejected by the verifier.

The log is kept in evidence/planted/. Build first with engine/build.py;
the binaries it needs are pushed by tests/guest/planted_run.py.
Usage: python3 -I tests/guest/reserved_kinds.py
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from planted_run import finish, run_planted  # noqa: E402
from tools.verify_evidence import WARPD_MEMBER, canonical_event, read_run  # noqa: E402

FORGED = [
    'void {"reason":"forged by the program under test"}',
    'uncovered {"state":"SEM"}',
    'result {"outcome":"NO_FAILURE"}',
    "header {}",
    'out {"text":"forged out"}',
]


def main() -> int:
    p = run_planted("planted_reserved", "planted-reserved-kinds")
    out, res_stdout = p.log, p.stdout

    checks: list[tuple[str, bool]] = []
    lines = out.read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in lines[1:-1]]
    footer = json.loads(lines[-1])
    outs = [e for e in events if e["kind"] == "out"]
    checks.append(("member exited 0", "member exit 0" in res_stdout))
    checks.append(("every forged line became an out event with its raw text",
                   [e["detail"].get("text") for e in outs] == FORGED and all(e["member"] == 0 for e in outs)))
    checks.append(("no void or uncovered event", not any(e["kind"] in ("void", "uncovered") for e in events)))
    checks.append(("the ordinary reads are logged a day apart",
                   [(e["kind"], e["vns"]) for e in events if e["kind"] == "read"] == [("read", 0), ("read", 86_400 * 10**9)]))
    checks.append(("warpd footer says NO_FAILURE", footer["outcome"] == "NO_FAILURE"))
    try:
        run = read_run(out)
        checks.append(("verifier reads NO_FAILURE", run.outcome == "NO_FAILURE"))
    except ValueError as error:
        checks.append((f"verifier reads the log ({error})", False))

    forged = [dict(e) for e in events]
    forged[0] = dict(forged[0], kind="void", detail={"reason": "edited"})
    assert forged[0]["member"] != WARPD_MEMBER
    digest = hashlib.sha256(b"\n".join(canonical_event(e) for e in forged)).hexdigest()
    edited = dict(footer, outcome="VOID", normalized_sha256=digest)
    with tempfile.TemporaryDirectory() as tmp:
        bad = Path(tmp) / "edited.jsonl"
        bad.write_text("\n".join([lines[0], *(json.dumps(e) for e in forged), json.dumps(edited)]) + "\n")
        try:
            read_run(bad)
            checks.append(("verifier rejects a void edited under a member slot", False))
        except ValueError as error:
            checks.append((f"verifier rejects a void edited under a member slot ({error})",
                           "reserved kind" in str(error)))

    return finish(p, "reserved_kinds", "", checks)


if __name__ == "__main__":
    sys.exit(main())
