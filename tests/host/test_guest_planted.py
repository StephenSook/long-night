"""Host checks of the planted guest drivers."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "guest"))

import planted_fixes as fixes  # noqa: E402
import planted_p5g as p5g  # noqa: E402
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

    def test_repeat_must_be_positive(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(p5g, "ROOT", Path(tmp)), \
                mock.patch.object(p5g, "built_problem", return_value=None), contextlib.redirect_stdout(io.StringIO()):
            for driver, case, count in [(mp, "pingpong", "0"), (mp, "plainpong", "-1"), (p5g, "register", "0"),
                                        (fixes, "pingpong", "0")]:
                with self.subTest(case=case):
                    self.assertEqual(driver.main([case, "--repeat", count]), 2)


class OrderTest(unittest.TestCase):
    def test_wrong_deadline_does_not_prove_wrong_order(self):
        events = [{"kind": "read", "detail": {"woke": True, "role": role}, "vns": second * mp.NS}
                  for role, second in [("a", 2), ("parker", 10)]]
        p = SimpleNamespace(log=None, stdout="member exit 0 a exit 0 b exit 0")
        with mock.patch.object(mp, "run_planted", return_value=p), \
                mock.patch.object(mp, "load", return_value=(events, {"outcome": "VOID"})), \
                mock.patch.object(mp, "warpd_voids", return_value=["ORDER VIOLATION"]), \
                mock.patch.object(mp, "verdict", return_value="VOID"), mock.patch.object(mp, "finish") as finish:
            for expected in (False, True):
                mp.one_pingpong("--hold --no-quiescence-check", "red", 1)
                self.assertEqual(all(ok for _, ok in finish.call_args.args[3]), expected)
                events.reverse()

    def test_old_engine_tally_counts_only_parker_first(self):
        p = SimpleNamespace(log=None, stdout="member exit 0 a exit 0 b exit 0")
        new = [("a", mp.NS), ("parker", 10 * mp.NS)]
        old = [("a", 2 * mp.NS), ("parker", 10 * mp.NS)]
        with mock.patch.object(fixes, "run_planted", return_value=p), \
                mock.patch.object(fixes, "load", return_value=([], {"outcome": "NO_FAILURE"})), \
                mock.patch.object(fixes, "verdict", return_value="NO_FAILURE"), \
                mock.patch.object(fixes, "finish", return_value=0), contextlib.redirect_stdout(io.StringIO()):
            for expected in (1, 0):
                with mock.patch.object(fixes, "pingpong_order", side_effect=[(old, False), (new, True)]):
                    self.assertEqual(fixes.main(["pingpong"]), expected)
                old.reverse()
