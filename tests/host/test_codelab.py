import re
import subprocess
import tempfile
import unittest
from pathlib import Path


LAB = Path(__file__).resolve().parents[2] / "docs" / "codelab"


class CodelabTest(unittest.TestCase):
    def test_negative_control_needs_the_failure_line_and_status(self):
        article = (LAB / "keep-a-qnx-service-alive-with-slm.md").read_text()
        control = article[article.index("red_status=0"):].split("```", 1)[0]
        control = "last_pid() { echo 23; }\n" + control
        failure = "FAIL: heartbeatd stayed down after 20 checks, restarts 0 -> 0, reporterd PID 23"
        with tempfile.TemporaryDirectory() as tmp:
            for line, status, expected in [(failure, 1, 0), ("error", 1, 2),
                                           (failure, 0, 2), (failure, 2, 2), (failure + "\nerror", 1, 2)]:
                with self.subTest(line=line, status=status):
                    Path(tmp, "test-restart.sh").write_text(f"echo '{line}'\nexit {status}\n")
                    run = subprocess.run(["sh", "-c", control], cwd=tmp, capture_output=True)
                    self.assertEqual(run.returncode, expected, run)

    def test_restart_setup_and_sleep_errors_exit_two(self):
        script = (LAB / "src/test-restart.sh").read_text().replace("/tmp/qnx-slm-lab", "lab")
        script = script.replace("/proc/boot/slmctl", "query")
        stubs = ("query() { echo heartbeatd; echo reporterd; }\n"
                 "slay() { :; }\nsleep() { return 1; }\n")
        with tempfile.TemporaryDirectory() as tmp:
            for step in ("cd", "sleep"):
                with self.subTest(step=step):
                    if step == "sleep":
                        lab = Path(tmp, "lab")
                        lab.mkdir()
                        (lab / "starts.log").write_text("heartbeatd 1\nreporterd 2\n")
                    run = subprocess.run(["sh", "-c", stubs + script], cwd=tmp, capture_output=True)
                    self.assertEqual(run.returncode, 2, run.stderr)
                    if step == "sleep":
                        self.assertIn(b"sleep failed", run.stderr)

    def test_source_blocks_are_byte_identical(self):
        article = (LAB / "keep-a-qnx-service-alive-with-slm.md").read_bytes()
        blocks = re.findall(
            rb"^Save this as `([a-z0-9.-]+)`\.[^\n]*\n{2,}```[a-z]+\n(.*?)^```$",
            article,
            re.MULTILINE | re.DOTALL,
        )
        names = ["heartbeatd.c", "reporterd.c", "slm.xml", "test-restart.sh"]
        self.assertCountEqual([name.decode("ascii") for name, _ in blocks], names)
        for name, contents in blocks:
            with self.subTest(file=name):
                self.assertEqual(contents, (LAB / "src" / name.decode("ascii")).read_bytes())
