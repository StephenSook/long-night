#!/usr/bin/env python3
"""Check Long Night logs and their preregistered verdicts."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from host.refmodel import DAY_NS, MASK64, scenario
from host.refmodel import events as model_events

FORMAT = "longnight-evidence/1"
HEADER = set("type format run_id case scenario seed code_sha guest_uname qemu_cmd prereg_sha started_utc".split())
EVENT = set("type seq vns member tid kind detail".split())
RESULT = set("type outcome failure_vns events normalized_sha256".split())
WINDOWS = {"table": (170_666, 170_667), "wrap": (248_551, 248_552)}
# The counted runs with several processes or threads (docs/PREREG.md, section
# "2026-12-11: counted runs with several processes and threads"). Their logs
# are checked with --counted-mp, never by the ventd rules.
MP_CASES = {"mp-ties", "mp-threads", "mp-msg", "mp-refuse", "mp-stall"}
CASES = {"table", "wrap", "none", "fixed"} | MP_CASES
RUNS_PER_CASE = 5
# warpd writes its own events (void, uncovered) under this member slot; no
# member ever gets it. A reserved kind under any other slot, or any other kind
# under this slot, means a member or an editor tried to speak for warpd.
WARPD_MEMBER = 0xFFFFFFFF
WARPD_KINDS = {"void", "uncovered"}
COUNTED_MEMBERS = frozenset({0})
# engine/run_counted.py writes one receipt per counted run into runs.json. A
# receipt binds the exact log bytes (SHA-256 of the whole file, header
# included) to what the runner saw: the guest, the code and the run id.
RECEIPT_FORMAT = "longnight-receipt/3"
# Format 1 has no ventd_argv or guest_rc. It is read only for the one set
# written in that format, evidence/counted-2/runs.json, pinned by its SHA-256,
# so relabelling any other receipt file as format 1 cannot skip those checks.
RECEIPT_FORMATS = {"longnight-receipt/1": 1, "longnight-receipt/2": 2, RECEIPT_FORMAT: 3}
LEGACY_RECEIPTS = {"evidence/counted-2/runs.json":
                   "61d42227289fe26cb0d744c1ce26666a353243bec9c8f107786c94bf3f5b2821"}
RUNDEF = ROOT / "scenarios" / "runs" / "counted.json"
FORECAST_PLAN = ROOT / "scenarios" / "runs" / "forecast.json"
RECEIPT_BINARIES = ("warp-run", "warpd", "libwarp.so", "ventd")
# Every run of a case must come from one build on one guest.
SHARED_IN_CASE = ("binary_sha256", "code_sha", "guest_uname", "qemu_cmd_sha256", "warp_run_argv")
HEX64 = re.compile(r"[0-9a-f]{64}")
# A counted run counts only if warpd finished normally (exit 0) and ventd
# exited as its case requires (ventd/ventd.c: 3 = failure detected, 0 = the
# horizon reached). Anything else, or a missing status, makes the run VOID.
EXPECTED_VENTD_EXIT = {"table": 3, "wrap": 3, "none": 0}
# ventd reports a failure at its next wake, so the logged day is the wake
# after the defect. The windows above assume one wake per virtual minute
# (scenarios/runs/counted.json, profile "sparse"), which lands on every
# virtual hour and day boundary. A counted run with any other period is not
# a run of the preregistered profile.
COUNTED_PERIOD_MS = 60_000
SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|\+00:00)")


@dataclass(frozen=True)
class Run:
    run_id: str
    case: str
    outcome: str
    failure_vns: int | None
    last_vns: int
    digest: str
    members: frozenset = frozenset()
    member_tids: frozenset = frozenset()  # thread indexes seen on member events
    scenario: str = ""
    seed: int = 0


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _uint(value) -> bool:
    return type(value) is int and value >= 0


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        _require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise ValueError(f"non-JSON constant: {value}")


def canonical_event(event: dict) -> bytes:
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def _header(header: dict) -> None:
    _require(header.keys() == HEADER and header["type"] == "header", "invalid header fields")
    _require(header["format"] == FORMAT, "unsupported evidence format")
    for key in ("run_id", "case", "scenario", "code_sha", "guest_uname", "prereg_sha", "started_utc"):
        _require(_text(header[key]), f"header {key} must be a nonempty string")
    _require(header["case"] in CASES, "unknown case")
    seed = header["seed"]
    _require(_uint(seed) and seed <= MASK64, "header seed must be an unsigned 64-bit integer")
    for key in ("code_sha", "prereg_sha"):
        _require(SHA.fullmatch(header[key]) is not None, f"invalid {key}")
    cmd = header["qemu_cmd"]
    _require(_text(cmd) or
             (isinstance(cmd, list) and bool(cmd) and _text(cmd[0])
              and all(isinstance(arg, str) for arg in cmd)),
             "qemu_cmd must be a command string or an argv list")
    _require(UTC.fullmatch(header["started_utc"]) is not None, "started_utc must be UTC ISO 8601")
    # Before Python 3.11, fromisoformat() refuses the "Z" suffix; "+00:00" is the same instant.
    started = header["started_utc"]
    datetime.fromisoformat(started[:-1] + "+00:00" if started.endswith("Z") else started)


def _event(event: dict) -> None:
    _require(event.keys() == EVENT and event["type"] == "event", "invalid event fields")
    for key in ("seq", "vns", "member", "tid"):
        _require(_uint(event[key]), f"event {key} must be a nonnegative integer")
    detail = event["detail"]
    _require(_text(event["kind"]) and isinstance(detail, dict), "invalid event kind or detail")
    _require((event["kind"] in WARPD_KINDS) == (event["member"] == WARPD_MEMBER),
             f"reserved kind and warpd member slot must go together (kind {event['kind']!r}, "
             f"member {event['member']})")
    if event["kind"] == "table_used":
        used, capacity = detail.get("used"), detail.get("capacity")
        _require(_uint(used) and _uint(capacity) and 0 <= used <= capacity and capacity > 0,
                 "invalid table_used occupancy or capacity")
    if event["kind"] == "fail":
        _require(_text(detail.get("reason")), "fail event needs a reason")


def _whole_code_points(record: dict) -> bool:
    # json.loads accepts an unpaired \ud800-\udfff escape; warpd never writes
    # one, and such a string has no UTF-8 form, so it cannot name a character.
    try:
        json.dumps(record, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def read_run(path: Path) -> Run:
    header = result = failure_vns = None
    digest = hashlib.sha256()
    count = 0
    last_seq = last_vns = -1
    saw_void = saw_uncovered = False
    members: set[int] = set()
    member_tids: set[int] = set()
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                record = json.loads(line, object_pairs_hook=_unique_object,
                                    parse_constant=_reject_constant)
                _require(isinstance(record, dict), "expected a JSON object")
                _require(_whole_code_points(record), "a string holds a lone surrogate escape")
                _require(result is None, "data after result footer")
                if line_number == 1:
                    _header(record)
                    header = record
                elif record.get("type") == "result":
                    _require(record.keys() == RESULT, "invalid result fields")
                    result = record
                else:
                    _event(record)
                    _require(record["seq"] > last_seq, "seq must strictly increase")
                    _require(record["vns"] >= last_vns, "vns must be non-decreasing")
                    last_seq, last_vns = record["seq"], record["vns"]
                    if record["kind"] == "fail" and failure_vns is None:
                        failure_vns = last_vns
                    saw_void |= record["kind"] == "void"
                    saw_uncovered |= record["kind"] == "uncovered"
                    if record["member"] != WARPD_MEMBER:
                        members.add(record["member"])
                        member_tids.add(record["tid"])
                    if count:
                        digest.update(b"\n")
                    digest.update(canonical_event(record))
                    count += 1
            except ValueError as error:
                raise ValueError(f"line {line_number}: {error}") from error
    _require(header is not None and result is not None, "missing header or result footer")
    outcome = result["outcome"]
    _require(outcome in ("FAIL_DETECTED", "NO_FAILURE", "VOID"), "invalid result outcome")
    _require(_uint(result["events"]) and result["events"] == count, "event count mismatch")
    _require(result["normalized_sha256"] == digest.hexdigest(), "normalized_sha256 mismatch")
    reported = result["failure_vns"]
    if outcome == "FAIL_DETECTED":
        _require(_uint(reported) and reported == failure_vns, "failure_vns must match first fail event")
    else:
        _require(reported is None, f"{outcome} requires null failure_vns")
    _require(outcome != "NO_FAILURE" or failure_vns is None, "NO_FAILURE has a fail event")
    _require(not saw_void or outcome == "VOID", "void event requires a VOID result")
    _require(not saw_uncovered or outcome == "VOID", "an uncovered wait requires a VOID result")
    case = "none" if header["case"] == "fixed" else header["case"]
    return Run(header["run_id"], case, outcome, reported, last_vns, digest.hexdigest(), frozenset(members),
               frozenset(member_tids), header["scenario"], header["seed"])


def model_digest(name: str, seed: int) -> tuple[str, int | None]:
    """The normalized hash and failure vns of the host model's events for a scenario and seed."""
    digest = hashlib.sha256()
    failure = None
    for i, record in enumerate(model_events(name, seed)):
        if i:
            digest.update(b"\n")
        digest.update(canonical_event(record))
        if record["kind"] == "fail" and failure is None:
            failure = record["vns"]
    return digest.hexdigest(), failure


def passes_window(run: Run) -> bool:
    if run.outcome == "VOID":
        return False
    if run.scenario == "ward-seeded":
        # The failure day depends on the seed: the run must log exactly the
        # host model's events for the seed in its header (host/refmodel.py).
        digest, failure = model_digest("ward-seeded", run.seed)
        return run.outcome == "FAIL_DETECTED" and run.failure_vns == failure and run.digest == digest
    if run.case in WINDOWS:
        lo, hi = WINDOWS[run.case]
        return (run.failure_vns is not None
                and lo * DAY_NS <= run.failure_vns * 1000 <= hi * DAY_NS)
    horizon = scenario("fixed")["duration_days"] * DAY_NS
    observed = run.last_vns if run.failure_vns is None else run.failure_vns
    return observed >= horizon


# The only ventd options a counted run may carry. Anything else (the breath
# page, a ward seed, ...) changes what ventd does without changing its event
# log, so matching hashes could not show it was absent: it is refused.
COUNTED_OPTIONS = {"--defect": re.compile(r"(table|wrap|none)"), "--period-ms": re.compile(r"[1-9][0-9]*"),
                   # at most 100 years (36,525 days): ventd's horizon in ns then fits 64 bits
                   "--days": re.compile(r"[1-9][0-9]{0,3}|[1-2][0-9]{4}|3[0-5][0-9]{3}|36[0-4][0-9]{2}|365[01][0-9]|3652[0-5]")}


def counted_argv_problem(argv: list) -> str | None:
    """Why argv is not a counted ventd command line, or None."""
    if not isinstance(argv, list) or len(argv) % 2 or not all(isinstance(a, str) for a in argv):
        return "ventd_argv must be option and value pairs of strings"
    seen = set()
    for option, value in zip(argv[::2], argv[1::2]):
        pattern = COUNTED_OPTIONS.get(option)
        if pattern is None:
            return f"{option} is not a counted ventd option"
        if option in seen:
            return f"{option} is given twice"
        if not pattern.fullmatch(value):
            return f"{option} {value!r} is not a valid counted value"
        seen.add(option)
    return None


def launch_problem(warpd_argv, warp_run_argv, selftest) -> str | None:
    """Why the launch record does not show the guards a counted run relies on, or None.

    run1.sh prints the exact warpd and warp-run arguments it used and warpd's
    reader self-test line. They must be exactly the counted launch, nothing
    more: warpd --runmask 8 --admit-only <pid> --exit-when-empty, and
    warp-run --lib <dir>/libwarp.so --member 0 --events --one-thread. Any extra
    or repeated flag (one that turns a check off, or a second --runmask that
    wins) makes the record fail, and so does a missing self-test line.
    """
    for name, argv in (("warpd", warpd_argv), ("warp-run", warp_run_argv)):
        if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
            return f"no {name} launch arguments"
    pid = warpd_argv[3] if len(warpd_argv) == 5 else ""
    if (len(warpd_argv) != 5 or warpd_argv[:3] != ["--runmask", "8", "--admit-only"]
            or not re.fullmatch(r"[1-9][0-9]{0,9}", pid) or int(pid) > 2**31 - 1
            or warpd_argv[4] != "--exit-when-empty"):
        return f"warpd launch {warpd_argv} is not exactly --runmask 8 --admit-only <pid> --exit-when-empty"
    if (len(warp_run_argv) != 6 or warp_run_argv[0] != "--lib" or not warp_run_argv[1].endswith("/libwarp.so")
            or warp_run_argv[1].startswith("-") or warp_run_argv[2:] != ["--member", "0", "--events", "--one-thread"]):
        return (f"warp-run launch {warp_run_argv} is not exactly "
                "--lib <dir>/libwarp.so --member 0 --events --one-thread")
    if selftest != "passed":
        return "warpd's reader self-test did not pass"
    return None


def counted_ventd_argv(case: str, rundef: dict | None = None) -> list[str]:
    """The exact ventd arguments of a counted run, from scenarios/runs/counted.json."""
    rundef = rundef or json.loads(RUNDEF.read_text(encoding="utf-8"))
    spec, period = rundef["cases"][case], rundef["profile"]["period_ms"]
    extra = spec["ventd_args"]
    _require(isinstance(extra, list) and all(isinstance(a, str) for a in extra), "ventd_args must be strings")
    _require(not {"--defect", "--period-ms"} & set(extra),
             f"counted.json ventd_args for {case} must not set --defect or --period-ms again")
    _require(period == COUNTED_PERIOD_MS, f"counted.json period {period} is not {COUNTED_PERIOD_MS}")
    argv = ["--defect", spec["defect"], "--period-ms", str(period), *extra]
    problem = counted_argv_problem(argv)
    _require(problem is None, f"counted.json ventd_args for {case}: {problem}")
    return argv


def load_receipts(path: Path) -> dict[Path, dict]:
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    version = RECEIPT_FORMATS.get(data.get("format")) if isinstance(data, dict) else None
    _require(version is not None, f"{path} is not a receipt file ({', '.join(RECEIPT_FORMATS)})")
    if version == 1:
        rel = path.resolve().relative_to(ROOT).as_posix() if path.resolve().is_relative_to(ROOT) else None
        _require(rel in LEGACY_RECEIPTS and hashlib.sha256(path.read_bytes()).hexdigest() == LEGACY_RECEIPTS[rel],
                 f"{path}: format 1 receipts are accepted only for the pinned "
                 f"{', '.join(LEGACY_RECEIPTS)}; new receipts must be {RECEIPT_FORMAT}")
    _require(isinstance(data.get("runs"), list), f"{path} has no runs list")
    receipts: dict[Path, dict] = {}
    for record in data["runs"]:
        _require(isinstance(record, dict) and _text(record.get("log")), f"{path}: a receipt has no log")
        target = (ROOT / record["log"]).resolve()
        _require(target not in receipts, f"{path}: two receipts name {record['log']}")
        receipts[target] = dict(record, _format=version)
    return receipts


def receipt_problem(path: Path, run: Run, receipts: dict[Path, dict],
                    ventd_argv: list[str] | None = None) -> str | None:
    """Why the runner's receipt does not back this log as a counted run, or None.

    ventd_argv, when given, is the exact planned command line (the forecast
    runs add --seed); otherwise it comes from scenarios/runs/counted.json.
    """
    record = receipts.get(path.resolve())
    if record is None:
        return "no runner receipt names this log"
    data = path.read_bytes()
    header = json.loads(data.split(b"\n", 1)[0])
    if record.get("log_sha256") != hashlib.sha256(data).hexdigest():
        return "log bytes differ from the runner receipt (log_sha256)"
    for key in ("run_id", "case", "code_sha", "guest_uname"):
        if record.get(key) != header.get(key):
            return f"receipt {key} differs from the log header"
    cmd = header.get("qemu_cmd")
    cmd_bytes = cmd.encode() if isinstance(cmd, str) else json.dumps(cmd, separators=(",", ":")).encode()
    if record.get("qemu_cmd_sha256") != hashlib.sha256(cmd_bytes).hexdigest():
        return "receipt qemu_cmd_sha256 differs from the log header"
    binaries = record.get("binary_sha256")
    if (not isinstance(binaries, dict) or sorted(binaries) != sorted(RECEIPT_BINARIES)
            or not all(isinstance(v, str) and HEX64.fullmatch(v) for v in binaries.values())):
        return f"receipt binary_sha256 must hash {', '.join(RECEIPT_BINARIES)}"
    if record.get("normalized_sha256") != run.digest or record.get("outcome") != run.outcome:
        return "receipt outcome or digest differs from the log"
    if ("failure_vns" not in record or record["failure_vns"] != run.failure_vns
            or type(record["failure_vns"]) is not type(run.failure_vns)):
        return "receipt failure_vns differs from the log"
    if record.get("period_ms") != COUNTED_PERIOD_MS:
        return f"receipt period_ms {record.get('period_ms')} is not the counted {COUNTED_PERIOD_MS}"
    if record["_format"] == 2:
        return "format 2 receipts have no launch record; counted runs need " + RECEIPT_FORMAT
    if record["_format"] >= 3:
        problem = launch_problem(record.get("warpd_argv"), record.get("warp_run_argv"), record.get("warpd_selftest"))
        if problem:
            return f"receipt launch: {problem}"
        # The library must be the one run_counted.py pushed and hashed: its batch
        # folder is named for this commit, /tmp/ln/batch-<sha[:12]>-<12 hex>.
        lib = record["warp_run_argv"][1]
        if not re.fullmatch(rf"/tmp/ln/batch-{re.escape(str(record.get('code_sha'))[:12])}-[0-9a-f]{{12}}/libwarp\.so",
                            lib):
            return f"receipt launch: warp-run --lib {lib} is not this commit's hashed batch library"
    if ventd_argv is not None:
        if record.get("ventd_argv") != ventd_argv:
            return f"receipt ventd_argv {record.get('ventd_argv')} differs from the planned {ventd_argv}"
    elif record["_format"] >= 2 and record.get("ventd_argv") != counted_ventd_argv(run.case):
        return (f"receipt ventd_argv {record.get('ventd_argv')} differs from scenarios/runs/counted.json "
                f"{counted_ventd_argv(run.case)}")
    if ventd_argv is None and record["_format"] >= 2 and counted_argv_problem(record.get("ventd_argv")):
        return f"receipt ventd_argv: {counted_argv_problem(record.get('ventd_argv'))}"
    expected = EXPECTED_VENTD_EXIT[run.case]  # run.case maps the fixed run to none
    warpd_exit, ventd_exit = record.get("warpd_exit"), record.get("ventd_exit")
    if type(warpd_exit) is not int or type(ventd_exit) is not int or warpd_exit != 0 or ventd_exit != expected:
        return (f"VOID by exit status: warpd {record.get('warpd_exit')} (want 0), "
                f"ventd {record.get('ventd_exit')} (want {expected})")
    if record["_format"] >= 2 and (type(record.get("guest_rc")) is not int or record["guest_rc"] != 0):
        return f"receipt guest_rc {record.get('guest_rc')!r}, want 0"
    if record.get("runner_verdict") != "COUNTED":
        return f"runner verdict {record.get('runner_verdict')!r}: {record.get('runner_note', '')}"
    return None


def _case(value: object) -> str:
    return "none" if value == "fixed" else str(value)


def _header_case(path: Path) -> str | None:
    try:
        with path.open("rb") as stream:
            header = json.loads(stream.readline())
    except (OSError, ValueError):
        return None
    return _case(header["case"]) if isinstance(header, dict) and isinstance(header.get("case"), str) else None


def verify_logs(paths: list[Path], *, counted: bool = False, receipts: dict[Path, dict] | None = None) -> bool:
    """Check logs (and their receipts); every failure shows in its case's verdict line."""
    groups = defaultdict(list)
    ids = Counter()
    rejected: dict[str, set[Path]] = defaultdict(set)  # given logs that failed a check, by case
    missing: dict[str, set[Path]] = defaultdict(set)   # recorded attempts not given, by case
    ok = True
    mp_read = 0  # multi-process logs read without --counted (structure only)
    given = {path.resolve() for path in paths}
    if receipts is not None:
        # Before anything is filtered by case: every receipt must name a log
        # whose own header has the receipt's case, so relabelling a receipt
        # cannot move an attempt out of the case being checked.
        for target, record in sorted(receipts.items()):
            header_case = _header_case(target)
            if header_case is None:
                print(f"{record['log']}: FAIL (the log this receipt names cannot be read)")
                rejected[_case(record.get("case"))].add(target)
                ok = False
            elif header_case != _case(record.get("case")):
                print(f"{record['log']}: FAIL (receipt case {record.get('case')!r} differs from the log "
                      f"header case {header_case!r})")
                rejected[header_case].add(target)
                ok = False
    for path in paths:
        case = _header_case(path)
        if case is None and receipts is not None and path.resolve() in receipts:
            case = _case(receipts[path.resolve()].get("case"))
        case = case or "unknown"
        try:
            run = read_run(path)
        except (OSError, ValueError, RecursionError) as error:
            print(f"{path}: FAIL ({error})")
            rejected[case].add(path.resolve())
            ok = False
            continue
        if run.case in MP_CASES:
            # A multi-process log has its own receipts and pass rules.
            if counted or receipts is not None:
                print(f"{path}: FAIL (a multi-process log is checked with --counted-mp)")
                rejected[case].add(path.resolve())
                ok = False
            else:
                print(f"{path}: {run.outcome} (multi-process log; its pass rule is checked with --counted-mp)")
                mp_read += 1
            continue
        problem = None if receipts is None else receipt_problem(path, run, receipts)
        if not problem and counted and not run.members <= COUNTED_MEMBERS:
            # A counted run has one target, member 0; any other slot is a
            # process the run did not launch speaking into the verdict.
            problem = (f"events from member slots {sorted(run.members - COUNTED_MEMBERS)}; "
                       f"a counted run has only member 0")
        if not problem and counted and not run.member_tids <= {0}:
            # The counted target is single-threaded; an event from another
            # thread means a thread the engine's quiescence proof does not cover.
            problem = (f"member events from thread indexes {sorted(run.member_tids - {0})}; "
                       f"a counted run's member is single-threaded")
        if problem:
            print(f"{path}: FAIL ({problem})")
            rejected[case].add(path.resolve())
            ok = False
            continue
        ids[run.run_id] += 1
        groups[run.case].append((path, run))
        if run.outcome == "VOID":
            print(f"{path}: VOID")
        elif not passes_window(run):
            print(f"{path}: FAIL ({run.case} pass rule)")
    for run_id, count in ids.items():
        if count > 1:
            print(f"duplicate run_id {run_id!r}: FAIL")
            ok = False
    if receipts is not None:
        if counted and len(groups) > 1:
            hashes = {receipts[path.resolve()]["binary_sha256"]["ventd"]
                      for items in groups.values() for path, _ in items}
            if len(hashes) > 1:
                print("counted: FAIL (the cases use different ventd executables)")
                ok = False
        # Every attempt the runner recorded for a case being checked must be
        # given, VOID ones included, so leaving a file out cannot raise the score.
        cases = {_header_case(path) or "unknown" for path in given}
        for target, record in sorted(receipts.items()):
            case = _header_case(target) or _case(record.get("case"))
            if case in cases and target not in given:
                print(f"{record['log']}: FAIL (recorded in the receipts but not given)")
                missing[case].add(target)
                ok = False
    for case in sorted(set(groups) | set(rejected) | set(missing)):
        items = groups.get(case, [])
        runs = [run for _, run in items]
        passed = sum(map(passes_window, runs))
        voids = sum(run.outcome == "VOID" for run in runs)
        identical = len({run.digest for run in runs}) == 1
        count_ok = len(runs) == RUNS_PER_CASE if counted or len(paths) > 1 else True
        unique = all(ids[run.run_id] == 1 for run in runs)
        group_ok = (bool(runs) and count_ok and passed == len(runs) and identical and unique
                    and not rejected[case] and not missing[case])
        if receipts is not None:
            records = [receipts[path.resolve()] for path, _ in items]
            for key in SHARED_IN_CASE:
                if len({json.dumps(r.get(key), sort_keys=True) for r in records}) > 1:
                    print(f"{case}: FAIL (the runs differ in {key})")
                    group_ok = False
        window = "in window" if case in WINDOWS else "meet duration rule"
        hashes = ("no accepted runs" if not runs else "one hash" if len(runs) == 1 else
                  "hashes identical" if identical else "hashes differ")
        void_text = f", {voids} VOID" if voids else ""
        count_text = f", expected {RUNS_PER_CASE} runs" if not count_ok else ""
        rejected_text = f", {len(rejected[case])} rejected" if rejected[case] else ""
        missing_text = f", {len(missing[case])} recorded but not given" if missing[case] else ""
        print(f"{case} {passed}/{len(runs)} {window}; {hashes}{void_text}{count_text}{rejected_text}"
              f"{missing_text}: {'PASS' if group_ok else 'FAIL'}")
        ok &= group_ok
    return ok and (bool(groups) or mp_read > 0)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          check=True).stdout.strip()


def _git_bytes(root: Path, *args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=True).stdout


MAX_MERGE_TAILS = 6  # more appended parts than this in one merge are refused, never searched


def _extends(old: bytes, new: bytes) -> bool:
    """new keeps every line of old unchanged: old is a byte prefix of new, and
    when old does not end a line, new must not continue old's last line."""
    if not new.startswith(old):
        return False
    return not old or old.endswith(b"\n") or new[len(old):len(old) + 1] in (b"", b"\n")


def _section_lines(data: bytes) -> list[bytes]:
    """The lines of an appended part, exact, empty lines included. A final
    newline ends the last line; it is not an extra empty line."""
    lines = data.split(b"\n")
    if data.endswith(b"\n"):
        lines.pop()
    return lines


def _merge_is_append_only(base: bytes, parents: list[bytes], merged: bytes) -> bool:
    """A merge keeps every pre-registered line: the merge base's docs/PREREG.md
    is kept whole by every parent and by the result, and what the result adds
    after the base is exactly the parents' appended parts, each whole with
    every line exact (whitespace included), in some order, with only empty
    lines between them."""
    if not _extends(base, merged):
        return False
    # A merge may not drop the line ending a parent committed at the end of the file.
    if any(p.endswith(b"\n") for p in parents if p) and not merged.endswith(b"\n"):
        return False
    tails: list[list[bytes]] = []
    for parent in parents:
        if not parent:
            continue
        if not _extends(base, parent):
            return False
        tail = _section_lines(parent[len(base):])
        if tail and tail not in tails:
            tails.append(tail)
    # A part another parent also carries at its start (shared history) counts once.
    # Known limit: a section cherry-picked onto both sides and then extended on
    # each is refused (it would have to appear twice); that fails closed.
    tails = [t for t in tails if not any(o != t and o[:len(t)] == t for o in tails)]
    if len(tails) > MAX_MERGE_TAILS:
        return False
    rest = _section_lines(merged[len(base):])

    def match(at: int, left: list[list[bytes]]) -> bool:
        # Each part must appear with every line exact, its own empty lines
        # included; only extra empty lines may sit between parts.
        if not left:
            return all(line == b"" for line in rest[at:])
        if any(rest[at:at + len(t)] == t and match(at + len(t), [o for o in left if o is not t])
               for t in left):
            return True
        return at < len(rest) and rest[at] == b"" and match(at + 1, left)

    return match(0, tails)


def verify_prereg(root: Path) -> bool:
    _require(_git(root, "rev-parse", "--is-shallow-repository") == "false",
             "prereg verification requires full git history")
    # The rules count from the commit that created docs/PREREG.md. Later commits
    # may only append (a dated section recording a change); none may change or
    # remove a line that was there.
    created = _git(root, "log", "--diff-filter=A", "--format=%H", "--", "docs/PREREG.md").splitlines()
    _require(bool(created), "no prereg commit in git history")
    prereg = created[-1]
    # Append-only by content. At an ordinary commit, the parent's docs/PREREG.md
    # must be an exact prefix of the commit's own. At a merge, two branches may
    # each have appended a dated section to the same base, so neither parent
    # can be a prefix of the result; there the base must stay a prefix, each
    # parent's appended part must appear whole with every line exact, and
    # nothing else may be added (see _merge_is_append_only).
    blobs: dict[str, str] = {}

    def blob(commit: str) -> str:
        if commit not in blobs:
            listed = _git(root, "ls-tree", commit, "--", "docs/PREREG.md").split()
            blobs[commit] = listed[2] if len(listed) >= 3 else ""
        return blobs[commit]

    def text(blob_id: str) -> bytes:
        return _git_bytes(root, "cat-file", "blob", blob_id) if blob_id else b""

    for line in _git(root, "rev-list", "--parents", "HEAD").splitlines():
        commit, *parents = line.split()
        mine = blob(commit)
        if len(parents) > 1:
            changed = [p for p in parents if blob(p) and blob(p) != mine]
            if changed:
                # A criss-cross history can have several best bases: the merge
                # passes if it is append-only against any of them.
                mode = ["--all"] if len(parents) == 2 else ["--octopus"]
                found = subprocess.run(["git", "merge-base", *mode, *parents], cwd=root,
                                       capture_output=True, text=True)
                bases = found.stdout.split() if found.returncode == 0 else []

                def shares_rules(base_commit: str) -> bool:
                    # The merge must join histories that share the pre-registration:
                    # a base with no docs/PREREG.md (or none at all) would let a
                    # whole foreign file pass as an appended section.
                    return bool(blob(base_commit)) and subprocess.run(
                        ["git", "merge-base", "--is-ancestor", prereg, base_commit], cwd=root,
                        capture_output=True).returncode == 0

                _require(any(shares_rules(b) and _merge_is_append_only(
                                 text(blob(b)), [text(blob(p)) for p in parents], text(mine))
                             for b in bases),
                         f"commit {commit} changes or removes a docs/PREREG.md line; append a dated section instead")
            continue
        for parent in parents:
            theirs = blob(parent)
            if not theirs or theirs == mine:
                continue
            old = _git_bytes(root, "cat-file", "blob", theirs)
            new = _git_bytes(root, "cat-file", "blob", mine) if mine else b""
            _require(_extends(old, new),
                     f"commit {commit} changes or removes a docs/PREREG.md line; append a dated section instead")
    additions = set(_git(root, "log", "--full-history", "-m", "--no-renames", "--diff-filter=A",
                         "--format=%H", "--", "evidence/").splitlines())
    if not additions:
        print("prereg: no evidence additions in git history")
        return False
    for commit in sorted(additions):
        ancestor = _git(root, "merge-base", prereg, commit)
        _require(prereg != commit and ancestor == prereg,
                 f"prereg commit {prereg} does not precede evidence commit {commit}")
    print(f"prereg: {prereg[:12]} precedes {len(additions)} evidence commit(s): PASS")
    return True


COVERAGE_ARMS = {"green": ("PASS", 0), "red": ("FAIL", 1)}


def _fields(text: str) -> dict[str, list[str]]:
    fields: dict[str, list[str]] = defaultdict(list)
    for line in text.split("--- guest output ---", 1)[0].splitlines():
        key, sep, value = line.partition(": ")
        if sep:
            fields[key].append(value)
    return fields


def _one(fields: dict[str, list[str]], key: str) -> str | None:
    values = fields.get(key, [])
    return values[0] if len(values) == 1 else None


def coverage_arm(text: str, wrapper: str, kind: str) -> tuple[str | None, dict[str, str]]:
    """Check one wrapper-test transcript (evidence/coverage/<wrapper>-<kind>.txt).

    Returns (problem or None, identity). The transcript must name the wrapper
    and arm once, show guest exit 0, hold exactly one wrapper status line and
    one wraptest exit line in the guest output, and those must be the arm's
    expected result (green: PASS and exit 0; red: FAIL and exit 1). The same
    function decides the arm in tests/guest/coverage.py and in this checker.
    """
    want_status, want_exit = COVERAGE_ARMS[kind]
    fields = _fields(text)
    if _one(fields, "wrapper") != wrapper:
        return f"wrapper line is not exactly one 'wrapper: {wrapper}'", {}
    if _one(fields, "run") != f"{kind} (expects {want_status})":
        return f"run line is not exactly one '{kind} (expects {want_status})'", {}
    if _one(fields, "guest exit") != "0":
        return f"guest exit {fields.get('guest exit')}, want exactly one 0", {}
    head, sep, rest = text.partition("\n--- guest output ---\n")
    output, sep2, tail = rest.partition("\n--- end ---\n")
    if not (sep and sep2) or "--- guest output ---" in tail or "--- end ---" in output:
        return "no single guest output section", {}
    statuses = [m.groups() for m in re.finditer(r"^(PASS|FAIL) (\S+?)(?::.*)?$", output, re.M)]
    exits = re.findall(r"^wraptest exit (\d+)$", output, re.M)
    if len(statuses) != 1 or len(exits) != 1:
        return f"{len(statuses)} wrapper status lines and {len(exits)} wraptest exit lines, want one of each", {}
    if statuses[0] != (want_status, wrapper) or int(exits[0]) != want_exit:
        return (f"guest output says {statuses[0][0]} {statuses[0][1]}, exit {exits[0]}; "
                f"the {kind} arm needs {want_status} {wrapper}, exit {want_exit}"), {}
    if tail.strip() != "verdict: as expected":
        return "the transcript does not end 'verdict: as expected'", {}
    library = re.fullmatch(r"(\S+) sha256 ([0-9a-f]{64})", _one(fields, "library") or "")
    warpd_lines = re.findall(r"^warpd sha256 ([0-9a-f]{64})$", head, re.M)
    test_lines = re.findall(r"^wraptest sha256 ([0-9a-f]{64})$", head, re.M)
    warpd = re.fullmatch(r"([0-9a-f]{64})", warpd_lines[0]) if len(warpd_lines) == 1 else None
    test = re.fullmatch(r"([0-9a-f]{64})", test_lines[0]) if len(test_lines) == 1 else None
    code_sha = _one(fields, "code_sha") or ""
    if not (library and warpd and test and re.fullmatch(r"[0-9a-f]{40}", code_sha)):
        return "missing code_sha, library, warpd or wraptest identity", {}
    want_lib = "libwarp/libwarp.so" if kind == "green" else f"libwarp/mutants/libwarp-no-{wrapper}.so"
    if library.group(1) != want_lib:
        return f"library {library.group(1)}, the {kind} arm runs {want_lib}", {}
    return None, {"code_sha": code_sha, "library": library.group(2), "warpd": warpd.group(1),
                  "wraptest": test.group(1)}


def coverage_static(text: str, wrapper: str, chain: list[str] | None = None) -> tuple[str | None, dict[str, str]]:
    """Check a static-hit file: a hit, and the hashes it read.

    With a chain (register format 2, docs/PREREG.md 2026-12-11), the file must
    also name exactly that chain as what the mutant left out, and say that
    libwarp.so exports all of it and the mutant none of it."""
    fields = _fields(text)
    if chain is not None:
        name = f"libwarp-no-{wrapper}.so exports none of them"
        if (_one(fields, "mutant leaves out (docs/coverage-chains.json)") != " ".join(chain)
                or _one(fields, "libwarp.so exports all of them") != "yes" or _one(fields, name) != "yes"):
            return f"static file does not show the mutant leaving out exactly {' '.join(chain)}", {}
    pattern = r"(yes|no) \(sha256 ([0-9a-f]{64})\)"
    lib = re.fullmatch(pattern, _one(fields, f"libwarp.so exports {wrapper}") or "")
    mutant = re.fullmatch(pattern, _one(fields, f"libwarp-no-{wrapper}.so exports {wrapper}") or "")
    test = re.fullmatch(pattern, _one(fields, f"wraptest imports {wrapper}") or "")
    code_sha = _one(fields, "code_sha") or ""
    if _one(fields, "wrapper") != wrapper or not (lib and mutant and test and re.fullmatch(r"[0-9a-f]{40}", code_sha)):
        return "static file does not name this wrapper with three hashed results and a code_sha", {}
    if (lib.group(1), mutant.group(1), test.group(1)) != ("yes", "no", "yes") or _one(fields, "static hit") != "yes":
        return (f"static result: library exports {lib.group(1)}, mutant exports {mutant.group(1)}, "
                f"wraptest imports {test.group(1)}, hit {_one(fields, 'static hit')}"), {}
    return None, {"code_sha": code_sha, "library": lib.group(2), "mutant": mutant.group(2),
                  "wraptest": test.group(2)}


def coverage_row_problem(row: dict, root: Path, code_sha: object, chains: dict | None = None) -> str | None:
    """Why a COVERED row is not backed by its three files, or None.

    chains (register format 2): each COVERED row's mutant_leaves_out must be
    the wrapper's chain in docs/coverage-chains.json, and its static file must
    say so."""
    wrapper = row.get("wrapper")
    if not _text(wrapper):
        return "no wrapper name"
    chain = None
    if chains is not None:
        chain = chains.get(wrapper)
        if not chain or row.get("mutant_leaves_out") != chain:
            return "mutant_leaves_out is not this wrapper's chain in docs/coverage-chains.json"
    texts = {}
    for field in ("green_log", "red_mutant_log", "static_hit"):
        value = row.get(field)
        target = (root / value).resolve() if _text(value) else None
        if target is None or not target.is_relative_to(root.resolve()) or not target.is_file():
            return f"missing {field} file"
        texts[field] = target.read_text(encoding="utf-8")
    problem, green = coverage_arm(texts["green_log"], wrapper, "green")
    if problem:
        return f"green: {problem}"
    problem, red = coverage_arm(texts["red_mutant_log"], wrapper, "red")
    if problem:
        return f"red: {problem}"
    problem, static = coverage_static(texts["static_hit"], wrapper, chain)
    if problem:
        return f"static: {problem}"
    if not (green["code_sha"] == red["code_sha"] == static["code_sha"] == code_sha):
        return "code_sha differs between the three files and docs/coverage.json"
    if not (green["wraptest"] == red["wraptest"] == static["wraptest"] and green["warpd"] == red["warpd"]):
        return "the green and red runs and the static check name different wraptest or warpd binaries"
    if green["library"] != static["library"] or red["library"] != static["mutant"]:
        return "the libraries the runs used are not the ones the static check read"
    return None


# These limits in tests/guest/coverage.py have no wrapper in coverage-chains.json.
UNWRAPPED = {
    "TimerTimeout, a future timeout on another kernel call",
    "pthread_mutex_timedlock, its _np, _monotonic and clocklock forms, mtx_timedlock",
    "pthread_rwlock_timedrdlock, timedwrlock, clockrdlock, clockwrlock",
    "pthread_timedjoin, pthread_timedjoin_np, pthread_timedjoin_monotonic",
    "sigtimedwait",
    "cnd_timedwait, __pthread_cond_timedwait, pthread_sleepon_timedwait, intr_timed_wait",
    "ClockCycles", "clock_gettime_mon_ns", "clock_gettime_rt_ns", "clock_gettime_ns",
    "alarm", "setitimer", "TimerCreate", "TimerSettime", "system page reads", "static binaries",
}


def verify_coverage(path: Path, root: Path) -> bool:
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    rows = data.get("wrappers") if isinstance(data, dict) else None
    _require(isinstance(rows, list) and bool(rows), "coverage requires a nonempty wrappers list")
    # Format 2 is the only register format: a row's mutant must leave out its
    # whole libc chain (docs/PREREG.md, 2026-12-11), and a register that names
    # any other format, or none, is refused rather than checked by older rules.
    _require(data.get("format") == "longnight-coverage/2", "coverage register format must be longnight-coverage/2")
    chains = json.loads((root / "docs" / "coverage-chains.json").read_text(encoding="utf-8"))["chains"]
    ok = True
    seen = set()
    for index, row in enumerate(rows, 1):
        _require(isinstance(row, dict) and row.get("status") in ("COVERED", "UNCOVERED"),
                 f"invalid status in coverage row {index}")
        name = row.get("wrapper")
        if not _text(name) or name in seen:
            print(f"coverage row {index}: missing or repeated wrapper name: FAIL")
            ok = False
            continue
        seen.add(name)
        if row["status"] == "UNCOVERED":
            if not _text(row.get("note")):
                print(f"coverage row {index} ({name}): missing reason: FAIL")
                ok = False
            continue
        if not _text(row.get("file")):
            print(f"coverage row {index} ({name}): missing source file name: FAIL")
            ok = False
        problem = coverage_row_problem(row, root, data.get("code_sha"), chains)
        if problem:
            print(f"coverage row {index} ({row.get('wrapper')}): {problem}: FAIL")
            ok = False
    expected = set(chains) | UNWRAPPED
    if seen != expected:
        print(f"coverage: missing {sorted(expected - seen)}, unexpected {sorted(seen - expected)}: FAIL")
        ok = False
    covered = sum(row["status"] == "COVERED" for row in rows)
    print(f"coverage: checked {len(rows)} wrapper row(s), {covered} COVERED: {'PASS' if ok else 'FAIL'}")
    return ok


def verify_forecast(path: Path) -> bool:
    """The on-target forecast runs of docs/PREREG.md (scenarios/runs/forecast.json).

    Each planned seed has exactly one run, in plan order. Each run's log must
    be bound to its receipt (log bytes, header, launch, exits), must be exactly
    the host model's run for its seed, and the forecast recomputed from the
    log's own samples up to the cutoff day must equal the receipt and put the
    log's own failure day inside the 95% interval.
    """
    from host.forecast import forecast_of_log

    plan = json.loads(FORECAST_PLAN.read_text(encoding="utf-8"))
    planned = plan.get("seeds")
    if (not isinstance(planned, list) or not planned or not all(_uint(seed) for seed in planned)
            or len(set(planned)) != len(planned)):
        print("forecast: the plan needs a nonempty list of distinct seeds: FAIL")
        return False
    receipts = load_receipts(path)
    runs = [(target, r) for target, r in receipts.items() if r.get("run_kind") == "forecast"]
    seeds = [r.get("seed") for _, r in runs]
    if seeds != planned or len(runs) != len(receipts):
        print(f"forecast: the runs' seeds {seeds} are not the planned seeds {planned}: FAIL")
        return False
    hits = 0
    for target, record in runs:
        seed = record["seed"]
        try:
            run = read_run(target)
        except (OSError, ValueError) as error:
            print(f"seed {seed}: the log does not read ({error}): FAIL")
            continue
        problem = receipt_problem(target, run, receipts,
                                  ventd_argv=[*counted_ventd_argv(plan["case"]), "--seed", str(seed)])
        if problem is None and (run.scenario, run.seed, run.case) != (plan["scenario"], seed, plan["case"]):
            problem = f"the log is {run.scenario} seed {run.seed} case {run.case}"
        if problem is None and not passes_window(run):
            problem = "the log is not the host model's run for its seed"
        if problem is None:
            again = forecast_of_log(target, seed, plan["cutoff_day"], plan["resamples"])
            if again != record.get("forecast"):
                problem = "the forecast recomputed from the log differs from the receipt"
            elif not again["hit"]:
                problem = f"failure day {again['failure_day']} is outside [{again['low']}, {again['high']}]"
        if problem:
            print(f"seed {seed}: {problem}: FAIL")
            continue
        hits += 1
        print(f"seed {seed}: failure day {again['failure_day']} inside [{again['low']}, {again['high']}]: PASS")
    ok = hits == len(plan["seeds"])
    print(f"forecast {hits}/{len(plan['seeds'])} failure days inside their 95% interval: {'PASS' if ok else 'FAIL'}")
    return ok


# --- counted runs with several processes and threads (--counted-mp) --------

MP_PLAN = ROOT / "scenarios" / "runs" / "mp-counted.json"
MP_RECEIPT_FORMAT = "longnight-mp-receipt/1"
MP_BINARIES = ("warpd", "warp-run", "libwarp.so", "mp_group")
# The heading of the dated PREREG section these runs follow. Its commit must
# come before every run's code and before the commit that adds its log.
MP_AMENDMENT = "## 2026-12-11: counted runs with several processes and threads (stated before they run)"
MP_STALL_REASON = "stall: every member thread is blocked and nothing is due"
UNCOVERED_REASON = "a member thread waited with a real kernel timeout (uncovered)"
SECOND_NS = 10**9
MP_RUNS_PER_CASE = 5
# Cases whose 5 runs must also share one normalized event hash.
MP_SAME_HASH = {"mp-ties", "mp-threads", "mp-msg"}
MP_SHARED_IN_CASE = ("binary_sha256", "code_sha", "guest_uname", "qemu_cmd_sha256", "batch")


def mp_expected(mode: str, rounds: int) -> list[tuple[int, int, int, str, dict]]:
    """The member events tests/guest/mp_group logs in a correct run, in order.

    Each entry is (vns, member slot, thread index, kind, detail). In "ties" the
    lead is member 0 and the follow member 1, one thread each; in "threads"
    they are threads 0 and 1 of member 0. In round k both log `tick` at k
    virtual seconds, lead first (the follow waits for the lead's post), then
    `half` at k and a half seconds, lead first: both park on that instant and
    warpd breaks the tie by member slot, then thread, never by arrival.

    In "msg" the server is member 0 and the client member 1. Round k starts at
    t = (k - 1) * 1.5 s: the client logs `send` and sends k, the server logs
    `got`, sleeps to t + 0.5 s while the client waits for its reply, logs
    `reply` and replies, and the client logs `back`.
    """
    if mode == "msg":
        out = []
        for k in range(1, rounds + 1):
            t = (k - 1) * (3 * SECOND_NS // 2)
            client, server = {"k": k, "role": "client"}, {"k": k, "role": "server"}
            out += [(t, 1, 0, "send", client), (t, 0, 0, "got", server),
                    (t + SECOND_NS // 2, 0, 0, "reply", server), (t + SECOND_NS // 2, 1, 0, "back", client)]
        return out
    who = {"ties": [(0, 0), (1, 0)], "threads": [(0, 0), (0, 1)]}[mode]
    out = []
    for k in range(1, rounds + 1):
        for kind, vns in (("tick", k * SECOND_NS), ("half", k * SECOND_NS + SECOND_NS // 2)):
            for (member, tid), role in zip(who, ("lead", "follow")):
                out.append((vns, member, tid, kind, {"k": k, "role": role}))
    return out


def _events(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines[1:-1]]


def _canon(value) -> str:
    """JSON text, so that true never equals 1 and 1.0 never equals 1 in a comparison."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def mp_rule_problem(case: str, rounds: int, run: Run, events: list[dict]) -> str | None:
    """Why a multi-process log does not meet its case's preregistered rule, or None."""
    members = [[e["vns"], e["member"], e["tid"], e["kind"], e["detail"]] for e in events
               if e["member"] != WARPD_MEMBER]
    warpd = [[e["vns"], e["kind"], e["detail"]] for e in events if e["member"] == WARPD_MEMBER]
    if case in ("mp-ties", "mp-threads", "mp-msg"):
        if run.outcome != "NO_FAILURE":
            return f"outcome {run.outcome}, the rule needs NO_FAILURE ({warpd[:2]})"
        want = [list(x) for x in mp_expected(case[3:], rounds)]
        for i, (got, exp) in enumerate(zip(members, want)):
            if _canon(got) != _canon(exp):
                return f"member event {i} is {_canon(got)}, expected {_canon(exp)}"
        if len(members) != len(want):
            return f"{len(members)} member events, expected {len(want)}"
        return None
    if case == "mp-refuse":
        uncovered = [d for _, kind, d in warpd if kind == "uncovered"]
        voids = [d.get("reason") for _, kind, d in warpd if kind == "void"]
        if run.outcome != "VOID":
            return f"outcome {run.outcome}, the rule needs VOID"
        if _canon(uncovered) != _canon([{"member": 1, "state": "SIGWAITINFO", "tid": 0}]):
            return f"uncovered events {uncovered}, the rule needs exactly one for member 1, thread 0, SIGWAITINFO"
        if _canon(voids) != _canon([UNCOVERED_REASON]):
            return f"void reasons {voids}, the rule needs only the uncovered wait"
        return None
    if case == "mp-stall":
        if run.outcome != "VOID":
            return f"outcome {run.outcome}, the rule needs VOID"
        want_members = [[SECOND_NS, 0, 0, "step", {"k": 1, "role": "a"}],
                        [2 * SECOND_NS, 1, 0, "step", {"k": 2, "role": "b"}]]
        if _canon(members) != _canon(want_members):
            return f"member events {members}, the rule needs a step 1 at second 1 and b step 2 at second 2"
        want = [[2 * SECOND_NS, "void", {"blocked": "member 0 thread 0 SEM; member 1 thread 0 SEM",
                                         "reason": MP_STALL_REASON}]]
        if _canon(warpd) != _canon(want):
            return f"warpd events {warpd}, the rule needs one stall at second 2 with both threads blocked in SEM"
        return None
    return f"unknown case {case}"


def _mp_argv_problem(record: dict, spec: dict, case: str) -> str | None:
    """The launch must be exactly the preregistered one (scenarios/runs/mp-counted.json)."""
    batch = record.get("batch")
    sha = str(record.get("code_sha"))[:12]
    if not isinstance(batch, str) or not re.fullmatch(rf"/tmp/ln/batch-mp-{re.escape(sha)}-[0-9a-f]{{12}}", batch):
        return f"batch {batch!r} is not this commit's hashed batch folder"
    roles = spec["roles"]
    warpd = record.get("warpd_argv")
    members = record.get("member_argv")
    if not isinstance(warpd, list) or not isinstance(members, list) or len(members) != len(roles):
        return "no launch record for warpd and every member"
    pids = warpd[5:-1:2] if isinstance(warpd, list) else []
    want = ["--runmask", "8", "--hold", "--closed-group"]
    for pid in pids:
        want += ["--admit-only", pid]
    want.append("--exit-when-empty")
    if (warpd != want or len(pids) != len(roles) or len(set(pids)) != len(pids)
            or not all(isinstance(p, str) and re.fullmatch(r"[1-9][0-9]{0,9}", p) for p in pids)):
        return f"warpd launch {warpd} is not exactly --runmask 8 --hold --closed-group, one --admit-only per member, --exit-when-empty"
    for slot, (argv, role) in enumerate(zip(members, roles)):
        expect = ["--lib", f"{batch}/libwarp.so", "--member", str(slot), "--events", "--",
                  "mp_group", spec["mode"], role, record.get("run_id"), str(spec["rounds"])]
        if argv != expect:
            return f"member {slot} launch {argv} is not {expect}"
    if record.get("warpd_selftest") != "passed":
        return "warpd's reader self-test did not pass"
    if record.get("warpd_mode") != f"hold=1 closed_group=1 quiescence_check=1 real_clock_ties=0 allow_threads=0 admitted={len(roles)}":
        return f"warpd mode line {record.get('warpd_mode')!r} is not the counted mode"
    return None


def mp_receipt_problem(path: Path, run: Run, record: dict, spec: dict) -> str | None:
    """Why the runner's receipt does not back this log as a counted multi-process run, or None."""
    data = path.read_bytes()
    header = json.loads(data.split(b"\n", 1)[0])
    if record.get("log_sha256") != hashlib.sha256(data).hexdigest():
        return "log bytes differ from the runner receipt (log_sha256)"
    for key in ("run_id", "case", "code_sha", "guest_uname"):
        if record.get(key) != header.get(key):
            return f"receipt {key} differs from the log header"
    if header.get("scenario") != "mp_group":
        return f"log scenario {header.get('scenario')!r}, want mp_group"
    cmd = header.get("qemu_cmd")
    cmd_bytes = cmd.encode() if isinstance(cmd, str) else json.dumps(cmd, separators=(",", ":")).encode()
    if record.get("qemu_cmd_sha256") != hashlib.sha256(cmd_bytes).hexdigest():
        return "receipt qemu_cmd_sha256 differs from the log header"
    binaries = record.get("binary_sha256")
    if (not isinstance(binaries, dict) or sorted(binaries) != sorted(MP_BINARIES)
            or not all(isinstance(v, str) and HEX64.fullmatch(v) for v in binaries.values())):
        return f"receipt binary_sha256 must hash {', '.join(MP_BINARIES)}"
    if record.get("normalized_sha256") != run.digest or record.get("outcome") != run.outcome:
        return "receipt outcome or digest differs from the log"
    problem = _mp_argv_problem(record, spec, run.case)
    if problem:
        return f"receipt launch: {problem}"
    guest_rc, warpd_exit, exits = record.get("guest_rc"), record.get("warpd_exit"), record.get("member_exits")
    if type(guest_rc) is not int or type(warpd_exit) is not int or guest_rc != 0 or warpd_exit != 0:
        return f"guest command exit {guest_rc!r} and warpd exit {warpd_exit!r}, want the integers 0 and 0"
    if (not isinstance(exits, list) or not all(type(x) is int for x in exits)
            or _canon(exits) != _canon(spec["member_exits"])):
        return f"member exits {exits!r}, the case needs {spec['member_exits']}"
    if record.get("runner_verdict") != "COUNTED":
        return f"runner verdict {record.get('runner_verdict')!r}: {record.get('runner_note', '')}"
    return None


def _is_ancestor(root: Path, older: str, newer: str) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", older, newer], cwd=root,
                          capture_output=True).returncode == 0


def mp_amendment(root: Path) -> str | None:
    """The commit that added the PREREG section for these runs."""
    found = _git(root, "log", "--format=%H", "-S", MP_AMENDMENT, "--", "docs/PREREG.md").splitlines()
    return found[-1] if found else None


def mp_plan(root: Path, amendment: str) -> dict:
    """The plan as committed with the PREREG section, never the working tree's."""
    shown = subprocess.run(["git", "show", f"{amendment}:scenarios/runs/mp-counted.json"], cwd=root,
                           capture_output=True, text=True)
    _require(shown.returncode == 0, "scenarios/runs/mp-counted.json is not in the PREREG section's commit")
    plan = json.loads(shown.stdout, object_pairs_hook=_unique_object)
    _require(plan.get("runs_per_case") == MP_RUNS_PER_CASE, f"the plan must have {MP_RUNS_PER_CASE} runs per case")
    _require(isinstance(plan.get("cases"), dict) and set(plan["cases"]) == MP_CASES,
             f"the plan's cases must be exactly {sorted(MP_CASES)}")
    return plan


def mp_committed_bytes_problem(root: Path, rel: str) -> str | None:
    """In committed mode the bytes checked must be the bytes committed at HEAD, in a regular file."""
    if (root / rel).is_symlink():
        return f"{rel} is a symbolic link"
    listed = _git(root, "ls-tree", "HEAD", "--", rel).split()
    if len(listed) < 3 or listed[0] != "100644":
        return f"{rel} is not a regular file committed at HEAD"
    committed = subprocess.run(["git", "cat-file", "blob", listed[2]], cwd=root, capture_output=True).stdout
    if committed != (root / rel).read_bytes():
        return f"{rel} differs from the copy committed at HEAD"
    return None


def mp_order_problem(root: Path, amendment: str, record: dict, header: dict, committed: bool) -> str | None:
    """The PREREG section must come before the run's code, and the code and the
    section before the commit that adds the run's log."""
    for name, commit in (("code_sha", record.get("code_sha")), ("prereg_sha", header.get("prereg_sha"))):
        if not (isinstance(commit, str) and SHA.fullmatch(commit)) or not _is_ancestor(root, amendment, commit):
            return f"the PREREG section ({amendment[:12]}) does not come before the run's {name}"
    added = _git(root, "log", "--diff-filter=A", "--format=%H", "--", record["log"]).splitlines()
    if not added:
        return None if not committed else "the log is not committed yet; commit it and check again"
    add = added[-1]
    for name, commit in (("the PREREG section", amendment), ("code_sha", record["code_sha"]),
                         ("prereg_sha", header["prereg_sha"])):
        if commit == add or not _is_ancestor(root, commit, add):
            return f"the log was added in {add[:12]}, which does not come after {name} ({commit[:12]})"
    return None


def verify_counted_mp(path: Path, root: Path = ROOT, committed: bool = True) -> bool:
    """The counted runs with several processes and threads, against their plan and PREREG section.

    The plan is read from the commit that added the PREREG section. Every
    receipt must name the log <receipts folder>/<case>/<run_id>.jsonl, with a
    run id no other receipt has. committed=False (the runner, right after the
    runs) accepts logs that are not committed yet; anyone checking published
    evidence uses the default.
    """
    _require(_git(root, "rev-parse", "--is-shallow-repository") == "false",
             "--counted-mp checks commit order and needs full git history (git fetch --unshallow)")
    amendment = mp_amendment(root)
    _require(amendment is not None, "docs/PREREG.md has no section dated 2026-12-11 for multi-process counted runs")
    plan = mp_plan(root, amendment)
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    _require(isinstance(data, dict) and data.get("format") == MP_RECEIPT_FORMAT,
             f"{path} is not a {MP_RECEIPT_FORMAT} receipt file")
    _require(isinstance(data.get("runs"), list) and all(isinstance(r, dict) for r in data["runs"]),
             f"{path} has no runs list")
    rel_dir = path.resolve().parent.relative_to(root.resolve()).as_posix()
    ok = True
    if committed:
        problem = mp_committed_bytes_problem(root, f"{rel_dir}/{path.name}")
        if problem:
            print(f"counted-mp: the receipt file: {problem}: FAIL")
            ok = False
    ids = Counter(r.get("run_id") for r in data["runs"])
    unknown = sorted({str(r.get("case")) for r in data["runs"]} - set(plan["cases"]))
    if unknown:
        print(f"counted-mp: receipts for cases outside the plan: {unknown}: FAIL")
        ok = False
    if not committed:
        print("counted-mp: logs not yet committed are accepted (--uncommitted); commit order is not checked for them")
    for case, spec in plan["cases"].items():
        records = [r for r in data["runs"] if r.get("case") == case]
        passed, hashes = 0, set()
        for record in records:
            run_id = record.get("run_id")
            want_log = f"{rel_dir}/{case}/{run_id}.jsonl"
            target = (root / want_log).resolve()
            problem = None
            if not _text(run_id) or not re.fullmatch(r"[A-Za-z0-9_.-]+", run_id) or ids[run_id] != 1:
                problem = "the run id is missing, malformed or named by another receipt too"
            elif record.get("log") != want_log:
                problem = f"the receipt names {record.get('log')!r}, not {want_log!r}"
            elif not target.is_file():
                problem = "the log is missing"
            elif committed and mp_committed_bytes_problem(root, want_log):
                problem = mp_committed_bytes_problem(root, want_log)
            else:
                try:
                    run = read_run(target)
                    header = json.loads(target.read_bytes().split(b"\n", 1)[0])
                    problem = (mp_receipt_problem(target, run, record, spec)
                               or mp_rule_problem(case, spec["rounds"], run, _events(target))
                               or mp_order_problem(root, amendment, record, header, committed))
                except (OSError, ValueError, subprocess.CalledProcessError) as error:
                    problem = f"the log does not read ({error})"
            if problem:
                print(f"{record.get('log')}: FAIL ({problem})")
                continue
            passed += 1
            hashes.add(run.digest)
        shared_ok = True
        for key in MP_SHARED_IN_CASE:
            if len({json.dumps(r.get(key), sort_keys=True) for r in records}) > 1:
                print(f"{case}: FAIL (the runs differ in {key})")
                shared_ok = False
        need = MP_RUNS_PER_CASE
        same = len(hashes) <= 1
        group_ok = (len(records) == need and passed == need and shared_ok
                    and (same or case not in MP_SAME_HASH))
        hash_text = ("hashes identical" if same and passed else f"{len(hashes)} different hashes")
        print(f"{case} {passed}/{len(records)} meet the rule (want {need}); {hash_text}: {'PASS' if group_ok else 'FAIL'}")
        ok &= group_ok
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="*", type=Path)
    parser.add_argument("--counted", action="store_true", help="require five runs even for one log")
    parser.add_argument("--runs", type=Path, help="runs.json with the runner's receipts (needed with --counted)")
    parser.add_argument("--no-receipts", action="store_true",
                        help="with --counted, check the logs alone (for evidence/counted/, made before receipts)")
    parser.add_argument("--prereg", action="store_true")
    parser.add_argument("--coverage", type=Path)
    parser.add_argument("--forecast", type=Path, metavar="RUNS_JSON",
                        help="check the on-target forecast runs (evidence/forecast-on-target/runs.json)")
    parser.add_argument("--counted-mp", type=Path, metavar="RUNS_JSON",
                        help="check the counted multi-process runs (evidence/counted-mp/runs.json)")
    parser.add_argument("--uncommitted", action="store_true",
                        help="with --counted-mp, accept logs not yet committed (the runner's own check)")
    args = parser.parse_args()
    if (not (args.logs or args.prereg or args.coverage or args.forecast or args.counted_mp)
            or (args.counted and not args.logs)):
        parser.error("provide logs, --prereg, --coverage, --forecast or --counted-mp")
    if args.counted and bool(args.runs) == args.no_receipts:
        parser.error("--counted needs --runs RUNS_JSON, or --no-receipts to check the logs alone")
    ok = True
    if args.logs:
        receipts = None
        if args.runs:
            try:
                receipts = load_receipts(args.runs)
            except (OSError, ValueError) as error:
                print(f"receipts: FAIL ({error})")
                print("verdict: FAIL")
                return 1
            if any(r["_format"] == 1 for r in receipts.values()):
                print("receipts: format 1 (made before the ventd command line was recorded); "
                      "ventd_argv is not checked")
        elif args.no_receipts:
            print("receipts: NOT CHECKED (--no-receipts); log bytes are not bound to a runner record")
        ok &= verify_logs(args.logs, counted=args.counted, receipts=receipts)
    for label, check in (
        ("prereg", (lambda: verify_prereg(ROOT)) if args.prereg else None),
        ("coverage", (lambda: verify_coverage(args.coverage, ROOT)) if args.coverage else None),
        ("forecast", (lambda: verify_forecast(args.forecast)) if args.forecast else None),
        ("counted-mp", (lambda: verify_counted_mp(args.counted_mp, committed=not args.uncommitted))
         if args.counted_mp else None),
    ):
        if check is None:
            continue
        try:
            ok &= check()
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            print(f"{label}: FAIL ({error})", file=sys.stderr)
            ok = False
    # One closing line, always the same verdict as the exit status.
    print(f"verdict: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
