"""ventd's ward-seeded mode uses the host model's numbers.

ventd --seed N must log exactly host/refmodel.py's ward-seeded events for N
(tools/verify_evidence.py checks every on-target log against the model).
This test keeps the constants the two share from drifting apart.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class WardSeededSourceTest(unittest.TestCase):
    def setUp(self):
        self.c = (ROOT / "ventd" / "ventd.c").read_text()
        self.py = (ROOT / "host" / "refmodel.py").read_text()

    def define(self, name):
        found = re.findall(rf"^#define {name} (\d+)", self.c, re.M)
        self.assertEqual(len(found), 1, name)
        return int(found[0])

    def test_the_transient_rule_matches_the_scenario_file(self):
        ward = json.loads((ROOT / "scenarios" / "ward-seeded.json").read_text())
        self.assertEqual(self.define("WARD_TRANSIENT_HOURS"), ward["transient_lifetime_hours"])
        self.assertEqual(self.define("WARD_DRAW_MODULUS"), ward["transient_draw_modulus"])
        quiet = json.loads((ROOT / "scenarios" / "ward-quiet.json").read_text())
        self.assertEqual(self.define("TABLE_SLOTS"), quiet["capacity"])

    def test_the_horizon_and_the_breath_token_fail_closed(self):
        # --days is capped where the horizon in ns still fits 64 bits, and a
        # breath writer without entropy exits rather than reuse a token.
        self.assertRegex(self.c, r"horizon_days > 36525")
        self.assertRegex(self.c, r'open\("/dev/urandom", O_RDONLY\);\n\s*if \(rnd < 0 \|\| read\(rnd, &token, sizeof token\) '
                                 r'!= \(ssize_t\)sizeof token\) _exit\(1\);')
        self.assertNotIn("getpid() << 32", self.c)

    def test_splitmix64_uses_the_model_constants(self):
        for constant in ("9E3779B97F4A7C15", "BF58476D1CE4E5B9", "94D049BB133111EB"):
            self.assertIn(f"0x{constant}", self.c.upper().replace("0X", "0x"))
            self.assertIn(f"0x{constant}", self.py.upper().replace("0X", "0x"))
        for shift in (30, 27, 31):
            self.assertIn(f">> {shift}", self.c)
            self.assertIn(f">> {shift}", self.py)


if __name__ == "__main__":
    unittest.main()
