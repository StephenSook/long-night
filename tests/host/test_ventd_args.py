"""ventd refuses an argument it cannot use exactly as given.

Builds ventd/ventd.c for the host with a shim that ends the program (exit 9)
at its first sleep, so a run either reaches that sleep or is a usage error
(exit 2). Under CI a missing compiler fails the test instead of skipping it.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHIM = """
#include <time.h>
#include <unistd.h>
#ifndef TIMER_ABSTIME
#define TIMER_ABSTIME 1
#endif
static inline int shim_sleep(const struct timespec *until) { (void)until; _exit(9); }
#define clock_nanosleep(clock, flags, until, left) shim_sleep(until)
"""
USAGE, SLEPT = 2, 9


class VentdArgumentsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        if compiler is None:
            if os.environ.get("CI"):
                raise AssertionError("no C compiler on the CI runner")
            raise unittest.SkipTest("no C compiler")
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        shim = Path(directory.name) / "shim.h"
        shim.write_text(SHIM)
        cls.ventd = Path(directory.name) / "ventd"
        subprocess.run([compiler, "-std=c11", "-D_GNU_SOURCE", "-O1", "-include", str(shim), "-o", str(cls.ventd),
                        str(ROOT / "ventd/ventd.c"), "-lm"], check=True, capture_output=True)

    def ventd_exit(self, *args: str) -> int:
        return subprocess.run([str(self.ventd), "--defect", "table", *args], capture_output=True).returncode

    def test_numbers_in_range_are_accepted(self):
        for args in ([], ["--period-ms", "10"], ["--period-ms", "3155760000000"], ["--days", "36525"], ["--seed", "0"]):
            with self.subTest(args=args):
                self.assertEqual(self.ventd_exit(*args), SLEPT)

    def test_a_period_that_would_wrap_is_refused(self):
        # 2^58 ms is a multiple of 2^64 ns: unchecked, the period is zero.
        for period in ("288230376151711744", "3155760000001", "18446744073709551615", "18446744073709551616", "0"):
            with self.subTest(period=period):
                self.assertEqual(self.ventd_exit("--period-ms", period), USAGE)

    def test_a_number_must_be_the_whole_argument(self):
        for option in ("--period-ms", "--days", "--seed"):
            for value in ("1x", "", " 1", "-1", "+1", "0x10"):
                with self.subTest(option=option, value=value):
                    self.assertEqual(self.ventd_exit(option, value), USAGE)


if __name__ == "__main__":
    unittest.main()
