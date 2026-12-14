#!/usr/bin/env python3
"""Planted on-target tests for exiting members, warpd --hold and the planted engine switches.

  exitvoid  N short-lived members join and exit while ventd parks every
            virtual second (the short member is tests/guest/diag_close.c with 0
            rounds: it says hello and exits). The QNX 8.0 kernel closes an
            exiting process's connections from that process's own thread, each
            close a MsgSendv with a SEND and REPLY kernel timeout. Red (--warpd
            PATH, the warpd before the fix): warpd reads those closes as
            uncovered waits and voids the run. Green (the current warpd): no
            uncovered wait. warpd's stderr lines for uncovered waits are kept
            next to the log (<run>.uncovered.txt); a warpd built with the
            diagnostic prints the member's process flags there, and 0x4 is
            _NTO_PF_TERMING.
  pingpong  tests/guest/planted_pingpong.c (three members, no admission)
            under warpd --hold. Green: a wakes at 1 s, then the parker at 10 s,
            NO_FAILURE, in every run. Red (--hold --no-quiescence-check):
            warpd releases the parker while a and b run, so it logs an ORDER
            VIOLATION void and the parker wakes before a.
  plainpong the same fixture with the current warpd and no --hold (the rule
            that counts only a park as quiet with several members): the run
            must be NO_FAILURE in the right order; two of five such runs on
            the warpd before the exit fix were VOID.
  ties      tests/guest/mp_group ties, two admitted processes, launched by
            engine/guest/run_mp.sh. Green (the counted warpd arguments):
            every run logs exactly mp_expected('ties') and the hashes are
            identical. Red (--real-clock-ties): equal deadlines go to the
            request that reached warpd first in real time, so the hashes
            differ between runs.

Logs and a runs.json go to evidence/planted-q1/.

Usage: python3 -I tests/guest/planted_mp.py <test> [--warpd PATH] [--repeat N] [--members N] [--label TEXT]
Exit status: 0 when every check passes, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from planted_run import ENGINE, ROOT, Planted, finish, git, guest, run_planted, sha256  # noqa: E402
from engine.run_counted import qemu_command  # noqa: E402
from tools.verify_evidence import WARPD_MEMBER, mp_expected, read_run  # noqa: E402

OUT = ROOT / "evidence" / "planted-q1"
MANIFEST = OUT / "runs.json"
NS = 10**9


def load(log: Path) -> tuple[list[dict], dict]:
    lines = log.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines[1:-1]], json.loads(lines[-1])


def verdict(log: Path) -> str:
    try:
        return read_run(log).outcome
    except ValueError as error:
        return f"unreadable ({error})"


def warpd_voids(events: list[dict]) -> list[str]:
    return [str(e["detail"].get("reason", "")) for e in events if e["kind"] == "void" and e["member"] == WARPD_MEMBER]


def push_folder(names: dict[str, Path], folder: str) -> dict[str, str]:
    if guest("run", "--timeout", "30", "--", f"mkdir -p /tmp/lnq1 && mkdir -m 700 {folder}").returncode != 0:
        raise SystemExit(f"planted_mp: could not make {folder}")
    for name, path in names.items():
        if guest("push", str(path), f"{folder}/{name}", "--exec").returncode != 0:
            raise SystemExit(f"planted_mp: push of {name} failed")
    return {name: sha256(path) for name, path in names.items() if path.suffix != ".sh"}


def header(run_id: str, scenario: str) -> dict:
    u = guest("run", "--timeout", "30", "--", "uname -a")
    uname = u.stdout.strip().splitlines()[-1] if u.returncode == 0 and u.stdout.strip() else ""
    if not uname.startswith("QNX "):
        raise SystemExit("planted_mp: could not read the guest uname")
    return {"type": "header", "format": "longnight-evidence/1", "run_id": run_id, "case": "none",
            "scenario": scenario, "seed": 0, "code_sha": git("rev-parse", "HEAD"), "guest_uname": uname,
            "qemu_cmd": qemu_command(), "prereg_sha": git("log", "-1", "--format=%H", "--", "docs/PREREG.md"),
            "started_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")}


def push_header(hdr: dict, remote: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / "h.json"
        local.write_text(json.dumps(hdr, sort_keys=True, separators=(",", ":")) + "\n")
        if guest("push", str(local), remote).returncode != 0:
            raise SystemExit("planted_mp: header push failed")


def pull_log(remote: str, run_id: str) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{run_id}.jsonl"
    if guest("pull", remote, str(out)).returncode != 0 or out.stat().st_size == 0:
        raise SystemExit(f"planted_mp: could not pull {remote}")
    return out


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


# --- exitvoid ---------------------------------------------------------------

def t_exitvoid(args) -> int:
    red = args.warpd is not None
    warpd = args.warpd or ROOT / ENGINE["warpd"]
    folder = f"/tmp/lnq1/exit-{secrets.token_hex(6)}"
    names = {"warpd": warpd, "warp-run": ROOT / ENGINE["warp-run"], "libwarp.so": ROOT / ENGINE["libwarp.so"],
             "ventd": ROOT / "build-qnx" / "ventd" / "ventd", "diag_close": ROOT / "build-qnx" / "tests" / "diag_close"}
    binaries = push_folder(names, folder)
    run_id = f"planted-exit-members-{stamp()}"
    push_header(header(run_id, "planted-exit-members"), f"{folder}/{run_id}.hdr")
    log = f"{folder}/{run_id}.jsonl"
    n = args.members
    cmd = (f"D={folder}; if [ -e /dev/warp ]; then echo 'planted: /dev/warp busy'; exit 90; fi; "
           f"sudo -n $D/warpd --runmask 8 --log {log} --header $D/{run_id}.hdr --exit-when-empty 2>{log}.err & W=$!; "
           "i=0; while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done; "
           "$D/warp-run --lib $D/libwarp.so --member 0 --events -- $D/ventd --defect none --period-ms 1000 "
           "--days 3000 >/dev/null 2>&1 & V=$!; "
           f"k=1; bad=0; while [ $k -le {n} ]; do "
           "$D/warp-run --lib $D/libwarp.so --member $k --events -- $D/diag_close 0 >/dev/null 2>&1 || bad=$((bad+1)); "
           "k=$((k+1)); done; echo \"short members $((k-1)) nonzero $bad\"; "
           "kill $V; wait $V; echo \"ventd stopped\"; wait $W; echo \"warpd exit $?\"; "
           f"grep '^warpd: uncovered' {log}.err; echo uncovered-lines-end")
    res = guest("run", "--timeout", "1800", "--", cmd, timeout=1800)
    if res.returncode:
        raise SystemExit(f"planted_mp: guest command failed with exit {res.returncode}")
    out = pull_log(log, run_id)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("warpd: uncovered")]
    (OUT / f"{run_id}.uncovered.txt").write_text("".join(f"{ln}\n" for ln in lines))
    events, footer = load(out)
    unc = [e["detail"] for e in events if e["kind"] == "uncovered" and e["member"] == WARPD_MEMBER]
    short = [d for d in unc if d.get("member", 0) >= 1]
    m = re.search(r"short members (\d+) nonzero (\d+)", res.stdout)
    checks = [(f"{n} short members ran and exited 0", bool(m) and m.group(1) == str(n) and m.group(2) == "0"),
              ("warpd exited 0", "warpd exit 0" in res.stdout)]
    if red:
        checks += [(f"the defect: {len(short)} uncovered wait(s) logged for short-lived members "
                    f"({sorted({d.get('state') for d in short})})", len(short) >= 1),
                   ("the run is VOID", footer["outcome"] == "VOID" and verdict(out) == "VOID")]
        if any("process_flags" in ln for ln in lines):
            term = [ln for ln in lines if re.search(r"process_flags=0x[0-9a-f]*[4567cdef]\b", ln)]
            checks.append((f"every uncovered member's process flags carry _NTO_PF_TERMING (0x4): {len(term)} of {len(lines)}",
                           bool(lines) and len(term) == len(lines)))
    else:
        checks += [("no uncovered wait in the log", not unc),
                   ("no uncovered line in warpd's stderr", not lines),
                   ("warpd footer and verifier agree, not VOID", footer["outcome"] == verdict(out) != "VOID")]
    p = Planted(out, res.stdout, run_id, git("rev-parse", "HEAD"), binaries)
    return finish(p, "exitvoid", f"{args.label} {'red' if red else 'green'}".strip(), checks, MANIFEST)


# --- pingpong under --hold -------------------------------------------------

def pingpong_order(events: list[dict]) -> tuple[list[tuple[str, int]], bool]:
    wakes = [(e["detail"]["role"], e["vns"]) for e in events
             if e["kind"] == "read" and isinstance(e.get("detail"), dict) and e["detail"].get("woke") is True]
    return wakes, wakes == [("a", NS), ("parker", 10 * NS)]


def one_pingpong(warpd_args: str, label: str, rounds: int) -> tuple[int, bool]:
    tag = secrets.token_hex(6)
    member = "/tmp/ln/warp-run --lib /tmp/ln/libwarp.so --member {n} --events -- /tmp/ln/planted_pingpong {role} "
    extra = (member.format(n=1, role="a") + f"{tag} {rounds} & PA=$!; "
             + member.format(n=2, role="b") + f"{tag} {rounds}; echo \"b exit $?\"; "
             "wait $PA; echo \"a exit $?\";")
    p = run_planted("planted_pingpong", "planted-pingpong-hold" if "--hold" in warpd_args else "planted-pingpong",
                    warpd_args=warpd_args, prog_args=f"parker {tag}", extra=extra, timeout=600, out_dir=OUT)
    events, footer = load(p.log)
    wakes, right = pingpong_order(events)
    order = " then ".join(f"{role} at {vns // NS} s" for role, vns in wakes)
    exits = ", ".join(re.findall(r"(?:member|a|b) exit \d+", p.stdout))
    voids = warpd_voids(events)
    checks = [(f"all three members exited 0 ({exits})", all(f"{w} exit 0" in p.stdout for w in ("member", "a", "b"))),
              (f"two wakes logged: {order}", len(wakes) == 2)]
    if "--no-quiescence-check" in warpd_args:
        checks += [("warpd voided the run for an ORDER VIOLATION",
                    any(v.startswith("ORDER VIOLATION") for v in voids)),
                   ("the parker woke before a (out of deadline order)",
                    [role for role, _ in wakes] == ["parker", "a"]),
                   ("warpd footer and verifier say VOID", footer["outcome"] == "VOID" and verdict(p.log) == "VOID")]
    else:
        checks += [("a woke at 1 s before the parker at 10 s", right),
                   ("no void event", not voids),
                   ("warpd footer and verifier say NO_FAILURE",
                    footer["outcome"] == "NO_FAILURE" and verdict(p.log) == "NO_FAILURE")]
    return finish(p, "pingpong-hold" if "--hold" in warpd_args else "plainpong", label, checks, MANIFEST), right


def t_pingpong(args) -> int:
    rc = 0
    for arm, wargs in (("hold, check off", "--hold --no-quiescence-check"), ("hold", "--hold")):
        for _ in range(args.repeat):
            r, _ = one_pingpong(wargs, f"{args.label} {arm}".strip(), args.rounds)
            rc |= r
    return rc


def t_plainpong(args) -> int:
    rc = 0
    for _ in range(args.repeat):
        r, _ = one_pingpong("", f"{args.label} no hold".strip(), args.rounds)
        rc |= r
    return rc


# --- ties ------------------------------------------------------------------

def t_ties(args) -> int:
    folder = f"/tmp/lnq1/ties-{secrets.token_hex(6)}"
    names = {"warpd": ROOT / ENGINE["warpd"], "warp-run": ROOT / ENGINE["warp-run"],
             "libwarp.so": ROOT / ENGINE["libwarp.so"], "mp_group": ROOT / "build-qnx" / "tests" / "mp_group",
             "run_mp.sh": ROOT / "engine" / "guest" / "run_mp.sh"}
    binaries = push_folder(names, folder)
    sums = "".join(f"{binaries[n]} {n}\n" for n in ("warpd", "warp-run", "libwarp.so", "mp_group"))
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "SUMS").write_text(sums)
        if guest("push", str(Path(tmp) / "SUMS"), f"{folder}/SUMS").returncode != 0:
            raise SystemExit("planted_mp: SUMS push failed")
    rounds = args.rounds_ties
    want = mp_expected("ties", rounds)
    rc = 0
    tally: dict[str, list[str]] = {}
    for arm, extra in (("deterministic ties", ""), ("real-clock ties", "--real-clock-ties")):
        for _ in range(args.repeat):
            run_id = f"planted-ties-{'rt' if extra else 'det'}-{stamp()}"
            push_header(header(run_id, "planted-ties"), f"{folder}/{run_id}.hdr")
            log = f"{folder}/{run_id}.jsonl"
            res = guest("run", "--timeout", "900", "--",
                        f"sh {folder}/run_mp.sh {folder} {log} {folder}/{run_id}.hdr ties {rounds} {extra}", timeout=900)
            if res.returncode:
                raise SystemExit(f"planted_mp: guest command failed with exit {res.returncode}")
            out = pull_log(log, run_id)
            # Keep what run_mp.sh and warpd printed (launch, statuses, warpd's lines), never a duration.
            keep = [ln for ln in res.stdout.splitlines() if ln.startswith(("runmp", "warpd:", "WARP LOST"))]
            (OUT / f"{run_id}.out.txt").write_text("".join(f"{ln}\n" for ln in keep))
            events, footer = load(out)
            got = [(e["vns"], e["member"], e["tid"], e["kind"], e["detail"]) for e in events if e["member"] != WARPD_MEMBER]
            status = re.findall(r"^runmp-status \S+ m0=(\S+) m1=(\S+) warpd=(\S+)$", res.stdout, re.M)
            checks = [("both members and warpd exited 0", status == [("0", "0", "0")]),
                      ("warpd footer and verifier say NO_FAILURE",
                       footer["outcome"] == "NO_FAILURE" and verdict(out) == "NO_FAILURE")]
            if not extra:
                checks.append(("the member events are exactly mp_expected('ties')", got == want))
            p = Planted(out, res.stdout, run_id, git("rev-parse", "HEAD"), binaries)
            rc |= finish(p, "ties", f"{args.label} {arm}".strip(), checks, MANIFEST)
            tally.setdefault(arm, []).append(footer["normalized_sha256"] if got == want or extra else "wrong")
    det, rt = tally.get("deterministic ties", []), tally.get("real-clock ties", [])
    summary = [(f"deterministic ties: {len(set(det))} distinct hash(es) in {len(det)} runs", len(det) == args.repeat
                and len(set(det)) == 1 and "wrong" not in det),
               (f"the defect shows with real-clock ties: {len(set(rt))} distinct hashes in {len(rt)} runs",
                len(set(rt)) >= 2)]
    for name, ok in summary:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    return rc | (0 if all(ok for _, ok in summary) else 1)


TESTS = {"exitvoid": t_exitvoid, "pingpong": t_pingpong, "plainpong": t_plainpong, "ties": t_ties}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("test", choices=sorted(TESTS))
    ap.add_argument("--warpd", type=Path, help="exitvoid: the warpd before the fix (the red run)")
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--members", type=int, default=600, help="exitvoid: short-lived members")
    ap.add_argument("--rounds", type=int, default=200000, help="pingpong: semaphore round trips")
    ap.add_argument("--rounds-ties", type=int, default=20)
    ap.add_argument("--label", default="")
    args = ap.parse_args(argv)
    if args.repeat < 1:
        print("planted_mp: --repeat must be at least 1")
        return 2
    return TESTS[args.test](args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
