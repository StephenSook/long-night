"""Run the serial driver against a local shell without a guest."""
import contextlib
import io
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools import guest  # noqa: E402


class ConfigTest(unittest.TestCase):
    def test_exported_socket_wins_and_other_defaults_survive(self):
        values = 'export QNX_GUEST_SOCK="file.sock"\nQNX_GUEST_HTTP_PORT=8091\n'
        with mock.patch.dict(os.environ, {"QNX_GUEST_SOCK": "env.sock"}, clear=True), \
                mock.patch.object(Path, "exists", return_value=True), \
                mock.patch.object(Path, "read_text", return_value=values):
            config = guest.effective_config()
            self.assertEqual(config["QNX_GUEST_SOCK"], "env.sock")
            self.assertEqual(config["QNX_GUEST_HTTP_PORT"], "8091")
            with mock.patch.object(guest, "login", return_value=0) as login:
                self.assertEqual(guest.main(["login"]), 0)
                login.assert_called_once_with(config["QNX_GUEST_SOCK"])


class SerialTest(unittest.TestCase):
    def shell(self, command, *, drop=False, noisy=False):
        sock = mock.Mock()
        now = 0
        output = None

        def send(data):
            nonlocal output
            if data != b"\x03":
                script = data.decode().rstrip("\r")
                output = subprocess.run(["sh", "-c", script], capture_output=True).stdout

        def receive(size):
            nonlocal output, now
            if output is None:
                if noisy and now < 10:
                    now += 0.1
                    return b"background\n"
                raise guest.socket.timeout()
            chunk, output = output, b""
            return b"" if drop else chunk

        sock.sendall.side_effect = send
        sock.recv.side_effect = receive
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(guest, "effective_config", return_value={}), \
                mock.patch.object(guest, "console_lock", return_value=contextlib.nullcontext()), \
                mock.patch.object(guest.socket, "socket", return_value=sock), \
                mock.patch.object(guest.time, "monotonic", side_effect=lambda: now), \
                mock.patch.object(guest.time, "sleep"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = guest.main(["--sock", __file__, "run", "--timeout", "1", "--", command])
        return rc, out.getvalue().rstrip("\n"), err.getvalue(), now

    def test_unterminated_output(self):
        self.assertEqual(self.shell("printf ok")[:3], (0, "ok", ""))

    def test_inline_exit(self):
        self.assertEqual(self.shell("exit 90")[:3], (90, "", ""))

    def test_completed_exit_124_is_not_a_timeout(self):
        self.assertEqual(self.shell("(exit 124)")[:3], (124, "", ""))
        rc, _, err, _ = self.shell("true", drop=True)
        self.assertEqual(rc, 124)
        self.assertIn("end marker", err)

    def test_continuous_console_output_cannot_starve_send(self):
        rc, out, _, elapsed = self.shell("echo done", noisy=True)
        self.assertLess(elapsed, 1)
        self.assertEqual((rc, out), (0, "done"))
