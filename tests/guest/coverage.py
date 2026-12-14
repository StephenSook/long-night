#!/usr/bin/env python3
"""Build the libwarp coverage register (docs/coverage.json) from on-target runs.

For every wrapper libwarp.so carries, three pieces of evidence:
  green   tests/guest/wraptest.c passes with libwarp.so preloaded
          (evidence/coverage-2/<wrapper>-green.txt);
  red     the same test fails with the mutant library that leaves out the
          wrapper and every libwarp wrapper libc's own version of the call
          reaches (docs/coverage-chains.json, docs/PREREG.md 2026-12-11)
          (evidence/coverage-2/<wrapper>-red.txt);
  static  libwarp.so exports the wrapper and the rest of its chain, the mutant
          exports none of them, and wraptest imports the wrapper
          (evidence/coverage-2/static/<wrapper>.txt).
A row is COVERED only when all three hold (docs/PREREG.md); otherwise it is
UNCOVERED. Time paths libwarp does not wrap are listed as UNCOVERED with the
reason. Run engine/build.py (no arguments) first; the code must be committed,
and build-qnx/build-record.json must name this commit and every binary used.
The files in evidence/coverage/ are the first register's and are kept as they
are; this script never writes there.

A repeat (--evidence-dir DIR, a new folder directly under evidence/) runs
every wrapper into DIR and writes its register to DIR/coverage.json, leaving
docs/coverage.json and evidence/coverage-2/ as they are.

Usage: python3 -I tests/guest/coverage.py [wrapper ...]
       python3 -I tests/guest/coverage.py --evidence-dir DIR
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

# Each wrapper and the libwarp source file that holds it.
FILES = {
    "warp_clock.c": ["clock_gettime", "time", "gettimeofday", "ClockTime", "ClockTime_r"],
    "warp_sleep.c": ["clock_nanosleep", "nanosleep", "sleep", "usleep", "delay"],
    "warp_timer.c": ["timer_create", "timer_settime", "timer_gettime", "timer_getoverrun", "timer_delete"],
    "warp_tt.c": ["TimerTimeout", "TimerTimeout_r"],
    "warp_wait.c": ["sem_timedwait", "sem_clockwait", "sem_timedwait_np", "sem_timedwait_monotonic",
                    "mq_timedreceive", "mq_clockreceive", "mq_timedreceive_monotonic", "mq_timedsend",
                    "mq_clocksend", "mq_timedsend_monotonic", "poll", "ppoll", "select", "pselect",
                    "pthread_cond_timedwait", "pthread_cond_clockwait"],
}
WRAPPERS = [w for names in FILES.values() for w in names]
FILE_OF = {w: f for f, names in FILES.items() for w in names}
# warpd --epoch per row. The timed-wait rows start CLOCK_REALTIME in 2001, so
# a red run's real-time absolute deadline has already passed and the run ends
# at once (their tests read the clock, so they hold for any epoch). The
# TimerTimeout rows start it in 2100: their test needs a virtual
# CLOCK_REALTIME far ahead of the real one. Other rows keep warpd's 2027.
EPOCHS = {**{w: "1000000000" for w in FILES["warp_wait.c"]}, **{w: "4102444800" for w in FILES["warp_tt.c"]}}
UNWRAPPED_TIMED = ("Not wrapped. For a future deadline set through TimerTimeout or TimerTimeout_r, libwarp clears "
                   "TIMER_ABSTIME and passes the remaining virtual time to the kernel as a relative timeout. The wait "
                   "uses real time. warpd marks the run VOID if a scan sees it. A short wait can escape the scan "
                   "(docs/ASSUMPTIONS.md).")
# What a COVERED row does not promise.
LIMITS = {
    **dict.fromkeys(FILES["warp_wait.c"],
                    "exact for single-thread members (the counted shape): the thread parks on warpd until the virtual "
                    "deadline, so something another process makes ready during the wait is seen at the deadline, not at "
                    "once."),
    "timer_getoverrun":
        "exact when the timer is the only source of its signal. If another timer, kill() or sigqueue() raises the same "
        "blocked signal, the kernel keeps both and warpd cannot, so warpd voids the run when it sees them pending "
        "together. It cannot see every case: one raised by kill() or sigqueue() after the timer's own signal was taken "
        "is counted as the timer's. After sigwait() takes a signal that was already pending, the QNX 8.0 kernel can "
        "count the next expirations as overruns and raise nothing. libwarp raises the next one.",
}
UNCOVERED = [
    ("TimerTimeout, a future timeout on another kernel call",
     "TimerTimeout and TimerTimeout_r keep only the sleep form (_NTO_TIMEOUT_NANOSLEEP) and an immediate or "
     "already-passed timeout on virtual time (rows above). A timeout still in the future on the next kernel call "
     "(MsgSend, MsgReceive, SyncMutexLock and the like) uses the real clock. libwarp clears TIMER_ABSTIME and passes "
     "the remaining virtual time to the kernel as a relative timeout. warpd voids the run if a scan sees the armed "
     "kernel timeout."),
    ("pthread_mutex_timedlock, its _np, _monotonic and clocklock forms, mtx_timedlock", UNWRAPPED_TIMED),
    ("pthread_rwlock_timedrdlock, timedwrlock, clockrdlock, clockwrlock", UNWRAPPED_TIMED),
    ("pthread_timedjoin, pthread_timedjoin_np, pthread_timedjoin_monotonic", UNWRAPPED_TIMED),
    ("sigtimedwait", UNWRAPPED_TIMED),
    ("cnd_timedwait, __pthread_cond_timedwait, pthread_sleepon_timedwait, intr_timed_wait", UNWRAPPED_TIMED),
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
COV = ROOT / "evidence" / "coverage-2"
CHAINS = ROOT / "docs" / "coverage-chains.json"


def load_chains() -> dict[str, list[str]]:
    """Each wrapper's chain: the wrapper first, then what libc's version reaches."""
    chains = json.loads(CHAINS.read_text())["chains"]
    for w in WRAPPERS:
        if not chains.get(w) or chains[w][0] != w or not set(chains[w]) <= set(WRAPPERS):
            raise SystemExit(f"coverage: docs/coverage-chains.json has no valid chain for {w}")
    return chains


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exports(path: Path, name: str) -> bool:
    return any(s.name == name and s.exported for s in read_symbols(path))


def imports(path: Path, name: str) -> bool:
    return any(s.name == name and not s.defined for s in read_symbols(path))


def run_case(lib_remote: str, lib_local: Path, wrapper: str, kind: str, code_sha: str,
             out_dir: Path) -> tuple[Path, bool]:
    """Run one arm on the guest and judge it with tools/verify_evidence.coverage_arm.

    The checker that later reads the transcript is the one that decides here,
    so the harness cannot accept a transcript the checker would refuse (a
    failed guest command, a missing or repeated status line).
    """
    cmd = f"/tmp/ln/cover1.sh {lib_remote} {wrapper}" + (f" {EPOCHS[wrapper]}" if wrapper in EPOCHS else "")
    res = guest("run", "--timeout", "120", "--", cmd, timeout=120)
    body = (
        f"wrapper: {wrapper}\nrun: {kind} ({'expects PASS' if kind == 'green' else 'expects FAIL'})\n"
        f"code_sha: {code_sha}\nlibrary: {lib_local.relative_to(ROOT / 'build-qnx').as_posix()} "
        f"sha256 {sha(lib_local)}\nwarpd sha256 {sha(ROOT / 'build-qnx' / 'engine' / 'warpd')}\n"
        f"wraptest sha256 {sha(ROOT / 'build-qnx' / 'tests' / 'wraptest')}\n"
        f"guest command: {cmd}\nguest exit: {res.returncode}\n"
        f"--- guest output ---\n{res.stdout.strip()}\n--- end ---\n")
    problem, _ = coverage_arm(body + "verdict: as expected\n", wrapper, kind)
    out = out_dir / f"{wrapper}-{kind}.txt"
    out.write_text(body + ("verdict: as expected\n" if problem is None else f"verdict: NOT as expected ({problem})\n"))
    return out, problem is None


def binaries_problem(code_sha: str, built: dict[str, str]) -> str | None:
    """Every binary coverage runs or inspects must be the full build of code_sha."""
    record_path = ROOT / "build-qnx" / "build-record.json"
    record = json.loads(record_path.read_text()) if record_path.exists() else None
    hashes = {name: sha(ROOT / rel) for name, rel in built.items() if (ROOT / rel).is_file()}
    return build_record_problem(record, code_sha, hashes, expected=built)


def main(argv: list[str]) -> int:
    repeat = None
    if argv[:1] == ["--evidence-dir"]:
        if len(argv) != 2:
            print("coverage: --evidence-dir takes one folder and runs every wrapper")
            return 2
        repeat = Path(argv[1]).resolve()
        if repeat.parent != (ROOT / "evidence").resolve() or repeat == COV.resolve() or repeat.exists():
            print("coverage: --evidence-dir must be a new folder directly under evidence/")
            return 2
        argv = []
    wanted = argv or WRAPPERS
    if not set(wanted) <= set(WRAPPERS):
        print(f"coverage: unknown wrapper(s): {sorted(set(wanted) - set(WRAPPERS))}")
        return 2
    if git("status", "--porcelain", "--", "libwarp", "tests/guest", "engine", "docs/coverage-chains.json"):
        print("coverage: commit libwarp, engine, tests/guest and docs/coverage-chains.json first so code_sha is true")
        return 2
    chains = load_chains()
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
    # The chains were read from one libc: refuse to run on a guest whose libc differs.
    libc_copy = ROOT / ".private" / "coverage-libc.so.6"
    libc_copy.parent.mkdir(parents=True, exist_ok=True)
    if guest("pull", "/usr/lib/libc.so.6", str(libc_copy)).returncode != 0:
        print("coverage: could not pull the guest's /usr/lib/libc.so.6 to check it against the chains")
        return 2
    want_libc = json.loads(CHAINS.read_text())["libc_sha256"]
    if sha(libc_copy) != want_libc:
        print(f"coverage: the guest libc hashes {sha(libc_copy)}; docs/coverage-chains.json was read from {want_libc}")
        return 2
    pushes = dict(built, **{"cover1.sh": "tests/guest/cover1.sh"})
    guest("run", "--timeout", "20", "--", "mkdir -p /tmp/ln/mutants")
    for remote, local in pushes.items():
        if guest("push", str(ROOT / local), f"/tmp/ln/{remote}", "--exec").returncode != 0:
            print(f"coverage: push of {local} failed")
            return 2
    # A partial run is for development: its files go to .private/, never next
    # to a register they could contradict.
    out_dir = repeat or (COV if not argv else ROOT / ".private" / "coverage-partial")
    (out_dir / "static").mkdir(parents=True, exist_ok=True)
    rows = []
    for w in wanted:
        mutant = ROOT / "build-qnx" / "libwarp" / "mutants" / f"libwarp-no-{w}.so"
        green, g_ok = run_case("/tmp/ln/libwarp.so", lib, w, "green", code_sha, out_dir)
        red, r_ok = run_case(f"/tmp/ln/mutants/libwarp-no-{w}.so", mutant, w, "red", code_sha, out_dir)
        chain = chains[w]
        lib_all = all(exports(lib, c) for c in chain)
        mutant_none = not any(exports(mutant, c) for c in chain)
        hit = exports(lib, w) and not exports(mutant, w) and imports(test, w) and lib_all and mutant_none
        static = out_dir / "static" / f"{w}.txt"
        static.write_text(
            f"wrapper: {w}\ncode_sha: {code_sha}\n"
            f"libwarp.so exports {w}: {'yes' if exports(lib, w) else 'no'} (sha256 {sha(lib)})\n"
            f"libwarp-no-{w}.so exports {w}: {'yes' if exports(mutant, w) else 'no'} (sha256 {sha(mutant)})\n"
            f"wraptest imports {w}: {'yes' if imports(test, w) else 'no'} (sha256 {sha(test)})\n"
            f"mutant leaves out (docs/coverage-chains.json): {' '.join(chain)}\n"
            f"libwarp.so exports all of them: {'yes' if lib_all else 'no'}\n"
            f"libwarp-no-{w}.so exports none of them: {'yes' if mutant_none else 'no'}\n"
            f"static hit: {'yes' if hit else 'no'}\n")
        covered = g_ok and r_ok and hit
        row = {"wrapper": w, "status": "COVERED" if covered else "UNCOVERED", "file": f"libwarp/{FILE_OF[w]}",
               "green_log": green.relative_to(ROOT).as_posix(), "red_mutant_log": red.relative_to(ROOT).as_posix(),
               "static_hit": static.relative_to(ROOT).as_posix(), "mutant_leaves_out": chain}
        if w in LIMITS:
            row["limit"] = LIMITS[w]
        if len(chain) > 1:
            row["note"] = (f"libc's own {w} reaches {', '.join(chain[1:])} through its PLT, so the red run's mutant "
                           f"leaves those out too. The red run shows the test fails on libc's real-time path; it does "
                           f"not show that the {w} wrapper alone is needed.")
        if not covered:
            row["note"] = (f"green {'ok' if g_ok else 'failed'}, red {'ok' if r_ok else 'did not fail'}, "
                           f"static hit {'yes' if hit else 'no'}") + (". " + row["note"] if "note" in row else "")
        rows.append(row)
        print(f"{w}: green {'PASS' if g_ok else 'FAIL'}, red {'FAIL as expected' if r_ok else 'NOT red'}, "
              f"static {'yes' if hit else 'no'} -> {row['status']}", flush=True)
    if argv:
        print("coverage: partial run; docs/coverage.json not written (run with no arguments for the register)")
        return 0 if all(r["status"] == "COVERED" for r in rows) else 1
    for name, why in UNCOVERED:
        rows.append({"wrapper": name, "status": "UNCOVERED", "note": why})
    doc = {
        "format": "longnight-coverage/2",
        "about": "libwarp coverage register. COVERED needs a green on-target test, a red run with a mutant library "
                 "that leaves out the wrapper and every libwarp wrapper libc's own version of the call reaches "
                 "(docs/coverage-chains.json), and a static hit (docs/PREREG.md, 2026-12-11 amendment). "
                 "Built by tests/guest/coverage.py.",
        "code_sha": code_sha,
        "wrappers": rows,
    }
    register = (repeat / "coverage.json") if repeat else ROOT / "docs" / "coverage.json"
    register.write_text(json.dumps(doc, indent=1) + "\n")
    covered = sum(r["status"] == "COVERED" for r in rows)
    print(f"coverage: {covered} COVERED, {len(rows) - covered} UNCOVERED; "
          f"wrote {register.relative_to(ROOT).as_posix()}")
    return 0 if all(r["status"] == "COVERED" for r in rows if r["wrapper"] in wanted) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
