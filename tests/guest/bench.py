#!/usr/bin/env python3
"""Run the Long Night twin bench on the guest and check it from the Mac.

The bench is config/slm/longnight.xml under a private SLM instance
(/dev/slm_ln): the aged copy of ventd with its own warpd run (started as the
counted runs start it: warpd --admit-only, warp-run --one-thread
--drop-abilities), the real-time copy of the same ventd file, the watchdog
lnwatch and the bridge lnbridge. This script pushes the built binaries, the
start scripts and the forecast helper to /tmp/ln-bench, starts SLM, and reads
the bridge's event stream through QEMU's forward to the Mac (the guest's http
port from .private/guest.env, 8091 by default).

The twin bench (the default):

  1. Once both copies are ALIVE it presses the F key: POST /swap-fixed with
     the bench's secret token, which runs warpctl swap-fixed (with --no-fkey
     it does not: the red run). The token is made fresh for each bench, kept
     in .private/ on the Mac and in a root-only file on the guest, and removed
     at teardown. Later it sends four requests that must be refused: no token,
     a wrong token, the right token from inside the guest, and no token
     through the host's forward from inside the guest.
  2. The aged copy still runs the faulty build and fails on its planted day
     (table, virtual day 170.666667). The card carries the run's event hash
     and the forecast made at virtual day 20. SLM restarts the copy.
  3. The restart runs ventd-fixed, which lives to its horizon (3,652 virtual
     days) and ends with exit 0. With --no-fkey the restart runs the faulty
     build again and fails again on the same day.
  While the restarted copy runs, the bench also: stops lnwatch (the watchdog
  goes DOWN, then UP), stops the real-time copy (lnwatch reads its heartbeat
  ring as STALE, then FRESH), starts an outside process that tries to join the
  run (warpd refuses it), and reads pidin's placement.

With --wait-for-f SECONDS the bench does not press F itself. Once both copies
are ALIVE it waits, up to SECONDS, for F from outside: a person pressing F in
the live panel on this Mac, which POSTs /swap-fixed through the same forward
with the token from .private/bench/swap-token. The bench cannot tell who
pressed: fkey.json says "outside the bench", and the panel's own record
(tests/guest/fkey_panel.py) says it was the panel. The bench reads the bridge's
own log line for each warpctl it ran and stops waiting at an F that warpd
recorded (warpctl exit 0), at the aged copy's fault, or at the bound. With an
F the run continues as the F-key bench; without one it continues as the red
no-F bench and is labelled so. Its evidence goes to evidence/fkey-panel/.

The fault mode (--fault lnwatch|lnbridge|rt): the aged copy runs the fixed
build from its first start, the named process is killed with SIGKILL, and the
bench checks that SLM restarted it with a new pid while the other copy kept its
pid and its restart count. With --repair-none the uploaded SLM config has
repair none for that one component (the red run): it must stay down.

Evidence: evidence/twin-bench/<run_id>/ (twin bench),
evidence/fkey-panel/<run_id>/ (--wait-for-f) or
evidence/bench-faults/<run_id>/ (fault mode), each with a runs.json manifest.
Committed: the state frames in order (hello, twin, fault, watchdog) and the
other kinds seen without counts, the snapshot without its date, the aged logs
and headers, the start, exit and build records, SLM's log, the F key's answer,
the forecast record, warp-run's ability lines, the watchdog's heartbeat
states, the intruder's result, our own slog2 lines without their timestamps,
pidin's placement and teardown.txt. The programs' stderr stays in .private/.
Nothing committed pairs a real clock with the virtual one (licence 4.6(i)).

--evidence-dir DIR (a new folder directly under evidence/) puts the run folder
and its runs.json there instead, so a repeat leaves the committed folders as
they are.

Usage: python3 -I tests/guest/bench.py [--timeout S] [--trial] [--no-fkey | --wait-for-f SECONDS]
                                       [--evidence-dir DIR]
       python3 -I tests/guest/bench.py --fault lnwatch|lnbridge|rt [--repair-none] [--trial]
                                       [--evidence-dir DIR]
Exit status: 0 when every check passes, 1 otherwise, 2 when the bench could
not be set up.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.run_counted import build_record_problem, git, guest, guest_env  # noqa: E402

B = "/tmp/ln-bench"
NODE = "/dev/slm_ln"
BOOT_NODE = "/dev/slm_lnboot"  # our boot image's own bench (tools/build_ifs_ln.py)
DAY_NS = 86400 * 10**9
TABLE_DAY = 4096 / 24
BINARIES = {
    "warpd": "build-qnx/engine/warpd",
    "warp-run": "build-qnx/engine/warp-run",
    "libwarp.so": "build-qnx/libwarp/libwarp.so",
    "ventd": "build-qnx/ventd/ventd",
    "ventd-fixed": "build-qnx/ventd/ventd-fixed",
    "warpctl": "build-qnx/engine/warpctl",
    "lnwatch": "build-qnx/engine/lnwatch",
    "lnbridge": "build-qnx/engine/lnbridge",
    "planted_intruder": "build-qnx/tests/planted_intruder",
}
# Pushed to the guest exactly as the commit holds them: the start scripts, the
# SLM config, and the bridge's forecast helper with the host forecast code.
SCRIPTS = {
    "start-aged.sh": "config/bench/start-aged.sh",
    "start-rt.sh": "config/bench/start-rt.sh",
    "start-lnwatch.sh": "config/bench/start-lnwatch.sh",
    "start-lnbridge.sh": "config/bench/start-lnbridge.sh",
    "swap_probe.py": "tests/guest/swap_probe.py",
    "longnight.xml": "config/slm/longnight.xml",
    "ln_forecast.py": "engine/lnbridge/ln_forecast.py",
    "forecast.py": "host/forecast.py",
    "refmodel.py": "host/refmodel.py",
}
EVIDENCE = ROOT / "evidence" / "twin-bench"
PANEL_EVIDENCE = ROOT / "evidence" / "fkey-panel"
FAULT_EVIDENCE = ROOT / "evidence" / "bench-faults"
ENDED = "ENDED"
STOPPED_BY_BENCH = "STOPPED BY BENCH"
FORCED = "FORCED STOP"
# lnbridge's two refusals of POST /swap-fixed (engine/lnbridge/main.cpp).
TOKEN_REFUSAL = "a missing or wrong swap token"
PEER_REFUSAL = "only the host's forward may press F"
# The bench's root-only state folder on the guest: the F key's build choice
# (aged.next, written by warpd) and the secret swap token. The bench folder
# itself is writable by the console user, so neither lives there.
STATE = "/root/.ln-" + B.rsplit("/", 1)[-1]
KEY = STATE + "/swap-token"
# The token: made fresh for each bench by root inside the guest, pulled to the
# Mac's .private/ (gitignored, mode 0600), removed from both at teardown. It
# is never printed or committed.
TOKEN_FILE = ROOT / ".private" / "bench" / "swap-token"
FAULT_COMPONENTS = {"lnwatch": "lnwatch", "lnbridge": "lnbridge", "rt": "ventd-rt"}


def url() -> str:
    return f"http://127.0.0.1:{guest_env().get('QNX_GUEST_HTTP_PORT', '8091')}"


def classify_aged_runs(run_ids: list[str], exits: str) -> list[tuple[str, str]]:
    """ENDED, FORCED STOP or STOPPED BY BENCH for each aged warpd run, from aged.exits.

    start-aged.sh writes `warpd run N exit S` when warpd ends on its own (its
    member left), `warpd run N forced stop` when it had to stop a warpd that
    did not end after its member left, and `warpd run N stopped by bench` once
    the bench has begun its teardown. Only ENDED is a result. A run with no
    line is treated as stopped: nothing says it ended on its own.
    """
    out = []
    for run_id in run_ids:
        m = re.match(r"bench-aged-(\d+)-", run_id)
        if not m:
            raise ValueError(f"not an aged run id: {run_id}")
        n = m.group(1)
        stopped = re.search(rf"^warpd run {n} stopped by bench$", exits, re.M)
        ended = re.search(rf"^warpd run {n} exit 0$", exits, re.M)
        # A forced stop, or a warpd that exited with another status: not a result.
        forced = re.search(rf"^warpd run {n} (forced stop|exit [1-9]\d*)$", exits, re.M)
        out.append((run_id, STOPPED_BY_BENCH if stopped or not (ended or forced) else FORCED if forced else ENDED))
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
# The same, while the aged copy runs the fixed build (after the F key).
PLACEMENT_FIXED = {**{k: v for k, v in PLACEMENT.items() if "60000" not in k},
                   "ventd-fixed --defect table --period-ms 60000 ": ("ventd-fixed", "10r", 0x8)}


def placement_problems(text: str, placement: dict | None = None) -> list[str]:
    """Differences between pidin's report (placement.txt) and the planned placement.

    Each block is "pid args", then pidin's row for that pid, then its runmask.
    A block counts for a program only if the row's pid is the block's pid and
    the row's executable is the program's; a program seen twice is an error.
    """
    placement = PLACEMENT if placement is None else placement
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
        key = next((k for k in placement if (head[1] + " ").startswith(k)), None)
        if key is None:
            continue
        if len(lines) != 3 or len(re.findall(r"Runmask", block)) != 1:
            problems.append(f"{key.strip()}: the block does not have exactly one pidin row and one Runmask line")
            continue
        cells = lines[1].split()
        mask = re.search(r"Runmask\s*:\s*0x([0-9a-fA-F]+)", lines[2])
        name = placement[key][0]
        if head[0] in pids and pids[head[0]] != key:
            problems.append(f"{key.strip()}: pid {head[0]} is also named for {pids[head[0]].strip()}")
            continue
        pids[head[0]] = key
        if len(cells) < 4 or cells[0] != head[0] or cells[2].rsplit("/", 1)[-1] != name:
            problems.append(f"{key.strip()}: pidin's row is not pid {head[0]} running {name}")
            continue
        found.setdefault(key, []).append((cells[2], cells[3], int(mask.group(1), 16) if mask else -1))
    for key, (name, prio, mask) in placement.items():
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
        elif status == FORCED:
            lines.append(f"{run_id}: FORCED STOP. warpd did not end after its member left and was stopped; "
                         "its footer is not a result.")
        else:
            lines.append(f"{run_id}: STOPPED BY BENCH. The bench stopped this aged run at teardown; "
                         "its NO_FAILURE footer is not a result.")
    return "\n".join(lines) + "\n"


SLOG2_LINE = re.compile(r"^[A-Z][a-z]{2} +\d+ \d\d:\d\d:\d\d\.\d+\s+(\S+)\s+\S+\s+\d+\s+(.*)$")


def slog2_public(text: str) -> tuple[str, int]:
    """slog2info's lines as "<buffer set> <message>", without slog2's timestamps.

    Returns the text and how many lines did not have the expected shape (they
    are dropped, never kept with a time in them).
    """
    kept, dropped = [], 0
    for line in text.splitlines():
        if not line.strip():
            continue
        m = SLOG2_LINE.match(line)
        if m:
            kept.append(f"{m.group(1)} {m.group(2).rstrip()}")
        else:
            dropped += 1
    return "\n".join(kept) + ("\n" if kept else ""), dropped


def merge_slog2(first: str, last: str) -> str:
    """Two slog2info reads as one: the first read's lines, then the later read's new ones.

    Lines are compared whole, timestamps included, so a message logged twice
    stays twice. A line the later read lacks (its buffer was discarded) is kept
    from the first read.
    """
    seen = [line for line in first.splitlines() if line.strip()]
    known = set(seen)
    return "\n".join(seen + [line for line in last.splitlines() if line.strip() and line not in known]) + "\n"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sh(command: str, timeout: float = 120) -> tuple[int, str]:
    res = guest("run", "--timeout", str(int(timeout)), "--", command, timeout=timeout)
    return res.returncode, res.stdout


def repair_none(config: bytes, component: str) -> bytes:
    """The SLM config with repair none for one component (the red fault run)."""
    text = config.decode()
    start = text.index(f'<SLM:component name="{component}">')
    end = text.index("</SLM:component>", start)
    block = text[start:end]
    if block.count("<SLM:repair>restart</SLM:repair>") != 1:
        raise SystemExit(f"bench: {component} has no repair restart to turn off")
    return (text[:start] + block.replace("<SLM:repair>restart</SLM:repair>", "<SLM:repair>none</SLM:repair>")
            + text[end:]).encode()


def stop_boot_bench() -> bool:
    """Stops our boot image's own bench if it runs, so this bench can take /dev/warp."""
    rc, out = sh(f"[ -e {BOOT_NODE} ] && echo running; true")
    if "running" not in out:
        return False
    sh(f"for p in $(sudo -n pidin arg | grep 'slm -n {BOOT_NODE}' | grep -v grep | awk '{{print $1}}'); do "
       f"sudo -n kill -TERM $p; done; i=0; while [ -e {BOOT_NODE} ] && [ $i -lt 50 ]; do sleep 0.2; i=$((i+1)); done",
       timeout=60)
    sh("i=0; while [ -e /dev/warp ] && [ $i -lt 50 ]; do sleep 0.2; i=$((i+1)); done", timeout=60)
    return True


def setup(code_sha: str, trial: bool, aged_build: str, red_component: str | None) -> tuple[dict, dict, bool]:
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
    stopped_boot = stop_boot_bench()
    rc, out = sh(f"[ ! -e /dev/warp ] && [ ! -e {NODE} ] && echo free")
    if rc != 0 or "free" not in out:
        raise SystemExit("bench: /dev/warp or the bench SLM node already exists on the guest")
    rc, _ = sh(f"rm -rf {B}; rm -f /dev/shmem/ln-breath-rt /dev/shmem/ln-breath-aged; mkdir -p {B}/bin")
    if rc != 0:
        raise SystemExit("bench: could not clear the bench folder")
    for name, rel in BINARIES.items():
        if guest("push", str(ROOT / rel), f"{B}/bin/{name}", "--exec").returncode != 0:
            raise SystemExit(f"bench: push of {name} failed")
    # The SLM config, start scripts and helpers are uploaded as the commit holds
    # them (git show <sha>:<path>), so what the guest runs is what code_sha
    # names whatever the working tree does meanwhile; their hashes are of those bytes.
    upload = ROOT / ".private" / "bench-upload"
    upload.mkdir(parents=True, exist_ok=True)
    config = {}
    for name, rel in SCRIPTS.items():
        data = (ROOT / rel).read_bytes() if trial else subprocess.run(
            ["git", "show", f"{code_sha}:{rel}"], cwd=ROOT, capture_output=True, check=True).stdout
        if name == "longnight.xml" and red_component:
            data = repair_none(data, red_component)
        (upload / name).write_bytes(data)
        config[name] = hashlib.sha256(data).hexdigest()
        if guest("push", str(upload / name), f"{B}/bin/{name}", "--exec").returncode != 0:
            raise SystemExit(f"bench: push of {name} failed")
    prereg = git("log", "-1", "--format=%H", "--", "docs/PREREG.md")
    rc, _ = sh(f"echo {code_sha} > {B}/code_sha; echo {prereg} > {B}/prereg_sha")
    if rc != 0:
        raise SystemExit("bench: could not write the bench's commit files")
    install_state(aged_build)
    # Only this bench's slog2 lines: clear our two buffer sets first.
    sh("sudo -n slog2info -c -b warpd,lnwatch >/dev/null 2>&1; true")
    return hashes, config, stopped_boot


def install_state(aged_build: str) -> None:
    """The root-only state folder, a fresh swap token in it, and its copy on the Mac.

    Root makes the token inside the guest. The Mac fetches it through a folder
    only the console user can read, by the guest PUTting it to this process
    (tools/guest.py pull checks its hash); nothing serves it to anyone.
    """
    rc, out = sh(f"sudo -n sh -c 'umask 077; mkdir -p {STATE}; chmod 700 {STATE}; rm -f {STATE}/aged.next {KEY}; "
                 f"od -An -tx1 -N32 /dev/urandom | tr -d \" \\n\" > {KEY}.new && chmod 400 {KEY}.new && "
                 f"mv -f {KEY}.new {KEY}"
                 + (f"; echo fixed > {STATE}/aged.next" if aged_build == "fixed" else "")
                 + f"'; sudo -n ls -ld {STATE} {KEY}")
    if rc != 0 or not re.search(r"(?m)^drwx------ .* root ", out) or not re.search(r"(?m)^-r-------- .* root ", out):
        raise SystemExit("bench: the state folder or the swap token on the guest is not root-only")
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.unlink(missing_ok=True)
    # Made empty with mode 0600 first: the pull then writes into it and keeps the mode.
    os.close(os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    # In a subshell: a umask set in the console's own shell would outlive this
    # step and make every file SLM's programs create unreadable to the bench.
    rc, _ = sh(f"(umask 077; rm -f /tmp/ln-tok/k; rmdir /tmp/ln-tok 2>/dev/null; mkdir -m 700 /tmp/ln-tok && "
               f"sudo -n cat {KEY} > /tmp/ln-tok/k)")
    pulled = rc == 0 and guest("pull", "/tmp/ln-tok/k", str(TOKEN_FILE)).returncode == 0
    sh("rm -f /tmp/ln-tok/k; rmdir /tmp/ln-tok")
    if TOKEN_FILE.exists():
        TOKEN_FILE.chmod(0o600)
    if not pulled or not re.fullmatch(r"[0-9a-f]{64}", token()):
        TOKEN_FILE.unlink(missing_ok=True)
        raise SystemExit("bench: could not fetch the swap token")


def token() -> str:
    return TOKEN_FILE.read_text().strip()


def start() -> None:
    # slm puts itself in the background and returns once its node exists.
    rc, out = sh(f"umask 022; sudo -n /proc/boot/slm -n {NODE} -V {B}/bin/longnight.xml > {B}/slm.log 2>&1; "
                 f"[ -e {NODE} ] && echo started")
    if rc != 0 or "started" not in out:
        raise SystemExit("bench: SLM did not start")


def bench_processes() -> list[str]:
    """`pid args` lines of every process running from the bench folder, and the bench's slm."""
    rc, out = sh("sudo -n pidin arg")
    rows = [line.strip() for line in out.splitlines() if re.match(r"^\s*\d+\s+\S", line)]
    if rc or not rows:
        raise SystemExit(f"bench: pidin arg did not return a process list (exit {rc})")
    return [line for line in rows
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
    try:
        slm = [line.split()[0] for line in bench_processes() if f"slm -n {NODE}" in line]
        if slm:
            sh(f"sudo -n kill -TERM {slm[0]}; i=0; "
               f"while [ -e {NODE} ] && [ $i -lt 50 ]; do sleep 0.2; i=$((i+1)); done", timeout=60)
        sh("sleep 1")
        left = bench_processes()
        if left:  # leave the guest as it was found
            sh("sudo -n kill -KILL " + " ".join(line.split()[0] for line in left))
    finally:
        sh(f"sudo -n rm -f {KEY} {STATE}/aged.next")  # no live swap credential outlives the bench
        TOKEN_FILE.unlink(missing_ok=True)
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
                self.resp = urllib.request.urlopen(f"{url()}/events", timeout=5)
            except OSError:
                time.sleep(1)
        if self.resp is None:
            raise SystemExit("bench: the bridge never answered")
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
        # A frame that a return cut short (done, abort or the deadline between its lines)
        # is finished by the next call instead of being dropped.
        event, data, size = getattr(self, "partial", (None, None, 0))
        try:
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
        finally:
            self.partial = (event, data, size)

    def close(self):
        self.resp.close()


def aged(frames, state: str, restarts: int) -> int:
    """Index of the first aged twin frame with this state and restart count, or -1."""
    return next((i for i, (e, d, _) in enumerate(frames) if e == "twin" and d["twin"] == "aged"
                 and d["state"] == state and d["restarts"] == restarts), -1)


def both_alive(frames) -> bool:
    twins = {d["twin"]: d for e, d, _ in frames if e == "twin"}
    up = [d for e, d, _ in frames if e == "watchdog"]
    return (all(t in twins and twins[t]["state"] == "ALIVE" for t in ("rt", "aged"))
            and bool(up) and up[-1]["state"] == "UP")


def aged_launch_failed() -> bool:
    """start-aged.sh recorded an end other than the planted failure."""
    rc, out = sh(f"cat {B}/aged.exits 2>/dev/null; true")
    return "not the planted failure" in out


def post_swap(key: str | None) -> dict:
    """The F key: POST /swap-fixed to the bridge through the host's forward, with this token."""
    headers = {"X-Swap-Token": key} if key is not None else {}
    req = urllib.request.Request(f"{url()}/swap-fixed", data=b"", method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return {"status": r.status, "body": json.loads(r.read())}
    except urllib.error.HTTPError as e:
        body = e.read()
        return {"status": e.code, "body": json.loads(body) if body else None}
    except OSError as e:
        return {"status": None, "body": None, "error": str(e)}


SWAP_LOG = re.compile(r"(?m)^lnbridge: swap-fixed: warpctl exit (-?\d+): (.*)$")


def bridge_swaps(err_text: str) -> list[dict]:
    """The bridge's own record of each F it passed to warpctl (lnbridge.err): exit status and warpctl's words.

    A refused F (403, 409 busy, 400) never reaches warpctl and has no line here.
    """
    return [{"warpctl_exit": int(m.group(1)), "message": m.group(2)} for m in SWAP_LOG.finditer(err_text)]


def answer_from_log(entry: dict) -> dict:
    """The bridge's answer to an F, rebuilt from its log line: the HTTP status follows warpctl's exit."""
    status = {0: 200, 1: 409, 86: 503}.get(entry["warpctl_exit"], 500)
    return {"status": status, "from": "lnbridge.err",
            "body": {"v": 1, "swap": "fixed", "warpctl_exit": entry["warpctl_exit"], "message": entry["message"]}}


def wait_for_f(stream: "Stream", seconds: float) -> None:
    """Reads the stream until warpd recorded an F from outside, the aged copy's fault, or the bound.

    The bench never presses F here. It reads the bridge's log at most once a
    second; the stream keeps being read in between. The answer changes only
    when a new frame has arrived: Stream.until() checks done() after every line,
    and ending between a frame's lines would drop that frame.
    """
    seen = {"next": 0.0, "pressed": False, "frames": -1}

    def done(frames) -> bool:
        if len(frames) == seen["frames"]:
            return seen["pressed"]
        seen["frames"] = len(frames)
        if any(e == "fault" for e, _, _ in frames) or aged(frames, "STOPPED", 0) >= 0:
            seen["pressed"] = True  # stop waiting; F is decided from the bridge's log after
            return True
        if time.monotonic() >= seen["next"]:
            seen["next"] = time.monotonic() + 1.0
            _, text = sh(f"cat {B}/lnbridge.err 2>/dev/null; true")
            seen["pressed"] = any(s["warpctl_exit"] == 0 for s in bridge_swaps(text))
        return seen["pressed"]

    stream.until(done, seconds, abort=aged_launch_failed)


def planted_swaps() -> list[dict]:
    """Four F-key requests that must each be refused with 403, before the real one.

    From the Mac with no token and with a wrong one; from inside the guest, as
    root, with the right token read from the root-only file (its peer is the
    guest itself, not the host's forward); and from inside the guest, as the
    console user, through the host's forward (10.0.2.2, so it passes the peer
    rule) with no token. Every refusal happens in the bridge before warpctl
    runs; the bench checks that warpctl ran once in all, for the real F.
    """
    port = guest_env().get("QNX_GUEST_HTTP_PORT", "8091")
    def mac(key):
        r = post_swap(key)
        return {"status": r.get("status"), "reason": (r.get("body") or {}).get("error")}
    out = [{"case": "from the Mac, no token", **mac(None)}, {"case": "from the Mac, a wrong token", **mac("0" * 64)}]
    for case, command in (
            ("inside the guest as root, the right token, to the bridge's own port",
             f"sudo -n python3 -I {B}/bin/swap_probe.py --url http://127.0.0.1:8080/swap-fixed --token-file {KEY}"),
            ("inside the guest as the console user, no token, through the host's forward",
             f"python3 -I {B}/bin/swap_probe.py --url http://10.0.2.2:{port}/swap-fixed")):
        _, text = sh(command)
        m = re.search(r"^swap-status (\S+)(?: (.*))?$", text, re.M)
        out.append({"case": case, "status": int(m.group(1)) if m and m.group(1).isdigit() else None,
                    "reason": m.group(2) if m else None})
    return out


def beat() -> list[str]:
    rc, text = sh(f"cat {B}/lnwatch.beat")
    return text.split() if rc == 0 else []


def heartbeat_state(fields: list[str], twin: str) -> str | None:
    return next((f.split("=", 1)[1] for f in fields if f.startswith(f"{twin}=")), None)


def watchdog_step(stream: Stream) -> dict:
    """Stops lnwatch, waits for WATCHDOG DOWN, resumes it, waits for UP, reads its misses."""
    start = len(stream.frames)
    fields = beat()
    if len(fields) < 4 or not fields[2].isdigit():
        return {"down": False, "up": False, "misses_counted": False}
    pid = fields[2]
    sh(f"sudo -n kill -STOP {pid}")
    down = stream.until(lambda f: any(e == "watchdog" and d["state"] == "DOWN" for e, d, _ in f[start:]), 10)
    sh(f"sudo -n kill -CONT {pid}")
    mark = len(stream.frames)
    up = stream.until(lambda f: any(e == "watchdog" and d["state"] == "UP" for e, d, _ in f[mark:]), 10)
    after = beat()
    counted = len(after) >= 2 and after[1].isdigit() and int(after[1]) > int(fields[1])
    return {"down": down, "up": down and up, "misses_counted": counted}


def heartbeat_step(stream: Stream) -> dict:
    """Stops the real-time copy for a moment: lnwatch must read its ring STALE, then FRESH.

    Returns the states seen (never a count or a time).
    """
    rc, text = sh(f"tail -n 1 {B}/rt.starts")
    pid = text.strip()
    before = heartbeat_state(beat(), "rt")
    if rc != 0 or not pid.isdigit():
        return {"before": before, "stopped": None, "resumed": None}
    sh(f"sudo -n kill -STOP {pid}")
    stopped = None
    for _ in range(20):
        stream.until(lambda f: False, 0.5)
        stopped = heartbeat_state(beat(), "rt")
        if stopped == "STALE":
            break
    sh(f"sudo -n kill -CONT {pid}")
    resumed = None
    for _ in range(20):
        stream.until(lambda f: False, 0.5)
        resumed = heartbeat_state(beat(), "rt")
        if resumed == "FRESH":
            break
    return {"before": before, "stopped": stopped, "resumed": resumed, "pid": int(pid)}


def intruder_step() -> dict:
    """An outside process loads libwarp and tries to join the open run: warpd must refuse it."""
    rc, out = sh(f"sudo -n sh -c 'LD_PRELOAD={B}/bin/libwarp.so {B}/bin/planted_intruder; "
                 f"echo intruder-exit=$?' 2>&1")
    m = re.search(r"^intruder-exit=(\d+)$", out, re.M)
    return {"exit": int(m.group(1)) if m else None,
            "refused": "hello to /dev/warp refused: Operation not permitted" in out,
            "output": out.strip()}


def swapped_before_fault(swap: dict, public_slog2: str) -> bool:
    """warpd recorded the swap at a virtual day before the planted fault day, and in the
    same warpd's slog2 buffer the swap line comes before its fail line."""
    m = re.search(r"recorded it at virtual day (\d+\.\d+)", (swap.get("body") or {}).get("message", ""))
    if not m or float(m.group(1)) >= TABLE_DAY:
        return False
    lines = public_slog2.splitlines()
    swaps = [ln.split()[0] for ln in lines if "swap: the aged copy's next start runs the fixed build" in ln]
    if len(swaps) != 1:
        return False
    own = [ln for ln in lines if ln.split()[0] == swaps[0]]
    i_swap = next(i for i, ln in enumerate(own) if "swap: the aged copy" in ln)
    i_fail = next((i for i, ln in enumerate(own) if 'logged fail {"reason":"table"}' in ln), -1)
    return 0 <= i_swap < i_fail


def counted_hash(case: str) -> str | None:
    """The one normalized event hash of the counted runs of a case (evidence/counted-3), or None."""
    manifest = json.loads((ROOT / "evidence" / "counted-3" / "runs.json").read_text())
    hashes = {r["normalized_sha256"] for r in manifest["runs"]
              if r.get("case") == case and r.get("runner_verdict") == "COUNTED"}
    return hashes.pop() if len(hashes) == 1 else None


def footer(log_text: str) -> dict:
    lines = [line for line in log_text.splitlines() if line.strip()]
    last = json.loads(lines[-1]) if lines else {}
    return last if last.get("type") == "result" else {}


def verify(path: Path) -> bool:
    return path.exists() and subprocess.run(["python3", "-I", str(ROOT / "tools" / "verify_evidence.py"),
                                             str(path)], capture_output=True, text=True).returncode == 0


def local_forecast(log: Path) -> dict | None:
    out = subprocess.run(["python3", "-I", str(ROOT / "engine" / "lnbridge" / "ln_forecast.py"), "--log", str(log),
                          "--cutoff-day", "20", "--seed", "0"], capture_output=True, text=True)
    return json.loads(out.stdout) if out.returncode == 0 else None


# The fault card's and slog2's checks, as functions so tests/guest/output_controls.py
# can run the very same checks on a recorded bench with a piece taken out.

def card_checks(faults: list[dict], first_footer: dict, table_hash: str | None, forecast_record: dict,
                local: dict | None) -> list[tuple[str, bool]]:
    card = faults[-1] if faults else {}
    return [
        ("the fault was sent again with the run's event hash from warpd's footer",
         bool(first_footer) and any(f.get("receipt_sha256") == first_footer.get("normalized_sha256") for f in faults)),
        ("that event hash equals the counted table runs' hash (evidence/counted-3)",
         table_hash is not None and first_footer.get("normalized_sha256") == table_hash),
        ("the fault card carries the forecast made at virtual day 20, before the fault",
         bool(forecast_record.get("on_fault_card")) and local is not None
         and card.get("forecast_interval") == [local["low"], local["high"]]),
    ]


def slog2_checks(public_slog2: str, dropped: int) -> list[tuple[str, bool]]:
    return [
        ("slog2 holds warpd's own lines: ready, joined, the fail, the run's end",
         all(s in public_slog2 for s in ("warpd.", "ready: /dev/warp attached", "member slot 0 joined",
                                          'logged fail {"reason":"table"}', "run ended: outcome FAIL_DETECTED"))
         and dropped == 0),
        ("slog2 holds lnwatch's own lines: ready and the real-time ring going STALE",
         re.search(r"^lnwatch\.\d+ ready: pid \d+\b", public_slog2, re.M) is not None
         and re.search(r"^lnwatch\.\d+ rt copy heartbeat FRESH -> STALE\b", public_slog2, re.M) is not None),
        ("slog2 shows warpd refusing the outside process", "refused a hello from pid" in public_slog2),
    ]


def slog2_swap_check(public_slog2: str) -> tuple[str, bool]:
    return ("slog2 shows warpd recording the swap for the next start",
            "swap: the aged copy's next start runs the fixed build" in public_slog2)


def slog2_horizon_check(public_slog2: str) -> tuple[str, bool]:
    return ("slog2 shows the fixed run reaching its horizon",
            "logged horizon" in public_slog2 and "run ended: outcome NO_FAILURE" in public_slog2)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--timeout", type=float, default=1800)
    ap.add_argument("--trial", action="store_true",
                    help="use build-qnx/ as it is (engine/build.py --worktree) and write to .private/bench-trial/ only")
    ap.add_argument("--no-fkey", action="store_true", help="the red twin bench: never press F")
    ap.add_argument("--wait-for-f", type=float, metavar="SECONDS",
                    help="never press F: wait up to SECONDS for F from the live panel, then go on with or without it")
    ap.add_argument("--fault", choices=sorted(FAULT_COMPONENTS), help="kill this process and check SLM restarts it")
    ap.add_argument("--repair-none", action="store_true", help="with --fault: the red run, repair none for it")
    ap.add_argument("--evidence-dir", type=Path, metavar="DIR",
                    help="a new folder under evidence/ for the run folder and its runs.json "
                         "(a repeat that must leave the committed folders as they are)")
    args = ap.parse_args(argv)
    if args.repair_none and not args.fault:
        ap.error("--repair-none needs --fault")
    if args.evidence_dir is not None:
        args.evidence_dir = args.evidence_dir.resolve()
        if args.evidence_dir.parent != (ROOT / "evidence").resolve() or args.evidence_dir in (
                EVIDENCE.resolve(), PANEL_EVIDENCE.resolve(), FAULT_EVIDENCE.resolve()):
            ap.error("--evidence-dir must be a new folder directly under evidence/")
    if args.wait_for_f is not None and (args.no_fkey or args.fault or args.wait_for_f <= 0):
        ap.error("--wait-for-f takes a positive number of seconds and goes with neither --no-fkey nor --fault")
    with bench_lock():
        return run_fault(args) if args.fault else run_bench(args)


def pull_common(out: Path, private: Path) -> tuple[dict, list[str], list[dict], list[str]]:
    for name in ("lnwatch.err", "lnbridge.err", "warpd.err", "rt.out", "aged.out"):
        guest("pull", f"{B}/{name}", str(private / name))
    for name in ("slm.log", "aged.exits", "aged.builds"):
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
    # warp-run's line about the abilities it dropped, one per aged start.
    aged_out = (private / "aged.out").read_text(errors="replace") if (private / "aged.out").exists() else ""
    (out / "abilities.txt").write_text("".join(f"{line}\n" for line in aged_out.splitlines()
                                               if line.startswith("warp-run: abilities")))
    return starts, paths, headers, logs


def write_private_frames(private: Path, frames: list, snapshot: dict) -> None:
    with (private / "frames.jsonl").open("w", encoding="utf-8") as f:
        for event, data, _ in frames:
            f.write(json.dumps({"event": event, "data": data}, sort_keys=True) + "\n")
    (private / "snapshot.json").write_text(json.dumps(snapshot, indent=1, sort_keys=True) + "\n")


def record(manifest_path: Path, entry: dict) -> None:
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"runs": []}
    manifest["runs"].append(entry)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")


def run_bench(args) -> int:
    code_sha = git("rev-parse", "HEAD")
    panel = args.wait_for_f is not None  # F comes from the live panel, or not at all
    fkey = not args.no_fkey and not panel
    started = datetime.now(timezone.utc).replace(microsecond=0)
    hashes, config, stopped_boot = setup(code_sha, args.trial, "faulty", None)
    start()
    frames, snapshot, placed, slog2, swap, admitted_pid, slog_first = [], {}, "", "", {}, "", ""
    launch_failed, silences, planted, came_up = False, 0, [], False
    watch = {"down": False, "up": False, "misses_counted": False}
    heart, intruder, admit_line = {}, {}, ""
    try:
        stream = Stream(120)
        came_up = stream.until(both_alive, 300, abort=aged_launch_failed)
        if panel and came_up:
            print(f"bench: both copies ALIVE; waiting up to {args.wait_for_f:g} s for F from the panel", flush=True)
            wait_for_f(stream, args.wait_for_f)
            _, err = sh(f"cat {B}/lnbridge.err 2>/dev/null; true")
            recorded = [s for s in bridge_swaps(err) if s["warpctl_exit"] == 0]
            fkey = bool(recorded)
            swap = answer_from_log(recorded[0]) if recorded else {}
            print(f"bench: {'an F from outside the bench: warpd recorded it' if fkey else 'no F from outside the bench'}",
                  flush=True)
        elif fkey and both_alive(stream.frames):
            swap = post_swap(token())
        # The first run fails on its day and SLM restarts the copy. slogger2
        # discards a dead process's buffers after a while, so our slog2 lines
        # are read now as well as at the end, and the two reads are merged.
        stream.until(lambda f: aged(f, "ALIVE", 1) >= 0, args.timeout, abort=aged_launch_failed)
        _, slog_first = sh("sudo -n slog2info -b warpd,lnwatch")
        # While the restarted copy runs: the watchdog, the heartbeat rings, an
        # intruder, and pidin's placement.
        watch = watchdog_step(stream)
        heart = heartbeat_step(stream)
        intruder = intruder_step()
        if fkey:
            planted = planted_swaps()
        procs = bench_processes()
        admit_line = next((p for p in procs if "/bin/warpd " in p), "")
        rc, admitted_pid = sh(f"tail -n 1 {B}/aged.starts")
        placed = placement(procs)
        if fkey:  # the fixed build lives to its horizon and ends; nothing restarts it
            stream.until(lambda f: aged(f, "STOPPED", 1) > aged(f, "ALIVE", 1) >= 0, args.timeout,
                         abort=aged_launch_failed)
        else:  # the faulty build fails again and SLM restarts it again
            stream.until(lambda f: aged(f, "ALIVE", 2) >= 0, args.timeout, abort=aged_launch_failed)
        launch_failed = stream.aborted
        silences = stream.silences
        stream.close()
        frames = stream.frames
        with urllib.request.urlopen(f"{url()}/snapshot.json", timeout=10) as r:
            snapshot = json.loads(r.read())
        _, slog_last = sh("sudo -n slog2info -b warpd,lnwatch")
        slog2 = merge_slog2(slog_first, slog_last)
    finally:
        left = stop()
    run_id = f"twin-{'fkey' if fkey else 'nofkey'}{'-panel' if panel else ''}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    evidence = args.evidence_dir or (PANEL_EVIDENCE if panel else EVIDENCE)
    out = (ROOT / ".private" / "bench-trial" if args.trial else evidence) / run_id
    out.mkdir(parents=True, exist_ok=True)
    private = ROOT / ".private" / "bench" / run_id
    private.mkdir(parents=True, exist_ok=True)
    starts, paths, headers, logs = pull_common(out, private)
    sh(f"ls {B}/forecast-*.json > {B}/forecast.list 2>/dev/null; true")
    guest("pull", f"{B}/forecast.list", str(private / "forecast.list"))
    forecasts = (private / "forecast.list").read_text().split() if (private / "forecast.list").exists() else []
    for path in forecasts:
        guest("pull", path, str(out / Path(path).name))
    write_private_frames(private, frames, snapshot)
    write_public_frames(out, frames, snapshot)
    (out / "placement.txt").write_text(placed)
    public_slog2, dropped = slog2_public(slog2)
    (out / "slog2.txt").write_text(public_slog2)
    bridge_log = private / "lnbridge.err"
    bridge_err = bridge_log.read_text() if bridge_log.exists() else ""
    # With --wait-for-f the bench knows only that an F reached warpd from outside the bench; the
    # browser's own record (fkey_panel.py) says it was the panel. Every warpctl the bridge ran,
    # read again at the end, sits beside it, so a press after the wait ended is not hidden.
    outside = {"pressed_by": "outside the bench" if fkey else None,
               "bridge_swaps_at_end": bridge_swaps(bridge_err) if bridge_log.exists() else None} if panel else {}
    (out / "fkey.json").write_text(json.dumps({"pressed": fkey, **outside, **swap, "planted_refusals": planted},
                                              indent=1, sort_keys=True) + "\n")
    (out / "heartbeat.json").write_text(json.dumps({k: v for k, v in heart.items() if k != "pid"}, indent=1,
                                                   sort_keys=True) + "\n")
    (out / "intruder.json").write_text(json.dumps(intruder, indent=1, sort_keys=True) + "\n")
    (out / "admit.txt").write_text(" ".join(admit_line.split()[1:]).replace(f"{B}/bin/", "") + "\n")
    exits = (out / "aged.exits").read_text() if (out / "aged.exits").exists() else ""
    builds = (out / "aged.builds").read_text() if (out / "aged.builds").exists() else ""
    statuses = classify_aged_runs([Path(path).stem for path in paths], exits)
    (out / "teardown.txt").write_text(teardown_text(statuses))

    twins = [d for e, d, _ in frames if e == "twin"]
    rt = [d for d in twins if d["twin"] == "rt"]
    aged_frames = [d for d in twins if d["twin"] == "aged"]
    faults = [d for e, d, _ in frames if e == "fault"]
    order = [e for e, _, _ in frames]
    i_fault = order.index("fault") if "fault" in order else -1
    i_stop, i_back = aged(frames, "STOPPED", 0), aged(frames, "ALIVE", 1)
    first_log = out / Path(paths[0]).name if paths else None
    first_footer = footer(logs[0]) if logs else {}
    second_footer = footer(logs[1]) if len(logs) > 1 else {}
    vfixed = hashes["ventd-fixed"][:12]
    vfaulty = hashes["ventd"][:12]
    table_hash, none_hash = counted_hash("table"), counted_hash("none")
    forecast_record = json.loads((out / forecasts[0].rsplit("/", 1)[-1]).read_text()) if forecasts else {}
    local = local_forecast(first_log) if first_log is not None and first_log.exists() else None
    aged_pid_now = admitted_pid.strip() or None
    checks = [
        ("the bench came up: both copies ALIVE and the watchdog UP", came_up),
        ("the stream starts with exactly one hello", order[:1] == ["hello"] and order.count("hello") == 1),
        ("every frame is v1 JSON of at most 16 KiB", all(d.get("v") == 1 and n <= 16384 for _, d, n in frames)),
        ("hello names the QNX guest", bool(frames) and frames[0][1].get("guest_uname", "").startswith("QNX ")),
        ("the first aged run ran the faulty build", builds.startswith("aged run 1 build faulty")),
        ("the aged copy reported a table fault on virtual day 170.666667",
         any(f["defect"] == "table" and abs(f["virtual_day"] - TABLE_DAY) < 1e-6 for f in faults)),
        ("the fault came before the aged copy's STOPPED", 0 <= i_fault < i_stop),
        *card_checks(faults, first_footer, table_hash, forecast_record, local),
        ("the aged copy STOPPED, then came back ALIVE with a new pid and restarts = 1",
         0 <= i_stop < i_back and frames[i_back][1]["pid"] != (aged_frames[0]["pid"] if aged_frames else None)),
        ("the real-time copy stayed ALIVE with restarts = 0 and ran the faulty ventd",
         bool(rt) and all(d["state"] == "ALIVE" and d["restarts"] == 0 and d["exe_sha256"] == vfaulty for d in rt)),
        ("the start records: real-time started once", len(starts.get("rt", [])) == 1),
        ("both copies sent breath frames",
         any(e == "breath" and d["twin"] == "rt" for e, d, _ in frames)
         and any(e == "breath" and d["twin"] == "aged" for e, d, _ in frames)),
        ("the watchdog was UP; the date frames carry the guest's date",
         any(e == "watchdog" and d["state"] == "UP" for e, d, _ in frames)
         and any(e == "date" and d["guest_date"].strip() for e, d, _ in frames)),
        ("with lnwatch stopped the watchdog went DOWN, and UP again when it resumed", watch["down"] and watch["up"]),
        ("lnwatch counted the beats it missed while stopped", watch["misses_counted"]),
        ("lnwatch read the real-time copy's heartbeat ring: STALE while it was stopped, FRESH after",
         (heart.get("before"), heart.get("stopped"), heart.get("resumed")) == ("FRESH", "STALE", "FRESH")),
        ("warpd admitted only the aged copy's pid (--admit-only)",
         aged_pid_now is not None and re.search(rf"--admit-only {aged_pid_now}\b", admit_line) is not None),
        ("an outside process that tried to join the run was refused (WARP LOST, exit 86)",
         intruder.get("exit") == 86 and intruder.get("refused") is True),
        ("warp-run dropped and locked the abilities at each aged start",
         len((out / "abilities.txt").read_text().splitlines()) == len(starts.get("aged", [])) >= 2),
        ("pidin shows every bench program at its planned priority and runmask",
         not placement_problems(placed, PLACEMENT_FIXED if fkey else PLACEMENT)),
        *slog2_checks(public_slog2, dropped),
        ("no bench process was left running after SLM stopped", not left),
        ("the aged copy launched every time (no exit record but its planned ones)", not launch_failed),
        ("the bridge passed its heartbeat continuity check", silences == 0),
        ("the first aged run's log passes tools/verify_evidence.py", first_log is not None and verify(first_log)),
    ]
    if fkey:
        restarted = [d for d in aged_frames if d["restarts"] == 1 and d["state"] == "ALIVE"]
        second = out / Path(paths[1]).name if len(paths) > 1 else None
        checks += [
            ("F: four planted requests (no token, wrong token, right token from inside the guest, "
             "no token through the forward from inside) were refused with 403, and none swapped",
             [r["status"] for r in planted] == [403, 403, 403, 403]
             and [r["reason"] for r in planted] == [TOKEN_REFUSAL, TOKEN_REFUSAL, PEER_REFUSAL, TOKEN_REFUSAL]
             and len(re.findall(r"(?m)^lnbridge: swap-fixed: warpctl exit ", bridge_err)) == 1
             and public_slog2.count("swap: the aged copy's next start runs the fixed build") == 1),
            ("F: POST /swap-fixed with the token was answered 200 (warpctl exit 0)"
             + (", as the bridge's own log records for a press from outside the bench" if panel else ""),
             swap.get("status") == 200 and (swap.get("body") or {}).get("warpctl_exit") == 0),
            ("F: warpd recorded the swap in the first run before its fault (virtual day, and its own slog2 order)",
             swapped_before_fault(swap, public_slog2)),
            slog2_swap_check(public_slog2),
            ("the restart ran the fixed build: aged run 2 build fixed, exe_sha256 is ventd-fixed's",
             "aged run 2 build fixed" in builds and bool(restarted)
             and all(d["exe_sha256"] == vfixed for d in restarted)),
            ("the fixed build lived to its horizon: NO_FAILURE at day 3,652, exit 0",
             second_footer.get("outcome") == "NO_FAILURE" and '"kind":"horizon"' in (logs[1] if len(logs) > 1 else "")
             and re.search(r"(?m)^ventd-aged pid \d+ exit 0$", exits) is not None),
            ("the fixed run's log passes tools/verify_evidence.py", second is not None and verify(second)),
            ("the fixed run's event hash equals the counted fixed runs' hash (evidence/counted-3)",
             none_hash is not None and second_footer.get("normalized_sha256") == none_hash),
            slog2_horizon_check(public_slog2),
            ("the aged copy started twice; both runs ENDED on their own",
             len(starts.get("aged", [])) == 2 and len(statuses) == 2 and all(st == ENDED for _, st in statuses)),
        ]
    else:
        checks += [
            ("no F key: the restart ran the faulty build again and failed on the same day",
             len(statuses) >= 2 and statuses[0][1] == ENDED and statuses[1][1] == ENDED
             and "aged run 2 build faulty" in builds and len(re.findall(r"(?m)^ventd-aged pid \d+ exit 3$", exits)) >= 2
             and second_footer.get("outcome") == "FAIL_DETECTED"
             and second_footer.get("failure_vns") == first_footer.get("failure_vns")),
            ("no F key: the restarted copy reported the faulty ventd's exe_sha256",
             all(d["exe_sha256"] == vfaulty for d in aged_frames if d["state"] == "ALIVE")),
        ]
        if panel:
            # Read from the bridge's own log, which must have been pulled and be this bridge's.
            checks += [("no F key: the bridge never ran warpctl (no F reached warpd)",
                        "lnbridge: ready" in bridge_err and not bridge_swaps(bridge_err)
                        and "swap: the aged copy" not in public_slog2)]
    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    rc = 0 if checks and all(ok for _, ok in checks) else 1
    if args.trial:
        print(f"trial: {out.relative_to(ROOT).as_posix()} rc={rc}")
        return rc
    record(evidence / "runs.json", {
        "run_id": run_id, "code_sha": code_sha, "fkey": fkey, **({"f_mode": "wait-for-f"} if panel else {}),
        "binary_sha256": hashes, "config_sha256": config,
        "stopped_boot_bench": stopped_boot, "checks": [{"name": n, "pass": ok} for n, ok in checks],
        "aged_runs": [{"run_id": r, "status": st} for r, st in statuses], "rc": rc})
    print(f"evidence: {out.relative_to(ROOT).as_posix()} rc={rc}")
    return rc


def run_fault(args) -> int:
    code_sha = git("rev-parse", "HEAD")
    target = args.fault
    component = FAULT_COMPONENTS[target]
    started = datetime.now(timezone.utc).replace(microsecond=0)
    run_id = f"fault-{target}-{'red' if args.repair_none else 'green'}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    hashes, config, stopped_boot = setup(code_sha, args.trial, "fixed", component if args.repair_none else None)
    start()
    frames, before, after, post = [], {}, {}, []
    back = killed = came_up = False
    try:
        stream = Stream(120)
        came_up = stream.until(both_alive, 300, abort=aged_launch_failed)
        stream.until(lambda f: False, 3)  # a few breaths of both copies first
        procs = bench_processes()
        bridge = [p.split()[0] for p in procs if "/bin/lnbridge " in p]
        fields = beat()
        rc, rt_start = sh(f"tail -n 1 {B}/rt.starts; tail -n 1 {B}/aged.starts")
        rt_pid, aged_pid = (rt_start.split() + [None, None])[:2]
        before = {"rt": rt_pid, "aged": aged_pid, "lnwatch": fields[2] if len(fields) > 2 else None,
                  "lnbridge": bridge[0] if bridge else None}
        mark = len(stream.frames)
        victim = before[target] if before[target] and str(before[target]).isdigit() and int(before[target]) > 0 \
            else None
        killed = False
        if victim:
            _, kill_text = sh(f"sudo -n kill -0 {victim} && echo was-alive; sudo -n kill -KILL {victim}; "
                              f"echo kill-status=$?; sleep 1; sudo -n kill -0 {victim} 2>&1; echo after=$?")
            # Gone means root's kill -0 failed with "No such process", not any other error.
            killed = ("was-alive" in kill_text and "kill-status=0" in kill_text
                      and re.search(r"^after=1$", kill_text, re.M) is not None
                      and f"No such process ({victim})" in kill_text)
        if target == "lnbridge":
            time.sleep(1)
            frames = list(stream.frames)
            stream.close()
            try:
                stream = Stream(25)
                mark = 0
            except SystemExit:
                stream = None
        if stream is not None:
            if target == "rt":
                back = stream.until(lambda f: any(e == "twin" and d["twin"] == "rt" and d["state"] == "ALIVE"
                                                  and d["restarts"] == 1 for e, d, _ in f[mark:]), 20)
            elif target == "lnwatch":
                stream.until(lambda f: any(e == "watchdog" and d["state"] == "DOWN" for e, d, _ in f[mark:]), 10)
                down_at = len(stream.frames)
                back = stream.until(lambda f: any(e == "watchdog" and d["state"] == "UP"
                                                  for e, d, _ in f[down_at:]), 20)
            else:
                back = True  # the bridge answered again
            stream.until(lambda f: False, 3)  # the other copy keeps breathing
            post = stream.frames[mark:]
            frames = frames + stream.frames if target == "lnbridge" else stream.frames
            stream.close()
        procs = bench_processes()
        bridge = [p.split()[0] for p in procs if "/bin/lnbridge " in p]
        fields = beat()
        rc, starts_now = sh(f"tail -n 1 {B}/rt.starts; tail -n 1 {B}/aged.starts")
        rt_now, aged_now = (starts_now.split() + [None, None])[:2]
        rc, alive = sh(f"for p in {rt_now} {aged_now}; do sudo -n kill -0 $p 2>/dev/null && echo alive $p; done; true")
        after = {"rt": rt_now, "aged": aged_now, "lnwatch": fields[2] if len(fields) > 2 else None,
                 "lnbridge": bridge[0] if bridge else None, "alive": alive.split("\n"),
                 "aged_ring": heartbeat_state(fields, "aged")}
    finally:
        left = stop()
    fault_evidence = args.evidence_dir or FAULT_EVIDENCE
    out = (ROOT / ".private" / "bench-trial" if args.trial else fault_evidence) / run_id
    out.mkdir(parents=True, exist_ok=True)
    private = ROOT / ".private" / "bench" / run_id
    private.mkdir(parents=True, exist_ok=True)
    starts, _, _, _ = pull_common(out, private)
    write_private_frames(private, frames, {})
    write_public_frames(out, frames, {})
    (out / "snapshot.json").unlink(missing_ok=True)
    other = "aged" if target == "rt" else None
    new_pid = after.get(target) not in (None, before.get(target))
    alive_now = after.get("alive", [])
    # The aged copy's breaths after the kill, seen by the bridge, or (with no
    # bridge up) by lnwatch reading its heartbeat ring.
    aged_breaths_after = (any(e == "breath" and d["twin"] == "aged" for e, d, _ in post) if post
                          else after.get("aged_ring") == "FRESH")
    aged_restarts = {d["restarts"] for e, d, _ in frames if e == "twin" and d["twin"] == "aged"}
    rt_restarts = {d["restarts"] for e, d, _ in frames if e == "twin" and d["twin"] == "rt"}
    unaffected = [
        ("the aged copy kept its pid and was not restarted",
         after.get("aged") == before.get("aged") and f"alive {before.get('aged')}" in alive_now
         and aged_restarts <= {0} and len(starts.get("aged", [])) == 1),
        ("the aged copy kept breathing after the kill", aged_breaths_after),
    ]
    if target != "rt":
        unaffected.append(("the real-time copy kept its pid and was not restarted",
                           after.get("rt") == before.get("rt") and f"alive {before.get('rt')}" in alive_now
                           and rt_restarts <= {0} and len(starts.get("rt", [])) == 1))
    checks = [("the bench came up: both copies ALIVE and the watchdog UP", came_up),
              (f"the SIGKILL reached a live {target} and that process ended", killed)]
    if args.repair_none:
        checks += [(f"red: with repair none, {target} stayed down after SIGKILL", not new_pid and not back)]
    else:
        checks += [(f"SLM restarted {target} with a new pid after SIGKILL", new_pid and back)]
        if target == "rt":
            checks.append(("the panel showed the real-time copy back with restarts = 1",
                           1 in rt_restarts and len(starts.get("rt", [])) == 2))
    checks += unaffected
    checks.append(("no bench process was left running after SLM stopped", not left))
    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    rc = 0 if all(ok for _, ok in checks) else 1
    # Pids are process numbers, not times; they show the restart.
    (out / "result.json").write_text(json.dumps({
        "run_id": run_id, "code_sha": code_sha, "target": target, "component": component,
        "repair": "none" if args.repair_none else "restart", "pids_before": before,
        "pids_after": {k: v for k, v in after.items() if k not in ("alive", "aged_ring")},
        "aged_ring_after": after.get("aged_ring"), "binary_sha256": hashes,
        "config_sha256": config, "checks": [{"name": n, "pass": ok} for n, ok in checks], "rc": rc,
    }, indent=1, sort_keys=True) + "\n")
    if args.trial:
        print(f"trial: {out.relative_to(ROOT).as_posix()} rc={rc}")
        return rc
    record(fault_evidence / "runs.json", {"run_id": run_id, "code_sha": code_sha, "target": target,
                                          "repair": "none" if args.repair_none else "restart",
                                          "stopped_boot_bench": stopped_boot, "rc": rc})
    print(f"evidence: {out.relative_to(ROOT).as_posix()} rc={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
