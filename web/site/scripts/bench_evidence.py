#!/usr/bin/env python3
"""Copy recorded twin-bench frames into one file the panel can replay.

`web/site/benches.json` holds `default` and `benches`. The default bench
comes first in the output, so the panel and Home open on it; the rest
follow in the order listed. To add a bench, add one entry there and run
this script. Each entry names its folder under evidence/, a title,
optional small text records to show beside the replay, and optionally the
receipts file that holds the bench's checks. A plain list still works:
its first entry is the default.

An entry with `"profile": "fkey"` is an F-key bench (tests/guest/bench.py
--wait-for-f). Beside its frames the panel shows the recorded F press and
how each aged run ended. Those facts are read from the bench's own records
and checked against each other before anything is written: the bridge's
and the panel's answers (fkey.json, browser/answers.json), warpd's slog2
order, the start, build and exit records, and every aged run's log, whose
event hash is recomputed (tools/verify_evidence.py read_run). A record
that disagrees stops the build. `default` may also name the folder of an
F-key bench not listed yet (for example a newer final-build bench); it is
then added first with this profile, its receipts read from the runs.json
beside its folder. That makes switching the default a one-line change.

The frames are copied as recorded. Only state frames are kept: hello,
twin, fault and watchdog. A guest date frame is refused, so no public page
can pair a real date with a virtual day. Breath samples and heartbeats are
not state, and the benches did not save them.

With --check it writes nothing and fails if the committed file differs.

Run from the repository root:

    python3 -m web.site.scripts.bench_evidence
    python3 -m web.site.scripts.bench_evidence --check
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from tools.verify_evidence import read_run

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "web/site/benches.json"
OUTPUT = ROOT / "web/site/public/evidence/bench/index.json"
FORMAT = "longnight-site-bench/1"
STATE = ("hello", "twin", "fault", "watchdog")
DROPPED = ("breath", "heartbeat")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
RECORD_LIMIT = 4096
DAY_NS = 86_400 * 10**9
# The side records an F-key bench shows when its entry lists none.
FKEY_RECORDS = ("slm.log", "aged.builds", "aged.exits", "slog2.txt")
# aged.builds names each aged run's build; receipts name the binaries by these keys.
BUILD_BINARY = {"faulty": "ventd", "fixed": "ventd-fixed"}
# ventd/ventd.c: 3 = failure detected, 0 = horizon reached (tools/verify_evidence.py EXPECTED_VENTD_EXIT).
OUTCOME_EXIT = {"FAIL_DETECTED": 3, "NO_FAILURE": 0}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_frames(path: Path) -> list[dict]:
    frames = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        frame = json.loads(line)
        if set(frame) != {"event", "data"} or not isinstance(frame["data"], dict):
            raise ValueError(f"{path}:{number}: expected an event and its data")
        kind = frame["event"]
        if kind == "date":
            raise ValueError(f"{path}:{number}: a guest date frame may not be published")
        if kind in DROPPED:
            continue
        if kind not in STATE:
            raise ValueError(f"{path}:{number}: unknown frame kind {kind!r}")
        frames.append({"event": kind, "data": frame["data"]})
    if not frames or frames[0]["event"] != "hello" or sum(f["event"] == "hello" for f in frames) != 1:
        raise ValueError(f"{path}: expected exactly one hello, first")
    if not str(frames[0]["data"].get("guest_uname", "")).startswith("QNX "):
        raise ValueError(f"{path}: hello does not name a QNX guest")
    return frames


def require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def record_lines(folder: Path, name: str) -> list[str]:
    path = folder / name
    require(path.is_file(), f"{folder.name}: {name} is missing")
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def last_event(path: Path) -> dict:
    """The last event line of a log, the line before its result footer."""
    last = None
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            if record.get("type") == "event":
                last = record
    require(last is not None, f"{path.name}: no event")
    return last


def fkey_press(folder: Path, root: Path, frames: list[dict]) -> dict:
    """The recorded F press: the bridge's answer, the panel's words, and its place before the fault."""
    bench_id = folder.name
    record = json.loads((folder / "fkey.json").read_text(encoding="utf-8"))
    body = record.get("body") or {}
    require(record.get("pressed") is True and record.get("status") == 200 and body.get("swap") == "fixed" and
            body.get("warpctl_exit") == 0, f"{bench_id}: fkey.json does not record an accepted F press")
    found = re.search(r"virtual day ([0-9]+\.[0-9]+)", str(body.get("message", "")))
    require(found, f"{bench_id}: fkey.json does not say the virtual day warpd recorded")
    day = found.group(1)
    refusals = record.get("planted_refusals") or []
    require(all(item.get("status") == 403 for item in refusals), f"{bench_id}: a planted press was not refused")
    faults = [frame["data"] for frame in frames if frame["event"] == "fault"]
    require(faults, f"{bench_id}: an F-key bench needs its fault frame")
    # The press must come before the fault twice over: in virtual time, and in warpd's own slog2 order.
    require(float(day) < float(faults[0]["virtual_day"]), f"{bench_id}: the F press is not before the fault")
    slog = record_lines(folder, "slog2.txt")
    swap = next((index for index, line in enumerate(slog) if "swap:" in line and f"virtual day {day}" in line), None)
    fail = next((index for index, line in enumerate(slog) if "logged fail" in line), None)
    require(swap is not None and fail is not None and swap < fail,
            f"{bench_id}: slog2 does not show warpd recording the swap before the fault")
    press = {
        "source": (folder / "fkey.json").relative_to(root).as_posix(),
        "status": record["status"],
        "virtual_day": day,
        "answer": None,
        "refused": len(refusals),
    }
    answers = folder / "browser/answers.json"
    if answers.is_file():
        accepted = [item for item in json.loads(answers.read_text(encoding="utf-8")).get("presses", [])
                    if item.get("status") == 200]
        require(len(accepted) == 1 and (accepted[0].get("body") or {}).get("message") == body.get("message"),
                f"{bench_id}: the panel's accepted answer differs from the bridge's record")
        press["panel_source"] = answers.relative_to(root).as_posix()
        press["answer"] = accepted[0]["panel"]
    return press


def forecast_of(folder: Path, root: Path, run_id: str) -> dict | None:
    path = folder / f"forecast-{run_id}.json"
    if not path.is_file():
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("on_fault_card") is not True:
        return None
    helper = json.loads(record["helper_output"])
    require(record.get("helper_exit") == 0 and helper.get("cutoff_day") == record.get("cutoff_day"),
            f"{path.name}: the forecast record disagrees with itself")
    return {"source": path.relative_to(root).as_posix(), "cutoff_day": record["cutoff_day"],
            "low": helper["low"], "high": helper["high"], "label": helper["label"]}


def aged_runs(folder: Path, root: Path, receipt: dict, frames: list[dict]) -> list[dict]:
    """How each aged run ended, read from its own log and the bench's start, build and exit records."""
    bench_id = folder.name
    listed = receipt.get("aged_runs")
    require(isinstance(listed, list) and listed, f"{bench_id}: the receipt lists no aged runs")
    builds = []
    for number, line in enumerate(record_lines(folder, "aged.builds"), 1):
        found = re.fullmatch(r"aged run (\d+) build (faulty|fixed)", line)
        require(found and int(found.group(1)) == number, f"{bench_id}: aged.builds line {number} is not run {number}")
        builds.append(found.group(2))
    starts = [int(line) for line in record_lines(folder, "aged.starts")]
    exits = {}
    for line in record_lines(folder, "aged.exits"):
        found = re.fullmatch(r"ventd-aged pid (\d+) exit (\d+)", line)
        if found:
            exits[int(found.group(1))] = int(found.group(2))
    require(len(listed) == len(builds) == len(starts),
            f"{bench_id}: the receipt, aged.builds and aged.starts count different aged runs")
    alive = {}
    for frame in frames:
        data = frame["data"]
        if frame["event"] == "twin" and data.get("twin") == "aged" and data.get("state") == "ALIVE":
            alive.setdefault(data["pid"], data)
    require(list(alive) == starts, f"{bench_id}: the frames do not show the aged starts in aged.starts")
    runs = []
    failed_case = None
    for row, build, pid in zip(listed, builds, starts):
        run_id = row["run_id"]
        log = folder / f"{run_id}.jsonl"
        run = read_run(log)  # recomputes the event hash and the outcome from the log
        require(run.run_id == run_id, f"{log.name}: header names run {run.run_id}")
        if run.outcome == "FAIL_DETECTED" and failed_case is None:
            failed_case = run.case
        binary = BUILD_BINARY[build]
        exe = receipt["binary_sha256"][binary][:12]
        require(alive[pid].get("exe_sha256") == exe,
                f"{bench_id}: aged run {run_id} started {alive[pid].get('exe_sha256')}, "
                f"but its build record names {binary} (exe_sha256 {exe})")
        require(run.outcome in OUTCOME_EXIT and exits.get(pid) == OUTCOME_EXIT[run.outcome],
                f"{bench_id}: pid {pid} exit {exits.get(pid)} does not match the {run.outcome} its log ends with")
        last = last_event(log)
        horizon = last["detail"].get("day") if last["kind"] == "horizon" else None
        require(run.outcome != "NO_FAILURE" or horizon is not None, f"{log.name}: NO_FAILURE without its horizon event")
        runs.append({
            "run_id": run_id,
            "log": log.relative_to(root).as_posix(),
            "status": row.get("status"),
            "build": build,
            "binary": binary,
            "exe_sha256": exe,
            "pid": pid,
            "exit": exits[pid],
            "outcome": run.outcome,
            "events": json.loads(log.read_text(encoding="utf-8").splitlines()[-1])["events"],
            "event_sha256": run.digest,
            "end_day": f"{run.last_vns / DAY_NS:.6f}",
            "horizon_day": horizon,
            "forecast": forecast_of(folder, root, run_id),
        })
    failed = [run for run in runs if run["outcome"] == "FAIL_DETECTED"]
    for frame in frames:
        data = frame["data"]
        if frame["event"] != "fault":
            continue
        require(failed and f"{data['virtual_day']:.6f}" == failed[0]["end_day"],
                f"{bench_id}: the fault frame's day is not the failed run's last day")
        require(data.get("twin") == "aged" and data.get("defect") == failed_case,
                f"{bench_id}: the fault must match the aged run and its defect")
        if data.get("receipt_sha256") is not None:
            require(data["receipt_sha256"] == failed[0]["event_sha256"],
                    f"{bench_id}: the fault frame's event hash is not the failed run's own")
        if "forecast_interval" in data:
            forecast = failed[0]["forecast"]
            require(forecast and data["forecast_interval"] == [forecast["low"], forecast["high"]],
                    f"{bench_id}: the fault frame's forecast is not the failed run's forecast record")
    return runs


def entries_in_order(config: Path, root: Path) -> tuple[list[dict], str]:
    """The entries with the default first, and the default's id."""
    raw = json.loads(config.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        entries, default = list(raw), None
    else:
        require(isinstance(raw, dict) and set(raw) == {"default", "benches"} and isinstance(raw["benches"], list),
                "benches.json: expected a list, or an object with default and benches")
        entries, default = list(raw["benches"]), raw["default"]
    require(entries or default, "benches.json lists no bench")
    if default is None:
        return entries, entries[0]["id"]
    chosen = next((entry for entry in entries if default in (entry.get("id"), entry.get("dir"))), None)
    if chosen is None:
        # A folder not listed yet: an F-key bench whose receipts sit beside it.
        folder = root / str(default)
        require(str(default).startswith("evidence/") and (folder / "frames.jsonl").is_file() and
                (folder / "fkey.json").is_file() and (folder.parent / "runs.json").is_file(),
                f"benches.json: default {default!r} is no listed bench and no F-key bench folder")
        chosen = {"id": folder.name, "dir": str(default), "profile": "fkey",
                  "receipts": (folder.parent / "runs.json").relative_to(root).as_posix()}
    else:
        entries.remove(chosen)
    return [chosen, *entries], chosen["id"]


def build(config: Path = CONFIG, root: Path = ROOT) -> bytes:
    benches = []
    seen = set()
    entries, default = entries_in_order(config, root)
    for entry in entries:
        bench_id = entry["id"]
        if not ID.fullmatch(bench_id) or bench_id in seen:
            raise ValueError(f"bad or repeated bench id {bench_id!r}")
        seen.add(bench_id)
        profile = entry.get("profile")
        require(profile in (None, "fkey"), f"{bench_id}: unknown profile {profile!r}")
        folder = root / entry["dir"]
        if folder.name != bench_id or "evidence" not in folder.relative_to(root).parts[:1]:
            raise ValueError(f"{bench_id}: dir must be its own folder under evidence/")
        frames_path = folder / "frames.jsonl"
        frames = read_frames(frames_path)
        bench = {
            "id": bench_id,
            "title": entry.get("title"),
            "source": frames_path.relative_to(root).as_posix(),
            "frames_sha256": sha256(frames_path.read_bytes()),
            "frames": frames,
            "records": [],
        }
        names = entry["records"] if "records" in entry else [
            name for name in FKEY_RECORDS if profile == "fkey" and (folder / name).is_file() and
            (folder / name).stat().st_size <= RECORD_LIMIT]
        for name in names:
            data = (folder / name).read_bytes()
            if len(data) > RECORD_LIMIT:
                raise ValueError(f"{bench_id}/{name}: too large for a side record")
            bench["records"].append({
                "name": name,
                "source": (folder / name).relative_to(root).as_posix(),
                "text": data.decode("utf-8"),
            })
        receipt = None
        if "receipts" in entry:
            receipts = json.loads((root / entry["receipts"]).read_text(encoding="utf-8"))["runs"]
            rows = [row for row in receipts if row["run_id"] == bench_id]
            if len(rows) != 1:
                raise ValueError(f"{bench_id}: expected one receipt in {entry['receipts']}")
            receipt = rows[0]
            bench["checks"] = {
                "source": entry["receipts"],
                "rc": rows[0]["rc"],
                "list": [{"name": check["name"], "pass": bool(check["pass"])} for check in rows[0]["checks"]],
            }
        if profile == "fkey":
            require(receipt is not None, f"{bench_id}: an F-key bench needs its receipts")
            bench["fkey"] = fkey_press(folder, root, frames)
            bench["aged_runs"] = aged_runs(folder, root, receipt, frames)
            horizon = bench["aged_runs"][-1]["horizon_day"]
            if bench["title"] is None and horizon is not None:
                bench["title"] = f"F key, then the fixed build to virtual day {horizon:,}"
        require(isinstance(bench["title"], str) and bench["title"], f"{bench_id}: needs a title")
        benches.append(bench)
    index = {
        "format": FORMAT,
        "about": "State frames of recorded twin benches on the QNX guest, copied as recorded. "
                 "Written by web/site/scripts/bench_evidence.py from web/site/benches.json; do not edit by hand.",
        "default": default,
        "benches": benches,
    }
    return (json.dumps(index, indent=1) + "\n").encode("utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="write nothing; fail if the committed file is stale")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    try:
        data = build()
    except (OSError, ValueError, KeyError) as error:
        print(f"bench_evidence: FAIL {error}", file=sys.stderr)
        return 1
    if args.check:
        if not args.output.is_file() or args.output.read_bytes() != data:
            print("bench_evidence: STALE. Run python3 -m web.site.scripts.bench_evidence from the repository root.",
                  file=sys.stderr)
            return 1
        print(f"bench_evidence: {args.output.name} matches the benches in web/site/benches.json")
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(data)
    print(f"bench_evidence: wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
