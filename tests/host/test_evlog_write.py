"""warpd's event log (engine/warpd/evlog.hpp) when the disk cannot take it.

Builds a small host program around evlog.hpp and caps the size of the file it
may write (RLIMIT_FSIZE), which fails the same way a full filesystem does. The
log must say that its result footer was not written, and warpd must turn that
into a failed run: never an outcome and exit status 0. Under CI a missing
compiler fails the test instead of skipping it.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DRIVER = r"""
#include "evlog.hpp"
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <sys/resource.h>
int main(int argc, char **argv)
{
    if (argc != 3) return 2;
    std::signal(SIGXFSZ, SIG_IGN);
    evlog::Log log;
    if (!log.open(argv[1], "{\"type\":\"header\"}")) return 2;
    struct rlimit lim;
    getrlimit(RLIMIT_FSIZE, &lim);
    lim.rlim_cur = static_cast<rlim_t>(std::atol(argv[2]));
    if (setrlimit(RLIMIT_FSIZE, &lim) != 0) return 2;
    log.member_event(1, 0, 0, "read", "{\"tick\":1}");
    bool finished = log.finish();
    bool closed = log.close_file();
    std::printf("finish %d close %d\n", finished ? 1 : 0, closed ? 1 : 0);
    return 0;
}
"""


class EvlogWriteTest(unittest.TestCase):
    def run_with_limit(self, limit: int) -> tuple[str, bytes]:
        compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
        if compiler is None:
            if os.environ.get("CI"):
                raise AssertionError("no C++ compiler on the CI runner")
            raise unittest.SkipTest("no C++ compiler")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "write.cpp"
            source.write_text(DRIVER)
            binary = Path(directory) / "write"
            subprocess.run([compiler, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT / "engine/warpd"), "-o", str(binary), str(source)],
                           check=True, capture_output=True)
            log = Path(directory) / "run.jsonl"
            done = subprocess.run([str(binary), str(log), str(limit)], check=True, capture_output=True, text=True)
            return done.stdout, log.read_bytes()

    def test_a_log_that_fits_is_reported_written(self):
        out, log = self.run_with_limit(1 << 20)
        self.assertEqual(out, "finish 1 close 1\n")
        self.assertIn(b'"outcome":"NO_FAILURE"', log)

    def test_a_log_that_does_not_fit_is_reported(self):
        out, log = self.run_with_limit(32)
        self.assertTrue(out.startswith("finish 0"), out)
        self.assertNotIn(b'"outcome"', log)

    def test_warpd_acts_on_both_results(self):
        # warpd itself builds only for QNX, so its use of the two results is read from the source.
        body = re.search(r"\[\[noreturn\]\] void finish_and_exit\(int code\)\n\{.*?\n\}\n",
                         (ROOT / "engine/warpd/main.cpp").read_text(), re.S).group(0)
        self.assertRegex(body, r"bool written = elog\.finish\(&outcome\);")
        self.assertRegex(body, r"elog\.close_file\(\) && written")
        self.assertRegex(body, r"code = 1;")


if __name__ == "__main__":
    unittest.main()
