"""Run the serial driver against a local shell without a guest."""
import os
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
