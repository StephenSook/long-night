#!/usr/bin/env python3
"""Check that a demo target's time surface is exactly what libwarp covers.

A target passes only if its only time imports are clock_gettime and
clock_nanosleep, it imports no thread API, and its executable segments hold no
inline cycle-counter read (rdtsc 0F 31 or rdtscp 0F 01 F9; QNX's ClockCycles()
compiles to rdtsc and cannot be interposed). Anything else would let the
program see real time behind libwarp's back.

Usage: python3 -I tools/surface_check.py <elf> [<elf> ...] [--expect-fail]
Exit status: 0 every file passes (or, with --expect-fail, every file fails),
1 otherwise, 2 if a file could not be read or had nothing to check.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from elfsyms import read_symbols  # noqa: E402

ALLOWED_TIME = {"clock_gettime", "clock_nanosleep"}
# Names that read time, wait with a timeout or arm a timer. The pattern catches
# families (clock_gettime_mon_ns, timer_timeout_r, TimerSettime, ...); the
# explicit set catches the ones whose names do not say so.
TIME_PATTERN = re.compile(r"(?i)(time|sleep|clock|alarm|itimer|timeout)")
TIME_NAMES = {"poll", "ppoll", "select", "pselect", "sigtimedwait", "sem_timedwait", "sem_clockwait",
              "pthread_cond_timedwait", "pthread_cond_clockwait", "pthread_mutex_timedlock",
              "mq_timedreceive", "mq_timedsend", "MsgReceive", "MsgReceivev", "MsgReceivePulse",
              "SyncCondvarWait", "SyncCondvarWait_r", "SyncSemWait", "SyncSemWait_r", "ClockCycles",
              "ClockPeriod", "ClockPeriod_r", "ClockAdjust", "ClockAdjust_r", "_syspage_time"}
THREAD_PATTERN = re.compile(r"^(pthread_|thrd_|Thread(Create|Ctl)|__cxa_thread_atexit|fork$|vfork$|spawn|posix_spawn)")
RDTSC = (b"\x0f\x31", b"\x0f\x01\xf9")
PT_LOAD, PF_X = 1, 1
PHDR = struct.Struct("<IIQQQQQQ")


def exec_bytes(data: bytes) -> list[bytes]:
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise ValueError("not an ELF64 little-endian file")
    phoff, = struct.unpack_from("<Q", data, 32)
    phentsize, phnum = struct.unpack_from("<HH", data, 54)
    segs = []
    for i in range(phnum):
        p_type, p_flags, p_offset, _, _, p_filesz, _, _ = PHDR.unpack_from(data, phoff + i * phentsize)
        if p_type == PT_LOAD and p_flags & PF_X:
            segs.append(data[p_offset:p_offset + p_filesz])
    return segs


def check(path: Path) -> list[str]:
    data = path.read_bytes()
    imports = sorted({s.name for s in read_symbols(path) if not s.defined and s.name})
    segs = exec_bytes(data)
    if not imports or not segs or not any(segs):
        raise ValueError("no imports or no executable bytes to check")
    problems = []
    for name in imports:
        if name in ALLOWED_TIME:
            continue
        if name in TIME_NAMES or TIME_PATTERN.search(name):
            problems.append(f"time API outside the covered surface: {name}")
        elif THREAD_PATTERN.search(name):
            problems.append(f"thread API: {name}")
    for seg in segs:
        for pattern in RDTSC:
            at = seg.find(pattern)
            if at >= 0:
                problems.append(f"inline cycle-counter read ({pattern.hex(' ')}) in an executable segment")
    return problems


def main(argv: list[str]) -> int:
    expect_fail = "--expect-fail" in argv
    files = [Path(a) for a in argv if a != "--expect-fail"]
    if not files:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    ok = True
    for f in files:
        try:
            problems = check(f)
        except (OSError, ValueError, struct.error) as error:
            print(f"{f}: ERROR ({error})")
            return 2
        verdict = "FAIL" if problems else "PASS"
        print(f"{f}: {verdict}")
        for p in problems:
            print(f"  {p}")
        ok &= bool(problems) == expect_fail
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
