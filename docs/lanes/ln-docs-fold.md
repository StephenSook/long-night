# Lane LN-DOCS-FOLD: the shared docs after PRs #17 to #23

> Update 2026-12-12 (LN-P5W): two items below are done. The newer F-key bench is the `/panel` default replay in source (`e7723de`, live after the next deploy), and the Python 3.9 verifier failure was fixed in `faa25f4`. The site is deployed at https://long-night-web.vercel.app (it answered on 2026-12-12). The note below is kept as written.

Branch `lane/ln-docs-fold`, from `origin/main` at `340784e`. Docs and site text only: no QNX guest work, no new evidence, no PREREG change. Prototype, not for real-world use.

## What changed

| File | Change | Source |
|---|---|---|
| `docs/QNX-MAP.md`, `web/site/src/qnx-map.json` | Boot image, ability drop and slog2 move from PLANNED to WIRED, each with its commit and logs. New WIRED rows: process stop for a one-snapshot scan (`--hold`), kernel timeouts (`TimerTimeout`), the F key. Updated rows: message passing (`usleep`, `delay`, timed waits), channel flags (the twin bench now uses `--admit-only`), thread state (counted runs under `--hold`), watchdog (breath-page states; the three-periods text no longer names real-time values), SLM (repair for lnwatch, lnbridge, ventd-rt), io-sock (event hash and forecast on the fault card). The site data was regenerated with `python3 -m web.site.scripts.qnx_map`. | `docs/lanes/ln-q1.md`, `ln-q2.md`, `ln-q3.md` |
| `docs/ASSUMPTIONS.md` | The cause of the 2 of 5 VOID development runs (members exiting) replaces "the cause is not found". "Counted runs are single-member, single-thread" now holds for the counted `ventd` runs only; a new item describes the multi-process counted runs under `--hold` and their limits. A P11 row and section. The escaped-wait item names what is still UNCOVERED and drops a real-time interval value. The bench item says the twin bench uses `--admit-only` from `e093f70`. | `docs/lanes/ln-q1.md` sections 1 to 6, `ln-q2.md`, `ln-q3.md` |
| `README.md` | A "What runs today" list: counted `ventd` runs, multi-process counted runs, coreMQTT, the coverage register (33 of 49 COVERED), the forecast, the PREREG check, the twin bench, the boot image, the planted failures, the site. Each with its evidence path and check command. "Where QNX lives" gains process stop, kernel timeouts, ability drop, slog2, the F key and the boot image. Host checks list all six verifiers. The twin bench text no longer names the real-time copy's period. | all lane notes |
| `JUDGES.md` | Section 1 adds the coreMQTT result with its caveat. Section 3 adds the counted-mp, coreMQTT, coverage and PREREG checks with their exact output. The QNX table gains six rows. "What is not claimed" now says what the multi-process runs do and do not cover, the 16 of 49 UNCOVERED rows, the one-byte link, the code each set was recorded at, and the fresh calibration result. | all lane notes |
| `web/site/evidence.html`, `web/site/tests/pages.test.ts` | The second `#limits` sentence now covers the counted runs under `--hold` (the test pins it). A new section, "More runs on the QNX 8.0 guest", lists the multi-process set, coreMQTT and the coverage register, each with its result, a link to the logs and its verifier command, labelled as checked by the Python verifier, not in the browser. | `docs/lanes/ln-web.md` "For the shared files" |
| `web/site/judge.html` | One line in "What these runs are" points to the new section. | |
| `.github/workflows/ci.yml` | The host-python job runs `python3 -B -I tools/verify_realprog.py`. | `docs/lanes/ln-q2.md` |

Not changed: the how-it-works diagram (`web/site/src/how-diagram.ts`). LN-Q3 already changed its SLM text, and no other label became untrue.

## How the JUDGES commands were checked

`judge_check.py` (below) parses section 3 of `JUDGES.md` in a fresh clone, runs each command block with `sh -c`, and compares the output with the text block after it, byte for byte (the PREREG line's evidence-commit count may differ; it did not). It then checks `git status` is clean, since the tamper block must put the log back.

Results, each from a fresh `git clone -b lane/ln-docs-fold` of GitHub:

| Where | Python | Commit | Result |
|---|---|---|---|
| Mac | 3.14.7 | `505d00d` | 7 of 7 blocks the same, `git status` clean |
| Docker `python:3.12`, aarch64 | 3.12.16 | `505d00d` | 7 of 7 the same, clean |
| Docker `python:3.11`, aarch64 | 3.11.18 | `be8f93d` | 7 of 7 the same, clean; the section 3 blocks are byte-identical at `505d00d` |
| Red: the Mac clone with one expected line changed (`33 COVERED` to `34 COVERED`) | 3.14.7 | `23d2182` | 1 block DIFFERENT, exit 1 |

The PREREG line read `39a1f5552214 precedes 65 evidence commit(s)` in each run.

Found on the way: with the Mac's system Python 3.9.6, `--counted`, `--counted-mp`, `--coverage` and `--forecast` exit 1 (`--prereg` and `verify_realprog.py` exit 0). `datetime.fromisoformat()` before Python 3.11 rejects the logs' `Z` suffix (`tools/verify_evidence.py:130-131`). README and JUDGES used to say "Python 3"; they now say 3.11 or later. The verifier itself is not changed here (not this lane's file). A tools lane could accept `Z` on older Pythons, or check the version and say so.

```python
"""Run every command block in JUDGES.md section 3 from a fresh clone and compare
its output with the text block that follows it. Usage: judge_check.py CLONE_DIR"""
import re
import subprocess
import sys
from pathlib import Path

clone = Path(sys.argv[1])
text = (clone / "JUDGES.md").read_text(encoding="utf-8")
section = text.split("## 3.", 1)[1].split("## 4.", 1)[0]
blocks = re.findall(r"```(sh|text)\n(.*?)```", section, re.S)
if not blocks or blocks[0][0] != "sh" or "git clone" not in blocks[0][1]:
    sys.exit("first block is not the clone block")
pairs = []
rest = blocks[1:]
for i in range(0, len(rest), 2):
    (k1, code), (k2, want) = rest[i], rest[i + 1]
    if (k1, k2) != ("sh", "text"):
        sys.exit(f"block pair {i} is {k1},{k2}")
    pairs.append((code, want))
print(f"python {sys.version.split()[0]}; {len(pairs)} command blocks")
bad = 0
for code, want in pairs:
    got = subprocess.run(["sh", "-c", code], cwd=clone, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True).stdout
    if "--prereg" in code:
        pattern = re.escape(want).replace(re.escape("65"), r"\d+")
        ok = re.fullmatch(pattern, got) is not None
    else:
        ok = got == want
    first = code.strip().splitlines()[-1][:90] if "checkout" in code else code.strip().splitlines()[0][:90]
    print(f"{'SAME' if ok else 'DIFFERENT'}: {first}")
    if not ok:
        bad += 1
        print("--- want ---\n" + want + "--- got ---\n" + got + "---")
status = subprocess.run(["git", "status", "--porcelain"], cwd=clone, capture_output=True, text=True).stdout
print("git status after:", "clean" if not status else status)
print("RESULT:", "ALL SAME" if bad == 0 and not status else f"{bad} DIFFERENT")
sys.exit(1 if bad or status else 0)
```

## Local CI (mirror of `.github/workflows/ci.yml`)

At `3970ed8` and again at the head (see the PR): `check_repo`, `check_banned_api`, `check_trailers`, the host tests (287, 2 skipped), `numbers --check` (28 markers), `--prereg`, `--counted`, `--counted-mp`, `--forecast`, `--coverage` and `verify_realprog.py` each exit 0. Site: `npm ci`, `npm run lint`, `npm run test` (233 tests), `npm run build` and `npm run e2e` (60 passed, 4 skipped; axe in Chromium and WebKit at 1440 and 390 px) each exit 0 after the review fixes. The README's "4 host tests call git and fail without a repository" was rechecked in a copy without `.git`: 3 errors and 1 failure, all in `test_qnx_map` and `test_bench`.

## Review

One Codex (GPT-6.2 Sol, read-only) claims audit of `340784e..be8f93d`: 19 findings (2 high, 11 medium, 6 low). Each was checked against the code or the evidence before acting.

- Fixed: the Python floor (high, confirmed with Python 3.9.6, 3.11.18, 3.12.16 and 3.14.7); the `--hold` wording now says what a quiet scan shows (the group was quiet together when the last member stopped); PREREG claims now say they check commit order; the coreMQTT transport is "accepts at most one byte per send call", which makes the incomplete send the bug needs (the upstream loop in `realprog/coremqtt/upstream-v2.2.0/source/core_mqtt.c` gives up on any incomplete send, not only a partial write), and no longer mentions TCP; only `v2.3.0` reached day 100; timed waits park until the deadline or an earlier signal, and `cond_until()` and `timed_masked()` are named; immediate timeouts apply to a call that would block; `longnight check` hashes the listed files and checks that `/dev/warp` exists; the watchdog's stale rule has a fixed minimum; the beat file holds each copy's state and slog2 holds the changes; the exit-cause item says what the original logs show and that the libc check is private; a park on warpd counts as quiet; `--counted` (not `--counted-mp`) rejects second-thread events; multi-process runs admit one or two processes; `teardown.txt` names the stopped run (run 3 in the no-F bench); the swap endpoint checks the peer address and a token; the forecast is computed before the fault from samples through day 20; "49 entries" and the libc chain in the mutant description; slog2 filters per buffer set; the judge page says the coreMQTT bug is upstream, not planted.
- Partly disputed: finding 2 said a scan can skip an exiting member or one it could not hold. In `engine/warpd/main.cpp` `group_quiet()` (lines 594 to 615) a leaving, exiting or unheld member is marked busy, so warpd does not release on that scan. The wording was made exact anyway.
- Accepted, not changed: finding 17. `evidence/boot/boot-pass-20261211T200722Z/result.json` and the twin-bench `placement.txt` show our own programs' configured wake periods in their process arguments. These are settings of our software, not timings of QNX, and existing evidence is never edited. The docs no longer repeat the real-time value.
- CANNOT VERIFY here: the hosted site (finding 18). Nothing is deployed from this lane. JUDGES now says what the source does: the browser checks the 15 counted `ventd` logs; the other sets list Python commands.

No second round: the round found wording, not product code defects, so it does not earn another round under the review stopping rule.

## Not done, and why

- **A newer bench on `/panel`** (the twin bench with the F key, event hash and forecast on the card). CHOSEN: outside this brief. It is one entry in `web/site/benches.json` and one run of `web/site/scripts/bench_evidence.py`; the e2e test pins the current default bench path.
- **Browser checks for the new sets.** CHOSEN: `web/site/src/evidence.ts` checks `ventd` cases only; the multi-process and coreMQTT logs have other rules. The new section says the Python verifier checks them, not the browser.
- **The coverage register and coreMQTT runs at the merged head.** FORCED: guest work is outside this lane. JUDGES says both were recorded at `4cda82c`, before the multi-process warpd changes merged.
- **The verifier's Python 3.9 failure.** FORCED: `tools/verify_evidence.py` is not this lane's file. The docs state the floor instead.
