"""A successful longnight check still needs evidence from the boot bench."""
import contextlib
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/guest"))

import boot_check as boot  # noqa: E402


class BootTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.image = root / "ifs-ln.bin"
        self.image.write_bytes(b"test image")
        (root / "launch-kernel.sha256").write_text(hashlib.sha256(self.image.read_bytes()).hexdigest())
        (root / "ifs-ln.bin.manifest").write_text("code_sha fixture")
        binary = root / "build-qnx/engine/longnight"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"fixture")
        record = json.loads(next((ROOT / "evidence/boot").glob("boot-pass-*/result.json")).read_text())
        self.commands = {"cat /proc/boot/ln-image.txt": "code_sha fixture",
                         "sudo -n pidin arg": "\n".join(record["boot_bench"]),
                         "cat /dev/warp": record["cat_dev_warp"],
                         "sudo -n slog2info -b warpd,lnwatch": record["slog2"]}
        for block in record["placement"]:
            head, *lines = block.splitlines()
            cmd = "sudo -n pidin -p " + head.split()[0]
            self.commands[cmd] = "pid tid name prio\n" + "\n".join(s for s in lines if "Runmask" not in s)
            self.commands[cmd + " rmasks"] = "\n".join(s for s in lines if "Runmask" in s)
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(mock.patch.multiple(boot, ROOT=root, EVIDENCE=root / "evidence/boot",
                                              git=lambda *_: "fixture", build_record_problem=lambda *_: None,
                                              booted_kernel=lambda: self.image, slog2_public=lambda text: (text, 0)))

    def check_boot(self, failed=None):
        def sh(cmd):
            cmd = cmd.split(" | ")[0]
            return (125 if cmd == failed else 0, self.commands[cmd])

        responses = [subprocess.CompletedProcess([], 0, "QNX fixture"),
                     subprocess.CompletedProcess([], 0, "longnight check: PASS\nlongnight-exit=0\n")]
        with mock.patch.object(boot, "sh", sh), mock.patch.object(boot, "guest", side_effect=responses):
            return boot.main(["--expect", "pass", "--image", str(self.image)])

    def test_all_boot_queries_must_succeed(self):
        self.assertEqual(self.check_boot(), 0)
        for command in self.commands:
            with self.subTest(command=command):
                self.assertNotEqual(self.check_boot(command), 0)

    def test_missing_records_fail_even_when_the_queries_succeed(self):
        for command, remove in [("sudo -n pidin arg", "/lnbridge "), ("cat /dev/warp", ""),
                                ("sudo -n slog2info -b warpd,lnwatch", "warpd."),
                                ("sudo -n slog2info -b warpd,lnwatch", "lnwatch."),
                                ("sudo -n slog2info -b warpd,lnwatch", "")]:
            reduced = "\n".join(s for s in self.commands[command].splitlines() if remove not in s)
            with self.subTest(command=command, remove=remove), mock.patch.dict(self.commands, {command: reduced}):
                self.assertEqual(self.check_boot(), 1)
