import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.elfsyms import read_symbols

ROOT = Path(__file__).resolve().parents[2]


def make_elf(symbols):
    """Pack the four minimal section headers and two string tables."""
    names = b"\0.shstrtab\0.dynstr\0.dynsym\0"
    dynstr = bytearray(b"\0")
    dynsym = bytearray(24)
    for name, index, binding, visibility in symbols:
        dynsym += struct.pack("<IBBHQQ", len(dynstr), binding << 4, visibility, index, 0, 0)
        dynstr += name.encode("ascii") + b"\0"
    offset_names = 64
    offset_dynstr = offset_names + len(names)
    offset_dynsym = offset_dynstr + len(dynstr)
    offset_sections = offset_dynsym + len(dynsym)
    header = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 3, 62, 1,
                         0, 0, offset_sections, 0, 64, 0, 0, 64, 4, 1)
    sections = [bytes(64)]
    for name, typ, offset, size, link, alignment, entsize in [
        (1, 3, offset_names, len(names), 0, 1, 0),
        (11, 3, offset_dynstr, len(dynstr), 0, 1, 0),
        (19, 11, offset_dynsym, len(dynsym), 2, 8, 24),
    ]:
        sections.append(struct.pack("<IIQQQQIIQQ", name, typ, 0, 0, offset, size,
                                    link, 0, alignment, entsize))
    return header + names + dynstr + dynsym + b"".join(sections)


class ElfTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def fixture(self, name, *symbols):
        path = self.root / name
        path.write_bytes(make_elf(symbols))
        return path

    def cli(self, name, *files):
        command = [sys.executable, str(ROOT / "tools" / name), *files]
        return subprocess.run(command, capture_output=True, text=True)

    def test_list_defined_and_undefined_symbols(self):
        binary = self.fixture("binary", ("entry", 3, 1, 0), ("clock_gettime", 0, 1, 0))
        result = self.cli("elfsyms.py", binary)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["DEFINED entry", "UNDEFINED clock_gettime"])

    def test_symbol_sets_across_two_libraries_and_missing_export(self):
        binary = self.fixture("binary", ("one", 0, 1, 0), ("two", 0, 1, 0))
        left = self.fixture("left", ("one", 3, 1, 0))
        right = self.fixture("right", ("two", 3, 2, 3))
        self.assertEqual(self.cli("symdiff.py", binary, left, right).returncode, 0)
        red = self.cli("symdiff.py", binary, left)
        self.assertEqual(red.returncode, 1, red.stdout + red.stderr)
        self.assertIn("MISSING two", red.stdout.splitlines())

    def test_hidden_local_and_undefined_do_not_satisfy_imports(self):
        binary = self.fixture("binary", ("one", 0, 1, 0), ("two", 0, 1, 0), ("three", 0, 1, 0))
        library = self.fixture("library", ("one", 3, 1, 2), ("two", 3, 0, 0), ("three", 0, 1, 0))
        result = self.cli("symdiff.py", binary, library)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines()[:3], ["MISSING one", "MISSING three", "MISSING two"])

    def test_rejects_truncation_and_wrong_elf_byte_order(self):
        path = self.fixture("malformed", ("fixture", 0, 1, 0))
        good = path.read_bytes()
        for bad in (good[:40], good[:-1], good[:5] + b"\x02" + good[6:]):
            with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                path.write_bytes(bad)
                read_symbols(path)
        self.assertEqual(self.cli("elfsyms.py", path).returncode, 2)
