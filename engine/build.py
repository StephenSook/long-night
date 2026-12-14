#!/usr/bin/env python3
"""Build the engine, libwarp, ventd and the on-target tests in the qnx-dev container.

The worktree is not mounted in the container, so this copies the sources in
(tar over docker exec), runs make there, and copies build-qnx/ back out. The
binaries stay in build-qnx/ (gitignored); they are never committed.

By default the sources come from `git archive` of the commit HEAD names when
the build starts, never from the working tree, so the binaries are exactly
that commit's code even if HEAD moves or files change while make runs.
After a full build it writes build-qnx/build-record.json: that commit, and the
SHA-256 of every file built. engine/run_counted.py and tests/guest/coverage.py
use binaries only when that record names the commit they run at and the files
still match.

--worktree builds the working tree as it is (uncommitted changes included,
for trying a change on the guest before committing it). It writes no record,
and removes any old one, so nothing counted or covered can use those files.

Usage: python3 -I engine/build.py [--worktree] [make-dir ...]
       (default: every dir that has a Makefile)
Exit status: make's, 2 for a git error, or 125 if the container step failed.
"""
from __future__ import annotations

import fcntl
import hashlib
import io
import json
import secrets
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTAINER = "qnx-dev"
# Under the container user's home; each build gets its own folder inside it.
# Not "lnb": older copies of this script empty ~/lnb at the start of every build.
REMOTE = "lnb-builds"
SOURCES = ["engine", "libwarp", "ventd", "tests/guest", "realprog/coremqtt"]
SKIP_PARTS = {"__pycache__", "build-qnx"}


def git(*args: str, text: bool = True):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=text, check=True).stdout


def source_tar(commit: str | None) -> bytes:
    """The sources as a tar: `git archive` of commit, or the working tree if commit is None."""
    if commit is not None:
        present = git("ls-tree", "--name-only", commit, "--", *SOURCES).split()
        return git("archive", "--format=tar", commit, "--", *present, text=False)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for top in SOURCES:
            base = ROOT / top
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if path.is_file() and not SKIP_PARTS.intersection(path.relative_to(ROOT).parts):
                    tar.add(path, arcname=path.relative_to(ROOT).as_posix())
    return buf.getvalue()


def main(argv: list[str]) -> int:
    worktree = "--worktree" in argv
    argv = [a for a in argv if a != "--worktree"]
    try:
        commit = None if worktree else git("rev-parse", "HEAD").strip()  # pinned once
        sources = source_tar(commit)
    except subprocess.CalledProcessError as error:
        print(f"build: git failed: {error.stderr}", file=sys.stderr)
        return 2
    output = ROOT / "build-qnx"
    output.mkdir(exist_ok=True)
    with (output / ".build.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return build(argv, commit, sources)


def build(argv: list[str], commit: str | None, sources: bytes) -> int:
    record = ROOT / "build-qnx" / "build-record.json"
    record.unlink(missing_ok=True)  # no record survives until this build has finished
    dirs = argv or [d for d in SOURCES if (ROOT / d / "Makefile").is_file()]
    makes = " && ".join(f"make -C {d}" for d in dirs)
    # A private folder per build, so two worktrees building at once cannot mix
    # their sources or binaries in the container.
    work = f"~/{REMOTE}/{secrets.token_hex(8)}"
    script = (
        f"mkdir -p {work} && tar -C {work} -xf - && "
        f"cd {work} && source ~/qnx800/qnxsdp-env.sh >/dev/null && {makes}"
    )
    try:
        built = subprocess.run(["docker", "exec", "-i", CONTAINER, "bash", "-c", script], input=sources)
        if built.returncode != 0:
            print(f"build: make failed (exit {built.returncode})", file=sys.stderr)
            return built.returncode
        out = subprocess.run(
            ["docker", "exec", CONTAINER, "bash", "-c", f"tar -C {work} -cf - build-qnx"], capture_output=True
        )
    finally:
        subprocess.run(["docker", "exec", CONTAINER, "bash", "-c", f"find {work} -delete"], capture_output=True)
    if out.returncode != 0 or not out.stdout:
        print("build: could not copy build-qnx/ out of the container", file=sys.stderr)
        return 125
    with tarfile.open(fileobj=io.BytesIO(out.stdout), mode="r") as tar:
        members = [m for m in tar.getmembers() if m.name.startswith("build-qnx") and ".." not in m.name.split("/")]
        hashes = {m.name: hashlib.sha256(tar.extractfile(m).read()).hexdigest() for m in members if m.isfile()}
        tar.extractall(ROOT, members=members, filter="data")
    names = sorted(hashes)
    if commit is not None and not argv:  # a partial or working-tree build leaves no record
        write_record(hashes, commit)
    print(f"build: ok, {len(names)} files in build-qnx/ "
          f"({'working tree, no record' if commit is None else 'commit ' + commit[:12]})")
    for n in names:
        print(f"  {n}")
    return 0


def write_record(hashes: dict[str, str], commit: str) -> None:
    record = {
        "source_sha": commit,
        "sources": f"git archive {commit}",
        "sources_dirty": False,  # built from the commit's own tree, never the working tree
        "artifacts": hashes,
    }
    path = ROOT / "build-qnx" / "build-record.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    tmp.replace(path)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
