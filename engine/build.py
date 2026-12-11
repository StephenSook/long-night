#!/usr/bin/env python3
"""Build the engine, libwarp, ventd and the on-target tests in the qnx-dev container.

The worktree is not mounted in the container, so this copies the sources in
(tar over docker exec), runs make there, and copies build-qnx/ back out. The
binaries stay in build-qnx/ (gitignored); they are never committed.

Usage: python3 -I engine/build.py [make-dir ...]   (default: every dir that has a Makefile)
Exit status: make's, or 125 if the container step itself failed.
"""
from __future__ import annotations

import io
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTAINER = "qnx-dev"
REMOTE = "lnb"  # under the container user's home
SOURCES = ["engine", "libwarp", "ventd", "tests/target"]
SKIP_PARTS = {"__pycache__", "build-qnx"}


def source_tar() -> bytes:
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
    dirs = argv or [d for d in SOURCES if (ROOT / d / "Makefile").is_file()]
    makes = " && ".join(f"make -C {d}" for d in dirs)
    script = (
        f"mkdir -p ~/{REMOTE} && find ~/{REMOTE} -mindepth 1 -delete && tar -C ~/{REMOTE} -xf - && "
        f"cd ~/{REMOTE} && source ~/qnx800/qnxsdp-env.sh >/dev/null && {makes}"
    )
    built = subprocess.run(["docker", "exec", "-i", CONTAINER, "bash", "-c", script], input=source_tar())
    if built.returncode != 0:
        print(f"build: make failed (exit {built.returncode})", file=sys.stderr)
        return built.returncode
    out = subprocess.run(
        ["docker", "exec", CONTAINER, "bash", "-c", f"tar -C ~/{REMOTE} -cf - build-qnx"], capture_output=True
    )
    if out.returncode != 0 or not out.stdout:
        print("build: could not copy build-qnx/ out of the container", file=sys.stderr)
        return 125
    with tarfile.open(fileobj=io.BytesIO(out.stdout), mode="r") as tar:
        members = [m for m in tar.getmembers() if m.name.startswith("build-qnx") and ".." not in m.name.split("/")]
        tar.extractall(ROOT, members=members, filter="data")
    names = sorted(m.name for m in members if m.isfile())
    print(f"build: ok, {len(names)} files in build-qnx/")
    for n in names:
        print(f"  {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
