#!/usr/bin/env python3
"""Build the libwarp coverage register (docs/coverage.json) from on-target runs.

For every wrapper libwarp.so carries, three pieces of evidence:
  green   tests/guest/wraptest.c passes with libwarp.so preloaded
          (evidence/coverage/<wrapper>-green.txt);
  red     the same test fails with the mutant library that leaves that one
          wrapper out (evidence/coverage/<wrapper>-red.txt);
  static  libwarp.so exports the wrapper, the mutant does not, and wraptest
          imports it (evidence/coverage/static/<wrapper>.txt).
A row is COVERED only when all three hold (docs/PREREG.md); otherwise it is
UNCOVERED. Time paths libwarp does not wrap are listed as UNCOVERED with the
reason. Run engine/build.py (no arguments) first; the code must be committed,
and build-qnx/build-record.json must name this commit and every binary used.

Usage: python3 -I tests/guest/coverage.py [wrapper ...]
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.run_counted import build_record_problem, git, guest  # noqa: E402
from tools.elfsyms import read_symbols  # noqa: E402
from tools.verify_evidence import coverage_arm  # noqa: E402

WRAPPERS = ["clock_gettime", "time", "gettimeofday", "ClockTime", "ClockTime_r", "clock_nanosleep", "nanosleep",
            "sleep", "usleep", "timer_create", "timer_settime", "timer_gettime", "timer_getoverrun", "timer_delete"]
UNCOVERED = [
    ("TimerTimeout", "not wrapped yet. libc's timed waits (sem_timedwait, sem_clockwait, pthread_cond_timedwait, "
                     "pthread_cond_clockwait, pthread_mutex_timedlock, mq_timedreceive, poll, select, sigtimedwait) "
                     "arm a real kernel timeout through it (probe P3). warpd sees such a wait as a thread blocked with "
                     "a timeout, logs an uncovered event and makes the run VOID instead of advancing past it."),
    ("TimerTimeout_r", "not wrapped yet; same paths as TimerTimeout (condition-variable waits use the _r form)."),
    ("ClockCycles", "inline rdtsc, cannot be interposed. tools/surface_check.py rejects it in the demo target."),
    ("clock_gettime_mon_ns", "QNX libc extra, not wrapped. surface_check rejects it in the demo target."),
    ("clock_gettime_rt_ns", "QNX libc extra, not wrapped. surface_check rejects it in the demo target."),
    ("clock_gettime_ns", "QNX libc extra, not wrapped. surface_check rejects it in the demo target."),
    ("alarm", "not wrapped. surface_check rejects it in the demo target."),
    ("setitimer", "not wrapped. surface_check rejects it in the demo target."),
    ("TimerCreate", "kernel call, not wrapped (libwarp wraps timer_create above it)."),
    ("TimerSettime", "kernel call, not wrapped (libwarp wraps timer_settime above it)."),
    ("system page reads", "libraries that read time from the system page directly (libslog2 timestamps, probe P10) "
                          "see real time; log lines carry virtual time only in their text."),
    ("static binaries", "LD_PRELOAD cannot reach a statically linked program."),
]
# Why a mutant can pass when its wrapper is left out: the libc call it falls
# back to reaches another wrapper. The row still stays UNCOVERED (the rule
# needs a red run), with this as the reason.
NOT_RED = {
    "usleep": "QNX 8.0 libc's usleep calls nanosleep through its PLT (objdump -R and -d of the SDP libc.so), "
              "so with the usleep wrapper left out the call still lands in libwarp's nanosleep and the "
              "exact-value test passes. The red run cannot show that this wrapper is needed.",
}
COV = ROOT / "evidence" / "coverage"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exports(path: Path, name: str) -> bool:
    return any(s.name == name and s.exported for s in read_symbols(path))


def imports(path: Path, name: str) -> bool:
    return any(s.name == name and not s.defined for s in read_symbols(path))


def run_case(lib_remote: str, lib_local: Path, wrapper: str, kind: str, code_sha: str) -> tuple[Path, bool]:
    """Run one arm on the guest and judge it with tools/verify_evidence.coverage_arm.

    The checker that later reads the transcript is the one that decides here,
    so the harness cannot accept a transcript the checker would refuse (a
    failed guest command, a missing or repeated status line).
    """
    cmd = f"/tmp/ln/cover1.sh {lib_remote} {wrapper}"
    res = guest("run", "--timeout", "120", "--", cmd, timeout=120)
    body = (
        f"wrapper: {wrapper}\nrun: {kind} ({'expects PASS' if kind == 'green' else 'expects FAIL'})\n"
        f"code_sha: {code_sha}\nlibrary: {lib_local.relative_to(ROOT / 'build-qnx').as_posix()} "
        f"sha256 {sha(lib_local)}\nwarpd sha256 {sha(ROOT / 'build-qnx' / 'engine' / 'warpd')}\n"
        f"wraptest sha256 {sha(ROOT / 'build-qnx' / 'tests' / 'wraptest')}\n"
        f"guest command: {cmd}\nguest exit: {res.returncode}\n"
        f"--- guest output ---\n{res.stdout.strip()}\n--- end ---\n")
    problem, _ = coverage_arm(body + "verdict: as expected\n", wrapper, kind)
    out = COV / f"{wrapper}-{kind}.txt"
    out.write_text(body + ("verdict: as expected\n" if problem is None else f"verdict: NOT as expected ({problem})\n"))
    return out, problem is None


def binaries_problem(code_sha: str, built: dict[str, str]) -> str | None:
    """Every binary coverage runs or inspects must be the full build of code_sha."""
    record_path = ROOT / "build-qnx" / "build-record.json"
    record = json.loads(record_path.read_text()) if record_path.exists() else None
    hashes = {name: sha(ROOT / rel) for name, rel in built.items() if (ROOT / rel).is_file()}
    return build_record_problem(record, code_sha, hashes, expected=built)


def main(argv: list[str]) -> int:
    wanted = argv or WRAPPERS
    if git("status", "--porcelain", "--", "libwarp", "tests/guest", "engine"):
        print("coverage: commit libwarp, engine and tests/guest first so code_sha is true")
        return 2
    code_sha = git("rev-parse", "HEAD")
    lib = ROOT / "build-qnx" / "libwarp" / "libwarp.so"
    test = ROOT / "build-qnx" / "tests" / "wraptest"
    built = {"warpd": "build-qnx/engine/warpd", "warp-run": "build-qnx/engine/warp-run",
             "libwarp.so": "build-qnx/libwarp/libwarp.so", "wraptest": "build-qnx/tests/wraptest"}
    for w in wanted:
        built[f"mutants/libwarp-no-{w}.so"] = f"build-qnx/libwarp/mutants/libwarp-no-{w}.so"
    problem = binaries_problem(code_sha, built)
    if problem:
        print(f"coverage: {problem}")
        return 2
    pushes = dict(built, **{"cover1.sh": "tests/guest/cover1.sh"})
    guest("run", "--timeout", "20", "--", "mkdir -p /tmp/ln/mutants")
    for remote, local in pushes.items():
        if guest("push", str(ROOT / local), f"/tmp/ln/{remote}", "--exec").returncode != 0:
            print(f"coverage: push of {local} failed")
            return 2
    (COV / "static").mkdir(parents=True, exist_ok=True)
    rows = []
    for w in wanted:
        mutant = ROOT / "build-qnx" / "libwarp" / "mutants" / f"libwarp-no-{w}.so"
        green, g_ok = run_case("/tmp/ln/libwarp.so", lib, w, "green", code_sha)
        red, r_ok = run_case(f"/tmp/ln/mutants/libwarp-no-{w}.so", mutant, w, "red", code_sha)
        hit = exports(lib, w) and not exports(mutant, w) and imports(test, w)
        static = COV / "static" / f"{w}.txt"
        static.write_text(
            f"wrapper: {w}\ncode_sha: {code_sha}\n"
            f"libwarp.so exports {w}: {'yes' if exports(lib, w) else 'no'} (sha256 {sha(lib)})\n"
            f"libwarp-no-{w}.so exports {w}: {'yes' if exports(mutant, w) else 'no'} (sha256 {sha(mutant)})\n"
            f"wraptest imports {w}: {'yes' if imports(test, w) else 'no'} (sha256 {sha(test)})\n"
            f"static hit: {'yes' if hit else 'no'}\n")
        covered = g_ok and r_ok and hit
        row = {"wrapper": w, "status": "COVERED" if covered else "UNCOVERED",
               "file": "libwarp/" + ("warp_clock.c" if w in WRAPPERS[:5] else
                                    "warp_sleep.c" if w in WRAPPERS[5:9] else "warp_timer.c"),
               "green_log": green.relative_to(ROOT).as_posix(), "red_mutant_log": red.relative_to(ROOT).as_posix(),
               "static_hit": static.relative_to(ROOT).as_posix()}
        if not covered:
            row["note"] = f"green {'ok' if g_ok else 'failed'}, red {'ok' if r_ok else 'did not fail'}, " \
                          f"static hit {'yes' if hit else 'no'}"
            if g_ok and hit and not r_ok and w in NOT_RED:
                row["note"] += ". " + NOT_RED[w]
        rows.append(row)
        print(f"{w}: green {'PASS' if g_ok else 'FAIL'}, red {'FAIL as expected' if r_ok else 'NOT red'}, "
              f"static {'yes' if hit else 'no'} -> {row['status']}", flush=True)
    for name, why in UNCOVERED:
        rows.append({"wrapper": name, "status": "UNCOVERED", "note": why})
    doc = {
        "format": "longnight-coverage/1",
        "about": "libwarp coverage register. COVERED needs a green on-target test, a red run with the mutant library "
                 "that leaves the wrapper out, and a static hit (docs/PREREG.md). Built by tests/guest/coverage.py.",
        "code_sha": code_sha,
        "wrappers": rows,
    }
    (ROOT / "docs" / "coverage.json").write_text(json.dumps(doc, indent=1) + "\n")
    covered = sum(r["status"] == "COVERED" for r in rows)
    print(f"coverage: {covered} COVERED, {len(rows) - covered} UNCOVERED; wrote docs/coverage.json")
    return 0 if all(r["status"] == "COVERED" for r in rows if r["wrapper"] in wanted) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
