# Devpost images for Long Night

These are the images for the Devpost page. Built 2026-12-11 20:11 EST from `main` at `6c7e027`. Six images were rebuilt on 2026-12-11 20:24 EST: slides 9, 10, 12 and 13, the architecture strip and the cover.

Prototype, not for real-world use.

## Rules these images follow

- Every product pixel is a real capture of the live site at double pixel density. The site replays logs recorded on a QNX 8.0 guest.
- Log text on a slide is copied line for line from a file under `evidence/`. The slide names the file.
- The chart and the scorecard are computed from the run receipts in this repo. No number on them is typed by hand.
- The diagrams are drawn from the three Mermaid sources in `docs/diagrams/`. `loop.mmd` is the strip and `loop-slide.mmd` is the same five steps on two rows for the 3:2 slide. Every component name on them is in the shipped code.
- The cover and the YouTube thumbnail use a generated night-corridor backdrop for mood. No other image has generated content, and no image has generated UI, generated QNX output or generated numbers.
- Long Night was never used on the recalled ventilators named in the story. Slide 2 quotes the FDA recall notice that the write-up links.

## Gallery (3:2, in this order, after the film)

| File | Size | Where it is used | Caption | Source |
|---|---|---|---|---|
| `gallery-01-title.png` | 2400x1600, 316 KB | Gallery 1 | Long Night lets an engineer watch a ventilator-style program live months on QNX 8.0 and see the day it breaks. | caps2/clock-fail.png (live site, counted table log) |
| `gallery-02-problem.png` | 2400x1600, 157 KB | Gallery 2 | A 2023 recall covered 21,429 ventilators whose software fault needed more than 91 days without a restart to show. | FDA recall notice (FACTS W1 to W4) |
| `gallery-03-the-day-it-breaks.png` | 2400x1600, 353 KB | Gallery 3 | The uptime clock replays a counted QNX guest log and stops on virtual day 170.67, when the planted alarm table fills. | caps2/clock-fail.png |
| `gallery-04-two-copies.png` | 2400x1600, 272 KB | Gallery 4 | Two copies of the same program run side by side, one on the real clock and one aged on the virtual clock. | caps2/panel-step1.png (recorded bench bench-20261211T065311Z) |
| `gallery-05-aged-copy-stops.png` | 2400x1600, 274 KB | Gallery 5 | The aged copy hits its planted fault on virtual day 170.666667 and stops, while the real-time copy keeps running. | caps2/panel-step3.png |
| `gallery-06-slm-restart.png` | 2400x1600, 288 KB | Gallery 6 | SLM brings back only the aged copy with a new PID, and the real-time copy keeps its PID with zero restarts. | caps2/panel-step4.png |
| `gallery-07-press-f.png` | 2400x1600, 222 KB | Gallery 7 | After the F key, the QNX system log shows the restart running the fixed build all the way to day 3,652. | evidence/twin-bench/twin-fkey-20261211T195712Z/slog2.txt (text copied line for line) |
| `gallery-08-replay-check.png` | 2400x1600, 479 KB | Gallery 8 | The evidence page rebuilds 15 QNX guest logs in your browser and checks each one, so a judge needs no setup. | caps2/ev-guest.png |
| `gallery-09-the-loop.png` | 2400x1600, 169 KB | Gallery 9 | The whole loop in story words, from picking a program to anyone re-checking the log from a clone. | docs/diagrams/loop-slide.mmd |
| `gallery-10-how-it-works.png` | 2400x1600, 239 KB | Gallery 10 | A timed wait becomes a QNX message to warpd, which moves the virtual clock only when every thread is waiting. | docs/diagrams/architecture.mmd |
| `gallery-11-results.png` | 2400x1600, 161 KB | Gallery 11 | Each build with a defect stopped on the same virtual day in 5 of 5 counted runs, and each fixed build ran to the end. | evidence/counted-3/runs.json, evidence/real-program/coremqtt/runs.json |
| `gallery-12-scorecard.png` | 2400x1600, 202 KB | Gallery 12 | Four counts from the evidence files, including the 16 calls that are not covered yet. | evidence/counted-3/runs.json, evidence/counted-mp/runs.json, docs/coverage.json, host test run |
| `gallery-13-what-is-real.png` | 2400x1600, 159 KB | Gallery 13 | What is real, what is planted, what is replayed and what is not done yet, stated on one slide. | FACTS framing rows |

## In the write-up (wide strips, a different set)

Each one sits under the heading it supports and is linked as `https://raw.githubusercontent.com/StephenSook/long-night/main/docs/devpost/<file>`.

| File | Size | Where it is used | Caption | Source |
|---|---|---|---|---|
| `inline-1-screens.png` | 2400x784, 314 KB | Write-up, under the opening | Three real screens from the live site, each replaying a log recorded on my QNX 8.0 guest. | caps2/clock-fail.png, panel-step3.png, ev-guest.png |
| `inline-2-key-moment.png` | 2400x660, 168 KB | Write-up, under The key moment | The twin panel replaying a recorded bench. Only the aged copy stops and restarts. | caps2/panel-step1.png, panel-step3.png, panel-step4.png |
| `inline-3-loop.png` | 2400x600, 90 KB | Write-up, under What it does | The loop, from picking a program to anyone checking the log. | docs/diagrams/loop.mmd |
| `inline-4-architecture.png` | 2400x1280, 177 KB | Write-up, under How I built it | Inputs on the left, warpd in the middle, and what comes out on the right. | docs/diagrams/architecture.mmd |
| `inline-5-results.png` | 2400x940, 127 KB | Write-up, under Accomplishments | The virtual day each build reached, drawn from the run receipts in the repo. | evidence/counted-3/runs.json, evidence/real-program/coremqtt/runs.json |
| `inline-6-scorecard.png` | 2400x580, 74 KB | Write-up, under Accomplishments | Four counts from the evidence files. | evidence/counted-3/runs.json, evidence/counted-mp/runs.json, docs/coverage.json, host test run |

## Cover and video thumbnail

| File | Size | Where it is used | Caption | Source |
|---|---|---|---|---|
| `thumbnail-3x2.png` | 2400x1600, 2386 KB | Devpost thumbnail | Long Night. See the day it breaks. | Generated night-corridor backdrop (mood only), with the name and tagline set in type. No product pixels |
| `youtube-thumbnail.png` | 1280x720, 789 KB | YouTube thumbnail | Long Night. See the day it breaks. | Generated night-corridor backdrop (mood only), with the name and tagline set in type. No product pixels |

## Where the numbers come from

| On the image | Read from |
|---|---|
| Day 170.666667, day 248.551389, day 3,652, 5 of 5 runs | `evidence/counted-3/runs.json` |
| coreMQTT day 49.710069 and day 100 | `evidence/real-program/coremqtt/runs.json` |
| 15 of 15 and 25 of 25 | `evidence/counted-3/runs.json`, `evidence/counted-mp/runs.json` |
| 33 of 49 | `docs/coverage.json` |
| 287 host tests | `python3 -m unittest discover -s tests/host` at `6c7e027` |
| PIDs and restart counts on slide 6 | the recorded bench the twin panel replays, `bench-20261211T065311Z` |
| F key lines on slide 7 | `evidence/twin-bench/twin-fkey-20261211T195712Z/slog2.txt` and `aged.builds` |
| 21,429 devices, 80 complaints, more than 91 days, Class I | the FDA recall notice linked in the write-up, read again word for word on 2026-12-11 20:24 EST |

Captures were taken from https://long-night-web.vercel.app with a headless browser. The twin bench runs are development runs and are not counted runs.
