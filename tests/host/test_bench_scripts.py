"""The bench's start scripts (config/bench/), run with /bin/sh against stand-in programs.

start-aged.sh starts warpd and the aged ventd together, the way the counted
runs do: warpd admits only the launcher's pid, and warp-run runs with one
thread and dropped abilities. It reads the build the F key chose (aged.next)
only when it starts. How the run ends decides what SLM does next:

  - the planted failure (3) or WARP LOST (86): the script exits 1, so SLM
    restarts the component with a fresh run
  - the fixed build at its horizon (0): a pass, the script stays up
  - anything else (a launch that cannot exec): recorded as not the planted
    failure, and the script stays up so SLM does not restart a broken launch
    over and over

The script is copied into a temporary bin/ beside stand-in programs, and
/dev/warp is a stand-in file (LN_WARP_PATH).
"""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "config" / "bench"


class StartAgedTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.bench = Path(self.dir.name)
        self.bin = self.bench / "bin"
        self.bin.mkdir()
        shutil.copy(SCRIPTS / "start-aged.sh", self.bin / "start-aged.sh")
        (self.bench / "code_sha").write_text("0" * 40 + "\n")
        (self.bench / "prereg_sha").write_text("1" * 40 + "\n")
        self.warp = self.bench / "warp"
        self.warp.write_text("")
        self.state = self.bench / "state"  # the root-only state folder on the guest
        self.state.mkdir()
        # warpd records its arguments and exits once its member is gone.
        self.program("warpd", f'echo "$@" >> {self.bench}/warpd.args\nexit 0')
        # The guest's date comes from busybox; the stand-in prints a fixed UTC date.
        self.program("busybox", 'case "$*" in *%Y-*) echo 2026-12-11T00:00:00Z ;; *) echo 20261211T000000Z ;; esac')

    def program(self, name, body):
        fake = self.bin / name
        fake.write_text(f"#!/bin/sh\n{body}\n")
        fake.chmod(0o755)

    def stand_in(self, status):
        """A warp-run that records its arguments and exits with status, as ventd would."""
        self.program("warp-run", f'echo "$@" >> {self.bench}/warp-run.args\nexit {status}')

    def run_script(self):
        proc = subprocess.Popen(["/bin/sh", str(self.bin / "start-aged.sh"), str(self.bench)],
                                env={**os.environ, "LN_WARP_PATH": str(self.warp), "LN_STATE": str(self.state),
                                     "PATH": f"{self.bin}:{os.environ['PATH']}"})
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait()))
        return proc

    def test_the_planted_failure_ends_the_script_so_slm_restarts_it(self):
        self.stand_in(3)
        proc = self.run_script()
        self.assertEqual(proc.wait(timeout=10), 1)
        exits = (self.bench / "aged.exits").read_text()
        self.assertIn("ventd-aged pid", exits)
        self.assertIn("exit 3", exits)
        self.assertRegex(exits, r"(?m)^warpd run 1 exit 0$")

    def test_warp_lost_ends_the_script_so_slm_restarts_it(self):
        self.stand_in(86)
        self.assertEqual(self.run_script().wait(timeout=10), 1)

    def test_a_launch_failure_parks_the_script(self):
        self.stand_in(127)  # warp-run could not exec ventd
        proc = self.run_script()
        time.sleep(1.0)
        self.assertIsNone(proc.poll(), "a broken launch would be restarted over and over")
        self.assertIn("exit 127: not the planted failure", (self.bench / "aged.exits").read_text())

    def test_the_horizon_is_a_pass_and_is_not_restarted(self):
        (self.state / "aged.next").write_text("fixed\n")
        self.stand_in(0)
        proc = self.run_script()
        time.sleep(1.0)
        self.assertIsNone(proc.poll(), "a run that passed would be restarted")
        self.assertRegex((self.bench / "aged.exits").read_text(), r"(?m)^ventd-aged pid \d+ exit 0$")

    def test_warpd_admits_only_the_launcher_and_the_copy_drops_its_abilities(self):
        self.stand_in(3)
        proc = self.run_script()
        proc.wait(timeout=10)
        launcher = (self.bench / "aged.starts").read_text().split()
        self.assertEqual(len(launcher), 1)
        warpd = (self.bench / "warpd.args").read_text().split()
        self.assertEqual(warpd[warpd.index("--admit-only") + 1], launcher[0])
        self.assertEqual(warpd[warpd.index("--next-build") + 1], f"{self.state}/aged.next")
        self.assertIn("--exit-when-empty", warpd)
        run = (self.bench / "warp-run.args").read_text().split()
        for flag in ("--one-thread", "--drop-abilities", "--events"):
            self.assertIn(flag, run)
        self.assertEqual(run[run.index("--") + 1], f"{self.bin}/ventd")

    def test_the_f_key_choice_is_read_at_the_next_start(self):
        (self.state / "aged.next").write_text("fixed\n")
        self.stand_in(3)
        self.run_script().wait(timeout=10)
        run = (self.bench / "warp-run.args").read_text().split()
        self.assertEqual(run[run.index("--") + 1], f"{self.bin}/ventd-fixed")
        header = next(self.bench.glob("bench-aged-1-*.hdr")).read_text()
        self.assertIn('"case":"none"', header)
        self.assertIn('"scenario":"fixed"', header)
        self.assertIn("aged run 1 build fixed", (self.bench / "aged.builds").read_text())

    def test_a_warpd_that_does_not_end_is_a_forced_stop_not_a_result(self):
        self.program("warpd", f'echo "$@" >> {self.bench}/warpd.args\nexec sleep 60')
        self.stand_in(3)
        self.assertEqual(self.run_script().wait(timeout=30), 1)
        exits = (self.bench / "aged.exits").read_text()
        self.assertRegex(exits, r"(?m)^warpd run 1 forced stop$")
        self.assertNotRegex(exits, r"(?m)^warpd run 1 exit ")

    def test_each_start_is_a_new_run_listed_for_the_bridge(self):
        self.stand_in(3)
        self.run_script().wait(timeout=10)
        self.run_script().wait(timeout=10)
        logs = (self.bench / "aged.logs").read_text().split()
        self.assertEqual(len(logs), 2)
        self.assertEqual(len(set(logs)), 2)
        self.assertEqual((self.bench / "aged.runs").read_text().strip(), "2")


class SlmConfigTest(unittest.TestCase):
    def test_the_bench_config_is_well_formed_xml(self):
        # slm refuses a config that is not well-formed XML (a "--" inside a
        # comment is enough) and then starts nothing.
        import xml.parsers.expat
        xml.parsers.expat.ParserCreate().Parse((ROOT / "config" / "slm" / "longnight.xml").read_text(), True)

    def test_every_component_is_restarted_by_slm(self):
        text = (ROOT / "config" / "slm" / "longnight.xml").read_text()
        for name in ("lnwatch", "aged", "ventd-rt", "lnbridge"):
            start = text.index(f'<SLM:component name="{name}">')
            block = text[start:text.index("</SLM:component>", start)]
            self.assertIn("<SLM:repair>restart</SLM:repair>", block, name)


if __name__ == "__main__":
    unittest.main()
