"""tools/surface_check.py: what it accepts and rejects, and its committed transcripts."""
import json
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.surface_check import check

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evidence" / "surface-check"


def make_elf(imports, code=b"\x90\xc3"):
    """An ELF64 with one executable PT_LOAD segment holding code, and a dynsym importing each name."""
    names = b"\0.shstrtab\0.dynstr\0.dynsym\0"
    dynstr = bytearray(b"\0")
    dynsym = bytearray(24)
    for name in imports:
        dynsym += struct.pack("<IBBHQQ", len(dynstr), 1 << 4, 0, 0, 0, 0)  # global, undefined
        dynstr += name.encode("ascii") + b"\0"
    phoff = 64
    code_off = phoff + 56
    names_off = code_off + len(code)
    dynstr_off = names_off + len(names)
    dynsym_off = dynstr_off + len(dynstr)
    shoff = dynsym_off + len(dynsym)
    header = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 3, 62, 1,
                         0, phoff, shoff, 0, 64, 56, 1, 64, 4, 1)
    phdr = struct.pack("<IIQQQQQQ", 1, 5, code_off, 0, 0, len(code), len(code), 1)  # PT_LOAD, R+X
    sections = [bytes(64)]
    for name, typ, offset, size, link, alignment, entsize in [
        (1, 3, names_off, len(names), 0, 1, 0),
        (11, 3, dynstr_off, len(dynstr), 0, 1, 0),
        (19, 11, dynsym_off, len(dynsym), 2, 8, 24),
    ]:
        sections.append(struct.pack("<IIQQQQIIQQ", name, typ, 0, 0, offset, size, link, 0, alignment, entsize))
    return header + phdr + code + names + bytes(dynstr) + bytes(dynsym) + b"".join(sections)


class SurfaceCheckTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def elf(self, name, imports, code=b"\x90\xc3"):
        path = self.root / name
        path.write_bytes(make_elf(imports, code))
        return path

    def test_the_covered_surface_passes(self):
        path = self.elf("ok", ["clock_gettime", "clock_nanosleep", "printf", "exit"])
        self.assertEqual(check(path), [])

    def test_each_kind_of_violation_is_named(self):
        cases = {
            "nanosleep": (["clock_gettime", "nanosleep"], b"\xc3", "time API outside the covered surface: nanosleep"),
            "poll": (["poll"], b"\xc3", "time API outside the covered surface: poll"),
            "timeout": (["TimerTimeout_r"], b"\xc3", "time API outside the covered surface: TimerTimeout_r"),
            "thread": (["pthread_create"], b"\xc3", "thread API: pthread_create"),
            "rdtsc": (["clock_gettime"], b"\x90\x0f\x31\xc3", "inline cycle-counter read (0f 31)"),
            "rdtscp": (["clock_gettime"], b"\x0f\x01\xf9\xc3", "inline cycle-counter read (0f 01 f9)"),
        }
        for name, (imports, code, problem) in cases.items():
            with self.subTest(name):
                problems = check(self.elf(name, imports, code))
                self.assertTrue(any(p.startswith(problem) for p in problems), problems)

    def test_cli_exit_codes(self):
        ok = self.elf("ok", ["clock_gettime"])
        bad = self.elf("bad", ["select"])
        tool = [sys.executable, "-I", str(ROOT / "tools" / "surface_check.py")]
        self.assertEqual(subprocess.run(tool + [str(ok)], capture_output=True).returncode, 0)
        self.assertEqual(subprocess.run(tool + [str(bad)], capture_output=True).returncode, 1)
        self.assertEqual(subprocess.run(tool + [str(bad), "--expect-fail"], capture_output=True).returncode, 0)
        self.assertEqual(subprocess.run(tool + [str(ok), "--expect-fail"], capture_output=True).returncode, 1)
        empty = self.root / "empty"
        empty.write_bytes(b"")
        self.assertEqual(subprocess.run(tool + [str(empty)], capture_output=True).returncode, 2)


class SurfaceEvidenceTest(unittest.TestCase):
    """The committed transcripts (tests/guest/surface_evidence.py) say what they must."""

    def read(self, name):
        text = (EVIDENCE / f"{name}.txt").read_text()
        fields = dict(line.split(": ", 1) for line in text.split("--- output ---")[0].splitlines() if ": " in line)
        output = text.split("--- output ---\n", 1)[1].split("\n--- end ---", 1)[0]
        return text, fields, output

    def test_the_counted_ventd_passes_and_is_the_counted_file(self):
        text, fields, output = self.read("ventd-counted")
        runs = json.loads((ROOT / "evidence/counted-3/runs.json").read_text())["runs"]
        self.assertEqual({r["code_sha"] for r in runs}, {fields["built from commit"]})
        (counted_sha,) = {r["binary_sha256"]["ventd"] for r in runs}
        self.assertRegex(fields["file"], rf" sha256 {counted_sha}$")
        self.assertIn(f"record ventd sha256 {counted_sha}: match", text)
        self.assertEqual(fields["exit"], "0")
        self.assertRegex(output, r"^\S+ventd: PASS$")
        self.assertTrue(text.endswith("verdict: as expected\n"))

    def test_each_planted_fixture_fails_for_its_own_reason(self):
        reasons = {"clockcycles": "inline cycle-counter read", "nanosleep": "time API outside the covered surface: nanosleep",
                   "thread": "thread API: pthread_create"}
        for name, reason in reasons.items():
            with self.subTest(name):
                text, fields, output = self.read(f"planted-{name}")
                self.assertEqual(fields["exit"], "1")
                self.assertRegex(output.splitlines()[0], rf"planted/{name}: FAIL$")
                self.assertIn(reason, output)
                self.assertTrue(text.endswith("verdict: as expected\n"))

    def test_all_three_fail_together_under_expect_fail(self):
        text, fields, output = self.read("planted-all-expect-fail")
        self.assertEqual(fields["exit"], "0")
        self.assertEqual(len(re.findall(r"^\S+: FAIL$", output, re.M)), 3)
        self.assertTrue(text.endswith("verdict: as expected\n"))


if __name__ == "__main__":
    unittest.main()
