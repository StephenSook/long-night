# Devpost images for Long Night

These images use recorded guest runs. The site captures on slides 1, 3 to 6 and 8 and on strips 1 and 2 were taken on 2026-12-12. Slides 4 to 7 show the bench the twin panel opens on.

Prototype, not for real-world use.

## Rules these images follow

- Every product pixel is a real capture of the live site at double pixel density. The site replays logs recorded on a QNX 8.0 guest.
- Log text on a slide is copied line for line from a file under `evidence/`. The slide names the file.
- The results tables and the scorecards are computed from the verified run receipts, the Python checks and the coverage register. Ten group runs ended VOID as required.
- The two diagrams are drawn from the Mermaid sources in `docs/diagrams/`. Every component name on them is in the shipped code.
- The twin panel captures show a recorded bench. A test browser pressed F in it. Where F shows as pressed, the caption says so.
- The cover and the YouTube thumbnail use a 3D-style scene made with GPT Image. The screen on the machine is a real capture. No other image has generated content, and no image has generated UI, generated QNX output or generated numbers.
- Long Night was never used on the recalled ventilators. Slide 2 summarizes the FDA recall notice linked in the write-up.

## Gallery (3:2, in this order, after the film)

| File | Size | Where it is used | Caption | Source |
|---|---|---|---|---|
| `gallery-01-title.png` | 2400x1600, 313 KB | Gallery 1 | Watch a recorded QNX guest run of ventd stop on the day a planted defect fills the alarm table. | caps2/clock-fail.png (live site, 2026-12-12) |
| `gallery-02-problem.png` | 2400x1600, 152 KB | Gallery 2 | The US recall covered 21,429 ventilators. The fault could occur after more than 91 days without a restart in neonatal use. | FDA recall notice (FACTS W1 to W4) |
| `gallery-03-the-day-it-breaks.png` | 2400x1600, 366 KB | Gallery 3 | A recorded, counted QNX log sets the day and the slots. The two lines replay a separate recorded bench with the same event hash. | caps2/clock-fail.png (live site, 2026-12-12) |
| `gallery-04-two-copies.png` | 2400x1600, 256 KB | Gallery 4 | Recorded bench. Two copies start from one program file. One uses virtual time. Breath lines are illustrative. | caps2/panel-step1.png (recorded bench twin-fkey-panel-20261212T030730Z) |
| `gallery-05-aged-copy-stops.png` | 2400x1600, 385 KB | Gallery 5 | Recorded bench. The aged copy stops on virtual day 170.666667. A test browser pressed F earlier. Breath lines are illustrative. | caps2/panel-step4.png (recorded bench twin-fkey-panel-20261212T030730Z) |
| `gallery-06-slm-restart.png` | 2400x1600, 283 KB | Gallery 6 | Recorded bench. SLM restarts only the aged copy. A test browser pressed F, so it runs the fixed build. Breath lines are illustrative. | caps2/panel-step5.png (recorded bench twin-fkey-panel-20261212T030730Z) |
| `gallery-07-press-f.png` | 2400x1600, 256 KB | Gallery 7 | I use Playwright to press F in the live panel. After the planted fault, SLM restarts the aged copy on the fixed build. | evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json, slog2.txt and aged.builds |
| `gallery-08-replay-check.png` | 2400x1600, 441 KB | Gallery 8 | The browser rebuilds and checks 15 logs from the QNX 8.0 guest in QEMU. | caps2/ev-guest.png (live site, 2026-12-12) |
| `gallery-09-a-real-bug.png` | 2400x1600, 247 KB | Gallery 9 | Not planted. Recorded coreMQTT runs. My test connection accepts one byte per call, to force the partial write this bug needs. | evidence/real-program/coremqtt/runs.json and the two logs named on the slide |
| `gallery-10-how-it-works.png` | 2400x1600, 235 KB | Gallery 10 | Supported waits that need to block can park through a QNX message to warpd. A scan checks each watched thread before the clock moves. | docs/diagrams/architecture.mmd |
| `gallery-11-results.png` | 2400x1600, 213 KB | Gallery 11 | Five recorded cases, 5 runs each. For coreMQTT, my test connection accepts one byte per call, to force the partial write this bug needs. | evidence/counted-3/runs.json, evidence/real-program/coremqtt/runs.json |
| `gallery-12-scorecard.png` | 2400x1600, 202 KB | Gallery 12 | 33 clock, timer and wait calls are covered: tested and passing on QNX 8.0. 16 more entries are listed as not supported. | evidence/counted-3/runs.json, evidence/counted-mp/runs.json, docs/coverage.json |
| `gallery-13-what-is-real.png` | 2400x1600, 172 KB | Gallery 13 | Planted ventd defects and a real coreMQTT bug. My test connection accepts one byte per call, to force the partial write this bug needs. | FACTS framing rows |

## In the write-up (wide strips, a different set)

Each one sits under the heading it supports and is linked as `https://raw.githubusercontent.com/StephenSook/long-night/main/docs/devpost/<file>`.

| File | Size | Where it is used | Caption | Source |
|---|---|---|---|---|
| `inline-1-screens.png` | 2400x784, 373 KB | Write-up, under the opening | Two recorded replays and the browser evidence check. In the panel bench, a test browser pressed F. Breath lines are illustrative. | caps2/clock-fail.png, panel-step4.png, ev-guest.png (live site, 2026-12-12) |
| `inline-2-key-moment.png` | 2400x660, 195 KB | Write-up, under The key moment | Recorded bench. SLM restarts the aged copy after its planted fault. A test browser pressed F earlier. Breath lines are illustrative. | caps2/panel-step1.png, panel-step4.png, panel-step5.png (recorded bench twin-fkey-panel-20261212T030730Z) |
| `inline-3-loop.png` | 2400x600, 101 KB | Write-up, under What it does | Pick one of two planted defects in ventd. Check the recorded guest logs in your browser. | docs/diagrams/loop.mmd |
| `inline-4-architecture.png` | 2400x1280, 186 KB | Write-up, under How I built it | Supported waits that need to block can park through a QNX message to warpd. | docs/diagrams/architecture.mmd |
| `inline-5-results.png` | 2400x940, 153 KB | Write-up, under Accomplishments | Five recorded cases, 5 runs each. For coreMQTT, my test connection accepts one byte per call, to force the partial write this bug needs. | evidence/counted-3/runs.json, evidence/real-program/coremqtt/runs.json |
| `inline-6-scorecard.png` | 2400x580, 94 KB | Write-up, under Accomplishments | 33 clock, timer and wait calls are covered: tested and passing on QNX 8.0. 16 more entries are listed as not supported. | evidence/counted-3/runs.json, evidence/counted-mp/runs.json, docs/coverage.json |

## Cover and video thumbnail

| File | Size | Where it is used | Caption | Source |
|---|---|---|---|---|
| `thumbnail-3x2.jpg` | 3000x2000, 1404 KB | Devpost thumbnail | Long Night. This bug hides until day 170. | 3D-style scene made with GPT Image. The screen on the machine is a real capture of the deployed site, placed by a script. The knobs, case and label plate are part of the drawing |
| `youtube-thumbnail.jpg` | 1920x1080, 656 KB | YouTube thumbnail | Long Night. This bug hides until day 170. | 3D-style scene made with GPT Image. The screen on the machine is a real capture of the deployed site, placed by a script. The knobs, case and label plate are part of the drawing |

## Where the numbers come from

| On the image | Read from |
|---|---|
| Day 170.666667, day 248.551389 and the shared clean control at day 3,652 | `evidence/counted-3/runs.json` |
| coreMQTT day 49.710069 and day 100 | `evidence/real-program/coremqtt/runs.json`. My test connection accepts one byte per call, to force the partial write this bug needs. |
| The two log lines on slide 9 | the last event of the first run of each version, in the logs the slide names |
| 15 of 15, 25 of 25 and 10 expected VOID outcomes | `evidence/counted-3/runs.json`, `evidence/counted-mp/runs.json` |
| 33 clock, timer and wait calls covered, 16 entries listed as not supported | `docs/coverage.json` |
| PIDs, builds and restart counts on slides 4 to 6 and strip 2 | the recorded bench `twin-fkey-panel-20261212T030730Z` ([frames](../../evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/frames.jsonl)). The twin panel opens on it. |
| "The same event hash" on slide 3 | `evidence/counted-3/runs.json` (alarm table) and the [first aged run of that bench](../../evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/bench-aged-1-20261212T030821Z.jsonl) |
| Live panel request and restart on slide 7 | [Browser answers](../../evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json), [guest log](../../evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/slog2.txt) and [builds](../../evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/aged.builds) |
| 21,429 devices, 80 complaints, more than 91 days, Class I | the FDA recall notice linked in the write-up, read again word for word on 2026-12-11 20:24 EST |

Captures were taken from https://long-night-web.vercel.app with a headless browser. The twin bench runs are development runs and are not counted runs.

The host test count is separate from the scorecards. The recorded host run at `6c7e027` had 285 passed, 2 skipped (287 run).
