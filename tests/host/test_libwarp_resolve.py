"""libwarp's pointers to libc's own calls can be looked up by two threads at once.

A forwarded call finds libc's version with dlsym the first time it is needed.
Two threads of one program can make that first call together, so the pointer
each wrapper keeps must be atomic: a plain one is a data race in C11. libwarp
builds only for QNX, so this reads the declarations from the source.
"""
import re
import unittest
from pathlib import Path

LIBWARP = Path(__file__).resolve().parents[2] / "libwarp"
# static int (*real)(...);  static __typeof__(name) *real_##name;
POINTER = re.compile(r"static [\w ()#]*?\(?\*(\s*_Atomic)?\s*(real\w*(?:##name)?)\)?[;(]")


class LazyLookupTest(unittest.TestCase):
    def test_every_pointer_set_on_first_use_is_atomic(self):
        found = 0
        for path in sorted(LIBWARP.glob("*.c")):
            for atomic, name in POINTER.findall(path.read_text()):
                found += 1
                self.assertTrue(atomic, f"{path.name}: {name} is set on first use and is not _Atomic")
        # warp_clock.c's three, warp_timer.c's five and the one REAL macro of
        # warp_wait.c. warp_tt.c looks its pointer up at load time (real_tt).
        self.assertEqual(found, 9)


if __name__ == "__main__":
    unittest.main()
