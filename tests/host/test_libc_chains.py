"""tools/libc_chains.py: which libwarp wrappers libc's own version of a call reaches."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.libc_chains import call_graph, chain

ROOT = Path(__file__).resolve().parents[2]

# A cut-down objdump -d in the shape of the QNX libc: usleep calls nanosleep
# through the PLT, nanosleep tail-jumps to timer_timeout, which calls
# TimerTimeout; poll reaches ClockTime through a local helper; select calls
# pselect; every function has a stack-protector failure path that leads to
# open() and a mutex trylock that uses TimerTimeout_r.
DIS = """\
0000000000001000 <usleep>:
    1010:\tcall   2000 <ldiv@plt>
    1020:\tcall   2010 <nanosleep@plt>
    1030:\tcall   2020 <__stack_chk_fail@plt>

0000000000001100 <nanosleep>:
    1110:\tjmp    2030 <timer_timeout@plt>

0000000000001200 <timer_timeout>:
    1210:\tcall   2040 <TimerTimeout@plt>
    1220:\tcall   2040 <TimerTimeout@plt>

0000000000001300 <poll>:
    1310:\tjmp    1400 <_ppoll>

0000000000001400 <_ppoll>:
    1410:\tcall   2050 <ClockTime@plt>
    1420:\tjmp    1400 <_ppoll+0x10>

0000000000001500 <select>:
    1510:\tcall   2060 <pselect@plt>

0000000000001600 <pselect>:
    1610:\tcall   1400 <_ppoll>

0000000000001700 <ldiv>:
    1710:\tret

0000000000001800 <__stack_chk_fail>:
    1810:\tcall   2070 <open@plt>

0000000000001900 <open>:
    1910:\tcall   2080 <TimerTimeout_r@plt>

0000000000001a00 <TimerTimeout>:
    1a10:\tsyscall
"""
WRAPPED = {"usleep", "nanosleep", "poll", "select", "pselect", "TimerTimeout", "TimerTimeout_r", "ClockTime"}


class LibcChainsTest(unittest.TestCase):
    def setUp(self):
        self.graph = call_graph(DIS)

    def test_follows_plt_calls_into_libc_and_local_helpers(self):
        self.assertEqual(chain(self.graph, "usleep", WRAPPED), ["usleep", "TimerTimeout", "nanosleep"])
        self.assertEqual(chain(self.graph, "nanosleep", WRAPPED), ["nanosleep", "TimerTimeout"])
        self.assertEqual(chain(self.graph, "poll", WRAPPED), ["poll", "ClockTime"])
        self.assertEqual(chain(self.graph, "select", WRAPPED), ["select", "ClockTime", "pselect"])

    def test_a_bottom_call_has_no_chain(self):
        self.assertEqual(chain(self.graph, "TimerTimeout", WRAPPED), ["TimerTimeout"])

    def test_failure_only_paths_are_not_followed(self):
        # usleep -> __stack_chk_fail -> open -> TimerTimeout_r is not in the chain.
        self.assertNotIn("TimerTimeout_r", chain(self.graph, "usleep", WRAPPED))
        # Without the exclusion the path would be found: the fixture is not vacuous.
        self.assertEqual(chain(self.graph, "open", WRAPPED), ["open", "TimerTimeout_r"])

    def test_an_unwrapped_name_is_followed_but_not_listed(self):
        self.assertNotIn("timer_timeout", chain(self.graph, "nanosleep", WRAPPED))

    def test_unknown_function_is_an_error(self):
        with self.assertRaises(KeyError):
            chain(self.graph, "sem_timedwait", WRAPPED)

    def test_cli_prints_json_with_the_libc_hash(self):
        with tempfile.TemporaryDirectory() as d:
            dis = Path(d) / "libc.dis"
            dis.write_text(DIS)
            res = subprocess.run([sys.executable, "-I", str(ROOT / "tools/libc_chains.py"), str(dis), "a" * 64,
                                  "usleep", "nanosleep", "TimerTimeout"], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            out = json.loads(res.stdout)
            self.assertEqual(out["libc_sha256"], "a" * 64)
            self.assertEqual(out["chains"]["usleep"], ["usleep", "TimerTimeout", "nanosleep"])
            bad = subprocess.run([sys.executable, "-I", str(ROOT / "tools/libc_chains.py"), str(dis), "x", "usleep"],
                                 capture_output=True, text=True)
            self.assertEqual(bad.returncode, 2)


class CommittedChainsTest(unittest.TestCase):
    """docs/coverage-chains.json, libwarp/chains.mk, the Makefile and the coverage harness agree."""

    def test_chains_mk_is_rendered_from_the_json(self):
        from tools.libc_chains import render_make
        doc = json.loads((ROOT / "docs/coverage-chains.json").read_text())
        self.assertEqual((ROOT / "libwarp/chains.mk").read_text(), render_make(doc))

    def test_every_wrapper_has_a_chain_that_starts_with_itself(self):
        import re
        doc = json.loads((ROOT / "docs/coverage-chains.json").read_text())
        make = (ROOT / "libwarp/Makefile").read_text()
        block = re.search(r"^WRAPPERS := (.*?)\nMUTANTS", make, re.S | re.M).group(1)
        wrappers = block.replace("\\", " ").split()
        self.assertEqual(sorted(wrappers), sorted(doc["chains"]))
        for w, chain in doc["chains"].items():
            self.assertEqual(chain[0], w)
            self.assertLessEqual(set(chain), set(wrappers), w)
        spec = importlib.util.spec_from_file_location("coverage_harness", ROOT / "tests/guest/coverage.py")
        harness = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(harness)
        self.assertEqual(sorted(harness.WRAPPERS), sorted(wrappers))


if __name__ == "__main__":
    unittest.main()
