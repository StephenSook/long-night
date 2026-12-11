#!/usr/bin/env python3
"""Run the Long Night bench on the guest and check it from the Mac.

The bench is config/slm/longnight.xml under a private SLM instance
(/dev/slm_ln): warpd plus the aged copy of ventd, the real-time copy of the
same ventd file, the watchdog lnwatch and the bridge lnbridge. This script
pushes the built binaries and config/bench/ to /tmp/ln-bench, starts SLM,
reads the bridge's event stream through QEMU's forward (127.0.0.1:8091), and
waits until the aged copy has failed, stopped and come back once. Then it
stops SLM, checks nothing of the bench is left, pulls the aged runs' logs and
the start records, and checks:

  - the stream starts with one hello, every frame is v1 JSON of at most 16 KiB
  - the aged copy reported a table fault on its virtual day, STOPPED, then
    ALIVE with a new pid and restarts = 1
  - the real-time copy stayed ALIVE with restarts = 0 and never stopped
  - both copies report the same exe_sha256, and it is the pushed ventd's
  - both copies sent breath frames; the aged breath stops after its fault
  - the watchdog was UP; the date frames carry the guest's date
  - with lnwatch stopped (SIGSTOP) the watchdog went DOWN, and UP again when it
    resumed; lnwatch counted the beats it missed while stopped
  - the guest kept two aged warpd runs with different run ids in their headers

Evidence goes to evidence/bench/<run_id>/ (the state frames in order and a
list of the other kinds seen (no counts), the snapshot without its date, both aged logs and headers, the start and
exit records, SLM's log, each bench process's priority and runmask from
pidin, and teardown.txt) and evidence/bench/runs.json. teardown.txt and the
runs.json record mark each aged run ENDED (warpd ended it on its own) or
STOPPED BY BENCH: the bench stops the last one at teardown, and that run's
NO_FAILURE footer is not a result. The programs' stderr stays in
.private/bench/.

Usage: python3 -I tests/guest/bench.py [--timeout S] [--trial]
Exit status: 0 when every check passes, 1 otherwise, 2 when the bench could
not be set up.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.run_counted import build_record_problem, git, guest  # noqa: E402

B = "/tmp/ln-bench"
NODE = "/dev/slm_ln"
URL = "http://127.0.0.1:8091"
DAY_NS = 86400 * 10**9
BINARIES = {
    "warpd": "build-qnx/engine/warpd",
    "warp-run": "build-qnx/engine/warp-run",
    "libwarp.so": "build-qnx/libwarp/libwarp.so",
    "ventd": "build-qnx/ventd/ventd",
    "ventd-fixed": "build-qnx/ventd/ventd-fixed",
    "warpctl": "build-qnx/engine/warpctl",
    "lnwatch": "build-qnx/engine/lnwatch",
    "lnbridge": "build-qnx/engine/lnbridge",
}
# Pushed to the guest exactly as the commit holds them: the start scripts, the
# SLM config, and the bridge's forecast helper with the host forecast code.
SCRIPTS = {
    "start-aged.sh": "config/bench/start-aged.sh",
    "start-rt.sh": "config/bench/start-rt.sh",
    "start-lnwatch.sh": "config/bench/start-lnwatch.sh",
    "start-lnbridge.sh": "config/bench/start-lnbridge.sh",
    "longnight.xml": "config/slm/longnight.xml",
    "ln_forecast.py": "engine/lnbridge/ln_forecast.py",
    "forecast.py": "host/forecast.py",
    "refmodel.py": "host/refmodel.py",
}
EVIDENCE = ROOT / "evidence" / "bench"
MANIFEST = EVIDENCE / "runs.json"
ENDED = "ENDED"
STOPPED_BY_BENCH = "STOPPED BY BENCH"


def classify_aged_runs(run_ids: list[str], exits: str) -> list[tuple[str, str]]:
    """ENDED or STOPPED BY BENCH for each aged warpd run, from aged.exits.

    start-aged.sh writes `warpd run N exit S` when warpd ends on its own (its
    member left) and `warpd run N stopped by bench` once the bench has begun
    its teardown. A run with no exit line is treated as stopped: nothing says
    it ended on its own, so its footer is not a result.
    """
    out = []
    for run_id in run_ids:
        m = re.match(r"bench-aged-(\d+)-", run_id)
        if not m:
            raise ValueError(f"not an aged run id: {run_id}")
        n = m.group(1)
        stopped = re.search(rf"^warpd run {n} stopped by bench$", exits, re.M)
        ended = re.search(rf"^warpd run {n} exit \d+$", exits, re.M)
        out.append((run_id, ENDED if ended and not stopped else STOPPED_BY_BENCH))
    return out


# Executable, priority with policy, and runmask that pidin must show for each
# bench program, keyed by a fragment of its arguments (config/slm/longnight.xml).
PLACEMENT = {
    "lnwatch ": ("lnwatch", "50f", 0x1),
    "ventd --defect table --period-ms 100 ": ("ventd", "45f", 0x2),
    "lnbridge ": ("lnbridge", "35f", 0x4),
    "warpd ": ("warpd", "30f", 0x8),
    "ventd --defect table --period-ms 60000 ": ("ventd", "10r", 0x8),
}


def placement_problems(text: str) -> list[str]:
    """Differences between pidin's report (placement.txt) and PLACEMENT.

    Each block is "pid args", then pidin's row for that pid, then its runmask.
    A block counts for a program only if the row's pid is the block's pid and
    the row's executable is the program's; a program seen twice is an error.
    """
    found: dict[str, list[tuple[str, str, int]]] = {}
    pids: dict[str, str] = {}
    problems = []
    for block in text.strip().split("\n\n"):
        lines = block.splitlines()
        if len(lines) < 3:
            continue
        head = lines[0].split(None, 1)
        if len(head) < 2 or not head[0].isdigit():
            problems.append(f"a block without a pid: {lines[0][:40]}")
            continue
        key = next((k for k in PLACEMENT if (head[1] + " ").startswith(k)), None)
        if key is None:
            continue
        if len(lines) != 3 or len(re.findall(r"Runmask", block)) != 1:
            problems.append(f"{key.strip()}: the block does not have exactly one pidin row and one Runmask line")
            continue
        cells = lines[1].split()
        mask = re.search(r"Runmask\s*:\s*0x([0-9a-fA-F]+)", lines[2])
        name = PLACEMENT[key][0]
        if head[0] in pids and pids[head[0]] != key:
            problems.append(f"{key.strip()}: pid {head[0]} is also named for {pids[head[0]].strip()}")
            continue
        pids[head[0]] = key
        if len(cells) < 4 or cells[0] != head[0] or cells[2].rsplit("/", 1)[-1] != name:
            problems.append(f"{key.strip()}: pidin's row is not pid {head[0]} running {name}")
            continue
        found.setdefault(key, []).append((cells[2], cells[3], int(mask.group(1), 16) if mask else -1))
    for key, (name, prio, mask) in PLACEMENT.items():
        label = key.strip()
        rows = found.get(key, [])
        if len(rows) > 1:
            problems.append(f"{label}: {len(rows)} blocks, want 1")
        elif not rows:
            if not any(p.startswith(label) for p in problems):
                problems.append(f"{label}: not in pidin's report")
        elif rows[0][1:] != (prio, mask):
            problems.append(f"{label}: pidin shows {rows[0][1]} on 0x{rows[0][2]:x}, want {prio} on 0x{mask:x}")
    return problems


@contextlib.contextmanager
def bench_lock():
    """One bench at a time on this machine, for the whole run (setup to evidence).

    Two setups could otherwise interleave their uploads in .private/bench-upload/
    and record one setup's hashes for the other's bytes.
    """
    path = ROOT / ".private" / "bench.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("bench: another bench is running on this machine (.private/bench.lock)")
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def dirty_bench_files() -> list[str]:
    """Bench inputs with uncommitted changes: the SLM config, the start scripts, the helpers, this script."""
    out = subprocess.run(["git", "status", "--porcelain", "--", "config/slm", "config/bench",
                          "engine/lnbridge/ln_forecast.py", "host/forecast.py", "host/refmodel.py",
                          "tests/guest/bench.py"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return sorted(line[3:] for line in out.splitlines() if line.strip())


STATE_FRAMES = ("hello", "twin", "fault", "watchdog")


def write_public_frames(out: Path, frames: list, snapshot: dict) -> None:
    """The committed view of the stream: state frames in order, kinds seen, snapshot without a date."""
    kinds: dict[str, bool] = {}
    with (out / "frames.jsonl").open("w", encoding="utf-8") as f:
        for event, data, _ in frames:
            kinds[f"breath {data['twin']}" if event == "breath" else event] = True
            if event in STATE_FRAMES:
                f.write(json.dumps({"event": event, "data": data}, sort_keys=True) + "\n")
    (out / "frame-kinds.json").write_text(json.dumps(kinds, indent=1, sort_keys=True) + "\n")
    public = {k: v for k, v in snapshot.items() if k != "date"}
    (out / "snapshot.json").write_text(json.dumps(public, indent=1, sort_keys=True) + "\n")


def teardown_text(statuses: list[tuple[str, str]]) -> str:
    lines = []
    for run_id, status in statuses:
        if status == ENDED:
            lines.append(f"{run_id}: ENDED. warpd ended this run on its own when its member left.")
        else:
            lines.append(f"{run_id}: STOPPED BY BENCH. The bench stopped this aged run at teardown; "
                         "its NO_FAILURE footer is not a result.")
    return "\n".join(lines) + "\n"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sh(command: str, timeout: float = 120) -> tuple[int, str]:
    res = guest("run", "--timeout", str(int(timeout)), "--", command, timeout=timeout)
    return res.returncode, res.stdout


def setup(code_sha: str, trial: bool = False) -> tuple[dict[str, str], dict[str, str]]:
    record_path = ROOT / "build-qnx" / "build-record.json"
    record = json.loads(record_path.read_text()) if record_path.exists() else None
    hashes = {name: sha256(ROOT / rel) for name, rel in BINARIES.items() if (ROOT / rel).exists()}
    problem = None if trial else build_record_problem(record, code_sha, hashes, BINARIES)
    if not trial and dirty_bench_files():
        problem = (f"uncommitted changes in {', '.join(dirty_bench_files())}; a counted bench uploads only "
                   "committed files (use --trial to try a change)")
    if len(hashes) != len(BINARIES):
        problem = "a binary is missing from build-qnx/; run engine/build.py"
    if problem:
        raise SystemExit(f"bench: {problem}")
    rc, out = sh(f"[ ! -e /dev/warp ] && [ ! -e {NODE} ] && echo free")
    if rc != 0 or "free" not in out:
        raise SystemExit("bench: /dev/warp or the bench SLM node already exists on the guest")
    rc, _ = sh(f"rm -rf {B}; rm -f /dev/shmem/ln-breath-rt /dev/shmem/ln-breath-aged; mkdir -p {B}/bin")
    if rc != 0:
        raise SystemExit("bench: could not clear the bench folder")
    for name, rel in BINARIES.items():
        res = guest("push", str(ROOT / rel), f"{B}/bin/{name}", "--exec")
        if res.returncode != 0:
            raise SystemExit(f"bench: push of {name} failed")
    # The SLM config and start scripts are uploaded as the commit holds them
    # (git show <sha>:<path>), so what the guest runs is what code_sha names
    # whatever the working tree does meanwhile; their hashes are of those bytes.
    upload = ROOT / ".private" / "bench-upload"
    upload.mkdir(parents=True, exist_ok=True)
    config = {}
    for name, rel in SCRIPTS.items():
        data = (ROOT / rel).read_bytes() if trial else subprocess.run(
            ["git", "show", f"{code_sha}:{rel}"], cwd=ROOT, capture_output=True, check=True).stdout
        (upload / name).write_bytes(data)
        config[name] = hashlib.sha256(data).hexdigest()
        res = guest("push", str(upload / name), f"{B}/bin/{name}", "--exec")
        if res.returncode != 0:
            raise SystemExit(f"bench: push of {name} failed")
    prereg = git("log", "-1", "--format=%H", "--", "docs/PREREG.md")
    rc, _ = sh(f"echo {code_sha} > {B}/code_sha; echo {prereg} > {B}/prereg_sha")
    if rc != 0:
        raise SystemExit("bench: could not write the bench's commit files")
    return hashes, config


def start() -> None:
    # slm puts itself in the background and returns once its node exists.
    rc, out = sh(f"sudo -n /proc/boot/slm -n {NODE} -V {B}/bin/longnight.xml > {B}/slm.log 2>&1; "
                 f"[ -e {NODE} ] && echo started")
    if rc != 0 or "started" not in out:
        raise SystemExit("bench: SLM did not start")


def bench_processes() -> list[str]:
    """`pid args` lines of every process running from the bench folder, and the bench's slm."""
    rc, out = sh("sudo -n pidin arg")
    return [line.strip() for line in out.splitlines()
            if (f"{B}/bin/" in line or f"slm -n {NODE}" in line) and "pidin" not in line and "grep" not in line]


def placement(lines: list[str]) -> str:
    """Priority, policy, state and runmask of each bench process, from pidin."""
    report = []
    for line in lines:
        pid = line.split()[0]
        if not pid.isdigit() or f"slm -n {NODE}" in line:
            continue
        _, first = sh(f"sudo -n pidin -p {pid} | tail -n +2")
        _, masks = sh(f"sudo -n pidin -p {pid} rmasks | grep -i runmask")
        args = " ".join(line.split()[1:]).replace(f"{B}/bin/", "")
        report.append(f"{pid} {args}\n{first.strip()}\n{masks.strip()}\n")
    return "\n".join(report)


def stop() -> list[str]:
    """Stops SLM and returns the bench processes still running afterwards."""
    # From here on, a warpd run that ends was stopped by the bench (start-aged.sh).
    sh(f"touch {B}/teardown")
    slm = [line.split()[0] for line in bench_processes() if f"slm -n {NODE}" in line]
    if slm:
        sh(f"sudo -n kill -TERM {slm[0]}; i=0; "
           f"while [ -e {NODE} ] && [ $i -lt 50 ]; do sleep 0.2; i=$((i+1)); done", timeout=60)
    sh("sleep 1")
    left = bench_processes()
    if left:  # leave the guest as it was found
        sh("sudo -n kill -KILL " + " ".join(line.split()[0] for line in left))
    return left


class Stream:
    """The bridge's /events stream, read frame by frame.

    Frames are (event, payload, frame size) in arrival order. No arrival
    times are kept: they are real durations and stay out of the evidence.
    """

    def __init__(self, seconds: float):
        deadline = time.monotonic() + seconds
        self.resp = None
        while self.resp is None and time.monotonic() < deadline:
            try:
                self.resp = urllib.request.urlopen(f"{URL}/events", timeout=5)
            except OSError:
                time.sleep(1)
        if self.resp is None:
            raise SystemExit("bench: the bridge never answered on 8091")
        self.frames: list[tuple[str, dict, int]] = []
        self.aborted = False
        self.silences = 0  # read timeouts: 5 s with no byte from the bridge
        self.broken = False  # the response cannot be read any more

    def until(self, done, seconds: float, abort=None, every: float = 5.0) -> bool:
        """Reads frames until done(frames) is true or seconds pass; says which.

        abort, if given, is called every `every` seconds; a true result ends the
        wait at once (a failure the stream itself would never show).
        """
        deadline = time.monotonic() + seconds
        next_check = time.monotonic() + every
        event, data, size = None, None, 0
        while time.monotonic() < deadline:
            if done(self.frames):
                return True
            if abort is not None and time.monotonic() >= next_check:
                if abort():
                    self.aborted = True
                    return False
                next_check = time.monotonic() + every
            if self.broken:
                return done(self.frames)
            try:
                raw = self.resp.readline()
            except (TimeoutError, OSError) as error:
                # Heartbeats come every 400 ms, so 5 s of silence is a defect.
                # A timed-out response cannot be read again: record the
                # silence (a check fails on it) and stop reading this stream.
                self.silences += isinstance(error, TimeoutError)
                self.broken = True
                tail = [(e, d.get("twin"), d.get("state")) for e, d, _ in self.frames[-12:]]
                print(f"bench: the stream stopped ({error}) after {len(self.frames)} frames; last: {tail}",
                      file=sys.stderr)
                return done(self.frames)
            if not raw:
                return False
            size += len(raw)
            line = raw.decode("utf-8").rstrip("\r\n")
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
            elif line == "" and event is not None:
                self.frames.append((event, data, size))
                event, data, size = None, None, 0
        return done(self.frames)

    def close(self):
        self.resp.close()


def aged_back(frames) -> bool:
    """The aged copy came back after its restart and has breathed three times since."""
    back = next((i for i, (e, d, _) in enumerate(frames) if e == "twin" and d["twin"] == "aged"
                 and d["restarts"] == 1 and d["state"] == "ALIVE"), None)
    return back is not None and sum(1 for e, d, _ in frames[back:] if e == "breath" and d["twin"] == "aged") >= 3


def aged_launch_failed() -> bool:
    """start-aged.sh recorded an end other than the planted failure."""
    rc, out = sh(f"cat {B}/aged.exits 2>/dev/null; true")
    return "not the planted failure" in out


def watchdog_step(stream: Stream) -> dict:
    """Stops lnwatch, waits for WATCHDOG DOWN, resumes it, waits for UP, reads its misses."""
    start = len(stream.frames)
    rc, beat = sh(f"cat {B}/lnwatch.beat")
    fields = beat.split()
    if rc != 0 or len(fields) < 4 or not fields[2].isdigit():
        return {"down": False, "up": False, "misses_counted": False}
    pid = fields[2]
    sh(f"sudo -n kill -STOP {pid}")
    down = stream.until(lambda f: any(e == "watchdog" and d["state"] == "DOWN" for e, d, _ in f[start:]), 10)
    sh(f"sudo -n kill -CONT {pid}")
    mark = len(stream.frames)
    up = stream.until(lambda f: any(e == "watchdog" and d["state"] == "UP" for e, d, _ in f[mark:]), 10)
    rc, beat = sh(f"cat {B}/lnwatch.beat")
    after = beat.split()
    counted = rc == 0 and len(after) >= 2 and after[1].isdigit() and int(after[1]) > int(fields[1])
    return {"down": down, "up": down and up, "misses_counted": counted}


def check(frames, snapshot, hashes, starts, headers, logs) -> list[tuple[str, bool]]:
    twins = [(e, d) for e, d, _ in frames if e == "twin"]
    aged = [d for e, d in twins if d["twin"] == "aged"]
    rt = [d for e, d in twins if d["twin"] == "rt"]
    faults = [d for e, d, _ in frames if e == "fault"]
    ventd12 = hashes["ventd"][:12]
    order = [e for e, _, _ in frames]
    i_fault = order.index("fault") if "fault" in order else -1
    i_stop = next((i for i, (e, d, _) in enumerate(frames) if e == "twin" and d["twin"] == "aged"
                   and d["state"] == "STOPPED"), -1)
    i_back = next((i for i, (e, d, _) in enumerate(frames) if e == "twin" and d["twin"] == "aged"
                   and d["state"] == "ALIVE" and d["restarts"] == 1), -1)
    aged_breath_after = [i for i, (e, d, _) in enumerate(frames) if e == "breath" and d["twin"] == "aged"
                         and i_stop < i < i_back]
    first_pid = aged[0]["pid"] if aged else None
    run_ids = [h.get("run_id") for h in headers]
    return [
        ("the stream starts with exactly one hello", order[:1] == ["hello"] and order.count("hello") == 1),
        ("every frame is v1 JSON of at most 16 KiB", all(d.get("v") == 1 and n <= 16384 for _, d, n in frames)),
        ("hello names the QNX guest", frames[0][1].get("guest_uname", "").startswith("QNX ")
         and bool(frames[0][1].get("boot_id"))),
        ("the aged copy reported a table fault on virtual day 170.666667",
         any(f["defect"] == "table" and abs(f["virtual_day"] - 4096 / 24) < 1e-6 and f["receipt_sha256"] is None
             for f in faults)),
        ("the fault came before the aged copy's STOPPED",
         0 <= i_fault < i_stop),
        ("the aged copy STOPPED, then came back ALIVE with a new pid and restarts = 1",
         0 <= i_stop < i_back and frames[i_back][1]["pid"] != first_pid),
        ("no aged breath between its stop and its return", not aged_breath_after),
        ("the real-time copy stayed ALIVE with restarts = 0",
         bool(rt) and all(d["state"] == "ALIVE" and d["restarts"] == 0 for d in rt)),
        ("both copies report the pushed ventd's exe_sha256",
         bool(rt) and bool(aged) and all(d["exe_sha256"] == ventd12 for d in rt + aged if d["state"] == "ALIVE")),
        ("both copies sent breath frames",
         any(e == "breath" and d["twin"] == "rt" and "real_ms" in d for e, d, _ in frames)
         and any(e == "breath" and d["twin"] == "aged" and "virtual_ms" in d for e, d, _ in frames)),
        ("the watchdog was UP", any(e == "watchdog" and d["state"] == "UP" for e, d, _ in frames)),
        ("the date frames carry the guest's date", any(e == "date" and d["guest_date"].strip() for e, d, _ in frames)),
        ("the start records: aged started twice, real-time once",
         len(starts["aged"]) == 2 and len(starts["rt"]) == 1),
        ("two aged warpd runs with different run ids", len(run_ids) == 2 and len(set(run_ids)) == 2),
        ("the first aged run logged the table fail",
         bool(logs) and any('"kind":"fail"' in line and '"reason":"table"' in line for line in logs[0].splitlines())),
        ("the snapshot lists rt then aged and holds the fault",
         [t["twin"] for t in snapshot.get("twins", [])] == ["rt", "aged"] and snapshot.get("fault") is not None),
    ]


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--timeout", type=float, default=900)
    ap.add_argument("--trial", action="store_true",
                    help="use build-qnx/ as it is (engine/build.py --worktree) and write to .private/bench-trial/ only")
    args = ap.parse_args(argv)
    with bench_lock():
        return run_bench(args)


def run_bench(args) -> int:
    code_sha = git("rev-parse", "HEAD")
    started = datetime.now(timezone.utc).replace(microsecond=0)
    run_id = f"bench-{started.strftime('%Y%m%dT%H%M%SZ')}"
    hashes, config = setup(code_sha, args.trial)
    start()
    frames, snapshot = [], {}
    placed = ""
    launch_failed = False
    silences = 0
    watch = {"down": False, "up": False, "misses_counted": False}
    try:
        stream = Stream(args.timeout)
        # A launch that fails before the aged copy joins never shows in the
        # stream: check its exit record as well, and stop at once if it failed.
        stream.until(aged_back, args.timeout, abort=aged_launch_failed)
        launch_failed = stream.aborted
        silences = stream.silences
        # The watchdog's DOWN path: stop lnwatch, see DOWN, resume it, see UP.
        watch = watchdog_step(stream)
        silences = stream.silences
        stream.close()
        frames = stream.frames
        with urllib.request.urlopen(f"{URL}/snapshot.json", timeout=10) as r:
            snapshot = json.loads(r.read())
        placed = placement(bench_processes())
    finally:
        left = stop()
    out = (ROOT / ".private" / "bench-trial" if args.trial else EVIDENCE) / run_id
    out.mkdir(parents=True, exist_ok=True)
    private = ROOT / ".private" / "bench" / run_id
    private.mkdir(parents=True, exist_ok=True)
    for name in ("lnwatch.err", "lnbridge.err", "warpd.err", "rt.out", "aged.out"):
        guest("pull", f"{B}/{name}", str(private / name))
    for name in ("slm.log", "aged.exits"):  # SLM's own account of the restart
        guest("pull", f"{B}/{name}", str(out / name))
    starts = {}
    for twin in ("aged", "rt"):
        guest("pull", f"{B}/{twin}.starts", str(out / f"{twin}.starts"))
        text = (out / f"{twin}.starts").read_text() if (out / f"{twin}.starts").exists() else ""
        starts[twin] = [line for line in text.splitlines() if line.strip()]
    guest("pull", f"{B}/aged.logs", str(private / "aged.logs"))
    paths = (private / "aged.logs").read_text().split() if (private / "aged.logs").exists() else []
    headers, logs = [], []
    for path in paths:
        name = Path(path).name
        guest("pull", path, str(out / name))
        guest("pull", path[:-len(".jsonl")] + ".hdr", str(out / (name[:-len(".jsonl")] + ".hdr")))
        hdr = out / (name[:-len(".jsonl")] + ".hdr")
        headers.append(json.loads(hdr.read_text()) if hdr.exists() else {})
        logs.append((out / name).read_text() if (out / name).exists() else "")
    # Every frame goes to .private. Nothing committed pairs a real clock with
    # the virtual one: the committed file keeps only the state frames (hello,
    # twin, fault, watchdog) in order, frame-kinds.json says which other kinds
    # arrived without counting them (heartbeats, dates and breaths come at real
    # time intervals, so a count is a real duration), and the committed
    # snapshot drops its guest date.
    with (private / "frames.jsonl").open("w", encoding="utf-8") as f:
        for event, data, _ in frames:
            f.write(json.dumps({"event": event, "data": data}, sort_keys=True) + "\n")
    (private / "snapshot.json").write_text(json.dumps(snapshot, indent=1, sort_keys=True) + "\n")
    write_public_frames(out, frames, snapshot)
    (out / "placement.txt").write_text(placed)
    checks = check(frames, snapshot, hashes, starts, headers, logs)
    checks.append(("no bench process was left running after SLM stopped", not left))
    checks.append(("the aged copy launched (no exit record before it joined)", not launch_failed))
    checks.append(("the bridge passed its heartbeat continuity check", silences == 0))
    checks.append(("with lnwatch stopped the watchdog went DOWN, and UP again when it resumed",
                   watch["down"] and watch["up"]))
    checks.append(("lnwatch counted the beats it missed while stopped", watch["misses_counted"]))
    off = placement_problems(placed)
    checks.append(("pidin shows every bench program at its planned priority and runmask"
                   + (f" ({'; '.join(off)})" if off else ""), not off))
    # The first aged run ended on its own; the second was stopped with the bench.
    first = out / Path(paths[0]).name if paths else None
    verified = first is not None and first.exists() and subprocess.run(
        ["python3", "-I", str(ROOT / "tools" / "verify_evidence.py"), str(first)],
        capture_output=True, text=True).returncode == 0
    checks.append(("the first aged run's log passes tools/verify_evidence.py", verified))
    exits = (out / "aged.exits").read_text() if (out / "aged.exits").exists() else ""
    ventd_ends = re.findall(r"^ventd-aged pid \d+ (.*)$", exits, re.M)
    checks.append(("every aged ventd ended with the planted failure (exit 3) or was stopped by the bench",
                   bool(ventd_ends) and all(e in ("exit 3", "stopped by bench") for e in ventd_ends)))
    statuses = classify_aged_runs([Path(path).stem for path in paths], exits)
    (out / "teardown.txt").write_text(teardown_text(statuses))
    checks.append(("teardown.txt marks the last aged run STOPPED BY BENCH and every earlier one ENDED",
                   bool(statuses) and statuses[-1][1] == STOPPED_BY_BENCH
                   and all(status == ENDED for _, status in statuses[:-1])))
    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    rc = 0 if checks and all(ok for _, ok in checks) else 1
    if args.trial:
        print(f"trial: {out.relative_to(ROOT).as_posix()} rc={rc}")
        return rc
    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {"runs": []}
    manifest["runs"].append({"run_id": run_id, "code_sha": code_sha, "binary_sha256": hashes,
                             "checks": [{"name": n, "pass": ok} for n, ok in checks],
                             "config_sha256": config,
                             "aged_runs": [{"run_id": r, "status": st} for r, st in statuses],
                             "rc": rc})
    MANIFEST.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    print(f"evidence: {out.relative_to(ROOT).as_posix()} rc={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
