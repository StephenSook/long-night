# Lane LN-P5W: the strongest recorded story on the public site, and text that agrees with the code

Branch `lane/ln-p5w`, from `ec9ef57`. Host and site only: no guest was started and no guest evidence was touched. Prototype, not for real-world use.

## What is new, in one table

| Change | File and function | Evidence | Red log | Green log |
|---|---|---|---|---|
| `/panel` replays the F-key bench by default | `web/site/scripts/bench_evidence.py` `fkey_press()`, `forecast_of()`, `aged_runs()`, `entries_in_order()`, `build()`, `web/site/src/bench.ts` `readBenches()`, `agedRun()`, `horizonRun()`, `fixedRestart()`, `benchSteps()`, `web/site/src/panel.ts` `drawPress()`, `drawHorizon()`, `drawBuild()`, `replay()`, `web/site/panel.html` | `evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/` | `evidence/ln-p5w/panel-default-red-host.txt`, `panel-default-red-site.txt` | `panel-default-green-host.txt`, `panel-default-green-site.txt`, `panel-default-green-e2e.txt` |
| Fault card names the event hash, and a live null as not yet | `web/site/src/panel-protocol.ts` `faultHashRow()` | `web/site/tests/panel.test.ts`, `bench.test.ts` | `evidence/ln-p5w/hash-row-red-site.txt` | `hash-row-green-site.txt` |
| Evidence page explains only the QNX map statuses a row uses | `web/site/src/site-content.ts` `qnxLegend()`, `fillPage()` | `docs/qnx-map.json` (18 of 18 WIRED) | `evidence/ln-p5w/qnx-legend-red-site.txt` | `qnx-legend-green-site.txt` |
| Headline numbers checked against the evidence | `tools/numbers.py` `headline_values()`, `HEADLINES`, `check_headlines()`. CI runs `--headlines` on the page sources and on `dist` | counted-3, counted-mp, coreMQTT, coverage register, forecast-on-target, F-key bench | `evidence/ln-p5w/numbers-red-before.txt` | `evidence/ln-p5w/numbers-green.txt` |
| Judging probe checks each page, not just status 200 | `tools/judging_probe.py` `check_page()`, `check_image()`, `.github/workflows/judging-probe.yml` | saved pages served on 127.0.0.1, and the deployed site | `evidence/ln-p5w/probe-red.txt` | `evidence/ln-p5w/probe-green.txt` |
| The 13 planted failures in one table | `docs/PLANTED.md`, `tools/planted_host.py` for host rows 9, 11 and 13 | `evidence/planted/`, `evidence/planted-q1/`, `evidence/forecast/calibration.json`, `evidence/ln-p5w/` | per row | per row |

## 1. The default replay

`web/site/benches.json` now has `"default": "twin-fkey-panel-20261212T030730Z"`. The generator reads only recorded files. It refuses to build if the F press is not before the fault, if a frame's PID or `exe_sha256` does not match `aged.starts` and the receipt's binary hashes, if the fault frame's day or hash does not match the failed run, or if a log's bytes no longer match its normalized hash (`tests/host/test_site_bench_frames.py`, 15 tests).

The replay shows, in order: the F press on virtual day 25.534722 ("In the live panel, before the fault"), the planted fault on the aged copy at day 170.666667 with its event hash `b7fa115f...` and its forecast interval from `forecast-bench-aged-1-20261212T030821Z.json`, the aged copy back on the fixed build (PID 11059230 to 11280414, SHA-256 prefix `874e24e4a154` to `bef66bcd220d`), and a green "Run complete" card when the fixed build reaches virtual day 3,652 with `NO_FAILURE`, exit 0. ventd-rt keeps PID 10948629 with 0 restarts throughout. The watchdog bench and the film take stay selectable.

What the record lacks, so the panel shows nothing for it:
- The press was made by a Playwright test browser, not a person (`docs/lanes/ln-fkey.md`). The ledger says "A test browser pressed F".
- The fixed run's forecast record says `on_fault_card: false`, so the success card shows only its outcome, exit, binary prefix and event hash, all from its log and receipt.
- After the horizon, the bridge reports the aged copy STOPPED. The panel labels that state "ENDED" with the success card, so it does not read as another crash.

A newer final-build bench (`evidence/fkey-final-*/`) can become the default with one line: set `"default"` in `web/site/benches.json` to its folder, then run `python3 -m web.site.scripts.bench_evidence`. The generator adds an unlisted F-key folder first with derived records and title (test `FKeyRefusals`). None had landed on `origin/main` when this lane finished.

## 2. Stale text fixed

- `docs/PRIOR-ART.md`: the one-thread rule is the 15 counted `ventd` runs. The multi-process runs stop every member first.
- `tests/guest/planted_uncovered.c`: the header now says libwarp passes a future timeout to the kernel (`libwarp/warp_tt.c`), so the wait runs on real time.
- `web/site/src/panel-protocol.ts` and its tests: "Event SHA-256" everywhere. A live null reads "Not sent yet". The recorded null case stays tested.
- `web/site/evidence.html`: the legend lists only statuses present.
- `docs/PANEL-PROTOCOL.md`, Replay: names the F-key bench as the default.
- `README.md` item 7 and `web/site/judge.html` stop 2 name the F-key replay.
- Dated update lines at the top of `docs/lanes/ln-docs-2.md`, `ln-docs-fold.md`, `ln-web.md`, `ln-q2.md`, `ln-q3.md` and `ln-devpost.md`. Nothing below those lines changed.

## 3. Number-drift guard

`python3 tools/numbers.py --headlines` computes 25 values from the receipts and logs (for example the table day from `failure_vns` in `evidence/counted-3/runs.json`, the 3,652 horizon from each clean log's own `horizon` event, 33 of 49 from `docs/coverage.json`) and requires 51 claim phrases in README.md, JUDGES.md and the four site pages. A 2-decimal day in the 170s or 240s, or a 3,6xx horizon, that is not the evidence's own value also fails. SVG attributes are ignored. Tests: `tests/host/test_numbers_headlines.py` (8), including a README copy with 170.68.

## 4. Judging probe

Each route needs its own `<title>` and main heading, and `/art/og.png` must be a 1200 by 630 PNG. Tests: `tests/host/test_judging_probe.py` (8), on a local server with saved pages: the right pages pass, the home page on `/panel` fails, a challenge page with status 200 fails, a 404 fails, a wrong image fails. No Actions run was dispatched.

## 5. Planted failures

`docs/PLANTED.md` gives a red and a green log for 10 of the 13. MISSING: 1 (padded counter: never defined, no code or log uses the name), 7 (no run removes only `MsgRegisterEvent`, and the P5 probe log is private), and the green for 12 (no run of the warp-lost fixture with warpd left running was kept).

## Checks run on this branch (bare exit codes)

Mirror of `.github/workflows/ci.yml`, host steps on Python 3.12.5:

| Step | Command | Exit |
|---|---|---:|
| Repository guard | `python3 tools/check_repo.py` | 0 |
| Licence guard | `python3 tools/check_banned_api.py` | 0 |
| Trailers | `python3 tools/check_trailers.py` | 0 |
| Host tests | `python3 -m unittest discover -s tests/host -v` (331 tests, 2 skipped for this Mac) | 0 |
| Marked numbers | `python3 tools/numbers.py --check` | 0 |
| Headline numbers | `python3 tools/numbers.py --headlines` | 0 |
| PREREG order | `verify_evidence.py --prereg` | 0 |
| Counted runs | `verify_evidence.py --counted ...` | 0 |
| Multi-process runs | `verify_evidence.py --counted-mp ...` | 0 |
| Forecast | `verify_evidence.py --forecast ...` | 0 |
| Coverage | `verify_evidence.py --coverage docs/coverage.json` | 0 |
| coreMQTT | `verify_realprog.py` | 0 |
| Bench index | `python3 -m web.site.scripts.bench_evidence --check` | 0 |
| Site install | `npm ci` | 0 |
| Lint and types | `npm run lint` | 0 |
| Unit tests | `npm run test` | 0 |
| Build | `npm run build` | 0 |
| Built pages | `python3 ../../tools/numbers.py --headlines --pages dist` | 0 |
| Browsers | `npx playwright install chromium webkit` | 0 |
| Browser tests | `npx playwright test` (Chromium and WebKit, 1440 and 390, axe) | 1, then 0 |

Port 4173 was taken on this Mac, so the browser tests ran with a local copy of `playwright.config.ts` on port 4183 (not committed). The first full run had 71 passed and 1 failed: `[chromium-1440] Home > drops the bench restart line and the twin lines when the host model takes over`, where `#twin-stamp` did not get `show` within 5 s after `#jump`. That test then passed 8 of 8 alone, the whole suite passed 72 of 72 on a second run, and all Home tests passed 144 of 144 with `--repeat-each 6`. This lane did not change `src/home/`. On the 1440 layout the scroll position and the playhead follow each other (`src/home/motion.ts`), which may explain a rare late move. The cause was not found.

## Still not done, and why

- Planted failures 1, 7 and the green for 12 need guest runs, or a definition for 1. This lane was host and site only.
- `docs/devpost/README.md` says slide 6's PIDs come from "the recorded bench the twin panel replays, `bench-20261211T065311Z`". That bench is now the panel's second choice. The slide is still right. The words belong to the Devpost lane.
- `web/site/public/art/og.png` still shows the watchdog bench. It is accurate, so it was not regenerated.
- The deployed site still serves the old panel until the next deploy. This lane did not deploy.
