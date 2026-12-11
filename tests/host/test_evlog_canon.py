"""warpd's event-detail canonicalizer (engine/warpd/evlog.hpp) against Python.

Builds a small host program around evlog.hpp with the system C++ compiler and
feeds it random flat JSON objects written both with and without non-ASCII
escapes. Its output must equal Python's canonical form byte for byte, an
escape and the literal character it names must read the same, and invalid
UTF-8 or an unpaired surrogate must be rejected. Under CI a missing compiler
fails the test instead of skipping it.
"""
import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DRIVER = r"""
#include "evlog.hpp"
#include <iostream>
int main() {
    std::string line;
    while (std::getline(std::cin, line)) {
        std::string out;
        if (evlog::canon_flat_object(line, out)) std::cout << "OK " << out << "\n";
        else std::cout << "REJECT\n";
    }
}
"""
ALPHABET = [chr(c) for c in [*range(0x80), 0xA9, 0xC3, 0xE9, 0x7FF, 0x800, 0xFFFD, 0xFFFF,
                              0x10000, 0x1F600, 0x10FFFF]]


def esc(text: str) -> bytes:
    """Bytes of text with each %u turned into a JSON backslash-u escape."""
    return text.replace("%u", chr(92) + "u").encode("ascii")

class EvlogCanonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
        if compiler is None:
            if os.environ.get("CI"):
                raise AssertionError("no C++ compiler on the CI runner")
            raise unittest.SkipTest("no C++ compiler")
        cls.dir = tempfile.TemporaryDirectory()
        source = Path(cls.dir.name) / "canon.cpp"
        source.write_text(DRIVER)
        cls.binary = Path(cls.dir.name) / "canon"
        subprocess.run([compiler, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror",
                        "-I", str(ROOT / "engine/warpd"), "-o", str(cls.binary), str(source)],
                       check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def canon(self, lines: list[bytes]) -> list[str]:
        out = subprocess.run([str(self.binary)], input=b"\n".join(lines) + b"\n",
                             capture_output=True, check=True).stdout
        return out.decode("ascii").splitlines()

    def test_matches_python_on_random_objects(self):
        rng = random.Random(7)
        objects, lines = [], []
        for _ in range(2000):
            obj = {}
            for _ in range(rng.randint(0, 4)):
                key = "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 4)))
                pick = rng.random()
                obj[key] = ("".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 6)))
                            if pick < 0.6 else rng.randint(-2**40, 2**40) if pick < 0.8
                            else rng.choice([True, False, None]))
            objects.append(obj)
            lines.append(json.dumps(obj, ensure_ascii=rng.random() < 0.5).encode("utf-8"))
        got = self.canon(lines)
        self.assertEqual(len(got), len(objects))
        for obj, line in zip(objects, got):
            self.assertEqual(line, "OK " + json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                                     ensure_ascii=True))

    def test_escape_and_literal_agree_and_nothing_else_collides(self):
        got = self.canon([b'{"t":"\xc3\xa9"}', esc('{"t":"%u00e9"}'), esc('{"t":"%u00c3%u00a9"}'),
                          esc('{"t":"%ud83d%ude00"}'), b'{"t":"\xf0\x9f\x98\x80"}', b'{"t":"\x7f"}'])
        want = ['{"t":"%u00e9"}', '{"t":"%u00e9"}', '{"t":"%u00c3%u00a9"}',
                '{"t":"%ud83d%ude00"}', '{"t":"%ud83d%ude00"}', '{"t":"%u007f"}']
        self.assertEqual(got, ["OK " + esc(w).decode() for w in want])

    def test_invalid_utf8_and_lone_surrogates_are_rejected(self):
        got = self.canon([b'{"t":"\xff"}', b'{"t":"\xc3"}', b'{"t":"\xed\xa0\x80"}',
                          b'{"t":"\xc0\xaf"}', b'{"\xff":1}', esc('{"t":"%ud83d"}'),
                          esc('{"t":"%ude00"}')])
        self.assertEqual(got, ["REJECT"] * 7)
