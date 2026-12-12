#!/usr/bin/env python3
"""Three planted failures, each a red run next to a green one on the QNX guest.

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
            (handle): a 2-second clock_nanosleep through the pointer that
            dlsym returns on a dlopen handle to libc.so.6, so the wait is a
            real kernel timeout libwarp never sees: warpd logs an `uncovered`
            event (NANOSLEEP) for member 0 and the run is VOID. Green
            (covered): the same call through libwarp's wrapper, a virtual
            sleep, NO_FAILURE with step 2 at virtual second 2. A third arm
            (next) runs the plan's own bypass, dlsym(RTLD_NEXT) from
            libplanted_next.so: on this guest that lookup lands in libwarp.so,
            so it is no escape and the run is NO_FAILURE like the green arm.
  misorder  tests/guest/planted_pingpong.c (three members) under warpd --hold:
            the parker waits for ten virtual seconds while a and b pass a
            semaphore back and forth, then a waits for one. Green (warpd): a
            wakes at 1 s, then the parker at 10 s. Red (the planted
            build-qnx/engine/planted/warpd-latest-first, the same code with the
            latest deadline released first): the parker wakes first and a
            wakes late. warpd's quiescence check is on in both arms, so warpd
            logs no void for this; the fixture's expected order catches it.

The binaries must come from engine/build.py at this commit
(build-qnx/build-record.json). Each test writes its logs and a runs.json to a
new folder, evidence/planted-<test>-<UTC>/.

Usage: python3 -I tests/guest/planted_p5g.py register|bypass|misorder [--repeat N]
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
from planted_run import ENGINE, ROOT, finish, git, run_planted, sha256  # noqa: E402
from planted_mp import load, pingpong_order, verdict, warpd_voids  # noqa: E402
from tools.verify_evidence import WARPD_MEMBER  # noqa: E402
from engine.run_counted import build_record_problem  # noqa: E402

NS = 10**9
DAY = 86400 * NS
NO_REGISTER = ROOT / "build-qnx" / "libwarp" / "planted" / "libwarp-no-register.so"
LATEST_FIRST = ROOT / "build-qnx" / "engine" / "planted" / "warpd-latest-first"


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
    for arm, mode in (("green", "covered"), ("red", "handle"), ("next", "next")):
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
                       f"dlsym on a libc.so.6 handle in {first.get('handle_in')}, "
                       f"the program's own clock_nanosleep in {first.get('wrapper_in')}")
            common = [(lookups, first.get("handle_in", "").startswith("libc.")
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


TESTS = {"register": (t_register, {"libwarp-no-register.so": "build-qnx/libwarp/planted/libwarp-no-register.so",
                                   "planted_register": "build-qnx/tests/planted_register"}),
         "bypass": (t_bypass, {"planted_bypass": "build-qnx/tests/planted_bypass",
                               "libplanted_next.so": "build-qnx/tests/libplanted_next.so"}),
         "misorder": (t_misorder, {"warpd-latest-first": "build-qnx/engine/planted/warpd-latest-first",
                                   "planted_pingpong": "build-qnx/tests/planted_pingpong"})}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("test", choices=sorted(TESTS))
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--rounds", type=int, default=200000, help="misorder: semaphore round trips")
    args = ap.parse_args(argv)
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
