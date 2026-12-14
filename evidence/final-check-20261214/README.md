# Check after the last code fixes (2026-12-14)

This is a re-check. It is not a counted set, and no headline number comes from it. The counted runs are in `evidence/counted-3/` and stay as they are.

After the counted runs I fixed defects in `warpd`, `libwarp`, `ventd`, the bridge and the boot check. I then built everything again at commit `06e6701` and ran the program on the QNX 8.0 guest, to see if the fixes changed any result.

## The three cases

I ran each case five times with one `ventd` binary (`943247beb77d`). All five runs of a case gave the same event hash, and it is the hash of the counted runs.

| Case | Outcome | Events | Event hash, counted runs and now |
| --- | --- | --- | --- |
| table | FAIL_DETECTED | 8,194 | `b7fa115f14a21f4d1e9f37e0faf34802dbd7a0b5318f150ef624bad4c4d11ddb` |
| wrap | FAIL_DETECTED | 251 | `57708de7d65421dd22c8a4fb82b0ae702e2d02f4b15cad7a1046b7a15b1fdbbc` |
| none | NO_FAILURE | 7,305 | `357f1adaebf26de8c14e5acaa889ba03ce96ec3f60ad527c10cf36e85c51e613` |

`trial-receipts.json` is the runner's own record of the 15 runs, each marked SMOKE, with the hash of every binary. The first log of each case is here. The other 12 are not committed. To check one log and read its hash:

```sh
python3 -B -I tools/verify_evidence.py evidence/final-check-20261214/wrap-1-20261214T080203Z.jsonl
tail -n 1 evidence/final-check-20261214/wrap-1-20261214T080203Z.jsonl
```

The `ventd` binary is not the one of the counted runs. `ventd` now refuses malformed numbers on its command line, so its file changed.

## Timers, next to the kernel

`timer-compare.txt` is the output of `tests/guest/timer_compare.sh`. One program makes the same timer calls two times: first on the QNX kernel's own timers, then under `libwarp`. It prints counts only, and the two outputs are the same. It covers:

- a blocked signal over five expirations, for three kinds of signal event, with no handler and with an `SA_SIGINFO` handler. The program takes one signal and `timer_getoverrun` reads 4.
- a timer armed after its first deadline.
- 3,000 timers created and deleted.
- a value that does not fit 64 bits.
- a child forked by a program that holds 1,024 timers. It starts with none of them and can make its own.

`libwarp` does not copy every case. When a timer and something else raise the same blocked signal, the kernel keeps both. `warpd` then marks the run VOID. The last lines of the file show it. The `timer_getoverrun` row of `docs/coverage.json` gives all the limits I know.

## Run at the same commit, elsewhere

- The coverage register was run again in full: `evidence/coverage-3/` and `docs/coverage.json`, 33 of 49 COVERED.
- The boot check on our own image, green and red: `evidence/boot-check-20261214/`.
- One coreMQTT run of each version and one twin bench trial passed. Their event hashes are the ones already in `evidence/real-program/coremqtt/` and `evidence/counted-3/`. These logs are not committed, so this repository cannot confirm that line.

## The last three fixes

After the runs above I made three more small changes (`03efa8e` to `33b8942`): a forked child starts with no timers, a run is VOID when `warpd` cannot read a signal's state while a timer is deleted, and an older `libwarp` is refused by a newer `warpd`. The second one I checked by reading the code only. `timer-compare.txt` is from this code.

I built everything once more at `33b8942` and ran again: each `ventd` case two times, all five multi-process cases five times, the five forecast seeds, one coreMQTT run of each version, the ability test and a twin bench trial. **Every event hash is the same as in the published sets.** The multi-process logs are in `evidence/mp-recheck-20261214/`, and `final-code/` holds the receipts of the `ventd` and forecast runs. The other logs are not committed. To check the multi-process runs:

```sh
python3 -I tools/verify_evidence.py --counted-mp evidence/mp-recheck-20261214/runs.json --uncommitted
```

The coverage register and the boot check were not run again after these three changes. They name `06e6701`.
