#!/usr/bin/env python3
"""`longnight check` on the guest, green on a cold boot of our image, red otherwise.

    python3 -I tests/guest/boot_check.py --expect pass --image <ifs-ln.bin>
    python3 -I tests/guest/boot_check.py --expect warp-missing --image <ifs-ln.bin>
    python3 -I tests/guest/boot_check.py --expect not-our-image

pass          the guest booted our image (tools/build_ifs_ln.py) a moment ago;
              /proc/boot/longnight check must exit 0. The record also keeps
              the boot bench's processes from pidin (priority and runmask),
              `cat /dev/warp`, and our own slog2 lines without their times.
warp-missing  a broken piece: the boot bench is stopped first, so /dev/warp is
              gone and the check must exit 11.
not-our-image the guest runs the stock quickstart image: build-qnx's longnight
              is pushed to /tmp and run there; with no image manifest in
              /proc/boot the check must exit 10.

The binaries must come from engine/build.py at the commit checked out now
(build-qnx/build-record.json). With --image, the image's SHA-256 and its
manifest (/proc/boot/ln-image.txt, our own files' hashes) are recorded too,
and the manifest's code_sha must be this commit. Evidence goes to
evidence/boot/<run_id>/ and evidence/boot/runs.json, or with --evidence-dir DIR
(a new folder directly under evidence/) to DIR/<run_id>/ and DIR/runs.json.

The check's status is read twice: the guest echoes it, and the same status is
the last command's, so tools/guest.py returns it as its own exit code. The
result records both (exit, guest_rc), and with --evidence-dir both must equal
the wanted status.

Exit status: 0 when the check ended as expected, 1 otherwise, 2 when the run
could not be set up.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "guest"))

from engine.run_counted import build_record_problem, git, guest, guest_env  # noqa: E402
from bench import placement_problems, slog2_public  # noqa: E402

EVIDENCE = ROOT / "evidence" / "boot"
EXPECT = {"pass": 0, "warp-missing": 11, "not-our-image": 10}
BOOT = "/tmp/ln-boot"


def booted_kernel() -> Path | None:
    """The boot image the running guest's QEMU was started with (its -kernel file)."""
    run_dir = Path(guest_env()["QNX_GUEST_SOCK"]).parent
    pid = (run_dir / "qemu.pid").read_text().strip()
    argv = shlex.split(subprocess.run(["ps", "-o", "command=", "-p", pid], capture_output=True, text=True,
                                      check=True).stdout.strip())
    if "-kernel" not in argv or argv.index("-kernel") + 1 >= len(argv):
        return None
    return (run_dir / argv[argv.index("-kernel") + 1]).resolve()


def sh(command: str, timeout: float = 120) -> tuple[int, str]:
    res = guest("run", "--timeout", str(int(timeout)), "--", command, timeout=timeout)
    return res.returncode, res.stdout


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--expect", choices=sorted(EXPECT), required=True)
    ap.add_argument("--image", type=Path, help="the ifs-ln.bin the guest booted")
    ap.add_argument("--evidence-dir", type=Path, metavar="DIR",
                    help="a new folder directly under evidence/ for this repeat")
    args = ap.parse_args(argv)
    evidence = EVIDENCE
    if args.evidence_dir is not None:
        evidence = args.evidence_dir.resolve()
        if evidence.parent != (ROOT / "evidence").resolve() or evidence == EVIDENCE.resolve():
            ap.error("--evidence-dir must be a new folder directly under evidence/")
    code_sha = git("rev-parse", "HEAD")
    record = json.loads((ROOT / "build-qnx" / "build-record.json").read_text()) \
        if (ROOT / "build-qnx" / "build-record.json").exists() else None
    binary = ROOT / "build-qnx" / "engine" / "longnight"
    problem = build_record_problem(record, code_sha, {"longnight": hashlib.sha256(binary.read_bytes()).hexdigest()}
                                   if binary.exists() else {}, {"longnight": "build-qnx/engine/longnight"})
    if problem:
        print(f"boot_check: {problem}", file=sys.stderr)
        return 2
    if args.expect != "not-our-image" and args.image is None:
        print("boot_check: --image is needed for our image", file=sys.stderr)
        return 2
    identity = guest("run", "--", "uname -a")
    uname = identity.stdout.strip()
    if identity.returncode or not uname.startswith("QNX "):
        print("boot_check: could not read the guest uname", file=sys.stderr)
        return 2
    info: dict = {"guest_uname": uname}
    if args.expect == "not-our-image":
        rc, out = sh("[ -e /proc/boot/ln-image.txt ] && echo ours || echo stock")
        if "stock" not in out:
            print("boot_check: the guest runs our image; boot the stock one for this red run", file=sys.stderr)
            return 2
        sh("rm -rf /tmp/ln-check; mkdir -p /tmp/ln-check")
        if guest("push", str(binary), "/tmp/ln-check/longnight", "--exec").returncode != 0:
            return 2
        command = "sudo -n /tmp/ln-check/longnight check"
    else:
        data = args.image.read_bytes()
        info["image_sha256"] = hashlib.sha256(data).hexdigest()
        info["image_bytes"] = len(data)
        # The image named here must be the one QEMU booted (its path, and the
        # SHA-256 the run script recorded when it launched QEMU), and the
        # guest's manifest must be the one the builder wrote beside that image.
        launched = args.image.resolve().parent / "launch-kernel.sha256"
        if (booted_kernel() != args.image.resolve() or not launched.exists()
                or launched.read_text().strip() != info["image_sha256"]):
            print("boot_check: the guest's QEMU did not boot that image", file=sys.stderr)
            return 2
        sidecar = args.image.with_name(args.image.name + ".manifest")
        rc, manifest = sh("cat /proc/boot/ln-image.txt")
        info["manifest"] = manifest.strip()
        if rc or not sidecar.exists() or sidecar.read_text().strip() != manifest.strip():
            print("boot_check: the guest's manifest is not the one built beside that image", file=sys.stderr)
            return 2
        if f"code_sha {code_sha}" not in manifest or "build trial" in manifest:
            print("boot_check: the booted image was not built from this commit (or was a trial build)",
                  file=sys.stderr)
            return 2
        if args.expect == "warp-missing":
            sh(f"for p in $(sudo -n pidin arg | grep 'slm -n /dev/slm_lnboot' | grep -v grep | awk '{{print $1}}'); "
               f"do sudo -n kill -TERM $p; done; i=0; while [ -e /dev/warp ] && [ $i -lt 50 ]; do sleep 0.2; "
               f"i=$((i+1)); done", timeout=60)
        else:
            # The boot bench: its processes, their priorities and CPUs, and the clock server.
            rc, procs = sh("sudo -n pidin arg")
            lines = [ln.strip() for ln in procs.splitlines()
                     if re.match(r"^\s*\d+\s+/proc/boot/(?:warpd|ventd|lnwatch|lnbridge|slm -n /dev/slm_lnboot)\s", ln)]
            info["boot_bench"] = lines
            collected = rc == 0 and any("/proc/boot/slm " in line for line in lines)
            rows = []
            for line in lines:
                pid = line.split()[0]
                row_rc, report = sh(f"sudo -n pidin -p {pid}")
                mask_rc, masks = sh(f"sudo -n pidin -p {pid} rmasks")
                row = "\n".join(report.splitlines()[1:]).strip()
                mask = "\n".join(m for m in masks.splitlines() if "runmask" in m.lower()).strip()
                collected &= row_rc == mask_rc == 0 and row.startswith(pid + " ") and bool(mask)
                rows.append(f"{line}\n{row}\n{mask}")
            info["placement"] = rows
            collected &= not placement_problems("\n\n".join(rows).replace("/proc/boot/", ""))
            rc, warp = sh("cat /dev/warp")
            info["cat_dev_warp"] = warp.strip()
            collected &= rc == 0 and warp.strip().startswith("virtual day ")
        command = "sudo -n /proc/boot/longnight check"
    # The guest echoes the exit status itself: on this console the status the
    # driver read back was sometimes 1 for another nonzero status.
    # Longer than the check's own 120 s alarm, so the check reports a timeout itself.
    # The subshell's exit leaves the check's status as the last command's, so
    # guest.py's own exit code is the guest's status too.
    res = guest("run", "--timeout", "200", "--", f"{command}; s=$?; echo longnight-exit=$s; (exit $s)", timeout=200)
    guest_rc = res.returncode
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("longnight check: ")]
    status = re.findall(r"^longnight-exit=(\d+)$", res.stdout, re.M)
    exit_status = int(status[0]) if len(status) == 1 else None
    if args.expect == "pass":
        rc, slog2 = sh("sudo -n slog2info -b warpd,lnwatch")
        info["slog2"], dropped = slog2_public(slog2)
        info["slog2_dropped_lines"] = dropped
        collected &= rc == 0 and dropped == 0
        for name in ("lnwatch", "warpd"):
            collected &= bool(re.search(rf"^{name}\.\d+ ready: ", info["slog2"], re.M))
    started = datetime.now(timezone.utc).replace(microsecond=0)
    run_id = f"boot-{args.expect}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    folder = evidence / run_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "check.txt").write_text(f"$ {command.replace('sudo -n ', '')}\n" + "\n".join(lines) +
                                      f"\nexit status {exit_status}\n")
    ok = exit_status == EXPECT[args.expect] and bool(lines)
    if args.evidence_dir is not None:
        ok = ok and guest_rc == EXPECT[args.expect]
    if args.expect == "pass":
        ok = ok and guest_rc == 0 and lines[-1] == "longnight check: PASS" and collected
    result = {"run_id": run_id, "code_sha": code_sha, "expect": args.expect, "want_exit": EXPECT[args.expect],
              "exit": exit_status, "guest_rc": guest_rc, "pass": ok, "longnight_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
              **info}
    (folder / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    manifest = json.loads((evidence / "runs.json").read_text()) if (evidence / "runs.json").exists() else {"runs": []}
    manifest["runs"].append({"run_id": run_id, "code_sha": code_sha, "expect": args.expect,
                             "exit": exit_status, "guest_rc": guest_rc, "pass": ok})
    (evidence / "runs.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    print("\n".join(lines))
    print(f"exit {exit_status}, guest.py rc {guest_rc}, want {EXPECT[args.expect]}: {'PASS' if ok else 'FAIL'}")
    print(f"evidence: {folder.relative_to(ROOT).as_posix()}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
