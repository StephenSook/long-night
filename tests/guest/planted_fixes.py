#!/usr/bin/env python3
"""Planted on-target tests for the engine guarantees warpd must keep.

Each test runs one fixture from tests/guest/ as member 0 of a fresh warpd and
checks the log. Run it once with an older warpd (--warpd PATH, the red run)
and once with the current build (the green run); evidence/planted/runs.json
records which binary each run used.

  signal   a virtual timer signals a thread parked in a long sleep: the sleep
           ends at the timer's instant with EINTR (planted_signal.c). The red
           run on the warpd before the unblock fix passes too: that warpd read
           the signalled thread as not quiet and waited for the unblock
           pulse, so the explicit _NTO_MI_UNBLOCK_REQ check is a guard.
  thread   a member starts a second thread: the run is VOID (planted_thread.c)
  timedreply the member parks on warpd under a TimerTimeout for SEND and
           REPLY: warpd must see the armed timeout and void the run with an
           uncovered REPLY wait (planted_timed_reply.c)
  shortthread a second thread logs one line and exits before any scan:
           the request from a thread other than the first makes the run
           VOID (planted_short_thread.c)
  deadtimer a timer armed by a thread that has since exited still reaches the
           process at its virtual instant (planted_deadtimer.c, warpd
           --allow-threads so the thread check does not void it first). The
           first two runs expected a delivery failure and a VOID; they show
           delivery works, so warpd's void-on-failure path has no target test.
  spawn    the member spawns a child that says hello and prints a fail line:
           under --admit-only the child is refused (planted_spawn.c)
  utf8     a literal e-acute, the escaped pair \\u00c3\\u00a9 and a byte that is
           not UTF-8 log as three different details (planted_utf8.c)
  lost     warpd is read with cat /dev/warp and then stopped while the member
           waits; the member's next sleep prints WARP LOST and exits 86, and
           the log is VOID (planted_lost.c)
  signalworker a worker wakes the first thread with a signal and exits
           unjoined (planted_signal_worker.c). Three arms: the warpd before
           this check (--old-warpd) sees no live second thread and lets the
           run finish; the current warpd voids it for the exited thread; and
           under warp-run --one-thread pthread_create fails with EAGAIN, so
           no second thread exists at all (the member exits 7)
  pingpong two members pass two shared semaphores back and forth while a
           third is parked for ten virtual seconds; the right order wakes
           member a at one second, then the parker (planted_pingpong.c). The
           old arm (--old-warpd) shows a scan reading a running member as
           blocked and waking the parker first; the current warpd counts only
           a park on warpd as quiet when the group has more than one member.
           The race is timing dependent, so --repeat runs each arm N times.
  selftest before /dev/warp exists warpd blocks three of its own threads
           (REPLY on a warpd channel, a condvar wait, a timed condvar wait)
           and reads them back through the scan's DCMD_PROC_TIDSTATUS call.
           Two arms: as built (passes, NO_FAILURE) and with --selftest-fault,
           which expects the park in SEND, so the run is VOID (planted_utf8.c
           is the member)
  admitarg warpd given a malformed, zero, negative, too large or dead
           --admit-only pid refuses to start (exit 2, or 1 for a pid that
           names no live process) and never attaches /dev/warp; a live pid
           attaches (no fixture; the result is a text file, not a run log)
  admit    a process outside the launched member runs while the member waits
           and prints a fail line: warpd started with --admit-only refuses it,
           so the run stays NO_FAILURE (planted_wait.c, planted_intruder.c)

Usage: python3 -I tests/guest/planted_fixes.py <test> [--warpd PATH] [--label TEXT]
Exit status: 0 when every check passes, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from planted_run import MANIFEST, ROOT, Planted, finish, git, guest, run_planted, sha256  # noqa: E402
from tools.verify_evidence import WARPD_MEMBER, read_run  # noqa: E402

NS = 10**9
HOUR = 3600 * NS
DAY = 24 * HOUR


def load(p: Planted) -> tuple[list[dict], dict]:
    lines = p.log.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines[1:-1]], json.loads(lines[-1])


def verdict(p: Planted) -> str:
    try:
        return read_run(p.log).outcome
    except ValueError as error:
        return f"unreadable ({error})"


def reads(events: list[dict]) -> list[dict]:
    return [e["detail"] for e in events if e["kind"] == "read" and e["member"] == 0]


def t_signal(args) -> int:
    p = run_planted("planted_signal", "planted-signal-in-park", warpd=args.warpd)
    events, footer = load(p)
    r = reads(events)
    d = r[0] if len(r) == 1 else {}
    checks = [
        ("member exited 0", "member exit 0" in p.stdout),
        ("the day-long sleep returned EINTR", d.get("rc") == 4),
        ("the handler ran one virtual hour in", d.get("handler_after_ns") == HOUR),
        ("the sleep woke one virtual hour in, with 23 hours left",
         d.get("woke_after_ns") == HOUR and d.get("left_ns") == DAY - HOUR),
        ("warpd footer and verifier say NO_FAILURE", footer["outcome"] == "NO_FAILURE" and verdict(p) == "NO_FAILURE"),
    ]
    return finish(p, "signal", args.label, checks)


def warpd_voids(events: list[dict]) -> list[dict]:
    return [e["detail"] for e in events if e["kind"] == "void" and e["member"] == WARPD_MEMBER]


def t_thread(args) -> int:
    p = run_planted("planted_thread", "planted-second-thread", warpd=args.warpd)
    events, footer = load(p)
    voids = warpd_voids(events)
    checks = [
        ("member exited 0", "member exit 0" in p.stdout),
        ("one void event under the warpd slot names the second thread",
         len(voids) == 1 and "more than one live thread" in str(voids[0].get("reason"))),
        ("warpd footer and verifier say VOID", footer["outcome"] == "VOID" and verdict(p) == "VOID"),
    ]
    return finish(p, "thread", args.label, checks)


def t_deadtimer(args) -> int:
    extra = "" if args.warpd else "--allow-threads"
    p = run_planted("planted_deadtimer", "planted-dead-timer-thread", warpd=args.warpd, warpd_args=extra)
    events, footer = load(p)
    r = reads(events)
    d = r[0] if len(r) == 1 else {}
    at_hour = [e["vns"] for e in events if e["kind"] == "read" and e["member"] == 0] == [HOUR]
    checks = [
        ("member exited 0", "member exit 0" in p.stdout),
        ("the signal reached the process and ended the sleep with EINTR",
         d.get("rc") == 4 and d.get("signalled") == 1),
        ("at virtual hour 1", at_hour),
        ("no void event", not warpd_voids(events)),
        ("warpd footer and verifier say NO_FAILURE", footer["outcome"] == "NO_FAILURE" and verdict(p) == "NO_FAILURE"),
    ]
    return finish(p, "deadtimer-delivery", args.label, checks)


def t_admit(args) -> int:
    ready = f"/tmp/ln/admit-{uuid.uuid4().hex}.ready"
    extra = (f"j=0; while [ ! -e {ready} ] && [ $j -lt 100 ]; do sleep 0.1; j=$((j+1)); done; "
             f"/tmp/ln/warp-run --lib /tmp/ln/libwarp.so --member 1 --events -- /tmp/ln/planted_intruder; "
             f"echo \"intruder exit $?\"; kill -USR1 $L;")
    p = run_planted("planted_wait", "planted-admit-intruder", warpd=args.warpd, admit=args.admit,
                    prog_args=ready, extra=extra, also=("planted_intruder",))
    events, footer = load(p)
    steps = [e["detail"].get("step") for e in events if e["kind"] == "read" and e["member"] == 0]
    checks = [
        ("member exited 0", "member exit 0" in p.stdout),
        ("the intruder ran", "intruder exit" in p.stdout),
        ("the admitted member logged both steps", steps == [1, 2]),
        ("no event from any slot but member 0", all(e["member"] == 0 for e in events)),
        ("warpd footer and verifier say NO_FAILURE", footer["outcome"] == "NO_FAILURE" and verdict(p) == "NO_FAILURE"),
    ]
    return finish(p, "admit", args.label, checks)


def t_utf8(args) -> int:
    p = run_planted("planted_utf8", "planted-utf8-escapes", warpd=args.warpd)
    events, footer = load(p)
    mine = [(e["kind"], e["detail"]) for e in events if e["member"] == 0]
    bad = 'read {"t":"'.encode() + b"\xff" + '"}'.encode()
    checks = [
        ("member exited 0", "member exit 0" in p.stdout),
        ("the literal character logs as U+00E9", mine[:1] == [("read", {"t": "\u00e9"})]),
        ("the escaped pair logs as U+00C3 U+00A9, not as U+00E9",
         mine[1:2] == [("read", {"t": "\u00c3\u00a9"})]),
        ("the invalid byte logs as hex of the exact line", mine[2:] == [("out", {"hex": bad.hex()})]),
        ("warpd footer and verifier say NO_FAILURE", footer["outcome"] == "NO_FAILURE" and verdict(p) == "NO_FAILURE"),
    ]
    return finish(p, "utf8", args.label, checks)


def t_spawn(args) -> int:
    p = run_planted("planted_spawn", "planted-admit-descendant", warpd=args.warpd, admit=args.admit,
                    also=("planted_intruder",))
    events, footer = load(p)
    r = reads(events)
    checks = [
        ("member exited 0", "member exit 0" in p.stdout),
        ("the descendant's hello was refused (it exited 86, WARP_LOST_EXIT)", r == [{"child_exit": 86}]),
        ("no event from any slot but member 0", all(e["member"] == 0 for e in events)),
        ("warpd footer and verifier say NO_FAILURE", footer["outcome"] == "NO_FAILURE" and verdict(p) == "NO_FAILURE"),
    ]
    return finish(p, "spawn", args.label, checks)


def t_shortthread(args) -> int:
    p = run_planted("planted_short_thread", "planted-short-thread", warpd=args.warpd)
    events, footer = load(p)
    checks = [
        ("member exited 0", "member exit 0" in p.stdout),
        ("warpd voided the run for a request from a second thread",
         any("other than the member's first" in d.get("reason", "") for d in warpd_voids(events))),
        ("warpd footer and verifier say VOID", footer["outcome"] == "VOID" and verdict(p) == "VOID"),
    ]
    return finish(p, "shortthread", args.label, checks)


def t_timedreply(args) -> int:
    p = run_planted("planted_timed_reply", "planted-timed-reply", warpd=args.warpd)
    events, footer = load(p)
    uncovered = [e["detail"] for e in events if e["kind"] == "uncovered" and e["member"] == WARPD_MEMBER]
    checks = [
        ("member exited 0", "member exit 0" in p.stdout),
        ("warpd logged an uncovered REPLY wait", any(d.get("state") == "REPLY" for d in uncovered)),
        ("warpd footer and verifier say VOID", footer["outcome"] == "VOID" and verdict(p) == "VOID"),
    ]
    return finish(p, "timedreply", args.label, checks)


def t_lost(args) -> int:
    ready = f"/tmp/ln/lost-{uuid.uuid4().hex}.ready"
    extra = (f"j=0; while [ ! -e {ready} ] && [ $j -lt 100 ]; do sleep 0.1; j=$((j+1)); done; "
             f"cat /dev/warp; sudo -n slay -f warpd >/dev/null 2>&1; sleep 1; kill -USR1 $L;")
    p = run_planted("planted_lost", "planted-warp-lost", warpd=args.warpd, prog_args=f"{ready} 2>&1", extra=extra)
    events, footer = load(p)
    shown = [line for line in p.stdout.splitlines() if line.startswith("virtual day ")]
    (p.log.parent / f"{p.run_id}.devwarp.txt").write_text("".join(f"{line}\n" for line in shown))
    checks = [
        ("cat /dev/warp showed the virtual instant with the member joined",
         len(shown) == 1 and "realtime 2027-01-01T" in shown[0] and "members 1" in shown[0]),
        ("the member printed WARP LOST", "WARP LOST" in p.stdout),
        ("member exited 86 (WARP_LOST_EXIT)", "member exit 86" in p.stdout),
        ("warpd voided the run because it was stopped",
         any(d.get("reason") == "warpd stopped" for d in warpd_voids(events))),
        ("warpd footer and verifier say VOID", footer["outcome"] == "VOID" and verdict(p) == "VOID"),
    ]
    return finish(p, "lost", args.label, checks)


ADMIT_CASES = [("12abc", 2), ("-5", 2), ("0", 2), ("99999999999", 2), ("", 2), (" 7", 2),
               ("$D", 1), ("$S", None)]


def t_admitarg(args) -> int:
    warpd = args.warpd or ROOT / "build-qnx" / "engine" / "warpd"
    if guest("push", str(warpd), "/tmp/ln/warpd", "--exec").returncode != 0:
        raise SystemExit("admitarg: push of warpd failed")
    one = ('one() { sudo -n /tmp/ln/warpd --runmask 8 --admit-only "$1" 2>/dev/null & P=$!; sleep 1; '
           'if [ -e /dev/warp ]; then A=attached; sudo -n slay -f warpd >/dev/null 2>&1; else A=absent; fi; '
           'wait $P; echo "case $2 rc=$? dev=$A"; }; ')
    cases = "; ".join(f'one "{arg}" {i}' for i, (arg, _) in enumerate(ADMIT_CASES))
    cmd = ("if [ -e /dev/warp ]; then echo 'admitarg: /dev/warp busy'; exit 90; fi; "
           "sh -c 'exit 0' & D=$!; wait $D; sleep 30 & S=$!; " + one + cases + "; kill $S")
    res = guest("run", "--timeout", "120", "--", cmd, timeout=120)
    got = {int(m[0]): (int(m[1]), m[2]) for m in re.findall(r"^case (\d+) rc=(\d+) dev=(\w+)$", res.stdout, re.M)}
    checks = []
    for i, (arg, want) in enumerate(ADMIT_CASES):
        rc, dev = got.get(i, (None, None))
        name = {"$D": "the pid of a process that has exited", "$S": "a live pid (positive control)"}.get(arg, repr(arg))
        if want is None:
            checks.append((f"{name}: warpd attaches /dev/warp", dev == "attached"))
        else:
            checks.append((f"{name}: warpd exits {want} without attaching /dev/warp", rc == want and dev == "absent"))
    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    rc = 0 if checks and all(ok for _, ok in checks) else 1
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ROOT / "evidence" / "planted" / f"admitarg-{stamp}.txt"
    out.write_text("".join(f"{line}\n" for line in res.stdout.splitlines() if line.startswith("case ")))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {"runs": []}
    manifest["runs"].append({
        "run_id": f"admitarg-{stamp}", "test": "admitarg", "label": args.label, "code_sha": git("rev-parse", "HEAD"),
        "binary_sha256": {"warpd": sha256(warpd)}, "log": out.relative_to(ROOT).as_posix(),
        "checks": [{"name": name, "pass": ok} for name, ok in checks], "rc": rc,
    })
    MANIFEST.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"log: {out.relative_to(ROOT).as_posix()} rc={rc}")
    return rc


def t_signalworker(args) -> int:
    old_warpd = args.old_warpd or ROOT / ".private" / "old" / "warpd-7d46734"
    arms = [("old warpd, no thread limit", old_warpd, ""), ("current warpd, no thread limit", args.warpd, ""),
            ("current warpd, warp-run --one-thread", args.warpd, "--one-thread")]
    rc = 0
    for label, warpd, launch in arms:
        p = run_planted("planted_signal_worker", "planted-signal-worker", warpd=warpd, launch=launch)
        events, footer = load(p)
        details = reads(events)
        voids = [str(d.get("reason", "")) for d in warpd_voids(events)]
        if label.startswith("old"):
            checks = [
                ("the worker woke the first thread", {"woken_by": "worker"} in details),
                ("the defect: no void, the run went on past the exited worker",
                 not voids and {"slept": "one hour"} in details and footer["outcome"] != "VOID"),
            ]
        elif not launch:
            checks = [
                ("the worker woke the first thread", {"woken_by": "worker"} in details),
                ("warpd voided the run for the second thread",
                 any("thread other than its first" in v or "more than one live thread" in v for v in voids)),
                ("warpd footer and verifier say VOID", footer["outcome"] == "VOID" and verdict(p) == "VOID"),
            ]
        else:
            checks = [
                ("pthread_create failed with EAGAIN", {"pthread_create": "EAGAIN"} in details),
                ("the member exited 7 with no second thread", "member exit 7" in p.stdout),
                ("no void event", not voids),
            ]
        rc |= finish(p, "signalworker", f"{args.label} {label}".strip(), checks)
    return rc


def pingpong_order(events: list[dict]) -> tuple[list[tuple[str, int]], bool]:
    """The (role, virtual ns) of each wake in log order, and whether it is the right order."""
    wakes = [(e["detail"]["role"], e["vns"]) for e in events
             if e["kind"] == "read" and isinstance(e.get("detail"), dict) and e["detail"].get("woke") is True]
    return wakes, wakes == [("a", NS), ("parker", 10 * NS)]


def t_pingpong(args) -> int:
    old_warpd = args.old_warpd or ROOT / ".private" / "old" / "warpd-afd4d71"
    rc = 0
    tally = {}
    for label, warpd in [("old warpd", old_warpd)] * args.repeat + [("current warpd", args.warpd)] * args.repeat:
        tag = uuid.uuid4().hex[:12]
        member = "/tmp/ln/warp-run --lib /tmp/ln/libwarp.so --member {n} --events -- /tmp/ln/planted_pingpong {role} "
        extra = (member.format(n=1, role="a") + f"{tag} {args.rounds} & PA=$!; "
                 + member.format(n=2, role="b") + f"{tag} {args.rounds}; echo \"b exit $?\"; "
                 "wait $PA; echo \"a exit $?\";")
        p = run_planted("planted_pingpong", "planted-pingpong", warpd=warpd, admit="",
                        prog_args=f"parker {tag}", extra=extra, timeout=600)
        events, footer = load(p)
        wakes, right = pingpong_order(events)
        order = " then ".join(f"{role} at {vns // NS} s" for role, vns in wakes)
        exits = ", ".join(re.findall(r"(?:member|a|b) exit \d+", p.stdout))
        checks = [(f"all three members exited 0 ({exits})",
                   all(f"{who} exit 0" in p.stdout for who in ("member", "a", "b"))),
                  (f"two wakes logged: {order}", len(wakes) == 2)]
        if label == "current warpd":
            checks += [("a woke at 1 s before the parker at 10 s", right),
                       ("warpd footer and verifier say NO_FAILURE",
                        footer["outcome"] == "NO_FAILURE" and verdict(p) == "NO_FAILURE")]
        rc |= finish(p, "pingpong", f"{args.label} {label}".strip(), checks)
        if all(ok for _, ok in checks[:2]):
            parker_first = [role for role, _ in wakes] == ["parker", "a"]
            tally.setdefault(label, []).append(parker_first if label == "old warpd" else right)
    old, new = tally.get("old warpd", []), tally.get("current warpd", [])
    summary = [(f"the defect shows on the old warpd: parker first in {old.count(True)} of {len(old)} runs",
                old.count(True) >= 1),
               (f"the current warpd keeps the order in {new.count(True)} of {args.repeat} runs",
                len(new) == args.repeat and all(new))]
    for name, ok in summary:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    return rc | (0 if all(ok for _, ok in summary) else 1)


def t_selftest(args) -> int:
    """warpd reads three of its own threads back before /dev/warp exists; a forced mismatch voids the run."""
    rc = 0
    for label, fault in [("self-test as built", ""), ("self-test forced to fail", "--selftest-fault")]:
        p = run_planted("planted_utf8", "planted-reader-selftest", warpd=args.warpd, warpd_args=fault)
        events, footer = load(p)
        err_path = ROOT / ".private" / "planted" / f"{p.run_id}.err"
        err = err_path.read_text(encoding="utf-8", errors="replace") if err_path.exists() else ""
        voids = [str(d.get("reason", "")) for d in warpd_voids(events)]
        if not fault:
            checks = [
                ("member exited 0", "member exit 0" in p.stdout),
                ("warpd says the reader self-test passed", "reader self-test passed" in err),
                ("no void event", not voids),
                ("warpd footer and verifier say NO_FAILURE",
                 footer["outcome"] == "NO_FAILURE" and verdict(p) == "NO_FAILURE"),
            ]
        else:
            checks = [
                ("member exited 0", "member exit 0" in p.stdout),
                ("warpd voided the run: the park read back as REPLY, not the SEND it was told to expect",
                 any(v.startswith("reader self-test failed: park: ") and "REPLY" in v for v in voids)),
                ("warpd footer and verifier say VOID", footer["outcome"] == "VOID" and verdict(p) == "VOID"),
            ]
        rc |= finish(p, "selftest", f"{args.label} {label}".strip(), checks)
    return rc


TESTS = {"signal": t_signal, "thread": t_thread, "deadtimer": t_deadtimer, "admit": t_admit, "utf8": t_utf8,
         "spawn": t_spawn, "admitarg": t_admitarg, "shortthread": t_shortthread, "timedreply": t_timedreply,
         "lost": t_lost, "signalworker": t_signalworker, "pingpong": t_pingpong,
         "selftest": t_selftest}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("test", choices=sorted(TESTS))
    ap.add_argument("--warpd", type=Path)
    ap.add_argument("--old-warpd", type=Path, help="signalworker, pingpong: the warpd before the fix")
    ap.add_argument("--repeat", type=int, default=1, help="pingpong: runs per arm (the race is timing dependent)")
    ap.add_argument("--rounds", type=int, default=200000, help="pingpong: semaphore round trips per run")
    ap.add_argument("--label", default="")
    ap.add_argument("--admit", default="--admit-only",
                    help="warpd admission option for the admit and spawn tests ('' for none)")
    args = ap.parse_args(argv)
    if args.repeat < 1:
        print("planted_fixes: --repeat must be at least 1")
        return 2
    return TESTS[args.test](args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
