# libwarp coverage runs

One file per wrapper and run, written by `tests/guest/coverage.py` and summed up in `docs/coverage.json`.

- `<wrapper>-green.txt`: `tests/guest/wraptest.c` run on the guest with the full `libwarp.so`. Expects PASS.
- `<wrapper>-red.txt`: the same test with a mutant library that leaves that one wrapper out. Expects FAIL.
- `static/<wrapper>.txt`: the symbol check on the built library and its mutant.

The numbers in a red file's FAIL line are single values that a clock call returned to the test program. When the wrapper is missing, the call reads the guest's real clock instead of the virtual one, and that reading is the proof. They are not durations, rates or costs of any QNX operation. No file subtracts one reading from another.
