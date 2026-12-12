#!/usr/bin/env python3
"""The F key pressed in the live panel, in a real browser, against real bridges.

Two parts, each writing a new folder under evidence/fkey-panel/:

  checks  Needs no guest. Builds lnbridge on this Mac twice, from the commit
          before the bridge answered the browser's CORS preflight and from
          HEAD, each with a stand-in warpctl and a fresh token, and drives the
          real panel (served from http://localhost) against both: the press
          gets no answer from the old bridge (the browser refuses the POST
          after the preflight) and is recorded by the new one. It also opens
          the public replay and presses F there: no control, no request.
          Folder: browser-checks-<UTC time>/.

  bench   Runs tests/guest/bench.py --wait-for-f on the ln guest and, at the
          same time, the panel in Chromium. The panel waits for both copies,
          presses with no token and with a wrong token (both refused), then
          presses F with the bench token, and waits for the restart to show
          the fixed build's hash. The bench writes its own folder; this script
          adds the browser's record and screenshots to it under browser/.

Nothing here prints the token. The browser records say which kind of token a
press sent, never the token. Playwright's own output goes to .private/.

Usage: python3 -I tests/guest/fkey_panel.py checks
       python3 -I tests/guest/fkey_panel.py bench [--wait SECONDS]
Exit status: 0 when every part passed, 1 otherwise.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "web" / "site"
EVIDENCE = ROOT / "evidence" / "fkey-panel"
PRIVATE = ROOT / ".private" / "fkey-panel"
BRIDGE_SOURCE = "engine/lnbridge/main.cpp"
RECORDED = ("warpctl: warpd recorded it at virtual day 6.300000: "
            "the aged copy's next start runs the fixed build")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def playwright(grep: str, env: dict[str, str], log: Path) -> int:
    """Runs the live specs matching grep; their output goes to log, under .private/."""
    with log.open("w") as f:
        return subprocess.run(["npx", "playwright", "test", "-c", "playwright.live.config.ts", "-g", grep],
                              cwd=SITE, env={**os.environ, **env}, stdout=f, stderr=subprocess.STDOUT).returncode


def build_site(log: Path) -> int:
    with log.open("w") as f:
        return subprocess.run(["npm", "run", "build"], cwd=SITE, stdout=f, stderr=subprocess.STDOUT).returncode


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def preflight_rev() -> str:
    """The commit that added the bridge's answer to the CORS preflight."""
    revs = git("log", "--format=%H", "-S", "answer_preflight", "--", BRIDGE_SOURCE).split()
    if not revs:
        raise SystemExit("fkey_panel: no commit adds answer_preflight to the bridge")
    return revs[-1]


class HostBridge:
    """lnbridge built on this Mac from one commit's source, with a stand-in warpctl."""

    def __init__(self, rev: str, work: Path, token_file: Path):
        self.rev, self.dir = rev, work / rev[:12]
        self.dir.mkdir()
        # The bridge's source with the headers it includes, as that commit holds them.
        tree = self.dir / "src"
        tree.mkdir()
        archive = subprocess.run(["git", "archive", "--format=tar", rev, "engine/lnbridge", "engine/include",
                                  "engine/warpd"], cwd=ROOT, capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(tree)], input=archive, check=True)
        source = tree / BRIDGE_SOURCE
        self.binary = self.dir / "lnbridge"
        built = subprocess.run(["c++", "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-o", str(self.binary),
                                str(source)], capture_output=True, text=True)
        if built.returncode != 0:
            raise SystemExit(f"fkey_panel: lnbridge at {rev[:12]} did not build:\n{built.stderr}")
        self.calls = self.dir / "warpctl.calls"
        ctl = self.dir / "warpctl"
        ctl.write_text(f"#!/bin/sh\necho \"$@\" >> {self.calls}\necho \"{RECORDED}\"\nexit 0\n")
        ctl.chmod(0o755)
        self.port = free_port()
        self.err = self.dir / "lnbridge.err"
        with self.err.open("w") as err:
            self.proc = subprocess.Popen([str(self.binary), "--bench", str(self.dir), "--port", str(self.port),
                                          "--shm-prefix", f"/lnf{os.getpid() % 10000}{self.port % 1000}",
                                          "--twin-exe", "sleep", "--swap-peer", "127.0.0.1",
                                          "--swap-token-file", str(token_file), "--warpctl", str(ctl)], stderr=err)
        for _ in range(100):
            if "lnbridge: ready" in self.err.read_text():
                return
            if self.proc.poll() is not None:
                break
            time.sleep(0.05)
        self.stop()
        raise SystemExit(f"fkey_panel: lnbridge at {rev[:12]} never said ready")

    def warpctl_calls(self) -> int:
        return len(self.calls.read_text().splitlines()) if self.calls.exists() else 0

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)


def run_checks() -> int:
    PRIVATE.mkdir(parents=True, exist_ok=True)
    if build_site(PRIVATE / "site-build.log") != 0:
        print("fkey_panel: the site did not build (.private/fkey-panel/site-build.log)")
        return 1
    after = preflight_rev()
    before = git("rev-parse", f"{after}^")
    head = git("rev-parse", "HEAD")
    out = EVIDENCE / f"browser-checks-{stamp()}"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        token_file = work / "token"
        token_file.write_text(secrets.token_hex(32) + "\n")
        token_file.chmod(0o600)
        bridges = []
        try:
            bridges.append(HostBridge(before, work, token_file))
            bridges.append(HostBridge(head, work, token_file))
            out.mkdir(parents=True)
            rc = playwright("replay|cors", {
                "LN_LIVE_OUT": str(out), "LN_CORS_TOKEN_FILE": str(token_file),
                "LN_CORS_OLD": f"http://127.0.0.1:{bridges[0].port}",
                "LN_CORS_NEW": f"http://127.0.0.1:{bridges[1].port}"}, PRIVATE / "checks-playwright.log")
        finally:
            for bridge in bridges:
                bridge.stop()
        calls = [b.warpctl_calls() for b in bridges]
        errs = [b.err.read_text() for b in bridges]
    record = {
        "bridges": [
            {"label": "before", "source_rev": before, "note": "lnbridge before it answered OPTIONS /swap-fixed",
             "warpctl_runs": calls[0], "bridge_log_swap_lines": len(re.findall(r"swap-fixed: warpctl exit", errs[0]))},
            {"label": "after", "source_rev": head, "note": "lnbridge at HEAD",
             "warpctl_runs": calls[1], "bridge_log_swap_lines": len(re.findall(r"swap-fixed: warpctl exit", errs[1]))},
        ],
        "stand_in_warpctl": "prints warpd's recorded line and exits 0; the real warpctl and warpd are on the guest",
        "playwright_exit": rc,
    }
    (out / "host-bridges.json").write_text(json.dumps(record, indent=1) + "\n")
    ok = rc == 0 and calls == [0, 1]
    print(f"{'PASS' if ok else 'FAIL'} browser checks: playwright exit {rc}, warpctl runs before/after {calls}")
    print(f"evidence: {out.relative_to(ROOT).as_posix()}")
    return 0 if ok else 1


def prefix(path: str) -> str:
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()[:12]


def guest_http_port() -> str:
    """The guest's bridge port on this Mac, read exactly as bench.py reads it."""
    sys.path.insert(0, str(ROOT))
    from engine.run_counted import guest_env
    return guest_env().get("QNX_GUEST_HTTP_PORT", "8091")


def run_bench(wait: float, evidence_dir: Path | None = None) -> int:
    PRIVATE.mkdir(parents=True, exist_ok=True)
    if build_site(PRIVATE / "site-build.log") != 0:
        print("fkey_panel: the site did not build (.private/fkey-panel/site-build.log)")
        return 1
    browser = PRIVATE / f"browser-{stamp()}"
    browser.mkdir()
    bench_log = PRIVATE / f"{browser.name}-bench.log"
    go = PRIVATE / f"{browser.name}.go"
    bridge = f"http://127.0.0.1:{guest_http_port()}"
    env = {**os.environ, "LN_LIVE_OUT": str(browser), "LN_BRIDGE": bridge, "LN_GO_FILE": str(go),
           "LN_TOKEN_FILE": str(ROOT / ".private" / "bench" / "swap-token"),
           "LN_FIXED_PREFIX": prefix("build-qnx/ventd/ventd-fixed"), "LN_FAULTY_PREFIX": prefix("build-qnx/ventd/ventd")}
    with bench_log.open("w") as f, (PRIVATE / f"{browser.name}-playwright.log").open("w") as pw:
        # The browser starts first (its page server takes a moment): if it cannot start, no bench
        # runs. It presses only after THIS bench says it is waiting for F, and it is stopped as
        # soon as this bench ends, so it never presses F on a bench it did not start.
        browser_run = subprocess.Popen(["npx", "playwright", "test", "-c", "playwright.live.config.ts", "-g", "bench:"],
                                       cwd=SITE, env=env, stdout=pw, stderr=subprocess.STDOUT)
        bench = None
        try:
            bench = subprocess.Popen(["python3", "-I", str(ROOT / "tests" / "guest" / "bench.py"), "--wait-for-f",
                                      f"{wait:g}", *(["--evidence-dir", str(evidence_dir)] if evidence_dir else [])],
                                     cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
            while bench.poll() is None and "bench: both copies ALIVE; waiting" not in bench_log.read_text():
                time.sleep(1)
            if bench.poll() is None:
                go.write_text("go\n")
                while browser_run.poll() is None and bench.poll() is None:
                    time.sleep(1)
            if browser_run.poll() is None:
                print("fkey_panel: the bench ended first; the browser was stopped")
        finally:
            go.unlink(missing_ok=True)
            if browser_run.poll() is None:
                browser_run.terminate()
            rc_browser = browser_run.wait()
            rc_bench = bench.wait() if bench is not None else None
    text = bench_log.read_text()
    m = re.search(r"^evidence: (\S+) rc=(\d+)$", text, re.M)
    print("\n".join(line for line in text.splitlines()
                    if line.startswith(("PASS ", "FAIL ", "bench: ", "evidence: "))))
    if not m:
        print(f"fkey_panel: the bench wrote no evidence (exit {rc_bench}); see {bench_log.relative_to(ROOT)}")
        return 1
    folder = ROOT / m.group(1)
    shutil.copytree(browser, folder / "browser")
    (folder / "browser" / "run.json").write_text(json.dumps(
        {"playwright_exit": rc_browser, "bench_exit": rc_bench, "page": "http://localhost:4175/panel",
         "bridge": f"{bridge} (the guest's lnbridge through QEMU's forward)"}, indent=1) + "\n")
    ok = rc_browser == 0 and rc_bench == 0
    print(f"{'PASS' if ok else 'FAIL'} panel F: playwright exit {rc_browser}, bench exit {rc_bench}")
    print(f"evidence: {folder.relative_to(ROOT).as_posix()}")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("checks")
    p = sub.add_parser("bench")
    p.add_argument("--wait", type=float, default=900, help="seconds the bench waits for F (default 900)")
    p.add_argument("--evidence-dir", type=Path, metavar="DIR",
                   help="passed to bench.py: a new folder directly under evidence/ for this repeat")
    args = ap.parse_args(argv)
    return run_checks() if args.cmd == "checks" else run_bench(args.wait, args.evidence_dir)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
