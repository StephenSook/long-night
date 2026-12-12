# Devpost images for Long Night

These images use recorded guest runs. The F key slide uses the live panel run below. The other slides and inline strips use the evidence checked at `d32ec6b` and the revised diagram sources below.

Prototype, not for real-world use.

## Rules these images follow

- Every product pixel is a real capture of the live site at double pixel density. The site replays logs recorded on a QNX 8.0 guest.
- Log text on a slide is copied line for line from a file under `evidence/`. The slide names the file.
- The charts use the verified run receipts. The scorecards use the Python checks, run receipts and coverage register. Ten group runs ended VOID as required.
- The diagrams are drawn from the three Mermaid sources in `docs/diagrams/`. `loop.mmd` is the strip and `loop-slide.mmd` is the same five steps on two rows for the 3:2 slide. Every component name on them is in the shipped code.
- The cover and the YouTube thumbnail use a generated night-corridor backdrop for mood. No other image has generated content, and no image has generated UI, generated QNX output or generated numbers.
- Long Night was never used on the recalled ventilators. Slide 2 summarizes the FDA recall notice linked in the write-up.

## Gallery (3:2, in this order, after the film)

| File | Size | Where it is used | Caption | Source |
|---|---|---|---|---|
| `gallery-01-title.png` | 2400x1600, 375 KB | Gallery 1 | Watch a recorded QNX guest run of ventd stop on the day a planted defect fills the alarm table. | caps2/clock-fail.png (live site, counted table log) |
| `gallery-02-problem.png` | 2400x1600, 123 KB | Gallery 2 | The US recall covered 21,429 ventilators. The fault could occur after more than 91 days without a restart in neonatal use. | FDA recall notice (FACTS W1 to W4) |
| `gallery-03-the-day-it-breaks.png` | 2400x1600, 495 KB | Gallery 3 | The uptime clock replays a counted QNX guest log and stops on virtual day 170.67, when the planted alarm table fills. | caps2/clock-fail.png |
| `gallery-04-two-copies.png` | 2400x1600, 338 KB | Gallery 4 | Two copies start from the same program file. Recorded process states. Illustrative breath lines. | caps2/panel-step1.png (recorded bench bench-20261211T065311Z) |
| `gallery-05-aged-copy-stops.png` | 2400x1600, 371 KB | Gallery 5 | On day 170.666667 the aged copy stops at its planted fault. Recorded process states. Illustrative breath lines. | caps2/panel-step3.png |
| `gallery-06-slm-restart.png` | 2400x1600, 371 KB | Gallery 6 | SLM restarts the aged copy. The real-time copy keeps its PID with zero restarts. Recorded process states. Illustrative breath lines. | caps2/panel-step4.png |
| `gallery-07-press-f.png` | 2400x1600 | Gallery 7 | I use Playwright to press F in the live panel. After the planted fault, SLM restarts the aged copy on the fixed build. | evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json, slog2.txt and aged.builds |
| `gallery-08-replay-check.png` | 2400x1600, 579 KB | Gallery 8 | The browser rebuilds and checks 15 logs from the QNX 8.0 guest in QEMU. | caps2/ev-guest.png |
| `gallery-09-the-loop.png` | 2400x1600, 125 KB | Gallery 9 | Pick one of two planted defects in ventd. The separate restart replay shows the alarm-table case. | docs/diagrams/loop-slide.mmd |
| `gallery-10-how-it-works.png` | 2400x1600, 163 KB | Gallery 10 | Supported waits that need to block can park through a QNX message to warpd. A scan checks each watched thread before the clock moves. | docs/diagrams/architecture.mmd |
| `gallery-11-results.png` | 2400x1600, 120 KB | Gallery 11 | One shared clean control for ventd. coreMQTT. My test transport accepts one byte per call to force the partial write this bug needs. | evidence/counted-3/runs.json, evidence/real-program/coremqtt/runs.json |
| `gallery-12-scorecard.png` | 2400x1600, 135 KB | Gallery 12 | 33 of 49 coverage cases passed. The other 16 are outside the supported scope. | evidence/counted-3/runs.json, evidence/counted-mp/runs.json, docs/coverage.json |
| `gallery-13-what-is-real.png` | 2400x1600, 127 KB | Gallery 13 | Planted ventd defects and a real coreMQTT bug. My test transport accepts one byte per call to force the partial write this bug needs. | FACTS framing rows |

## In the write-up (wide strips, a different set)

Each one sits under the heading it supports and is linked as `https://raw.githubusercontent.com/StephenSook/long-night/main/docs/devpost/<file>`.

| File | Size | Where it is used | Caption | Source |
|---|---|---|---|---|
| `inline-1-screens.png` | 2400x784, 444 KB | Write-up, under the opening | Two recorded replays and the browser evidence check. Recorded process states. Illustrative breath lines. | caps2/clock-fail.png, panel-step3.png, ev-guest.png |
| `inline-2-key-moment.png` | 2400x660, 252 KB | Write-up, under The key moment | SLM restarts the aged copy after the planted fault. Recorded process states. Illustrative breath lines. | caps2/panel-step1.png, panel-step3.png, panel-step4.png |
| `inline-3-loop.png` | 2400x600, 83 KB | Write-up, under What it does | Pick one of two planted defects in ventd. Check the recorded guest logs in your browser. | docs/diagrams/loop.mmd |
| `inline-4-architecture.png` | 2400x1280, 139 KB | Write-up, under How I built it | Supported waits that need to block can park through a QNX message to warpd. | docs/diagrams/architecture.mmd |
| `inline-5-results.png` | 2400x940, 103 KB | Write-up, under Accomplishments | Shared clean control (both defects off). coreMQTT. My test transport accepts one byte per call to force the partial write this bug needs. | evidence/counted-3/runs.json, evidence/real-program/coremqtt/runs.json |
| `inline-6-scorecard.png` | 2400x580, 64 KB | Write-up, under Accomplishments | 33 of 49 coverage cases passed. The other 16 are outside the supported scope. | evidence/counted-3/runs.json, evidence/counted-mp/runs.json, docs/coverage.json |

## Cover and video thumbnail

| File | Size | Where it is used | Caption | Source |
|---|---|---|---|---|
| `thumbnail-3x2.png` | 2400x1600, 2386 KB | Devpost thumbnail | Long Night. See the day it breaks. | Generated night-corridor backdrop (mood only), with the name and tagline set in type. No product pixels |
| `youtube-thumbnail.png` | 1280x720, 789 KB | YouTube thumbnail | Long Night. See the day it breaks. | Generated night-corridor backdrop (mood only), with the name and tagline set in type. No product pixels |

## Where the numbers come from

| On the image | Read from |
|---|---|
| Day 170.666667, day 248.551389 and the shared clean control at day 3,652 | `evidence/counted-3/runs.json` |
| coreMQTT day 49.710069 and day 100 | `evidence/real-program/coremqtt/runs.json`. My test transport accepts one byte per call to force the partial write this bug needs. |
| 15 of 15, 25 of 25 and 10 expected VOID outcomes | `evidence/counted-3/runs.json`, `evidence/counted-mp/runs.json` |
| 33 of 49 coverage cases passed. The other 16 are outside the supported scope. | `docs/coverage.json` |
| PIDs and restart counts on slide 6 | the recorded bench `bench-20261211T065311Z` ([frames](../../evidence/bench/bench-20261211T065311Z/frames.jsonl)), one of the three benches the twin panel can replay. The panel opens on the F key bench by default. |
| Live panel request and restart on slide 7 | [Browser answers](../../evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json), [guest log](../../evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/slog2.txt) and [builds](../../evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/aged.builds) |
| 21,429 devices, 80 complaints, more than 91 days, Class I | the FDA recall notice linked in the write-up, read again word for word on 2026-12-11 20:24 EST |

Captures were taken from https://long-night-web.vercel.app with a headless browser. The twin bench runs are development runs and are not counted runs.

The host test count is separate from the scorecards. The recorded host run at `6c7e027` had 285 passed, 2 skipped (287 run).
