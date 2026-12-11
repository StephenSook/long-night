#!/usr/bin/env python3
"""Serve a verified JSONL replay and illustrative twin traces over panel v1."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import sys
from threading import Lock
import time

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from host.refmodel import DAY_NS
from tools.verify_evidence import read_run

DEFAULT_LOG = ROOT / "web/site/public/evidence/model-wrap.jsonl"
TICK = 0.1
WAVE = (0.13, 0.14, 0.45, 0.83, 0.76, 0.55, 0.28, 0.15)
GARBAGE = b"event: heartbeat\ndata: {\n\n"


def payload(**fields):
    return {"v": 1, "mode": "REPLAY", **fields}


def frame(event, data):
    return f"event: {event}\ndata: {json.dumps(data, allow_nan=False, separators=(',', ':'))}\n\n".encode()


def connection_injection(elapsed, kill_at, garbage_at):
    if kill_at is not None and elapsed >= kill_at:
        return "close"
    if garbage_at is not None and elapsed >= garbage_at:
        return "garbage"
    return None


@dataclass(frozen=True)
class Replay:
    hello: dict
    fault: dict | None
    end_ms: int
    duration: float

    @classmethod
    def load(cls, log, speed=1.0, fault_at=None):
        run = read_run(log)
        if run.outcome == "VOID":
            raise ValueError("A VOID log cannot drive the mock")
        with log.open(encoding="utf-8") as stream:
            header = json.loads(next(stream))
            fail = next((row for row in map(json.loads, stream) if row.get("kind") == "fail"), None)
        guest = header["guest_uname"]
        if guest == "reference-model":
            source = "reference-model"
        elif guest.split()[:1] == ["QNX"]:
            source = "qnx-guest-log"
        else:
            raise ValueError("Expected a reference model or QNX guest log")
        duration = fault_at if fault_at is not None else 10 / speed
        if not math.isfinite(duration):
            raise ValueError("Replay duration must be finite")
        hello = payload(boot_id=f"replay-{run.run_id}", guest_uname=guest,
                        source_file=log.name, source_kind=source)
        fault = None
        if run.failure_vns is not None:
            if run.case not in ("table", "wrap") or not fail or fail["detail"]["reason"] != run.case:
                raise ValueError("Failure reason does not match the planted case")
            fault = payload(twin="aged", defect=run.case,
                            virtual_day=round(run.failure_vns / DAY_NS, 6),
                            receipt_sha256=run.digest)
        end_vns = run.failure_vns if fault else run.last_vns
        return cls(hello, fault, max(0, end_vns) // 1_000_000, duration)

    def snapshot(self, step):
        elapsed = step * TICK
        fault = self.fault if elapsed >= self.duration else None
        state, pid, restarts = "ALIVE", 202, 0
        if fault:
            state, pid = "STOPPED", None
            if step >= math.ceil(self.duration / TICK) + 10:
                state = "RESTARTING"
            if step >= math.ceil(self.duration / TICK) + 20:
                state, pid, restarts = "ALIVE", 203, 1
        return payload(
            hello=self.hello,
            twins=[
                payload(twin="rt", state="ALIVE", pid=201, restarts=0, exe_sha256=None),
                payload(twin="aged", state=state, pid=pid, restarts=restarts, exe_sha256=None),
            ],
            fault=fault, date=None, watchdog=None,
        )

    def frames(self, step, previous):
        snapshot = self.snapshot(step)
        if previous is None:
            yield frame("hello", self.hello)
        for index, twin in enumerate(snapshot["twins"]):
            if previous is None or previous["twins"][index] != twin:
                yield frame("twin", twin)
        if snapshot["fault"] and (previous is None or not previous["fault"]):
            yield frame("fault", snapshot["fault"])
        yield frame("breath", payload(twin="rt", seq=step, real_ms=step * 100, value=WAVE[step % len(WAVE)]))
        aged = snapshot["twins"][1]
        if aged["state"] == "ALIVE":
            seq = step
            virtual_ms = int(self.end_ms * min(1, step * TICK / self.duration)) if self.duration else self.end_ms
            if aged["restarts"]:
                seq = step - math.ceil(self.duration / TICK) - 20
                virtual_ms = seq * 100
            yield frame("breath", payload(twin="aged", seq=seq, virtual_ms=virtual_ms, value=WAVE[seq % len(WAVE)]))
        if step % 4 == 0 or previous is None:
            yield frame("heartbeat", payload())


class ReplayServer(ThreadingHTTPServer):
    def __init__(self, port, replay, kill_at=None, garbage_at=None):
        self.replay = replay
        self.kill_at = kill_at
        self.garbage_at = garbage_at
        self._started = None
        self._lock = Lock()
        super().__init__(("127.0.0.1", port), ReplayHandler)

    def step(self):
        with self._lock:
            now = time.monotonic()
            if self._started is None:
                self._started = now
            return int((now - self._started) / TICK)


class ReplayHandler(BaseHTTPRequestHandler):
    server: ReplayServer
    timeout = 5

    def begin(self, content_type, length=None):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.end_headers()

    def do_GET(self):
        try:
            if self.path == "/snapshot.json":
                body = json.dumps(self.server.replay.snapshot(self.server.step())).encode()
                self.begin("application/json", len(body))
                self.wfile.write(body)
            elif self.path == "/events":
                self.begin("text/event-stream; charset=utf-8")
                self.stream()
            else:
                self.send_error(404)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def stream(self):
        started = time.monotonic()
        step = self.server.step()
        previous = None
        garbage_sent = False
        next_tick = started
        while True:
            now = time.monotonic()
            injection = connection_injection(now - started, self.server.kill_at,
                                             None if garbage_sent else self.server.garbage_at)
            if injection == "close":
                return
            if injection == "garbage":
                self.wfile.write(GARBAGE)
                self.wfile.flush()
                garbage_sent = True
            for chunk in self.server.replay.frames(step, previous):
                self.wfile.write(chunk)
            self.wfile.flush()
            previous = self.server.replay.snapshot(step)
            step += 1
            next_tick += TICK
            time.sleep(max(0, next_tick - time.monotonic()))


def seconds(value):
    try:
        result = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Expected a nonnegative finite number") from error
    if not math.isfinite(result) or result < 0:
        raise argparse.ArgumentTypeError("Expected a nonnegative finite number")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG, help="verified JSONL evidence file")
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--speed", type=seconds, default=1.0, help="scale the time to the recorded failure")
    parser.add_argument("--fault-at", type=seconds, help="replay seconds before the recorded fault")
    parser.add_argument("--kill-stream-at", type=seconds, help="connection seconds before closing the stream")
    parser.add_argument("--garbage-at", type=seconds, help="connection seconds before sending a bad frame")
    args = parser.parse_args()
    if not args.speed:
        parser.error("--speed must be greater than zero")
    try:
        replay = Replay.load(args.log, args.speed, args.fault_at)
        with ReplayServer(args.port, replay, args.kill_stream_at, args.garbage_at) as server:
            print(f"REPLAY: {args.log.name} at http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, OverflowError) as error:
        print(f"mock_lnbridge: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
