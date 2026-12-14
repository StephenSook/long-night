"""engine/lnbridge built with the host compiler and driven over HTTP.

lnbridge is QNX code, but everything it does apart from the CPU runmask and
the scheduling class is POSIX, so it also builds on Linux and macOS (the QNX
calls sit behind __QNXNTO__). These tests start it on a free port against a
temporary bench folder and check how it answers. Under CI a missing compiler
is a failure, never a skip.
"""
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from multiprocessing import shared_memory
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "engine" / "lnbridge" / "main.cpp"
PAGE = struct.Struct("<IIQQQQII")  # engine/include/ln_breath.h, version 2
MAGIC, VERSION = 0x52424E4C, 2


def compiler():
    for name in ("c++", "g++", "clang++"):
        path = shutil.which(name)
        if path:
            return path
    return None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BridgeTestCase(unittest.TestCase):
    binary: Path

    @classmethod
    def setUpClass(cls):
        cxx = compiler()
        if cxx is None:
            if os.environ.get("CI"):
                raise AssertionError("no C++ compiler on the CI runner; lnbridge's host tests cannot be skipped")
            raise unittest.SkipTest("no C++ compiler")
        cls.build = tempfile.TemporaryDirectory()
        cls.binary = Path(cls.build.name) / "lnbridge"
        built = subprocess.run([cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-o", str(cls.binary),
                                str(SOURCE)], capture_output=True, text=True)
        if built.returncode != 0:
            raise AssertionError(f"lnbridge did not build on the host:\n{built.stderr}")

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.bench = Path(self.dir.name)
        self.port = free_port()
        self.prefix = f"/lnt{os.getpid() % 100000}{self.port % 1000}"

    def start(self, *extra):
        self.err = self.bench / "lnbridge.err"
        with self.err.open("w") as err:
            # The stand-in twins are sleep processes.
            self.proc = subprocess.Popen([str(self.binary), "--bench", str(self.bench), "--port", str(self.port),
                                          "--shm-prefix", self.prefix, "--twin-exe", "sleep", *extra], stderr=err)
        self.addCleanup(self.stop)
        for _ in range(100):
            if "lnbridge: ready" in self.err.read_text():
                return
            self.assertIsNone(self.proc.poll(), self.err.read_text())
            time.sleep(0.05)
        self.fail("lnbridge never said ready")

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=5)

    def connect(self):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(s.close)
        return s

    def sleeper(self):
        proc = subprocess.Popen(["sleep", "30"])
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        return proc

    def open_stream(self):
        s = self.connect()
        s.sendall(b"GET /events HTTP/1.1\r\n\r\n")
        return s

    @staticmethod
    def read_for(s, seconds):
        """Every SSE frame that arrives on s within seconds, as (event, data)."""
        s.settimeout(0.2)
        data, end = b"", time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                chunk = s.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                break
            data += chunk
        out = []
        for block in data.split(b"\r\n\r\n", 1)[-1].decode().split("\n\n"):
            lines = block.strip().splitlines()
            if len(lines) == 2:
                out.append((lines[0][7:], json.loads(lines[1][6:])))
        return out

    def frames(self, seconds):
        s = self.open_stream()
        out = self.read_for(s, seconds)
        s.close()
        return out

    def exchange(self, request: bytes) -> bytes:
        s = self.connect()
        s.sendall(request)
        data = b""
        while chunk := s.recv(4096):
            data += chunk
        return data


class HttpTest(BridgeTestCase):
    def test_a_well_formed_snapshot_request_gets_200(self):
        self.start()
        reply = self.exchange(b"GET /snapshot.json HTTP/1.1\r\nHost: x\r\n\r\n")
        self.assertTrue(reply.startswith(b"HTTP/1.1 200 OK\r\n"), reply[:80])
        body = json.loads(reply.split(b"\r\n\r\n", 1)[1])
        self.assertEqual(body["v"], 1)

    def test_a_malformed_request_line_gets_400(self):
        self.start()
        for request in (b"GET /snapshot.json bogus\r\n\r\n", b"GET /snapshot.json\r\n\r\n",
                        b"POST /snapshot.json HTTP/1.1\r\n\r\n", b"GET  HTTP/1.1\r\n\r\n"):
            with self.subTest(request=request):
                self.assertTrue(self.exchange(request).startswith(b"HTTP/1.1 400 "))

    def test_an_unknown_path_gets_404(self):
        self.start()
        self.assertTrue(self.exchange(b"GET /other HTTP/1.1\r\n\r\n").startswith(b"HTTP/1.1 404 "))

    def test_a_client_that_never_finishes_its_request_is_closed(self):
        self.start("--request-deadline-ms", "300")
        s = self.connect()
        s.sendall(b"GET /snapshot.json HT")
        s.settimeout(3)
        start = time.monotonic()
        self.assertEqual(s.recv(4096), b"")  # closed, nothing sent
        self.assertLess(time.monotonic() - start, 2.5)

    def test_a_header_line_without_a_colon_gets_400(self):
        self.start()
        reply = self.exchange(b"GET /snapshot.json HTTP/1.0\r\nnot a header\r\n\r\n")
        self.assertTrue(reply.startswith(b"HTTP/1.1 400 "), reply[:60])

    def slow_date(self, seconds):
        script = self.bench / "slow-date.sh"
        script.write_text(f"#!/bin/sh\nsleep {seconds}\necho Fri Dec 11 00:00:00 UTC 2026\n")
        script.chmod(0o755)
        return str(script)

    def test_a_slow_date_command_never_blocks_the_stream(self):
        self.start("--date-command", self.slow_date(3))
        start = time.monotonic()
        reply = self.exchange(b"GET /snapshot.json HTTP/1.1\r\n\r\n")
        self.assertTrue(reply.startswith(b"HTTP/1.1 200 "))
        self.assertLess(time.monotonic() - start, 1.5)

    def test_a_stuck_date_helper_and_its_children_never_hold_the_port(self):
        # The helper starts a long sleep of its own and never finishes. On the
        # timeout the whole group is killed, and no helper ever held the
        # bridge's sockets, so a new bridge can bind the same port at once.
        marker = f"30.{self.port}"
        helper = self.bench / "stuck-date.sh"
        helper.write_text(f"#!/bin/sh\nsleep {marker} &\nsleep {marker}\n")
        helper.chmod(0o755)
        self.start("--date-command", str(helper))
        lookup = ["pgrep", "-f", f"(^|/)sleep 30[.]{self.port}$"]
        time.sleep(0.5)
        started = subprocess.run(lookup, capture_output=True, text=True)
        time.sleep(2.5)  # past the 2 s limit
        left = subprocess.run(lookup, capture_output=True, text=True)
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertTrue(started.stdout.split(), "the helper never started its child")
        self.assertEqual(left.returncode, 1, left.stderr or left.stdout)
        self.assertEqual(left.stdout.split(), [], "the helper's own child outlived the timeout")
        self.stop()
        self.start()  # the same port, straight away
        self.assertTrue(self.exchange(b"GET /snapshot.json HTTP/1.1\r\n\r\n").startswith(b"HTTP/1.1 200 "))

    def test_a_request_past_its_deadline_is_not_answered(self):
        self.start("--request-deadline-ms", "300", "--date-command", self.slow_date(1))
        s = self.connect()
        s.sendall(b"GET /snapshot.json HTTP/1.1\r\n")
        time.sleep(0.6)
        try:
            s.sendall(b"\r\n")
            s.settimeout(3)
            reply = s.recv(4096)
        except (ConnectionResetError, BrokenPipeError):
            reply = b""
        self.assertFalse(reply.startswith(b"HTTP/1.1 200"), reply[:60])

    def test_clients_beyond_the_cap_are_turned_away(self):
        self.start("--max-clients", "3", "--request-deadline-ms", "5000")
        held = [self.connect() for _ in range(3)]
        time.sleep(0.3)
        reply = self.exchange(b"GET /snapshot.json HTTP/1.1\r\n\r\n")
        self.assertTrue(reply.startswith(b"HTTP/1.1 503 "), reply[:80])
        for s in held:
            s.close()
        time.sleep(0.3)
        self.assertTrue(self.exchange(b"GET /snapshot.json HTTP/1.1\r\n\r\n").startswith(b"HTTP/1.1 200 "))


class Writer:
    """A stand-in for ventd's breath writer: one shared-memory page, one pid."""

    def __init__(self, name, pid, token, size=PAGE.size):
        self.shm = shared_memory.SharedMemory(name=name, create=True, size=size)
        self.pid, self.token, self.seq, self.gen = pid, token, 0, 2
        self.stopped = threading.Event()
        if size >= PAGE.size:
            self.write()
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()

    def write(self):
        PAGE.pack_into(self.shm.buf, 0, MAGIC, VERSION, self.token, self.gen, self.seq, self.seq * 100,
                       500000, self.pid)

    def run(self):
        while not self.stopped.wait(0.05):
            self.gen += 1
            PAGE.pack_into(self.shm.buf, 0, MAGIC, VERSION, self.token, self.gen, self.seq, self.seq * 100,
                           500000, self.pid)
            self.seq += 1
            self.gen += 1
            self.write()

    def close(self):
        self.stopped.set()
        if hasattr(self, "thread"):
            self.thread.join()
        self.shm.close()
        self.shm.unlink()


class BreathTest(BridgeTestCase):
    def test_a_recreated_breath_page_is_picked_up(self):
        first = self.sleeper()
        (self.bench / "rt.starts").write_text(f"{first.pid}\n")
        writer = Writer(self.prefix[1:] + "-rt", first.pid, 1)
        self.start()
        seen = [d for e, d in self.frames(1.0) if e == "breath" and d["twin"] == "rt"]
        self.assertTrue(seen, "no breath from the first writer")
        # The writer restarts: a new process, a new object under the same name.
        writer.close()
        second = self.sleeper()
        (self.bench / "rt.starts").write_text(f"{first.pid}\n{second.pid}\n")
        first.kill()
        writer = Writer(self.prefix[1:] + "-rt", second.pid, 2)
        self.addCleanup(writer.close)
        later = [d for e, d in self.frames(1.5) if e == "breath" and d["twin"] == "rt"]
        self.assertTrue(later, "the bridge kept the old object and never read the new writer")

    def test_a_reused_pid_with_a_new_object_is_read(self):
        proc = self.sleeper()
        (self.bench / "rt.starts").write_text(f"{proc.pid}\n")
        first = Writer(self.prefix[1:] + "-rt", proc.pid, 1)
        first.seq = 1000
        self.start()
        s = self.open_stream()
        before = [d["seq"] for e, d in self.read_for(s, 0.8) if e == "breath"]
        self.assertTrue(before and min(before) >= 1000, before)
        first.close()
        second = Writer(self.prefix[1:] + "-rt", proc.pid, 2)  # same pid, a new lifetime
        self.addCleanup(second.close)
        after = [d["seq"] for e, d in self.read_for(s, 1.2) if e == "breath"]
        self.assertTrue(after and min(after) < 1000, after)

    def test_a_page_smaller_than_the_layout_is_not_read(self):
        proc = self.sleeper()
        (self.bench / "aged.starts").write_text(f"{proc.pid}\n")
        small = Writer(self.prefix[1:] + "-aged", proc.pid, 1, size=8)
        self.addCleanup(small.close)
        self.start()
        frames = self.frames(0.8)
        self.assertFalse([d for e, d in frames if e == "breath"])
        self.assertIsNone(self.proc.poll(), "lnbridge died on a short page")


class OrderTest(BridgeTestCase):
    def test_the_fault_goes_out_before_the_aged_copy_stops(self):
        # The aged copy exits before its warpd log shows the fail line. The bridge
        # must hold STOPPED until the log settles, so the fault always comes first.
        proc = self.sleeper()
        log = self.bench / "bench-aged-1-X.jsonl"
        log.write_text('{"type":"header"}\n')
        (self.bench / "aged.logs").write_text(f"{log}\n")
        (self.bench / "aged.starts").write_text(f"{proc.pid}\n")
        self.start()
        s = self.open_stream()
        time.sleep(0.5)
        proc.kill()
        proc.wait()
        time.sleep(0.5)  # the bridge has looked several times with no fail line yet
        with log.open("a") as f:
            f.write('{"detail":{"reason":"table"},"kind":"fail","member":0,"seq":1,"tid":0,"type":"event",'
                    '"vns":14745600000000000}\n{"events":2,"failure_vns":14745600000000000,"type":"result"}\n')
        events = self.read_for(s, 1.5)
        order = [e if e != "twin" else d["state"] for e, d in events if e in ("fault", "twin") and
                 (e == "fault" or d["twin"] == "aged")]
        self.assertIn("fault", order)
        self.assertIn("STOPPED", order)
        self.assertLess(order.index("fault"), order.index("STOPPED"), order)

    def test_a_new_client_gets_the_fault_before_the_stopped_twin(self):
        proc = self.sleeper()
        log = self.bench / "bench-aged-1-X.jsonl"
        log.write_text('{"type":"header"}\n{"detail":{"reason":"table"},"kind":"fail","member":0,"seq":1,"tid":0,'
                       '"type":"event","vns":14745600000000000}\n{"type":"result"}\n')
        (self.bench / "aged.logs").write_text(f"{log}\n")
        (self.bench / "aged.starts").write_text(f"{proc.pid}\n")
        self.start()
        time.sleep(0.4)
        proc.kill()
        proc.wait()
        time.sleep(0.6)  # the bridge has the fault and the aged copy STOPPED
        order = [e if e != "twin" else d["state"] for e, d in self.frames(0.5)
                 if e == "fault" or (e == "twin" and d["twin"] == "aged")]
        self.assertEqual(order[:2], ["fault", "STOPPED"], order)

    def test_a_restart_waits_for_the_fault_line(self):
        first = self.sleeper()
        log1 = self.bench / "bench-aged-1-X.jsonl"
        log1.write_text('{"type":"header"}\n')
        (self.bench / "aged.logs").write_text(f"{log1}\n")
        (self.bench / "aged.starts").write_text(f"{first.pid}\n")
        self.start()
        s = self.open_stream()
        time.sleep(0.4)
        # The aged copy exits and its replacement starts before the fail line lands.
        first.kill()
        first.wait()
        second = self.sleeper()
        log2 = self.bench / "bench-aged-2-X.jsonl"
        log2.write_text('{"type":"header"}\n')
        (self.bench / "aged.logs").write_text(f"{log1}\n{log2}\n")
        (self.bench / "aged.starts").write_text(f"{first.pid}\n{second.pid}\n")
        time.sleep(0.5)
        with log1.open("a") as f:
            f.write('{"detail":{"reason":"table"},"kind":"fail","member":0,"seq":1,"tid":0,"type":"event",'
                    '"vns":14745600000000000}\n{"type":"result"}\n')
        order = [e if e != "twin" else f'{d["state"]} {d["restarts"]}' for e, d in self.read_for(s, 1.5)
                 if e == "fault" or (e == "twin" and d["twin"] == "aged")]
        self.assertIn("fault", order)
        self.assertLess(order.index("fault"), order.index("STOPPED 0"), order)
        self.assertLess(order.index("fault"), order.index("ALIVE 1"), order)

    def test_a_restart_before_its_new_log_is_listed_still_waits_for_the_fault(self):
        # The replacement start is visible while only the first run's log is
        # listed, and that log has no fail line yet.
        first = self.sleeper()
        log1 = self.bench / "bench-aged-1-X.jsonl"
        log1.write_text('{"type":"header"}\n')
        (self.bench / "aged.logs").write_text(f"{log1}\n")
        (self.bench / "aged.starts").write_text(f"{first.pid}\n")
        self.start()
        s = self.open_stream()
        time.sleep(0.4)
        first.kill()
        first.wait()
        second = self.sleeper()
        (self.bench / "aged.starts").write_text(f"{first.pid}\n{second.pid}\n")
        time.sleep(0.5)
        with log1.open("a") as f:
            f.write('{"detail":{"reason":"table"},"kind":"fail","member":0,"seq":1,"tid":0,"type":"event",'
                    '"vns":14745600000000000}\n{"type":"result"}\n')
        order = [e if e != "twin" else f'{d["state"]} {d["restarts"]}' for e, d in self.read_for(s, 1.5)
                 if e == "fault" or (e == "twin" and d["twin"] == "aged")]
        self.assertIn("fault", order)
        self.assertLess(order.index("fault"), order.index("STOPPED 0"), order)

    def test_a_new_client_sees_stopped_while_the_replacement_has_not_started_yet(self):
        # SLM's start script has recorded its pid but has not become the program yet.
        # A client that joins now must be told what the others were: STOPPED.
        first = self.sleeper()
        (self.bench / "rt.starts").write_text(f"{first.pid}\n")
        self.start()
        alive = [d for e, d in self.frames(1.0) if e == "twin" and d["twin"] == "rt"]
        self.assertEqual([(d["state"], d["pid"]) for d in alive], [("ALIVE", first.pid)])
        # The first copy is still running when the new pid is recorded, so the
        # bridge can only learn of the end from the replacement itself.
        launcher = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(lambda: (launcher.kill(), launcher.wait()))
        (self.bench / "rt.starts").write_text(f"{first.pid}\n{launcher.pid}\n")
        time.sleep(0.6)
        first.kill()
        first.wait()
        joined = [d for e, d in self.frames(1.0) if e == "twin" and d["twin"] == "rt"]
        self.assertEqual([(d["state"], d["pid"]) for d in joined], [("STOPPED", first.pid)])

    def test_stopped_is_not_held_for_ever(self):
        # With no log at all the aged copy's exit is reported anyway.
        proc = self.sleeper()
        (self.bench / "aged.starts").write_text(f"{proc.pid}\n")
        log = self.bench / "bench-aged-1-X.jsonl"
        log.write_text('{"type":"header"}\n')
        (self.bench / "aged.logs").write_text(f"{log}\n")
        self.start()
        proc.kill()
        proc.wait()
        stopped = [d for e, d in self.frames(4.0) if e == "twin" and d["twin"] == "aged" and d["state"] == "STOPPED"]
        self.assertTrue(stopped)


class WatchdogTest(BridgeTestCase):
    def beat(self, seq, pid, period_ms):
        tmp = self.bench / "lnwatch.beat.tmp"
        tmp.write_text(f"{seq} 0 {pid} {period_ms}\n")
        tmp.replace(self.bench / "lnwatch.beat")

    def test_a_beat_file_that_never_changes_is_never_up(self):
        # A stopped but live watchdog leaves an old beat file; a bridge that
        # starts then must not call it UP.
        proc = self.sleeper()
        self.beat(7, proc.pid, 100)
        self.start()
        states = [d["state"] for e, d in self.frames(1.5) if e == "watchdog"]
        self.assertEqual(states, ["DOWN"], states)

    def test_the_stale_limit_follows_the_watchdog_period(self):
        # A watchdog beating every 1.2 s (period 600 ms, late but alive) is UP
        # throughout; a fixed 1 s limit would flap it DOWN between beats. When
        # the beats stop it goes DOWN.
        proc = self.sleeper()
        self.beat(1, proc.pid, 600)
        self.start()
        s = self.open_stream()
        for seq in range(2, 5):
            time.sleep(1.2)
            self.beat(seq, proc.pid, 600)
        states = [d["state"] for e, d in self.read_for(s, 0.3) if e == "watchdog"]
        # DOWN until the first beat is seen to change, then UP throughout.
        self.assertEqual(states, ["DOWN", "UP"], states)
        later = [d["state"] for e, d in self.read_for(s, 3.0) if e == "watchdog"]
        self.assertEqual(later, ["DOWN"], later)


class ExeTest(BridgeTestCase):
    def test_no_alive_frame_carries_the_launcher_hash(self):
        # A start script records its own pid, then execs the program. The bridge
        # sends no ALIVE frame until the pid runs the program it expects.
        sleep = os.path.realpath(shutil.which("sleep"))
        usable = False
        if Path("/proc/self/exe").exists():
            probe = subprocess.Popen(["sleep", "5"])
            time.sleep(0.2)
            usable = os.path.realpath(f"/proc/{probe.pid}/exe") == sleep
            probe.kill()
            probe.wait()
        if not usable:
            if os.environ.get("CI"):
                raise AssertionError("this test needs a native Linux /proc/<pid>/exe, which CI has")
            self.skipTest("no native /proc/<pid>/exe on this host")
        import hashlib
        want = hashlib.sha256(Path(sleep).read_bytes()).hexdigest()[:12]
        proc = subprocess.Popen(["sh", "-c", "sleep 0.8; exec sleep 30"])
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        (self.bench / "rt.starts").write_text(f"{proc.pid}\n")
        self.start()
        twins = [d for e, d in self.frames(2.0) if e == "twin" and d["twin"] == "rt"]
        self.assertTrue(twins)
        self.assertEqual({d["exe_sha256"] for d in twins}, {want})
        self.assertEqual({d["pid"] for d in twins}, {proc.pid})

    def test_a_twin_may_run_any_program_in_the_list(self):
        # The aged copy restarts into ventd-fixed; the bridge reports it like ventd.
        proc = self.sleeper()
        (self.bench / "rt.starts").write_text(f"{proc.pid}\n")
        self.start("--twin-exe", "ventd,sleep")
        alive = [d for e, d in self.frames(1.0) if e == "twin" and d["twin"] == "rt" and d["state"] == "ALIVE"]
        self.assertTrue(alive)


DAY_NS = 86400 * 10**9
FAIL = ('{"detail":{"reason":"table"},"kind":"fail","member":0,"seq":9,"tid":0,"type":"event",'
        '"vns":14745600000000000}\n')
HASH = "ab" * 32


def table_used(day, seq):
    return (f'{{"detail":{{"capacity":4096,"used":{24 * day}}},"kind":"table_used","member":0,"seq":{seq},'
            f'"tid":0,"type":"event","vns":{day * DAY_NS}}}\n')


class CardTest(BridgeTestCase):
    """The live failure card: the run's event hash and the forecast made before the fault."""

    def helper(self, body, delay=0.0, hide_log=False):
        script = self.bench / "helper.py"
        script.write_text(f"import os, sys, time\ntime.sleep({delay})\n"
                          f"a = sys.argv\nlog = a[a.index('--log') + 1]\n"
                          f"open(log + '.args', 'w').write(' '.join(a[1:]))\n"
                          + ("os.rename(log, log + '.gone')\n" if hide_log else "")
                          + f"print({body!r})\n")
        return script

    def aged_log(self, *lines):
        log = self.bench / "bench-aged-1-X.jsonl"
        log.write_text('{"seed":7,"type":"header"}\n' + "".join(lines))
        (self.bench / "aged.logs").write_text(f"{log}\n")
        return log

    def test_the_fault_is_sent_again_with_the_runs_event_hash(self):
        log = self.aged_log(FAIL)
        self.start()
        s = self.open_stream()
        time.sleep(0.4)
        with log.open("a") as f:
            f.write(f'{{"events":9,"failure_vns":14745600000000000,"normalized_sha256":"{HASH}",'
                    '"outcome":"FAIL","type":"result"}\n')
        faults = [d for e, d in self.read_for(s, 1.0) if e == "fault"]
        self.assertEqual([d["receipt_sha256"] for d in faults], [None, HASH], faults)
        self.assertEqual(json.loads(self.exchange(b"GET /snapshot.json HTTP/1.1\r\n\r\n").split(b"\r\n\r\n", 1)[1])
                         ["fault"]["receipt_sha256"], HASH)

    def test_a_forecast_done_before_the_fault_goes_on_the_card(self):
        # The helper prints json.dumps(..., sort_keys=True): a space after each colon.
        helper = self.helper('{"high": 170.8, "label": "uncalibrated", "low": 170.5}')
        log = self.aged_log(table_used(10, 1), table_used(21, 2))
        self.start("--forecast-helper", str(helper), "--python", sys.executable)
        time.sleep(1.0)  # the helper ran on the log before any fail line
        with log.open("a") as f:
            f.write(FAIL)
        faults = [d for e, d in self.frames(1.0) if e == "fault"]
        self.assertEqual(faults[-1].get("forecast_interval"), [170.5, 170.8], faults)
        args = (self.bench / "bench-aged-1-X.jsonl.args").read_text().split()
        self.assertEqual(args[args.index("--cutoff-day") + 1], "20")
        self.assertEqual(args[args.index("--seed") + 1], "7")
        record = json.loads((self.bench / "forecast-bench-aged-1-X.json").read_text())
        self.assertTrue(record["on_fault_card"])
        self.assertFalse(record["fail_line_in_log_when_done"])

    def test_a_forecast_that_finishes_after_the_fault_stays_off_the_card(self):
        helper = self.helper('{"low":170.5,"high":170.8}', delay=1.2)
        log = self.aged_log(table_used(21, 1))
        self.start("--forecast-helper", str(helper), "--python", sys.executable)
        time.sleep(0.4)  # the helper is running
        with log.open("a") as f:
            f.write(FAIL)
        time.sleep(1.5)
        faults = [d for e, d in self.frames(0.5) if e == "fault"]
        self.assertTrue(faults)
        self.assertNotIn("forecast_interval", faults[-1])
        record = json.loads((self.bench / "forecast-bench-aged-1-X.json").read_text())
        self.assertFalse(record["on_fault_card"])
        self.assertTrue(record["fail_line_in_log_when_done"])

    def test_a_log_that_cannot_be_read_keeps_the_forecast_off_the_card(self):
        helper = self.helper('{"high": 170.8, "low": 170.5}', hide_log=True)
        log = self.aged_log(table_used(21, 1))
        self.start("--forecast-helper", str(helper), "--python", sys.executable)
        time.sleep(1.0)
        record = json.loads((self.bench / "forecast-bench-aged-1-X.json").read_text())
        self.assertFalse(record["log_read_to_end"])
        self.assertFalse(record["on_fault_card"])
        Path(str(log) + ".gone").rename(log)
        with log.open("a") as f:
            f.write(FAIL)
        faults = [d for e, d in self.frames(1.0) if e == "fault"]
        self.assertTrue(faults)
        self.assertNotIn("forecast_interval", faults[-1])

    def test_a_second_run_with_the_same_fault_gets_its_own_frame(self):
        footer = (f'{{"events":9,"failure_vns":14745600000000000,"normalized_sha256":"{HASH}",'
                  '"outcome":"FAIL_DETECTED","type":"result"}\n')
        self.aged_log(FAIL, footer)
        self.start()
        s = self.open_stream()
        time.sleep(0.4)
        second = self.bench / "bench-aged-2-X.jsonl"
        second.write_text('{"seed":7,"type":"header"}\n' + FAIL + footer)  # fail and footer in one read
        (self.bench / "aged.logs").write_text(f"{self.bench / 'bench-aged-1-X.jsonl'}\n{second}\n")
        faults = [d for e, d in self.read_for(s, 1.0) if e == "fault"]
        self.assertEqual(len(faults), 2, faults)  # the opening fault, then the second run's
        self.assertEqual(faults[0], faults[1])

    def test_two_runs_that_fail_in_one_read_each_get_a_frame(self):
        footer = (f'{{"events":9,"failure_vns":14745600000000000,"normalized_sha256":"{HASH}",'
                  '"outcome":"FAIL_DETECTED","type":"result"}\n')
        (self.bench / "aged.logs").write_text("")
        self.start()
        s = self.open_stream()
        time.sleep(0.4)
        logs = []
        for n in (1, 2):
            log = self.bench / f"bench-aged-{n}-X.jsonl"
            log.write_text('{"seed":7,"type":"header"}\n' + FAIL + footer)
            logs.append(log)
        (self.bench / "aged.logs").write_text("".join(f"{log}\n" for log in logs))  # both at once
        faults = [d for e, d in self.read_for(s, 1.0) if e == "fault"]
        self.assertEqual(len(faults), 2, faults)

    def test_no_forecast_before_the_cutoff_day(self):
        helper = self.helper('{"low":1,"high":2}')
        self.aged_log(table_used(19, 1))
        self.start("--forecast-helper", str(helper), "--python", sys.executable)
        time.sleep(1.0)
        self.assertFalse((self.bench / "forecast-bench-aged-1-X.json").exists())


class SwapTest(BridgeTestCase):
    """POST /swap-fixed, the F key: it runs warpctl swap-fixed and reports how it ended.

    It needs both the host's forward (the peer address) and the bench's
    secret token. Here the client is the host itself, 127.0.0.1; on the guest
    the host's forward arrives from 10.0.2.2, the default.
    """

    TOKEN = "5f" * 32

    def token_file(self, mode=0o600, token=TOKEN):
        path = self.bench / "swap.key"
        path.write_text(token + "\n")
        path.chmod(mode)
        return path

    def start(self, *extra, peer="127.0.0.1", mode=0o600):
        super().start("--swap-peer", peer, "--swap-token-file", str(self.token_file(mode)), *extra)

    def warpctl(self, status, delay=0.0):
        ctl = self.bench / "warpctl"
        ctl.write_text(f"#!/bin/sh\nsleep {delay}\necho \"$@\" >> {self.bench}/warpctl.calls\n"
                       f"echo 'warpctl: recorded'\nexit {status}\n")
        ctl.chmod(0o755)
        return ctl

    def post(self, *headers, token=TOKEN):
        if token is not None:
            headers = (f"X-Swap-Token: {token}", *headers)
        raw = self.exchange(b"POST /swap-fixed HTTP/1.1\r\n" + b"".join(h.encode() + b"\r\n" for h in headers)
                            + b"\r\n")
        head, _, body = raw.partition(b"\r\n\r\n")
        return head.split(b" ")[1].decode(), json.loads(body) if body else None

    def calls(self):
        f = self.bench / "warpctl.calls"
        return f.read_text().splitlines() if f.exists() else []

    def test_a_recorded_swap_is_200_and_runs_warpctl_swap_fixed(self):
        self.start("--warpctl", str(self.warpctl(0)))
        status, body = self.post("Content-Length: 0")
        self.assertEqual(status, "200")
        self.assertEqual((body["swap"], body["warpctl_exit"], body["message"]), ("fixed", 0, "warpctl: recorded"))
        self.assertEqual(self.calls(), ["swap-fixed"])

    def test_no_token_or_a_wrong_token_is_refused(self):
        self.start("--warpctl", str(self.warpctl(0)))
        self.assertEqual(self.post(token=None)[0], "403")
        self.assertEqual(self.post(token="5f" * 31 + "5e")[0], "403")
        self.assertEqual(self.post(token=self.TOKEN[:-2])[0], "403")
        self.assertEqual(self.calls(), [])

    def test_the_right_token_from_inside_the_guest_is_refused(self):
        self.start("--warpctl", str(self.warpctl(0)), peer="10.0.2.2")  # this client is 127.0.0.1
        status, body = self.post()
        self.assertEqual(status, "403")
        self.assertIn("forward", body["error"])
        self.assertEqual(self.calls(), [])

    def test_a_token_file_others_can_read_is_not_loaded(self):
        self.start("--warpctl", str(self.warpctl(0)), mode=0o644)
        self.assertEqual(self.post()[0], "403")
        self.assertIn("swap token NOT loaded", self.err.read_text())
        self.assertEqual(self.calls(), [])

    def test_a_refusal_and_a_missing_warpd_are_reported(self):
        self.start("--warpctl", str(self.warpctl(1)))
        self.assertEqual(self.post()[0], "409")
        self.stop()
        self.start("--warpctl", str(self.warpctl(86)))
        self.assertEqual(self.post()[0], "503")

    def test_the_reason_warpctl_gives_on_stderr_reaches_the_answer(self):
        # warpctl writes a refusal to stderr, as engine/warpctl/warpctl.c does.
        ctl = self.warpctl(1)
        reason = "warpctl: warpd refused the swap to the fixed build: Not supported"
        ctl.write_text(f"#!/bin/sh\necho '{reason}' >&2\nexit 1\n")
        self.start("--warpctl", str(ctl))
        status, body = self.post()
        self.assertEqual((status, body["warpctl_exit"], body["message"]), ("409", 1, reason))

    def test_only_this_mac_may_press_f_from_a_browser(self):
        self.start("--warpctl", str(self.warpctl(0)))
        for origin in ("https://evil.example", "http://127.0.0.1.evil.example", "http://localhost:80x",
                       "https://long-night-web.vercel.app"):
            self.assertEqual(self.post(f"Origin: {origin}")[0], "403", origin)
        self.assertEqual(self.calls(), [])
        for origin in ("http://127.0.0.1:5173", "http://localhost"):
            self.assertEqual(self.post(f"Origin: {origin}")[0], "200", origin)
        self.assertEqual(len(self.calls()), 2)

    def preflight(self, origin, method="POST", asked="x-swap-token"):
        """A browser's CORS preflight for POST /swap-fixed: (status, headers in lower case)."""
        lines = ([f"Origin: {origin}"] if origin else []) + [f"Access-Control-Request-Method: {method}",
                                                              f"Access-Control-Request-Headers: {asked}"]
        raw = self.exchange(b"OPTIONS /swap-fixed HTTP/1.1\r\n" + b"".join(h.encode() + b"\r\n" for h in lines)
                            + b"\r\n")
        head = raw.partition(b"\r\n\r\n")[0].decode().split("\r\n")
        fields = {}
        for line in head[1:]:
            name, _, value = line.partition(":")
            fields[name.strip().lower()] = value.strip()
        return head[0].split(" ")[1], fields

    def test_a_page_on_this_mac_is_answered_before_it_presses_f(self):
        # A fetch() with the token header sends this preflight first; without a
        # 2xx answer naming the page and the header, the browser never sends F.
        self.start("--warpctl", str(self.warpctl(0)))
        for origin in ("http://127.0.0.1:5173", "http://localhost:4173", "http://localhost"):
            with self.subTest(origin=origin):
                status, fields = self.preflight(origin)
                self.assertEqual(status, "204")
                self.assertEqual(fields.get("access-control-allow-origin"), origin)
                self.assertEqual(fields.get("access-control-allow-methods"), "POST")
                self.assertEqual(fields.get("access-control-allow-headers", "").lower(), "x-swap-token")
                self.assertEqual(fields.get("vary"), "Origin")
        self.assertEqual(self.calls(), [], "a preflight never runs warpctl")

    def test_a_preflight_from_any_other_page_gets_no_cors_answer(self):
        self.start("--warpctl", str(self.warpctl(0)))
        for origin in ("https://evil.example", "http://127.0.0.1.evil.example", "http://localhost:80x",
                       "https://long-night-web.vercel.app", "null", None):
            with self.subTest(origin=origin):
                status, fields = self.preflight(origin)
                self.assertEqual(status, "403")
                self.assertNotIn("access-control-allow-origin", fields)
        status, fields = self.preflight("http://localhost:4173", method="GET")
        self.assertEqual(status, "403")
        self.assertNotIn("access-control-allow-origin", fields)
        self.assertEqual(self.calls(), [])

    def test_a_preflight_from_inside_the_guest_gets_no_cors_answer(self):
        self.start("--warpctl", str(self.warpctl(0)), peer="10.0.2.2")  # this client is 127.0.0.1
        status, fields = self.preflight("http://localhost:4173")
        self.assertEqual(status, "403")
        self.assertNotIn("access-control-allow-origin", fields)

    def test_options_on_any_other_path_is_still_malformed(self):
        self.start("--warpctl", str(self.warpctl(0)))
        reply = self.exchange(b"OPTIONS /events HTTP/1.1\r\nOrigin: http://localhost:4173\r\n\r\n")
        self.assertTrue(reply.startswith(b"HTTP/1.1 400 "), reply[:40])

    def test_a_request_with_a_body_is_refused(self):
        self.start("--warpctl", str(self.warpctl(0)))
        self.assertEqual(self.post("Content-Length: 4")[0], "400")
        self.assertEqual(self.calls(), [])

    def test_get_is_not_a_swap(self):
        self.start("--warpctl", str(self.warpctl(0)))
        self.assertTrue(self.exchange(b"GET /swap-fixed HTTP/1.1\r\n\r\n").startswith(b"HTTP/1.1 404 "))
        self.assertEqual(self.calls(), [])

    def test_the_stream_keeps_flowing_while_warpctl_runs(self):
        self.start("--warpctl", str(self.warpctl(0, delay=1.5)))
        s = self.open_stream()
        self.read_for(s, 0.3)
        answer = {}
        poster = threading.Thread(target=lambda: answer.update(status=self.post()[0]))
        poster.start()
        beats = [e for e, _ in self.read_for(s, 1.2) if e == "heartbeat"]
        poster.join(timeout=5)
        self.assertGreaterEqual(len(beats), 2, "the stream stalled while warpctl ran")
        self.assertEqual(answer.get("status"), "200")


if __name__ == "__main__":
    unittest.main()
