# Lane LN-SITEFIX: site, README, JUDGES and codelab fixes

Branch `lane/ln-sitefix`, from `dd14b06`. One commit per fix. Guest `ln-b` for the codelab dry run.

## Changes

| Fix | Commit | What changed |
|---|---|---|
| Forecast row | `d8570a0` | The panel fault card no longer shows "Forecast interval (uncalibrated)". The interval stays in the run record. |
| STOPPED, then ALIVE | `7e3c658` | On Home, the aged twin reads STOPPED with a flat line and no stamp. After 1.2 s the restart stamp and ALIVE replace it. |
| Loader | `725d1a2` | The home loader lifts as soon as the page is ready. A 550 ms failsafe starts the lift if the ready signal is late. The inline failsafe is 2 s. Measured clear time is 0.58 to 0.64 s, against 2.23 to 2.25 s before. |
| Scroll on load | `e15f629` | A redraw is no longer a seek, so the bench record that arrives after load does not pull the page down to the clock. A new e2e test fails without the fix (scrollY 853) and passes with it. |
| Hero | `4b1812b` | The lede opens on the job and passes the first-clause check. One disclaimer line under the buttons. |
| coreMQTT on Home | `a047164` | A line under the defect cards: coreMQTT v2.2.0 failed on virtual day 49.710069 in 5 of 5 runs, v2.3.0 ran to day 100 in 5 of 5. `tools/numbers.py` checks both numbers in `index.html`. |
| Stack contrast | `8e6ce72` | Week numbers are never half transparent and are 12.8 px (12 px on a phone). Ink on each fill is 9.37:1 or more. axe found 0 violations in 30 samples during play. |
| Panel layout | `24c8ade` | The twin cards come first, the steps sit in one row under them, and the intro is one line. Twin tops: 280 px at 1440x900 (942 before), both cards on the first screen at 390x844. |
| README and JUDGES | `cda635e` | Both open with the job and the result, then the screens image and the architecture image. |
| Tamper demo | `970571d` | JUDGES says the command moves 2 records (an `alarm_add` and a `table_used`), and the command prints the count. |
| PRIOR-ART links | `5c6991b` | The three code links now point at `61c7bd5` lines 484, 683 and 1183. Each line was read at that commit. |
| Codelab recovery | `b2937a7` | A recovery block that works in a fresh root shell after a check closes the child shell. |

## Codelab dry run on ln-b

1. Built `heartbeatd` and `reporterd` in the SDP container with the article's two `qcc` lines (exit 0).
2. Ran the article's install and launch blocks, then ended the child shell with `exit 2`, as a failed check does.
3. The old advice failed in the root shell: `stop_lab: command not found` (exit 2), then `mkdir: '/tmp/qnx-slm-lab': File exists` (exit 1).
4. The new block printed `Lab removed. System SLM PID 16386 still running` (exit 0). The lab SLM, both services, the node and the directory were gone.
5. The install, launch and cleanup blocks then ran again with exit 0.
6. On a clean guest the new block also exits 0.

The guest was shut down after the run and the inbox directory removed.

## Local checks

Every step in `.github/workflows/ci.yml`, run bare. The e2e step ran with `CI=true` on port 4173.

| Step | Exit |
|---|---:|
| `check_repo.py`, `check_banned_api.py`, `check_trailers.py` | 0 |
| `python3 -m unittest discover -s tests/host -v` (331 tests, 2 skipped) | 0 |
| `numbers.py --check`, `numbers.py --headlines` | 0 |
| `verify_evidence.py` `--prereg`, `--counted`, `--counted-mp`, `--forecast`, `--coverage` | 0 |
| `verify_realprog.py` | 0 |
| `npm ci`, `npm run lint`, `npm run test` (280 tests), `npm run build` | 0 |
| `numbers.py --headlines --pages dist` | 0 |
| `npm run e2e` (80 passed, 4 skipped) | 0 |

Screens were checked at 1440x900, 1280x720 and 390x844 in Chromium and WebKit, with and without reduced motion. axe found 0 violations on Home and the panel at 1280x720 in both engines and both motion settings. The e2e suite runs axe at 1440x900 and 390x844.

## Not changed here

- Gallery slide 11: its source is not in this repo, so the five-row table was not made. Only the PNG is here.
- The write-up wording "wraps on day 248.551389" is not in this repo.
- `tests/guest/film_take_ln.py` reads panel element ids. The ids did not change, but the cards moved, so a framed take may need a new crop.

## Found, not fixed

At 1280x720 and 1280x800 the home clock scene is pinned (the roomy query is `min-width: 821px` and `min-height: 700px`) and is 829 to 835 px tall. The controls end 809 to 815 px into the scene, so Week and Jump to end sit below the screen while the scene is pinned. At 1440x900 the scene is 900 px and fits. No edit in this lane is inside the scene.
