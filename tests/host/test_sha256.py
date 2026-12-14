"""engine/warpd/sha256.hpp against Python's hashlib.

warpd's event hash, the boot check's file hashes and the bridge's program hash
all come from this one header. Builds a small host program around it. Under CI
a missing compiler fails the test instead of skipping it.
"""
import hashlib
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Hashes the file named by argv[1], given to update() in pieces of argv[2] bytes.
DRIVER = r"""
#include "sha256.hpp"
#include <algorithm>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <iterator>
int main(int, char **argv)
{
    std::ifstream in(argv[1], std::ios::binary);
    std::string data((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    std::size_t piece = static_cast<std::size_t>(std::atol(argv[2]));
    Sha256 h;
    for (std::size_t at = 0; at < data.size(); at += piece)
        h.update(data.data() + at, std::min(piece, data.size() - at));
    std::cout << h.hex() << "\n";
}
"""


class Sha256Test(unittest.TestCase):
    def test_every_length_around_a_block_and_every_split_match(self):
        compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
        if compiler is None:
            if os.environ.get("CI"):
                raise AssertionError("no C++ compiler on the CI runner")
            raise unittest.SkipTest("no C++ compiler")
        data = random.Random(1).randbytes(100_000)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "hash.cpp"
            source.write_text(DRIVER)
            binary = Path(directory) / "hash"
            subprocess.run([compiler, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT / "engine/warpd"), "-o", str(binary), str(source)],
                           check=True, capture_output=True)
            file = Path(directory) / "data"
            for size in (0, 1, 55, 56, 57, 63, 64, 65, 119, 120, 127, 128, 129, len(data)):
                file.write_bytes(data[:size])
                for piece in (1, 63, 64, 65, 4096):
                    with self.subTest(size=size, piece=piece):
                        got = subprocess.run([str(binary), str(file), str(piece)], check=True,
                                             capture_output=True, text=True).stdout.strip()
                        self.assertEqual(got, hashlib.sha256(data[:size]).hexdigest())


if __name__ == "__main__":
    unittest.main()
