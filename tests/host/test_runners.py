"""Host checks for the guest runners. No guest or container is needed."""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engine import run_counted as single, run_mp_counted as multi
from realprog import run_real as real
from tools import guest


class RunnerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def test_nonpositive_counts_stop_before_setup(self):
        for runner in single, multi, real:
            for count in ("0", "-1"):
                with self.subTest(runner=runner, count=count), mock.patch.object(runner, "git") as git:
                    with self.assertRaises(SystemExit) as error:
                        runner.main(["--runs", count])
                    self.assertEqual(error.exception.code, 2)
                    git.assert_not_called()

    def test_completed_mp_set_stops_before_setup(self):
        with mock.patch.object(multi, "git", return_value="dirty") as git:
            self.assertEqual(multi.main([]), 2)
            git.assert_not_called()

    def test_smoke_builds_use_the_working_tree(self):
        for runner in single, multi:
            with self.subTest(runner=runner), mock.patch.object(runner, "git", return_value="dirty"), \
                    mock.patch.object(subprocess, "run") as build:
                build.return_value.returncode = 2
                self.assertEqual(runner.main(["--smoke"]), 2)
                self.assertIn("--worktree", build.call_args.args[0])

    def test_socket_override_is_pinned_for_commands_and_receipts(self):
        config = self.root / ".private/guest.env"
        config.parent.mkdir()
        config.write_text("QNX_GUEST_SOCK=/other/serial.sock\n")
        sock = str(self.root / "serial.sock")
        (self.root / "qemu.pid").write_text("123")
        single.guest_env.cache_clear()
        self.addCleanup(single.guest_env.cache_clear)
        with mock.patch.object(single, "ROOT", self.root), \
                mock.patch.object(guest, "__file__", str(self.root / "tools/guest.py")), \
                mock.patch.dict(os.environ, QNX_GUEST_SOCK=sock), mock.patch.object(subprocess, "run") as run:
            self.assertEqual(single.guest_env()["QNX_GUEST_SOCK"], sock)
            os.environ["QNX_GUEST_SOCK"] = "/changed/serial.sock"
            single.guest("run", "--", "true")
            self.assertEqual(run.call_args.kwargs["env"]["QNX_GUEST_SOCK"], sock)
            run.return_value.stdout = "qemu-system-x86_64 -kernel ifs-ln.bin"
            self.assertEqual(single.qemu_command(), run.return_value.stdout)
            self.assertEqual(run.call_args.args[0][-1], "123")

    def build_fixture(self, runner):
        artifacts = {}
        for rel in runner.BINARIES.values():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"original")
            artifacts[rel] = single.sha256(path)
        record = dict(source_sha="a" * 40, sources_dirty=False, artifacts=artifacts)
        (self.root / "build-qnx/build-record.json").write_text(json.dumps(record))

    def test_rebuild_after_validation_cannot_replace_the_uploaded_binary(self):
        for runner, args in [(single, ["--skip-build"]), (real, [])]:
            self.build_fixture(runner)
            uploaded = {}

            def transfer(op, source, dest, *args, **kwargs):
                if op == "run":
                    for rel in runner.BINARIES.values():
                        (self.root / rel).write_bytes(b"replacement")
                if op == "push":
                    if Path(dest).name not in runner.BINARIES:
                        return subprocess.CompletedProcess([], 1)
                    uploaded[Path(dest).name] = Path(source).read_bytes()
                return subprocess.CompletedProcess([], 0)

            with self.subTest(runner=runner), mock.patch.object(runner, "ROOT", self.root), \
                    mock.patch.object(real, "OUT", self.root / "out"), \
                    mock.patch.object(runner, "git", side_effect=["", "a" * 40]), \
                    mock.patch.object(runner, "guest", transfer), mock.patch.object(subprocess, "run") as surface:
                surface.return_value = subprocess.CompletedProcess([], 0, stdout="ok")
                self.assertEqual(runner.main(args), 2)
                self.assertEqual(uploaded, dict.fromkeys(runner.BINARIES, b"original"))
                if runner is real:
                    self.assertNotEqual(surface.call_args.kwargs["cwd"], self.root)
