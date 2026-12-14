"""tools/build_ifs_ln.py's host-side parts: the boot SLM config and the file list.

The image itself is built in the qnx-dev container and checked against the
quickstart there; these tests cover what can go wrong on the host first.
"""
import re
import sys
import unittest
import xml.parsers.expat
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.build_ifs_ln import FILES, boot_config, our_files, rows  # noqa: E402


class BootConfigTest(unittest.TestCase):
    def setUp(self):
        self.bench = (ROOT / "config" / "slm" / "longnight.xml").read_text()

    def test_every_component_runs_from_proc_boot_with_the_boot_bench_folder(self):
        out = boot_config(self.bench)
        xml.parsers.expat.ParserCreate().Parse(out, True)
        commands = re.findall(r"<SLM:command>([^<]+)</SLM:command>\s*<SLM:args>([^<]+)</SLM:args>", out)
        self.assertEqual(len(commands), self.bench.count("<SLM:component "))
        for command, args in commands:
            self.assertTrue(command.startswith("/proc/boot/start-"), command)
            self.assertEqual(args, "/tmp/ln-boot")
        self.assertNotIn("/tmp/ln-bench", out.split("-->", 2)[-1])

    def test_a_component_outside_the_bench_folder_is_refused(self):
        broken = self.bench.replace("/tmp/ln-bench/bin/start-rt.sh", "/usr/bin/start-rt.sh", 1)
        with self.assertRaises(SystemExit):
            boot_config(broken)


class FileListTest(unittest.TestCase):
    def test_only_trial_images_use_a_changed_script_mapping(self):
        changed = FILES.read_text().replace("config/bench/start-aged.sh", "config/bench/start-rt.sh")
        read = Path.read_text
        with mock.patch.object(Path, "read_text", lambda path: changed if path == FILES else read(path)), \
                mock.patch.object(Path, "read_bytes", lambda path: path.name.encode()):
            self.assertEqual(our_files(True, "HEAD")["start-aged.sh"][0], b"start-rt.sh")
            self.assertEqual(our_files(False, "HEAD")["start-aged.sh"][0],
                             (ROOT / "config/bench/start-aged.sh").read_text().encode())

    def test_every_source_is_a_build_output_or_a_tracked_file(self):
        names = [name for name, _, _ in rows()]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreaterEqual(len(names), 15)
        for name, host, perms in rows():
            self.assertRegex(perms, r"^0[0-7]{3}$")
            if not host.startswith("build-qnx/"):
                self.assertTrue((ROOT / host).is_file(), host)

    def test_every_script_the_boot_config_runs_is_in_the_image(self):
        names = {name for name, _, _ in rows()}
        for script in re.findall(r"/proc/boot/([A-Za-z0-9_.-]+)", boot_config(
                (ROOT / "config" / "slm" / "longnight.xml").read_text())):
            self.assertIn(script, names)
        snippet = (ROOT / "config" / "ifs" / "slm-ln.xml").read_text()
        for script in re.findall(r"/proc/boot/([A-Za-z0-9_.-]+)", snippet):
            # slm and slm.cfg are the quickstart's; the other two are generated.
            self.assertIn(script, names | {"slm", "slm.cfg", "longnight-boot.xml", "ln-image.txt"})


if __name__ == "__main__":
    unittest.main()
