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
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "engine" / "lnbridge" / "main.cpp"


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
            self.proc = subprocess.Popen([str(self.binary), "--bench", str(self.bench), "--port", str(self.port),
                                          "--shm-prefix", self.prefix, *extra], stderr=err)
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


if __name__ == "__main__":
    unittest.main()
