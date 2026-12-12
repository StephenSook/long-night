#!/usr/bin/env python3
"""Write red and green logs for the planted failures that need no QNX guest.

  licence   an ELF file, then a private timing field, in a public file
            (tools/check_repo.py, tools/check_banned_api.py)
  bytes     one flipped byte in one counted log (tools/verify_evidence.py --counted)
  symbols   a missing export in the symbol diff (tools/symdiff.py on small ELF
            files built with tests/host/test_elf.py make_elf)

Each case runs on a fresh copy of the committed tree (git archive HEAD), so no
committed file changes. Each log names the command, its output and its exit code.

Usage: python3 tools/planted_host.py OUTDIR
"""

from __future__ import annotations

import argparse
import io
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELD = "per_" + "wake"  # a private timing field name, built here so this file stays clean


def copy_tree(target: Path) -> None:
    archive = subprocess.run(["git", "archive", "HEAD"], cwd=ROOT, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")


def run(copy: Path, *command: str, isolated: bool = True) -> tuple[str, int]:
    # symdiff.py imports elfsyms.py from its own folder, which -I leaves off sys.path.
    flags = ["-B", "-I"] if isolated else ["-B"]
    process = subprocess.run([sys.executable, *flags, *command], cwd=copy, capture_output=True, text=True)
    shown = " ".join(["python3", *flags, *command])
    output = (process.stdout + process.stderr).replace(str(copy), "<copy>").replace(FIELD, "<private field>")
    return f"$ {shown}\n{output}exit {process.returncode}\n", process.returncode


def write(out: Path, name: str, head: str, parts: list[tuple[str, int]], want: int) -> None:
    codes = [code for _, code in parts]
    if any(code != want for code in codes):
        raise SystemExit(f"{name}: expected exit {want} from every step, got {codes}")
    text = head + "\n" + "\n".join(part for part, _ in parts)
    (out / name).write_text(text, encoding="utf-8")
    print(f"wrote {out / name}")


def licence(out: Path, sha: str) -> None:
    with tempfile.TemporaryDirectory() as directory:
        copy = Path(directory)
        copy_tree(copy)
        subprocess.run(["git", "init", "-q"], cwd=copy, check=True)
        green = [run(copy, "tools/check_repo.py"), run(copy, "tools/check_banned_api.py")]
        write(out, "licence-green.txt", f"Clean copy of {sha}. Both guards pass.\n", green, 0)
        elf = copy / "web/site/public/planted.bin"
        elf.write_bytes(b"\x7fELF" + bytes(60))
        red = [run(copy, "tools/check_repo.py")]
        elf.unlink()
        field = copy / "evidence/planted-field.jsonl"
        field.write_text('{"detail": {"' + FIELD + '": 42}}\n', encoding="utf-8")
        red.append(run(copy, "tools/check_banned_api.py"))
        write(out, "licence-red.txt",
              f"Copy of {sha}. First an untracked file that starts with the ELF magic bytes,\n"
              f"web/site/public/planted.bin. Then, with that file gone, a log line\n"
              f"evidence/planted-field.jsonl that carries a private timing field (its name is\n"
              f"shown here as <private field>). Each guard must fail.\n", red, 1)


def flipped_byte(out: Path, sha: str) -> None:
    with tempfile.TemporaryDirectory() as directory:
        copy = Path(directory)
        copy_tree(copy)
        logs = sorted(str(path.relative_to(copy)) for path in (copy / "evidence/counted-3").glob("*/*.jsonl"))
        command = ("tools/verify_evidence.py", "--counted", "--runs", "evidence/counted-3/runs.json", *logs)
        write(out, "flipped-byte-green.txt", f"Clean copy of {sha}. All 15 counted logs as committed.\n",
              [run(copy, *command)], 0)
        target = copy / "evidence/counted-3/table/table-1-20261211T053400Z.jsonl"
        before = target.read_bytes()
        after = before.replace(b":3600000000000}", b":3600000000001}", 1)
        changed = [index for index, (a, b) in enumerate(zip(before, after)) if a != b]
        if len(before) != len(after) or len(changed) != 1:
            raise SystemExit(f"flipped-byte: expected one changed byte, got {len(changed)}")
        target.write_bytes(after)
        write(out, "flipped-byte-red.txt",
              f"Copy of {sha}. One byte changed in evidence/counted-3/table/table-1-20261211T053400Z.jsonl\n"
              f"(byte {changed[0]}: the first virtual hour, 3600000000000 ns, now ends in 1).\n",
              [run(copy, *command)], 1)


def symbols(out: Path, sha: str) -> None:
    sys.path.insert(0, str(ROOT))
    from tests.host.test_elf import make_elf  # noqa: E402 (needs the repo on sys.path)

    with tempfile.TemporaryDirectory() as directory:
        copy = Path(directory)
        copy_tree(copy)
        (copy / "binary").write_bytes(make_elf([("one", 0, 1, 0), ("two", 0, 1, 0)]))
        (copy / "libone.so").write_bytes(make_elf([("one", 3, 1, 0)]))
        (copy / "libtwo.so").write_bytes(make_elf([("two", 3, 1, 0)]))
        head = (f"Copy of {sha}. Three small ELF files built with tests/host/test_elf.py make_elf:\n"
                f"binary imports one and two, libone.so exports one, libtwo.so exports two.\n")
        write(out, "symbols-green.txt", head + "Both libraries supplied.\n",
              [run(copy, "tools/symdiff.py", "binary", "libone.so", "libtwo.so", isolated=False)], 0)
        write(out, "symbols-red.txt", head + "libtwo.so left out, so the export of two is missing.\n",
              [run(copy, "tools/symdiff.py", "binary", "libone.so", isolated=False)], 1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("outdir", type=Path)
    args = parser.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)
    sha = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=ROOT, capture_output=True,
                         text=True, check=True).stdout.strip()
    licence(args.outdir, sha)
    flipped_byte(args.outdir, sha)
    symbols(args.outdir, sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
