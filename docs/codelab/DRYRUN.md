# Dry run the SLM codelab

Use the disposable QNX 8.0 x86_64 QEMU quickstart guest and the local SDP 8.0 container. Run from this worktree. Set `QNX_GUEST_SOCK` to the console socket if this worktree has no local guest configuration. Use the guest's existing `sudo -n` access. Keep guest credentials out of the log.

## Build and stage the exact article blocks

Run on the host. The two generated scripts contain the command blocks from the article in the order shown below. Each output marker names one placeholder to fill.

```bash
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
assert article.count(b"PASTE REAL OUTPUT FROM THE GUEST DRY RUN") == 6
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

If the runner aborts before cleanup, read the lab log and inspect the guest's process list. Stop only the SLM process whose arguments include `-n /dev/slm_codelab`. Confirm the original system process is still present. Use a fresh guest snapshot before repeating. Keep the local capture private.

## VERIFY items

1. **V1** Run `launch`, `startup`, and `manual`. Confirm the XML parser accepts the root, components, repair rule, pathname wait, and the stateless dependency. Confirm the ready path is absent at the start of each run and the reporter's recorded start follows the heartbeat's. Check the reporter stays active with the same PID after the heartbeat dies.
2. **V2** Check the documented `-r none` global fallback and the explicit `restart` with `backoff` using the green, red, green sequence. Check that the negative XML differs by just the repair line. Check the private SLM log for configuration errors. The lab checks recovery with the backoff rule set. It does not measure retry delays or exercise repeated failed spawn attempts.
3. **V3** Check `-n` on the private endpoint and `-V` for console logging. Confirm the background PID is the lab instance, and TERM stops just that instance and its children. Check the final node and system PID assertions.
4. **V4** Confirm the active query with a PID and `listall` return the expected component names on this image. Check the slog2 buffer filter and the timestamp-free tick lines on startup and after repair.
5. **V5** Confirm `slay -9 -m pid` targets the saved lab heartbeat PID. Check its disappearance, the new active PID, the new ticks, and the unchanged reporter PID.
6. **V6** Run the shell test against all three fresh instances. Confirm it checks for recovery up to 20 times and prints the check count when the heartbeat stays down. The test prints PIDs and restart counts without elapsed times. Require exit statuses 0, 1, and 0. The negative control passes the lab only when the test itself fails with status 1 for the missing restart.

## Source notes

Paths starting with `research/` are relative to the local **QNX Global Hackathon** research workspace. Other source paths are relative to this repo.

- `research/sponsor/SP1-answer-key.md:32` records the example survey and the documented XML features. Line 199 records the repair actions, default restart, backoff, and retry limit. The [QNX SLM reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slm.html) supplies the exact stateless, pathname wait, and global recovery syntax.
- `research/sponsor/SP2-stack-people-contrib-risks.md:262` records SLM on the image and the proposed `slay` demo. Lines 258 and 364 explain why kernel and middleware timings stay out of the article.
- `research/TECH-AND-SPONSORS.md:255` records which utilities are on the guest. Line 272 records the official code example gap.
- `research/CORRECTIONS-WAVE2-2026-12-10.md:9` names QPLMS as the HAM replacement and records its absence from this image. Line 10 records SLM presence and deprecation status.
- `docs/ASSUMPTIONS.md:98` to `101` and `probes/run_p8.sh:12` to `18` and `42` to `55` give the earlier one-component probe. `docs/QNX-MAP.md:25` records the planned aged-twin restart in Long Night.
