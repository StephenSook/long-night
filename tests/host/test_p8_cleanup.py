"""probes/run_p8.sh stops the SLM it started and no other one.

The guest can run more than one SLM: the system's, the boot image's bench
(/dev/slm_lnboot) and a bench of ours. Feeds the script's own selector the rows
`pidin -p slm -f aA` prints for them on the QNX 8.0 guest.
"""
import re
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "probes" / "run_p8.sh"
# The trailing spaces are pidin's.
ROWS = "".join(f"{pid:>8} {arguments}  \n" for pid, arguments in [
    ("pid", "Arguments"),
    (16386, "slm -Vvv /proc/boot/slm.cfg -n /dev/slm-init"),
    (5943324, "/proc/boot/slm -n /dev/slm_lnboot /proc/boot/longnight-boot.xml"),
    (6111111, "/proc/boot/slm -n /dev/slm_probe_u -V p8.xml"),
    (6209568, "/proc/boot/slm -n /dev/slm_probe -V p8.xml"),
])


class ProbeCleanupTest(unittest.TestCase):
    def test_only_the_probes_own_slm_is_selected(self):
        found = re.search(r"^probe_slm\(\) \{.*?^\}\n", SCRIPT.read_text(), re.M | re.S)
        self.assertIsNotNone(found, "run_p8.sh has no probe_slm function")
        done = subprocess.run(["sh", "-c", found.group(0) + "probe_slm"], input=ROWS, capture_output=True, text=True)
        self.assertEqual(done.stdout.split(), ["6209568"])

    def test_the_cleanup_kills_what_the_selector_names(self):
        cleanup = SCRIPT.read_text().split('echo "=== cleanup"', 1)[1]
        self.assertIn("sudo -n pidin -p slm -f aA | probe_slm", cleanup)
        self.assertNotIn('grep "proc/boot/slm"', cleanup)


if __name__ == "__main__":
    unittest.main()
