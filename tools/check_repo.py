#!/usr/bin/env python3
"""Repository guard: fail if QNX SDP material, binaries, images or secrets are tracked or staged.

Walks tracked files plus untracked files that are not gitignored, so a file is
caught before its first commit. Exits 1 on any violation, 2 if it walked too
few files to be meaningful (a scan of nothing is not a clean scan).
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve().relative_to(ROOT).as_posix()
MIN_FILES = 5

BANNED_SUFFIX = (".ifs", ".qcow2", ".img", ".iso", ".raw", ".so", ".a", ".o", ".elf", ".pem", ".key", ".apk", ".aab", ".ipa")
BANNED_NAME = re.compile(r"(^|/)(ifs[^/]*\.bin|qnxsdp-env\.sh|license\.qlic|vm_key(\.pub)?|id_rsa[^/]*|\.env)$")
BANNED_DIR = re.compile(r"(^|/)(qnx800|\.qnx|qnxinstall)/")
SECRET_TEXT = re.compile(
    r"(-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----|ghp_[A-Za-z0-9]{30,}|gho_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9]{32,}|AKIA[0-9A-Z]{16})"
)
ELF_MAGIC = b"\x7fELF"
QNX_TOOLCHAIN = re.compile(r"(\bqcc\b|\bq\+\+|qnxsdp-env|QNX_HOST|QNX_TARGET)")


def files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ".", f":(exclude){SELF}"],
        cwd=ROOT, capture_output=True, check=True,
    ).stdout
    return [f for f in out.decode().split("\0") if f]


def main() -> int:
    walked = 0
    bad: list[str] = []
    for f in files():
        p = ROOT / f
        if f.endswith(BANNED_SUFFIX) or BANNED_NAME.search(f) or BANNED_DIR.search(f):
            bad.append(f"{f}: banned file type or path")
            continue
        if not p.is_file():
            continue
        head = p.read_bytes()[:4]
        walked += 1
        if head == ELF_MAGIC:
            bad.append(f"{f}: ELF binary")
            continue
        if p.stat().st_size < 2_000_000:
            text = p.read_bytes().decode("utf-8", "ignore")
            if SECRET_TEXT.search(text):
                bad.append(f"{f}: looks like a secret")
            if f.startswith(".github/workflows/") and QNX_TOOLCHAIN.search(text):
                bad.append(f"{f}: QNX toolchain in hosted CI (licence 4.2.6)")
    for b in bad:
        print(f"FAIL {b}")
    if walked < MIN_FILES:
        print(f"check_repo: walked only {walked} files; refusing to report clean", file=sys.stderr)
        return 2
    print(f"check_repo: walked {walked} files, {len(bad)} violations")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
