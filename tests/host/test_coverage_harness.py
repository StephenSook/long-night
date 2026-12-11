"""tests/guest/coverage.py judges each arm with the checker's own function."""
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]


def load_harness():
    spec = importlib.util.spec_from_file_location("coverage_harness", ROOT / "tests/guest/coverage.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CoverageHarnessTest(unittest.TestCase):
    def setUp(self):
        self.harness = load_harness()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cov = Path(directory.name)
        self.lib = ROOT / "build-qnx/libwarp/libwarp.so"
        self.mutant = ROOT / "build-qnx/libwarp/mutants/libwarp-no-clock_gettime.so"

    def arm(self, kind, stdout, returncode):
        result = subprocess.CompletedProcess(["guest"], returncode, stdout=stdout, stderr="")
        lib = self.lib if kind == "green" else self.mutant
        with mock.patch.object(self.harness, "guest", return_value=result), \
                mock.patch.object(self.harness, "sha", return_value="c" * 64), \
                mock.patch.object(self.harness, "COV", self.cov):
            out, ok = self.harness.run_case("/tmp/ln/x.so", lib, "clock_gettime", kind, "d" * 40)
        return ok, out.read_text()

    def test_a_clean_arm_is_accepted(self):
        self.assertTrue(self.arm("green", "PASS clock_gettime\nwraptest exit 0\n", 0)[0])
        self.assertTrue(self.arm("red", "FAIL clock_gettime: monotonic 2.0\nwraptest exit 1\n", 0)[0])

    def test_a_failed_guest_command_is_not_accepted(self):
        ok, text = self.arm("green", "PASS clock_gettime\nwraptest exit 0\n", 124)
        self.assertFalse(ok)
        self.assertIn("verdict: NOT as expected (guest exit ['124']", text)
        self.assertFalse(self.arm("red", "FAIL clock_gettime: x\nwraptest exit 1\n", 124)[0])

    def test_an_arm_needs_exactly_one_status_and_one_exit_line(self):
        for stdout in ("PASS clock_gettime\nPASS clock_gettime\nwraptest exit 0\n",
                       "PASS clock_gettime\nwraptest exit 0\nwraptest exit 0\n",
                       "PASS clock_gettime\n",
                       "PASS clock_gettime\nFAIL clock_gettime: x\nwraptest exit 0\n"):
            with self.subTest(stdout=stdout):
                self.assertFalse(self.arm("green", stdout, 0)[0])


if __name__ == "__main__":
    unittest.main()
