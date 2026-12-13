# Dry run the SLM codelab

Use the disposable QNX 8.0 x86_64 QEMU quickstart guest and the local SDP 8.0 container. Set `QNX_GUEST_SOCK` to the console socket if your checkout has no local guest configuration. Use the guest's existing `sudo -n` access. Keep guest credentials out of the log.

## Build and stage the exact article blocks

Run on the host from a separate checkout of `11a6908`, the article revision that first included the recorded output. The extractor below uses the comment markers in that revision. The published article keeps the same command and output blocks. The two generated scripts contain the command blocks in the order shown below.

```bash
set -e
work=$(mktemp -d "${TMPDIR:-/tmp}/qnx-slm-lab.XXXXXX")
cp docs/codelab/src/heartbeatd.c docs/codelab/src/reporterd.c docs/codelab/src/slm.xml docs/codelab/src/test-restart.sh "$work/"

python3 -I - "$work" <<'PY'
import re
import sys
from pathlib import Path

work = Path(sys.argv[1])
article = Path("docs/codelab/keep-a-qnx-service-alive-with-slm.md").read_bytes()
blocks = re.findall(
    rb"^<!-- dry-run: ([a-z-]+) -->\n```(?:bash|sh)\n(.*?)^```$",
    article,
    re.MULTILINE | re.DOTALL,
)
expected = [
    b"build", b"install", b"launch", b"startup", b"manual", b"first-green",
    b"red", b"restored-green", b"cleanup",
]
assert [name for name, _ in blocks] == expected
# 6 placeholders before the first recorded run, 0 once its output is pasted in.
assert article.count(b"PASTE REAL OUTPUT FROM THE GUEST DRY RUN") in (0, 6)
(work / "build.sh").write_bytes(b"set -e\n" + blocks[0][1])
with (work / "guest-run.sh").open("wb") as script:
    script.write(b"set -e\nstaging=$1\n")
    for name, commands in blocks[1:]:
        script.write(b"printf '\\n[%s]\\n' '" + name + b"'\n")
        script.write(commands)
    script.write(b"printf '[complete]\\n'\n")
PY

docker_dir=$(docker exec qnx-dev mktemp -d /tmp/qnx-slm-lab.XXXXXX)
docker cp "$work/." "qnx-dev:$docker_dir/"
docker exec qnx-dev bash -lc '. "$HOME/qnx800/qnxsdp-env.sh" && cd "$1" && bash build.sh' bash "$docker_dir"
docker cp "qnx-dev:$docker_dir/heartbeatd" "$work/heartbeatd"
docker cp "qnx-dev:$docker_dir/reporterd" "$work/reporterd"
```

Require both `qcc` commands to exit 0 and both executable files to copy out of the container. Run the next block in the same host shell.

```bash
python3 -I tools/guest.py run -- 'sudo -n true &&
    test ! -e /dev/slm_codelab &&
    test ! -e /tmp/qnx-slm-lab &&
    command -v slog2info >/dev/null &&
    command -v slay >/dev/null &&
    command -v sleep >/dev/null &&
    command -v rm >/dev/null &&
    mkdir -m 700 /tmp/qnx-slm-lab-inbox'
python3 -I tools/guest.py push "$work/heartbeatd" /tmp/qnx-slm-lab-inbox/heartbeatd
python3 -I tools/guest.py push "$work/reporterd" /tmp/qnx-slm-lab-inbox/reporterd
python3 -I tools/guest.py push "$work/slm.xml" /tmp/qnx-slm-lab-inbox/slm.xml
python3 -I tools/guest.py push "$work/test-restart.sh" /tmp/qnx-slm-lab-inbox/test-restart.sh
python3 -I tools/guest.py push "$work/guest-run.sh" /tmp/qnx-slm-lab-inbox/guest-run.sh
```

The preflight must exit 0. Each transfer must exit 0 with the guest hash confirmed. Stop on any failure. If a path already exists, check who owns it before you reuse the guest.

## Run and capture the guest session

```bash
python3 -I tools/guest.py run --timeout 180 -- sudo -n sh /tmp/qnx-slm-lab-inbox/guest-run.sh /tmp/qnx-slm-lab-inbox > "$work/guest-output.txt" 2>&1
guest_status=$?
cat "$work/guest-output.txt"
test "$guest_status" -eq 0 && grep -Fx '[complete]' "$work/guest-output.txt"
```

Check every success signal before you fill the placeholders. Copy each section's actual output, with the marker removed. The counter values and PIDs belong to this run. Keep timestamps, elapsed times, and any raw SLM logs out of the article.

| Order | Exact command block in the article | Required guest result |
| --- | --- | --- |
| 1 | `install` | Root creates a new lab directory and installs the four files. No output block. |
| 2 | `launch` | The saved background PID stays up and the private node reports both lab PIDs active. No output block. |
| 3 | `startup` | Both component names appear. The start file has one heartbeat line followed by one reporter line. Slog2 shows ticks for that heartbeat PID. Paste in **Start the private SLM instance**. |
| 4 | `manual` | The old heartbeat PID disappears. The start file adds one heartbeat line with a different PID and no other reporter line. Slog2 shows ticks for the new heartbeat PID. Paste in **Kill the heartbeat and observe recovery**. |
| 5 | `first-green` | The shell test exits 0 with its PASS line. The replacement PID differs, the restart count rises, and the reporter keeps its PID. Paste at the first test run. |
| 6 | `red` | The same test exits 1 with the heartbeat-stayed-down line and an unchanged count. The wrapper prints the test exit status and continues. An ERROR line or a different status fails the dry run. Paste at the test with repair removed. |
| 7 | `restored-green` | The original XML yields a fresh PASS and exit 0. Paste at the test after restoring the rule. |
| 8 | `cleanup` | Both lab PIDs are gone, the private node is gone, and the original system SLM PID is still present. Paste in **Clean up and try the next step**. |

If the runner aborts before cleanup, read the lab log and inspect the guest's process list. Stop only the SLM process whose arguments include `-n /dev/slm_codelab`. Confirm the original system process is still present. Keep the local capture private.

On this image `/tmp` is on the guest disk and survives a reboot. Before repeating, remove `/tmp/qnx-slm-lab` and `/tmp/qnx-slm-lab-inbox` as root, or use a fresh guest disk; the preflight refuses to start while either exists.

## VERIFY items

1. **V1** Run `launch`, `startup`, and `manual`. Confirm the XML parser accepts the root, components, repair rule, pathname wait, and the stateless dependency. Confirm the ready path is absent at the start of each run and the reporter's recorded start follows the heartbeat's. Check the reporter stays active with the same PID after the heartbeat dies.
2. **V2** Check the documented `-r none` global fallback and the explicit `restart` with `backoff` using the green, red, green sequence. Check that the negative XML differs by just the repair line. Check the private SLM log for configuration errors. The lab checks recovery with the backoff rule set. It does not measure retry delays or exercise repeated failed spawn attempts.
3. **V3** Check `-n` on the private endpoint and `-V` for console logging. Confirm the background PID is the lab instance, and TERM stops just that instance and its children. Check the final node and system PID assertions.
4. **V4** Confirm the active query with a PID and `listall` return the expected component names on this image. Check the slog2 buffer filter and the timestamp-free tick lines on startup and after repair.
5. **V5** Confirm `slay -9 -m pid` targets the saved lab heartbeat PID. Check its disappearance, the new active PID, the new ticks, and the unchanged reporter PID.
6. **V6** Run the shell test against all three fresh instances. Confirm it checks for recovery up to 20 times and prints the check count when the heartbeat stays down. The test prints PIDs and restart counts without elapsed times. Require exit statuses 0, 1, and 0. The negative control passes the lab only when the test itself fails with status 1 for the missing restart.

## Recorded run (2026-12-11)

On a fresh boot of the ln QEMU guest (QNX 8.0 x86_64), with the article at `c70ad18`, every block ran as written and the runner printed `[complete]`. The article's six output blocks are that run's output, with trailing spaces removed; the PIDs belong to that run.

- **V1** The XML loaded; `heartbeatd` started first (its start line comes first), `reporterd` after the ready file, and `reporterd` kept its PID through every repair.
- **V2** `-r none` was accepted, the heartbeat's repair rule restarted it (green), and the copy without that line left it down (red, exit status 1), then green again with the original file. The lab checks recovery only; it does not measure the backoff delay.
- **V3** The private node answered queries; stopping the saved instance removed the node and both lab PIDs, and the system SLM PID stayed the same.
- **V4** `slmctl active -p` and `listall` returned the two component names; the filtered slog2 lines carry no timestamps.
- **V5** `slay -9 -m pid` stopped only the saved heartbeat PID; a new PID started and logged ticks, and the reporter PID did not change.
- **V6** The shell test gave exit statuses 0, 1 and 0, and the red run reported 20 checks.

Two defects were found and fixed on the way (`c70ad18`): `stop_lab` checked for the stopped components before SLM had finished stopping them, and the green blocks skipped the test silently when the lab could not restart.

The clean-up block got one more line after this run. It removes the lab directory, so the first `mkdir` works on a second run. The line it prints did not change. The next section records the edited block on the guest.

## Second run with the edited clean-up (2026-12-12)

I ran the lab two times in a row on a fresh boot of a QNX 8.0 x86_64 quickstart guest, with the article at `81edae4`. The lab's guest steps ran as written, in order, in one shell. The second run started at the first guest step and used the same staging directory. I removed nothing by hand between the two runs. The [full output](second-run-output.txt) has trailing spaces removed.

- **Both runs** passed every step. The test gave PASS, then the expected FAIL with exit status 1, then PASS. The lab PIDs are new in each run.
- **Clean-up** printed its line both times. After each run the lab directory and the private node were gone, and the system SLM PID stayed the same.
- **Control.** I ran the clean-up block without the new line, then the first guest step again. `mkdir` failed with `File exists`, and the step gave exit status 1. The block for a closed child shell then removed the lab.

## Source notes

- The [QNX SLM reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slm.html) supplies the XML syntax, the repair actions and the global recovery option. The [QNX slay reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slay.html) supplies `slay -m pid`.
- `docs/ASSUMPTIONS.md` (P8) and `probes/run_p8.sh` in this repo give the earlier one-component SLM probe on the same guest.
