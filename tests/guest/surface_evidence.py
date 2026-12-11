#!/usr/bin/env python3
"""Run tools/surface_check.py on the counted ventd and on the three planted fixtures, and keep the transcripts.

The counted ventd is rebuilt from the commit its counted runs name
(evidence/counted-3/runs.json) and must hash to the ventd those receipts
record, so the check reads the same file the counted runs ran. The planted
fixtures (ventd/planted/) and the current ventd are built from HEAD. Builds run
in the qnx-dev container from `git archive`, never from the working tree, into
build-qnx/surface/<commit>/ (gitignored).

Each binary gets one transcript in evidence/surface-check/: what it is, the
commit it was built from, its SHA-256, the surface_check command, its full
output and exit status, and the verdict it must give. A planted fixture must
FAIL (exit 1); a ventd must PASS (exit 0). The last transcript runs all three
fixtures with --expect-fail, which exits 0 only if every one of them fails.

Usage: python3 -I tests/guest/surface_evidence.py
Exit status: 0 every result as expected, 1 otherwise, 2 for a build or git error.
"""
from __future__ import annotations

import hashlib
import io
import json
import secrets
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "evidence" / "surface-check"
CONTAINER = "qnx-dev"
PLANTED = ["clockcycles", "nanosleep", "thread"]


def git(*args: str, text: bool = True):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=text, check=True).stdout


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_ventd(commit: str) -> Path:
    """make -C ventd from `git archive commit` in the container; returns the local build-qnx copy."""
    sources = git("archive", "--format=tar", commit, "--", "ventd", "engine/include", text=False)
    work = f"~/lnb-builds/surface-{secrets.token_hex(6)}"
    script = (f"mkdir -p {work} && tar -C {work} -xf - && cd {work} && "
              f"source ~/qnx800/qnxsdp-env.sh >/dev/null && make -C ventd >/dev/null")
    try:
        built = subprocess.run(["docker", "exec", "-i", CONTAINER, "bash", "-c", script], input=sources)
        if built.returncode != 0:
            raise RuntimeError(f"make -C ventd at {commit[:12]} failed (exit {built.returncode})")
        out = subprocess.run(["docker", "exec", CONTAINER, "bash", "-c", f"tar -C {work}/build-qnx -cf - ventd"],
                             capture_output=True)
    finally:
        subprocess.run(["docker", "exec", CONTAINER, "bash", "-c", f"find {work} -delete"], capture_output=True)
    if out.returncode != 0 or not out.stdout:
        raise RuntimeError("could not copy the build out of the container")
    dest = ROOT / "build-qnx" / "surface" / commit[:12]
    with tarfile.open(fileobj=io.BytesIO(out.stdout), mode="r") as tar:
        members = [m for m in tar.getmembers() if ".." not in m.name.split("/")]
        tar.extractall(dest, members=members, filter="data")
    return dest / "ventd" / "ventd"


def run_check(files: list[Path], expect_fail: bool) -> tuple[list[str], int, str]:
    rel = [f.relative_to(ROOT).as_posix() for f in files]
    argv = ["python3", "-I", "tools/surface_check.py", *rel] + (["--expect-fail"] if expect_fail else [])
    res = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "surface_check.py"), *rel]
                         + (["--expect-fail"] if expect_fail else []), cwd=ROOT, capture_output=True, text=True)
    return argv, res.returncode, (res.stdout + res.stderr).strip()


def transcript(name: str, what: str, commit: str, files: list[Path], expect_fail: bool, want_rc: int,
               extra: str = "") -> bool:
    argv, rc, output = run_check(files, expect_fail)
    verdicts = [line.rsplit(": ", 1)[1] for line in output.splitlines()
                if not line.startswith(" ") and line.rsplit(": ", 1)[-1] in ("PASS", "FAIL")]
    want = "FAIL" if (expect_fail or want_rc == 1) else "PASS"
    ok = rc == want_rc and len(verdicts) == len(files) and all(v == want for v in verdicts)
    lines = [f"check: {name}", f"what: {what}", f"built from commit: {commit}"]
    lines += [f"file: {f.relative_to(ROOT).as_posix()} sha256 {sha(f)}" for f in files]
    if extra:
        lines.append(extra)
    lines += [f"command: {' '.join(argv)}", f"expected: every file {want}, exit {want_rc}",
              f"exit: {rc}", "--- output ---", output, "--- end ---",
              f"verdict: {'as expected' if ok else 'NOT as expected'}"]
    (OUT / f"{name}.txt").write_text("\n".join(lines) + "\n")
    print(f"{name}: exit {rc}, {'as expected' if ok else 'NOT as expected'}")
    return ok


def main() -> int:
    if git("status", "--porcelain", "--", "ventd", "tools/surface_check.py", "tools/elfsyms.py"):
        print("surface_evidence: commit ventd/ and tools/ first, so the commit named is the code checked")
        return 2
    runs = json.loads((ROOT / "evidence" / "counted-3" / "runs.json").read_text())["runs"]
    counted = {r["code_sha"] for r in runs}
    counted_ventd = {r["binary_sha256"]["ventd"] for r in runs}
    if len(counted) != 1 or len(counted_ventd) != 1:
        print("surface_evidence: the counted receipts do not name one commit and one ventd")
        return 2
    counted_commit, want_sha = counted.pop(), counted_ventd.pop()
    head = git("rev-parse", "HEAD").strip()
    try:
        old = build_ventd(counted_commit)
        new = build_ventd(head)
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"surface_evidence: {error}")
        return 2
    if sha(old) != want_sha:
        print(f"surface_evidence: ventd rebuilt at {counted_commit[:12]} hashes {sha(old)}, "
              f"the counted receipts record {want_sha}; not the same file")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    planted = [new.parent / "planted" / p for p in PLANTED]
    ok = transcript("ventd-counted", "ventd as run in evidence/counted-3 (rebuilt; hash matches the receipts)",
                    counted_commit, [old], False, 0,
                    f"counted receipts (evidence/counted-3/runs.json) record ventd sha256 {want_sha}: match")
    ok &= transcript("ventd-head", "ventd at this commit", head, [new], False, 0)
    for p, f in zip(PLANTED, planted):
        ok &= transcript(f"planted-{p}", f"planted fixture ventd/planted/{p}.c (must be rejected)", head, [f], False, 1)
    ok &= transcript("planted-all-expect-fail", "the three planted fixtures with --expect-fail", head, planted,
                     True, 0)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
