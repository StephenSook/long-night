# Lane LN-P5G: the headline results repeated on the final build

Branch `lane/ln-p5g`, rebased on `main` at `067699e`. Guest `ln` (QNX 8.0 x86_64 under QEMU on the Mac). Every run below is a development run, not a counted run. No PREREG text and no existing evidence file was changed. Prototype, not for real-world use.

## What is new, in one table

| Item | Code | Red | Green |
|---|---|---|---|
| guest.py reads two- and three-digit exit codes | `tools/guest.py` `run()`, `selftest()` | `evidence/guest-exit-20261212T152245Z/selftest-red.txt`: the old read gave 11 as 1, 137 as 1, 255 as 2 | `selftest-green.txt`: 9 of 9 codes right |
| Boot check on the final image | `tests/guest/boot_check.py` (`--evidence-dir`, real guest exit) | `evidence/boot-final-20261212T152245Z/boot-warp-missing-*`: exit 11, guest.py rc 11. `evidence/boot-stock-20261212T154407Z/`: stock image, exit 10, guest.py rc 10 | `boot-final-20261212T152245Z/boot-pass-*`: `longnight check` PASS, exit 0, guest.py rc 0 |
| Product imports against the guest's own libraries | `tests/guest/symbols_final.py` | `evidence/symbols-red-20261212T152345Z/`: with `libslog2.so.1` treated as absent, warpd and lnwatch fail, 6 missing, exit 1 | `evidence/symbols-final-20261212T152302Z/`: 11 binaries, 0 missing, exit 0 |
| F-key bench | `tests/guest/fkey_panel.py bench --evidence-dir`, `tests/guest/bench.py --evidence-dir` | browser presses with no token and a wrong token: 403 (`browser/answers.json`) | `evidence/fkey-final-20261212T171311Z/twin-fkey-panel-20261212T171312Z/`: 39 of 39 bench checks, and the panel's Playwright run passed |
| Fault card controls | `tests/guest/output_controls.py card`, `bench.py` `card_checks()` | `evidence/planted-card-20261212T172232Z/`: 3 of 3 reds fail the right check | the recorded frames pass |
| slog2 controls | `output_controls.py slog2`, `bench.py` `slog2_checks()` | `evidence/planted-slog2-20261212T172232Z/`: 10 of 10 reds fail the right check | the recorded slog2 passes |
| Coverage register | `tests/guest/coverage.py --evidence-dir` | each COVERED wrapper's red mutant run fails | `evidence/coverage-final-20261212T154417Z/coverage.json`: 33 COVERED, 16 UNCOVERED, same status for all 49 as `docs/coverage.json` |
| coreMQTT | `realprog/run_real.py --evidence-dir` | `evidence/real-program-final-20261212T154659Z/`: v2.2.0 FAIL_DETECTED on day 49.710069, exit 3, 5 of 5 | v2.3.0 NO_FAILURE, exit 0, 5 of 5 |
| `MsgRegisterEvent` removed | `libwarp/warp_timer.c` (`WARP_PLANTED_NO_REGISTER`), `tests/guest/planted_register.c`, `tests/guest/planted_p5g.py register` | `evidence/planted-register-20261212T152419Z/`: timer event refused, VOID, 3 of 3 | signal at virtual second 3, NO_FAILURE, 3 of 3 |
| Uncovered kernel-call escape | `tests/guest/planted_bypass.c`, `planted_p5g.py bypass` | `evidence/planted-bypass-20261212T153645Z/`: libc's own `TimerTimeout_r`, one `uncovered` NANOSLEEP event, VOID, 3 of 3 | through libwarp, NO_FAILURE, 3 of 3 |
| Misordered release | `engine/warpd/main.cpp` `DueLater` (`WARP_PLANTED_LATEST_FIRST`), `planted_p5g.py misorder` | `evidence/planted-misorder-20261212T153111Z/`: parker before `a`, 3 of 3 | `a` at 1 s, then the parker at 10 s, NO_FAILURE, 3 of 3 |
| warpd killed mid-run | `planted_p5g.py lost` | `evidence/planted-lost-20261212T152915Z/`: WARP LOST, exit 86, VOID, 3 of 3 | warpd left running: exit 0, NO_FAILURE, 3 of 3 |

`docs/PLANTED.md` rows 7 and 12 now point at these logs. Rows 2, 3 and 13 add the final-build pairs. Row 1 (padded counter) stays MISSING: the plan never says what it means.

## The binaries

All product binaries were built by `engine/build.py` from the commit each run names. The product binaries did not change between those commits (only test fixtures, harness code and evidence did). Their SHA-256 values are in `evidence/symbols-final-20261212T152302Z/report.txt`. Prefixes: warpd `650c6aecfedf`, warp-run `8cfe40b0883c`, warpctl `a1ffeb107e01`, lnwatch `35b837aa64da`, lnbridge `112c525b7fcf`, longnight `7a703c49742b`, libwarp.so `50278283e0e8`, ventd `874e24e4a154`, ventd-fixed `bef66bcd220d`, mqtt-uptime-v2.2.0 `68a91cfbb173`, mqtt-uptime-v2.3.0 `dc370746d332`. Every new run's receipt records these values, except the two planted red arms, which name their planted warpd or libwarp. warpd and libwarp.so are the same files the committed F-key bench used.

Where each run was made:
- `e55581e`, guest booted from the boot image built at that commit (18 files): guest-exit, boot-final, symbols, register, lost, misorder.
- `fb7d83e`, same boot: bypass.
- `bf1e640`, stock quickstart image: boot-stock, coverage, coreMQTT.
- `8ded19d`, stock image, as `ln-fkey` ran it: fkey-final. The card and slog2 controls read that folder on the host.

To boot the image, `qnx-env/qemu-run/ln/run.sh` (outside the repo) took a `KERNEL` setting for this lane only. It was restored afterwards. The image itself is not committed; its SHA-256 is in each boot-final `result.json`.

## Findings

1. **guest.py could cut a two- or three-digit exit status short.** `run()` stopped reading when the end marker matched, before the marker's newline arrived, so "rc=1" then "1" gave 1 for 11. The first boot-check red showed it: the guest printed exit 11 and guest.py returned 1. The marker now counts only once its line has ended. The bug could only turn one nonzero status into another nonzero status, never 0 into nonzero or the reverse, so checks that want exit 0 were not affected. I did not re-audit older records that took a nonzero two-digit status from guest.py's own exit code.
2. **The plan's `dlsym(RTLD_NEXT)` bypass is not an escape on this guest.** With libwarp preloaded, `RTLD_NEXT` from a library loaded later lands in `libwarp.so`. libc's own `clock_nanosleep` through a `dlopen` handle also stays virtual, because libc sleeps through `TimerTimeout_r`, which libwarp wraps. The real escape is libc's `TimerTimeout_r` itself, the kernel call. warpd catches it (`uncovered`, VOID). The two non-escapes are kept as arms `next` and `libc`, 3 of 3 each, NO_FAILURE. Two earlier bypass folders, one for each of those lookups, expected an escape and failed their own checks. They were not committed; these arms replace them.
3. **Misordered release.** In the red arm, `a` wakes at virtual 10 s with the parker, not at 11 s as the old warpd did. The red checks are the order and "after 1 s"; both hold.
4. **F-key bench.** Same steps as `ln-fkey`. As there, F is pressed before the planted fault: virtual day 23.852778 here (25.534722 before; the press time depends on when the test browser presses). Fault on day 170.666667 with event hash `b7fa115f...`, the fixed run's hash `357f1ada...`, both equal to the committed bench. The real-time copy restarted 0 times. The press was made by a Playwright test browser, not a person.
5. **coreMQTT.** The event hashes equal the committed run's (`39dbf74b...`, `fb1045e5...`), now with the final libwarp.

## Commands (each run with a bare exit code)

```sh
python3 -I tools/guest.py selftest
python3 -I tests/guest/boot_check.py --expect pass|warp-missing --image <ifs-ln.bin> --evidence-dir evidence/boot-final-<UTC>
python3 -I tests/guest/boot_check.py --expect not-our-image --evidence-dir evidence/boot-stock-<UTC>
python3 -I tests/guest/symbols_final.py --evidence-dir evidence/symbols-final-<UTC>
python3 -I tests/guest/symbols_final.py --drop-library libslog2.so.1 --evidence-dir evidence/symbols-red-<UTC>
python3 -I tests/guest/planted_p5g.py register|bypass|lost|misorder
python3 -I tests/guest/coverage.py --evidence-dir evidence/coverage-final-<UTC>
python3 -I realprog/run_real.py --evidence-dir evidence/real-program-final-<UTC>
python3 -I tests/guest/fkey_panel.py bench --evidence-dir evidence/fkey-final-<UTC>
python3 -I tests/guest/output_controls.py card|slog2 <bench folder> --evidence-dir evidence/planted-card|slog2-<UTC>
```
