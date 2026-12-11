"""The bench's start scripts (config/bench/), run with /bin/sh against stand-in programs.

start-aged.sh runs the aged ventd under warp-run, records how it ended, and
then stays up so SLM's dependency can restart it with its warpd run. A ventd
that ends any other way than the planted failure (exit 3), such as a launch
that cannot exec, must end the script loudly instead: a parked script would
hold the bench still with nothing to restart.
"""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGED = ROOT / "config" / "bench" / "start-aged.sh"


class StartAgedTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.bench = Path(self.dir.name)
        (self.bench / "bin").mkdir()

    def stand_in(self, status):
        """A warp-run that exits with status, as a failed launch or ventd would."""
        fake = self.bench / "bin" / "warp-run"
        fake.write_text(f"#!/bin/sh\nexit {status}\n")
        fake.chmod(0o755)

    def run_script(self):
        proc = subprocess.Popen(["/bin/sh", str(AGED)], env={**os.environ, "LN_BENCH": str(self.bench)})
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait()))
        return proc

    def test_a_launch_failure_ends_the_script_with_an_error(self):
        self.stand_in(127)  # warp-run could not exec ventd
        proc = self.run_script()
        self.assertEqual(proc.wait(timeout=10), 1)
        exits = (self.bench / "aged.exits").read_text()
        self.assertIn("exit 127", exits)
        self.assertIn("not the planted failure", exits)

    def test_the_planted_failure_parks_the_script_for_the_restart(self):
        self.stand_in(3)
        proc = self.run_script()
        time.sleep(1.0)
        self.assertIsNone(proc.poll(), "the script ended instead of waiting for SLM's restart")
        self.assertIn("exit 3", (self.bench / "aged.exits").read_text())


if __name__ == "__main__":
    unittest.main()
