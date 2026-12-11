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
                mock.patch.object(self.harness, "sha", return_value="c" * 64):
            out, ok = self.harness.run_case("/tmp/ln/x.so", lib, "clock_gettime", kind, "d" * 40, self.cov)
        return ok, out.read_text()

    def test_a_clean_arm_is_accepted(self):
        self.assertTrue(self.arm("green", "PASS clock_gettime\nwraptest exit 0\n", 0)[0])
        self.assertTrue(self.arm("red", "FAIL clock_gettime: monotonic 2.0\nwraptest exit 1\n", 0)[0])

    def test_a_failed_guest_command_is_not_accepted(self):
        ok, text = self.arm("green", "PASS clock_gettime\nwraptest exit 0\n", 124)
        self.assertFalse(ok)
        self.assertIn("verdict: NOT as expected (guest exit ['124']", text)
        self.assertFalse(self.arm("red", "FAIL clock_gettime: x\nwraptest exit 1\n", 124)[0])

    def test_a_test_that_could_not_set_itself_up_is_not_a_red_run(self):
        ok, text = self.arm("red", "ERROR clock_gettime: pipe errno 12\nwraptest exit 2\n", 0)
        self.assertFalse(ok)
        self.assertIn("NOT as expected", text)

    def test_an_arm_needs_exactly_one_status_and_one_exit_line(self):
        for stdout in ("PASS clock_gettime\nPASS clock_gettime\nwraptest exit 0\n",
                       "PASS clock_gettime\nwraptest exit 0\nwraptest exit 0\n",
                       "PASS clock_gettime\n",
                       "PASS clock_gettime\nFAIL clock_gettime: x\nwraptest exit 0\n"):
            with self.subTest(stdout=stdout):
                self.assertFalse(self.arm("green", stdout, 0)[0])


class CoverageBuildRecordTest(unittest.TestCase):
    """coverage.py refuses binaries the build record does not tie to this commit."""

    def setUp(self):
        self.harness = load_harness()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.built = {"warpd": "build-qnx/engine/warpd", "wraptest": "build-qnx/tests/wraptest",
                      "mutants/libwarp-no-time.so": "build-qnx/libwarp/mutants/libwarp-no-time.so"}
        for rel in self.built.values():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_bytes(rel.encode())
        self.record = {"source_sha": "a" * 40, "sources_dirty": False,
                       "artifacts": {rel: self.harness.sha(self.root / rel) for rel in self.built.values()}}

    def problem(self, record):
        path = self.root / "build-qnx/build-record.json"
        if record is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(__import__("json").dumps(record))
        with mock.patch.object(self.harness, "ROOT", self.root):
            return self.harness.binaries_problem("a" * 40, self.built)

    def test_main_touches_no_guest_without_a_matching_record(self):
        calls = []

        def fake_guest(*args, **kwargs):
            calls.append(args)
            return subprocess.CompletedProcess(["guest"], 1, stdout="", stderr="")

        def fake_git(*args):
            return "" if args[0] == "status" else "a" * 40

        (self.root / "build-qnx/build-record.json").unlink(missing_ok=True)
        with mock.patch.object(self.harness, "ROOT", self.root), \
                mock.patch.object(self.harness, "guest", fake_guest), \
                mock.patch.object(self.harness, "git", fake_git), \
                mock.patch("sys.stdout", new_callable=__import__("io").StringIO) as out:
            self.assertEqual(self.harness.main(["time"]), 2)
        self.assertEqual(calls, [], "coverage pushed or ran on the guest with no build record")
        self.assertIn("no build-qnx/build-record.json", out.getvalue())

    def test_a_matching_record_is_accepted(self):
        self.assertIsNone(self.problem(self.record))

    def test_a_missing_or_wrong_record_is_refused(self):
        self.assertIn("no build-qnx/build-record.json", self.problem(None))
        self.assertIn("not " + "a" * 40, self.problem(dict(self.record, source_sha="b" * 40)))
        self.assertIn("uncommitted", self.problem(dict(self.record, sources_dirty=True)))

    def test_every_binary_is_checked_mutants_included(self):
        for rel in self.built.values():
            with self.subTest(rel=rel):
                saved = (self.root / rel).read_bytes()
                (self.root / rel).write_bytes(b"other build")
                self.assertIn(f"{rel} differs", self.problem(self.record))
                (self.root / rel).write_bytes(saved)
        artifacts = dict(self.record["artifacts"])
        del artifacts["build-qnx/libwarp/mutants/libwarp-no-time.so"]
        self.assertIn("libwarp-no-time.so differs", self.problem(dict(self.record, artifacts=artifacts)))
        (self.root / "build-qnx/libwarp/mutants/libwarp-no-time.so").unlink()
        self.assertIn("libwarp-no-time.so differs", self.problem(self.record))


if __name__ == "__main__":
    unittest.main()
