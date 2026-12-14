"""tests/guest/timer_compare.sh says "same" only when every program did its whole job.

Runs the guest script on the host with stand-ins for sudo, warpd, warp-run and
timer_compare, and breaks one of them at a time.
"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "tests" / "guest" / "timer_compare.sh"
# warpd: attaches, then ends once the member has left (warp-run's stand-in says so).
WARPD = """#!/bin/sh
echo $$ >> "$LN_DIR/warpd.pids"
while [ $# -gt 0 ]; do [ "$1" = --log ] && log=$2; shift; done
rm -f "$LN_DIR/left"; : > "$LN_WARP"
while [ ! -e "$LN_DIR/left" ]; do sleep 0.05; done
rm -f "$LN_WARP"
[ -n "$log" ] && printf '{"reason":"shared"}\\n{"outcome":"%s"}\\n' "${OUTCOME:-VOID}" > "$log"
exit ${WARPD_EXIT:-0}
"""
WARP_RUN = """#!/bin/sh
[ -n "$NEVER_JOINS" ] && exit 1
while [ "$1" != -- ]; do shift; done; shift
MEMBER=1 "$@"; s=$?; : > "$LN_DIR/left"; exit $s
"""
COMPARE = """#!/bin/sh
echo "case: taken ${MEMBER:+$MEMBER_TAKEN}${MEMBER:-1}"
[ -n "$CUT_SHORT" ] || echo complete
exit ${COMPARE_EXIT:-0}
"""


class TimerCompareScriptTest(unittest.TestCase):
    def run_script(self, **broken: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in (("sudo", '#!/bin/sh\nshift\nexec "$@"\n'), ("warpd", WARPD), ("warp-run", WARP_RUN),
                               ("timer_compare", COMPARE)):
                (root / name).write_text(body)
                (root / name).chmod(0o755)
            env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}", LN_DIR=str(root), LN_WARP=str(root / "warp"),
                       **broken)
            done = subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
            for pid in (root / "warpd.pids").read_text().split():
                with self.assertRaises(ProcessLookupError, msg="the script left warpd running"):
                    os.kill(int(pid), 0)
            return done.returncode, done.stdout

    def test_a_whole_run_passes(self):
        status, out = self.run_script()
        self.assertEqual(status, 0, out)
        self.assertIn("--- same ---", out)
        self.assertIn("--- VOID, as it must be ---", out)

    def test_failed_programs_are_never_the_same(self):
        for broken in ({"COMPARE_EXIT": "2"}, {"WARPD_EXIT": "1"}, {"COMPARE_EXIT": "2", "WARPD_EXIT": "1"},
                       {"CUT_SHORT": "1"}):
            with self.subTest(broken=broken):
                status, out = self.run_script(**broken)
                self.assertEqual(status, 2, out)
                self.assertNotIn("--- same ---", out)

    def test_a_member_that_never_joins_ends_the_run(self):
        status, out = self.run_script(NEVER_JOINS="1")
        self.assertEqual(status, 2, out)
        self.assertIn("warpd did not end", out)

    def test_a_difference_or_a_run_that_is_not_void_fails(self):
        self.assertEqual(self.run_script(MEMBER_TAKEN="5")[0], 1)
        self.assertEqual(self.run_script(OUTCOME="NO_FAILURE")[0], 1)


if __name__ == "__main__":
    unittest.main()
