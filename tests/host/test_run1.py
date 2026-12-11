"""engine/guest/run1.sh launches a counted run the way docs/ASSUMPTIONS.md says."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Run1ScriptTest(unittest.TestCase):
    def setUp(self):
        self.script = (ROOT / "engine/guest/run1.sh").read_text()

    def launches(self):
        return re.findall(r"^\s*exec \$B/warp-run (.*) -- \$B/ventd \"\$@\"", self.script, re.M)

    def test_ventd_starts_with_a_thread_limit_of_one(self):
        launches = self.launches()
        self.assertEqual(len(launches), 1, self.script)
        self.assertIn("--one-thread", launches[0].split())

    def test_warp_run_implements_the_option_with_rlimit_nthr(self):
        source = (ROOT / "engine/warp-run/warp-run.c").read_text()
        self.assertIn('strcmp(argv[i], "--one-thread") == 0', source)
        self.assertRegex(source, r"setrlimit\(RLIMIT_NTHR, &rl\)")
        self.assertIn("struct rlimit rl = {1, 1};", source)

    def test_binaries_are_re_hashed_before_the_launch(self):
        self.assertLess(self.script.index("run1-hashes"), self.script.index("exec $B/warp-run"))


if __name__ == "__main__":
    unittest.main()
