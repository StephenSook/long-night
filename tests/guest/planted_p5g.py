#!/usr/bin/env python3
"""Five planted failures, each a red run next to a green one on the QNX guest.

  register  tests/guest/planted_register.c: one POSIX timer on CLOCK_MONOTONIC
            raises SIGUSR1 three virtual seconds on; the program waits in
            sigwait. Both arms run under warpd --hold --closed-group.
            Green (libwarp.so): the timer is delivered and step 2 is logged at
            virtual second 3, NO_FAILURE. Red (the planted
            build-qnx/libwarp/planted/libwarp-no-register.so, timer_create
            without its MsgRegisterEvent): warpd's MsgDeliverEvent is refused,
            warpd voids the run ("virtual timer event could not be
            delivered"), and the member never wakes (warpd ends it as a stall).
  bypass    tests/guest/planted_bypass.c with libplanted_next.so. Red
            (kernel): a 2-second sleep through libc's own TimerTimeout_r, the
            kernel call, found with dlsym on a dlopen handle to libc.so.6, so
            the wait is a real kernel timeout libwarp never sees: warpd logs
            an `uncovered` event (NANOSLEEP) for member 0 and the run is VOID.
            Green (covered): a 2-second clock_nanosleep through libwarp's
            wrapper, a virtual sleep, NO_FAILURE with step 2 at virtual
            second 2. Two more arms show lookups that are not escapes, each
            NO_FAILURE like the green arm: next, the plan's own bypass,
            dlsym(RTLD_NEXT) from libplanted_next.so, which on this guest
            lands in libwarp.so; and libc, libc's own clock_nanosleep through
            the same handle, which sleeps through TimerTimeout_r, and libwarp
            wraps that.
  misorder  tests/guest/planted_pingpong.c (three members) under warpd --hold:
            the parker waits for ten virtual seconds while a and b pass a
            semaphore back and forth, then a waits for one. Green (warpd): a
            wakes at 1 s, then the parker at 10 s. Red (the planted
            build-qnx/engine/planted/warpd-latest-first, the same code with the
            latest deadline released first): the parker wakes first and a
            wakes late. warpd's quiescence check is on in both arms, so warpd
            logs no void for this; the fixture's expected order catches it.
  lost      tests/guest/planted_lost.c, the fixture of planted_fixes.py lost:
            the member logs step 1 and waits for SIGUSR1; the script reads
            /dev/warp and then sends the signal, and the member sleeps one
            second through libwarp. Red: warpd is stopped (slay) before the
            signal, as in planted_fixes.py; the member prints WARP LOST, exits
            86, and warpd's log ends VOID ("warpd stopped"). Green: the same
            run with warpd left running; the sleep is virtual, the member
            exits 0, and the log is NO_FAILURE.
  admitexec tests/guest/admit_exec.c. First the probe on its own: a procfs
            handle opened before a child execs twice answers EINVAL for a
            moment during each exec and then names the child again (poll
            mode), and answers right at the first code of each new image,
            where libwarp says hello (hello mode). Then the member
            planted_utf8 is launched as the bench launches the aged copy, a
            subshell that execs warp-run under --admit-only, except that the
            subshell first execs admit_exec --chain N, which execs itself N
            times, so warpd's idle polls meet many exec windows before the
            member joins. Red (the warpd before the fix, --old-warpd, default
            .private/old/warpd-dd14b06): warpd closes admission at one wrong
            answer, voids the run "no admitted process joined" and exits, and
            warp-run, finding /dev/warp gone, prints WARP LOST and exits 86.
            Green (this commit's warpd): warpd says once on stderr that the
            handle answered wrong and then right again, the member joins and
            exits 0, NO_FAILURE. Gone (this commit's warpd): the launcher execs
            a path that does not exist and exits 127 before it joins; warpd
            still voids the run "no admitted process joined". Stopped (this
            commit's warpd): the launcher is sh running sleep 5, alive and never
            joining, and this run's warpd gets SIGTERM once it is ready; the
            run is VOID ("warpd stopped before an admitted process joined"),
            not NO_FAILURE.

The binaries must come from engine/build.py at this commit
(build-qnx/build-record.json). Each test writes its logs and a runs.json to a
new folder, evidence/planted-<test>-<UTC>/.

Usage: python3 -I tests/guest/planted_p5g.py register|bypass|misorder|lost|admitexec [--repeat N]
       [--chain N] [--probe-rounds N] [--old-warpd PATH]
Exit status: 0 when every check of every run passes, 1 otherwise, 2 when the
binaries are not this commit's.
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from planted_run import ENGINE, ROOT, Planted, finish, git, run_planted, sha256  # noqa: E402
from planted_mp import load, pingpong_order, verdict, warpd_voids  # noqa: E402
from tools.verify_evidence import WARPD_MEMBER  # noqa: E402
from engine.run_counted import build_record_problem, guest  # noqa: E402

NS = 10**9
DAY = 86400 * NS
NO_REGISTER = ROOT / "build-qnx" / "libwarp" / "planted" / "libwarp-no-register.so"
LATEST_FIRST = ROOT / "build-qnx" / "engine" / "planted" / "warpd-latest-first"
OLD_WARPD = ROOT / ".private" / "old" / "warpd-dd14b06"


def reads(events: list[dict]) -> list[tuple[dict, int]]:
    return [(e["detail"], e["vns"]) for e in events
            if e["kind"] == "read" and e["member"] == 0 and isinstance(e.get("detail"), dict)]


def steps(events: list[dict]) -> dict[int, int]:
    return {d["step"]: vns for d, vns in reads(events) if "step" in d}


def built_problem(extra: dict[str, str]) -> str | None:
    record_path = ROOT / "build-qnx" / "build-record.json"
    record = json.loads(record_path.read_text()) if record_path.exists() else None
    expected = {name: str(Path(rel)) for name, rel in ENGINE.items()} | extra
    hashes = {name: sha256(ROOT / rel) for name, rel in expected.items() if (ROOT / rel).is_file()}
    return build_record_problem(record, git("rev-parse", "HEAD"), hashes, expected=expected)


def t_register(args, out: Path) -> int:
    rc = 0
    for arm in ("green", "red"):
        for _ in range(args.repeat):
            p = run_planted("planted_register", f"planted-register-{arm}", timeout=180,
                            warpd_args="--hold --closed-group", out_dir=out,
                            lib=NO_REGISTER if arm == "red" else None)
            events, footer = load(p.log)
            got = steps(events)
            voids = warpd_voids(events)
            exits = dict(re.findall(r"(member|warpd) exit (\d+)", p.stdout))
            if arm == "green":
                checks = [("step 1 logged at virtual 0, step 2 (the timer's signal) at virtual second 3",
                           got == {1: 0, 2: 3 * NS}),
                          ("no void event", not voids),
                          ("the member and warpd exited 0", exits == {"member": "0", "warpd": "0"}),
                          ("warpd footer and verifier say NO_FAILURE",
                           footer["outcome"] == "NO_FAILURE" and verdict(p.log) == "NO_FAILURE")]
            else:
                checks = [("step 1 logged, step 2 never: the timer's signal was not delivered",
                           set(got) == {1}),
                          ("warpd voided the run first because the timer event could not be delivered",
                           voids[:1] == ["virtual timer event could not be delivered"]),
                          ("warpd then ended the member, left waiting for a signal that never comes, as a stall",
                           "stall: every member thread is blocked and nothing is due" in voids),
                          ("warpd exited 0", exits.get("warpd") == "0"),
                          ("warpd footer and verifier say VOID",
                           footer["outcome"] == "VOID" and verdict(p.log) == "VOID")]
            rc |= finish(p, "register", arm, checks, out / "runs.json")
    return rc


def t_bypass(args, out: Path) -> int:
    rc = 0
    for arm, mode in (("green", "covered"), ("red", "kernel"), ("next", "next"), ("libc", "libc")):
        for _ in range(args.repeat):
            p = run_planted("planted_bypass", f"planted-bypass-{arm}", timeout=180, prog_args=mode, out_dir=out,
                            also=("libplanted_next.so",))
            events, footer = load(p.log)
            got = steps(events)
            first = next((d for d, _ in reads(events) if d.get("step") == 1), {})
            unc = [e for e in events if e["kind"] == "uncovered"]
            voids = warpd_voids(events)
            exits = re.findall(r"(member|warpd) exit (\d+)", p.stdout)
            lookups = (f"step 1: dlsym(RTLD_NEXT) landed in {first.get('next_in')}, "
                       f"clock_nanosleep and TimerTimeout_r on a libc.so.6 handle in {first.get('handle_in')} "
                       f"and {first.get('kernel_in')}, the program's own clock_nanosleep in {first.get('wrapper_in')}")
            common = [(lookups, first.get("handle_in", "").startswith("libc.")
                       and first.get("kernel_in", "").startswith("libc.")
                       and first.get("wrapper_in") == "libwarp.so"),
                      ("the member and warpd exited 0", exits == [("member", "0"), ("warpd", "0")])]
            virtual = [("steps 1, 2 and 3 at virtual 0, 2 s, and 2 s plus one day",
                        got == {1: 0, 2: 2 * NS, 3: 2 * NS + DAY}),
                       ("no uncovered event and no void", not unc and not voids),
                       ("warpd footer and verifier say NO_FAILURE",
                        footer["outcome"] == "NO_FAILURE" and verdict(p.log) == "NO_FAILURE")]
            if arm == "green":
                checks = common + virtual
            elif arm == "next":
                checks = common + [("dlsym(RTLD_NEXT) from a library loaded after libwarp landed in libwarp.so "
                                    "(not an escape on this guest)", first.get("next_in") == "libwarp.so")] + virtual
            elif arm == "libc":
                checks = common + virtual
            else:
                checks = common + [
                    ("one uncovered event under the warpd slot, for member 0 thread 0 in NANOSLEEP",
                     len(unc) == 1 and unc[0]["member"] == WARPD_MEMBER
                     and unc[0]["detail"] == {"member": 0, "tid": 0, "state": "NANOSLEEP"}),
                    ("virtual time held across the escaped wait; the libwarp sleep landed one day later",
                     got == {1: 0, 2: 0, 3: DAY}),
                    ("one void event under the warpd slot names the uncovered wait",
                     voids == ["a member thread waited with a real kernel timeout (uncovered)"]),
                    ("warpd footer and verifier say VOID",
                     footer["outcome"] == "VOID" and verdict(p.log) == "VOID")]
            rc |= finish(p, "bypass", arm, checks, out / "runs.json")
    return rc


def t_misorder(args, out: Path) -> int:
    rc = 0
    for arm in ("green", "red"):
        for _ in range(args.repeat):
            tag = secrets.token_hex(6)
            member = "/tmp/ln/warp-run --lib /tmp/ln/libwarp.so --member {n} --events -- /tmp/ln/planted_pingpong {role} "
            extra = (member.format(n=1, role="a") + f"{tag} {args.rounds} & PA=$!; "
                     + member.format(n=2, role="b") + f"{tag} {args.rounds}; echo \"b exit $?\"; "
                     "wait $PA; echo \"a exit $?\";")
            p = run_planted("planted_pingpong", f"planted-misorder-{arm}", warpd_args="--hold",
                            prog_args=f"parker {tag}", extra=extra, timeout=600, out_dir=out,
                            warpd=LATEST_FIRST if arm == "red" else None)
            events, footer = load(p.log)
            wakes, right = pingpong_order(events)
            order = " then ".join(f"{role} at {vns / NS:g} s" for role, vns in wakes)
            voids = warpd_voids(events)
            exits = ", ".join(re.findall(r"(?:member|a|b) exit \d+", p.stdout))
            checks = [(f"all three members exited 0 ({exits})",
                       all(f"{w} exit 0" in p.stdout for w in ("member", "a", "b"))),
                      (f"two wakes logged: {order}", len(wakes) == 2),
                      ("no void event (the quiescence check is on in both arms)", not voids)]
            if arm == "green":
                checks += [("a woke at 1 s before the parker at 10 s", right),
                           ("warpd footer and verifier say NO_FAILURE",
                            footer["outcome"] == "NO_FAILURE" and verdict(p.log) == "NO_FAILURE")]
            else:
                a_at = dict(wakes).get("a")
                checks += [("the parker woke before a: the later deadline was released first",
                            [role for role, _ in wakes] == ["parker", "a"]),
                           ("a woke after its 1-second deadline", a_at is not None and a_at > NS),
                           ("the expected order (a at 1 s, then the parker at 10 s) is not met", not right)]
            rc |= finish(p, "misorder", arm, checks, out / "runs.json")
    return rc


def t_lost(args, out: Path) -> int:
    rc = 0
    for arm in ("green", "red"):
        for _ in range(args.repeat):
            ready = f"/tmp/ln/lost-{secrets.token_hex(8)}.ready"
            stop = "sudo -n slay -f warpd >/dev/null 2>&1; " if arm == "red" else ""
            extra = (f"j=0; while [ ! -e {ready} ] && [ $j -lt 100 ]; do sleep 0.1; j=$((j+1)); done; "
                     f"cat /dev/warp; {stop}sleep 1; kill -USR1 $L;")
            p = run_planted("planted_lost", f"planted-warp-lost-{arm}", prog_args=f"{ready} 2>&1", extra=extra,
                            out_dir=out)
            events, footer = load(p.log)
            shown = [line for line in p.stdout.splitlines() if line.startswith("virtual day ")]
            (p.log.parent / f"{p.run_id}.devwarp.txt").write_text("".join(f"{line}\n" for line in shown))
            voids = warpd_voids(events)
            checks = [("cat /dev/warp showed the virtual instant with the member joined",
                       len(shown) == 1 and "realtime 2027-01-01T" in shown[0] and "members 1" in shown[0]),
                      ("step 1 logged at virtual 0", steps(events) == {1: 0})]
            if arm == "green":
                checks += [("the member did not print WARP LOST", "WARP LOST" not in p.stdout),
                           ("member exited 0 and warpd exited 0",
                            "member exit 0" in p.stdout and "warpd exit 0" in p.stdout),
                           ("no void event", not voids),
                           ("warpd footer and verifier say NO_FAILURE",
                            footer["outcome"] == "NO_FAILURE" and verdict(p.log) == "NO_FAILURE")]
            else:
                checks += [("the member printed WARP LOST", "WARP LOST" in p.stdout),
                           ("member exited 86 (WARP_LOST_EXIT)", "member exit 86" in p.stdout),
                           ("warpd voided the run because it was stopped", "warpd stopped" in voids),
                           ("warpd footer and verifier say VOID",
                            footer["outcome"] == "VOID" and verdict(p.log) == "VOID")]
            rc |= finish(p, "lost", arm, checks, out / "runs.json")
    return rc


def probe_field(line: str, key: str) -> str | None:
    m = re.search(rf"\b{key}=(\S+)", line)
    return m.group(1) if m else None


def t_admitexec(args, out: Path) -> int:
    rc = 0
    probe = ROOT / "build-qnx" / "tests" / "admit_exec"
    # A fresh boot has no /tmp/ln yet (the other tests push there after an earlier one made it).
    if guest("run", "--timeout", "30", "--", "mkdir -p /tmp/ln").returncode != 0:
        raise SystemExit("admitexec: could not make /tmp/ln on the guest")
    if guest("push", str(probe), "/tmp/ln/admit_exec", "--exec").returncode != 0:
        raise SystemExit("admitexec: push of admit_exec failed")
    n = args.probe_rounds
    res = guest("run", "--timeout", "1200", "--",
                f"/tmp/ln/admit_exec {n} | tail -n 1; /tmp/ln/admit_exec --hello {n} | tail -n 1", timeout=1200)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("admit-exec")]
    poll = next((ln for ln in lines if ln.startswith("admit-exec rounds=")), "")
    hello = next((ln for ln in lines if ln.startswith("admit-exec-hello ")), "")
    log = out / "admit-exec-probe.txt"
    log.write_text("".join(f"{ln}\n" for ln in (poll, hello) if ln))
    wrong = probe_field(poll, "wrong") or ""
    checks = [(f"poll: {n} rounds ran ({2 * n} execs)", probe_field(poll, "rounds") == str(n)),
              ("poll: the handle answered wrong while the child was alive, in an exec",
               int(probe_field(poll, "transient_rounds") or 0) > 0),
              (f"poll: each of those answers was EINVAL ({wrong})", re.fullmatch(r"EINVAL:\d+", wrong) is not None),
              (f"hello: {2 * n} hellos, the handle right at each", probe_field(hello, "hellos") == str(2 * n)
               and probe_field(hello, "wrong") == "none")]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    p = Planted(log, res.stdout, f"admit-exec-probe-{stamp}", git("rev-parse", "HEAD"), {"admit_exec": sha256(probe)})
    rc |= finish(p, "admitexec", "probe", checks, out / "runs.json")

    chain = f"/tmp/ln/admit_exec --chain {args.chain} -- "
    gone = "/tmp/ln/admit_exec --chain 3 -- /tmp/ln/no-such-program "
    # The stopped arm: a launcher that stays alive (sh running sleep 5) and never joins, and a
    # SIGTERM to this run's own warpd only (its pid from its ready line), not every warpd.
    waiting = "/bin/sh -c 'sleep 5' "
    stop = ("E=$(ls -t /tmp/ln/planted-admitexec-stopped-*.err | head -n 1); j=0; "
            "while ! grep -q 'warpd: ready' $E && [ $j -lt 50 ]; do sleep 0.1; j=$((j+1)); done; "
            "P=$(sed -n 's/^warpd: ready .* pid=\\([0-9]*\\) .*/\\1/p' $E); "
            "sudo -n sh -c \"kill -TERM $P\"; echo \"stop sent to warpd pid $P exit $?\";")
    arms = [("red", args.old_warpd, chain, "")] * args.repeat + [("green", None, chain, "")] * args.repeat + \
           [("gone", None, gone, ""), ("stopped", None, waiting, stop)]
    for arm, warpd, pre, extra in arms:
        p = run_planted("planted_utf8", f"planted-admitexec-{arm}", timeout=900, warpd=warpd, admit="--admit-only",
                        pre=pre, prog_args="2>&1", also=("admit_exec",), out_dir=out, extra=extra)
        events, footer = load(p.log)
        voids = warpd_voids(events)
        joined = any(e.get("member") == 0 for e in events)
        if arm == "green":
            # warpd's own line (stderr, kept private; the line is copied next to the log): during
            # the launcher's execs a poll found the handle wrong, and admission held.
            err = ROOT / ".private" / "planted" / f"{p.run_id}.err"
            said = [ln for ln in (err.read_text(errors="replace") if err.exists() else "").splitlines()
                    if "answered wrong and then right again" in ln]
            (out / f"{p.run_id}.recovered.txt").write_text("".join(f"{ln}\n" for ln in said))
            checks = [("member exited 0 and warpd exited 0", "member exit 0" in p.stdout and "warpd exit 0" in p.stdout),
                      ("warpd met a wrong answer during the launcher's execs and kept admission", len(said) == 1),
                      ("the member joined and logged its lines", joined),
                      ("no void event", not voids),
                      ("warpd footer and verifier say NO_FAILURE",
                       footer["outcome"] == "NO_FAILURE" and verdict(p.log) == "NO_FAILURE")]
        elif arm == "red":
            checks = [("warpd voided the run: no admitted process joined", voids == ["no admitted process joined"]),
                      ("warp-run found /dev/warp gone, printed WARP LOST and exited 86",
                       "WARP LOST: cannot open /dev/warp for events" in p.stdout and "member exit 86" in p.stdout),
                      ("the member never joined", not joined),
                      ("warpd exited 0", "warpd exit 0" in p.stdout),
                      ("warpd footer and verifier say VOID", footer["outcome"] == "VOID" and verdict(p.log) == "VOID")]
        elif arm == "gone":
            checks = [("the admitted process exited 127 before it joined", "member exit 127" in p.stdout and not joined),
                      ("warpd voided the run: no admitted process joined", voids == ["no admitted process joined"]),
                      ("warpd exited 0", "warpd exit 0" in p.stdout),
                      ("warpd footer and verifier say VOID", footer["outcome"] == "VOID" and verdict(p.log) == "VOID")]
        else:
            # Stopped (SIGTERM to its pid) while the admitted launcher is alive and has not joined.
            checks = [("SIGTERM sent to this run's warpd only", re.search(r"stop sent to warpd pid \d+ exit 0", p.stdout)
                       is not None),
                      ("no member joined", not joined),
                      ("warpd voided the run: stopped before an admitted process joined",
                       voids == ["warpd stopped before an admitted process joined"]),
                      ("warpd footer and verifier say VOID", footer["outcome"] == "VOID" and verdict(p.log) == "VOID")]
        rc |= finish(p, "admitexec", arm, checks, out / "runs.json")
    return rc


TESTS = {"register": (t_register, {"libwarp-no-register.so": "build-qnx/libwarp/planted/libwarp-no-register.so",
                                   "planted_register": "build-qnx/tests/planted_register"}),
         "bypass": (t_bypass, {"planted_bypass": "build-qnx/tests/planted_bypass",
                               "libplanted_next.so": "build-qnx/tests/libplanted_next.so"}),
         "misorder": (t_misorder, {"warpd-latest-first": "build-qnx/engine/planted/warpd-latest-first",
                                   "planted_pingpong": "build-qnx/tests/planted_pingpong"}),
         "lost": (t_lost, {"planted_lost": "build-qnx/tests/planted_lost"}),
         "admitexec": (t_admitexec, {"admit_exec": "build-qnx/tests/admit_exec",
                                     "planted_utf8": "build-qnx/tests/planted_utf8"})}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("test", choices=sorted(TESTS))
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--rounds", type=int, default=200000, help="misorder: semaphore round trips")
    ap.add_argument("--chain", type=int, default=3000, help="admitexec: execs the launcher makes before warp-run")
    ap.add_argument("--probe-rounds", type=int, default=300, help="admitexec: rounds of each probe mode")
    ap.add_argument("--old-warpd", type=Path, default=OLD_WARPD, help="admitexec: the warpd before the fix")
    args = ap.parse_args(argv)
    if args.test == "admitexec" and not args.old_warpd.is_file():
        print(f"planted_p5g: admitexec needs the warpd before the fix at {args.old_warpd}")
        return 2
    if args.test == "admitexec" and min(args.repeat, args.chain, args.probe_rounds) < 1:
        print("planted_p5g: admitexec needs --repeat, --chain and --probe-rounds of at least 1")
        return 2
    run, extra = TESTS[args.test]
    problem = built_problem(extra)
    if problem:
        print(f"planted_p5g: {problem}")
        return 2
    out = ROOT / "evidence" / f"planted-{args.test}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    out.mkdir(parents=True)
    return run(args, out)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
