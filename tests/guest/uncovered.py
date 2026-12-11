#!/usr/bin/env python3
"""Planted test: warpd catches a wait that escapes libwarp.

Runs tests/guest/planted_uncovered.c as the only member of a fresh warpd. The
program waits 2 seconds in sigtimedwait(), whose kernel timeout libwarp does
not wrap, then sleeps one virtual day through libwarp. Pass requires all of:
  - exactly one `uncovered` event, under warpd's slot, naming member 0,
    thread 0 and state SIGWAITINFO;
  - virtual time did not move across the escaped wait (steps 1 and 2 at
    virtual 0), and the libwarp sleep after it lands exactly one day later;
  - the footer and tools/verify_evidence.py agree on NO_FAILURE.

Usage: python3 -I tests/guest/uncovered.py [--warpd PATH] [--label TEXT]
--warpd runs an older warpd binary in place of build-qnx/engine/warpd (the red
run before the idle-sampling fix); runs.json records its SHA-256.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from planted_run import finish, run_planted  # noqa: E402
from tools.verify_evidence import WARPD_MEMBER, read_run  # noqa: E402

DAY = 86_400 * 10**9


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--warpd", type=Path)
    ap.add_argument("--label", default="")
    args = ap.parse_args(argv)
    p = run_planted("planted_uncovered", "planted-uncovered-wait", warpd=args.warpd)
    out, stdout = p.log, p.stdout
    lines = out.read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in lines[1:-1]]
    footer = json.loads(lines[-1])
    unc = [e for e in events if e["kind"] == "uncovered"]
    reads = [(e["detail"].get("step"), e["vns"]) for e in events if e["kind"] == "read"]
    checks = [
        ("member exited 0", "member exit 0" in stdout),
        ("one uncovered event under the warpd slot, for member 0 thread 0 in SIGWAITINFO",
         len(unc) == 1 and unc[0]["member"] == WARPD_MEMBER
         and unc[0]["detail"] == {"member": 0, "tid": 0, "state": "SIGWAITINFO"}),
        ("virtual time held across the escaped wait; the libwarp sleep landed one day later",
         reads == [(1, 0), (2, 0), (3, DAY)]),
        ("warpd footer says NO_FAILURE", footer["outcome"] == "NO_FAILURE"),
    ]
    try:
        checks.append(("verifier reads NO_FAILURE", read_run(out).outcome == "NO_FAILURE"))
    except ValueError as error:
        checks.append((f"verifier reads the log ({error})", False))
    return finish(p, "uncovered", args.label, checks)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
