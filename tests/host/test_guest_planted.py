"""Host checks of the planted guest drivers."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "guest"))

import planted_mp as mp  # noqa: E402
import planted_run as run  # noqa: E402


class LaunchTest(unittest.TestCase):
    def test_no_upload_after_failed_mkdir(self):
        with mock.patch.object(run, "sha256", return_value="hash"), \
                mock.patch.object(run, "guest", return_value=SimpleNamespace(returncode=1)) as guest:
            with self.assertRaisesRegex(SystemExit, "/tmp/ln"):
                run.run_planted("program", "scenario")
            guest.assert_called_once_with("run", "--timeout", "30", "--", "mkdir -p /tmp/ln")

    def test_busy_guest_has_no_log_to_pull(self):
        def guest(op, *args, **kwargs):
            self.assertNotEqual(op, "pull")
            rc = 90 if "exit 90" in args[-1] else 0
            return SimpleNamespace(returncode=rc, stdout="QNX guest")

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(run, "sha256", return_value="hash"), \
                mock.patch.object(run, "git", return_value="commit"), \
                mock.patch.object(run, "qemu_command", return_value="qemu"), \
                mock.patch.object(run, "guest", side_effect=guest):
            with self.assertRaisesRegex(SystemExit, "90"):
                run.run_planted("program", "scenario", out_dir=Path(tmp))

    def test_exitvoid_stops_before_pull(self):
        with mock.patch.object(mp, "push_folder"), mock.patch.object(mp, "push_header"), \
                mock.patch.object(mp, "header"), mock.patch.object(mp, "pull_log", side_effect=AssertionError), \
                mock.patch.object(mp, "guest", return_value=SimpleNamespace(returncode=90)):
            with self.assertRaisesRegex(SystemExit, "90"):
                mp.main(["exitvoid"])

    def test_ties_stops_before_pull(self):
        with mock.patch.object(mp, "push_folder"), mock.patch.object(mp, "push_header"), \
                mock.patch.object(mp, "header"), mock.patch.object(mp, "pull_log", side_effect=AssertionError), \
                mock.patch.object(mp, "guest", side_effect=[SimpleNamespace(returncode=0), SimpleNamespace(returncode=90)]):
            with self.assertRaisesRegex(SystemExit, "90"):
                mp.main(["ties"])
