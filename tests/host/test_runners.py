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

    def simulate(self, runner, case, trial, pull):
        self.build_fixture(runner)
        out = self.root / ".private" / ("smoke/receipts" if runner is single else "smoke-mp")
        manifest = out / "runs.json"

        def transfer(op, *args, **kwargs):
            if op == "pull":
                if args[0].endswith(".jsonl"):
                    return pull(Path(args[1]))
                Path(args[1]).write_bytes(b"original")
            if op == "run" and args[-1] == "uname -a":
                return subprocess.CompletedProcess([], 0, "QNX fixture")
            if op == "run" and ".sh " in args[-1]:
                return trial(args[-1], manifest)
            return subprocess.CompletedProcess([], 0)

        with mock.patch.object(runner, "ROOT", self.root), mock.patch.object(runner, "guest", transfer), \
                mock.patch.object(runner, "qemu_command", return_value="qemu-system-x86_64"), \
                mock.patch.object(runner, "git", return_value="a" * 40):
            rc = runner.main(["--case", case, "--runs", "1", "--smoke", "--skip-build"])
        return rc, json.loads(manifest.read_text())["runs"][-1]

    def test_failed_and_truncated_pulls_keep_one_attempt_and_private_bytes(self):
        partial = b'{"type":"header"}\n{"type":"res'
        for runner, case in [(single, "table"), (multi, "mp-msg")]:
            for failure in ("failed", "truncated", "timeout"):
                started = []

                def trial(cmd, manifest):
                    if manifest.exists():
                        started.append(json.loads(manifest.read_text())["runs"][-1])
                    return subprocess.CompletedProcess([], 0, "", "")

                def pull(path):
                    path.write_bytes(partial)
                    if failure == "timeout":
                        raise subprocess.TimeoutExpired("pull", 1)
                    return subprocess.CompletedProcess([], int(failure == "failed"))

                with self.subTest(runner=runner, failure=failure):
                    _, rec = self.simulate(runner, case, trial, pull)
                    self.assertEqual(started[0]["outcome"], "STARTED")
                    self.assertEqual(started[0]["run_id"], rec["run_id"])
                    self.assertEqual(rec["outcome"], "NO_LOG")
                    self.assertEqual(rec["runner_verdict"], "VOID")
                    self.assertFalse((self.root / rec["log"]).exists())
                    self.assertEqual(next(self.root.rglob(rec["run_id"] + ".partial.jsonl")).read_bytes(), partial)

    def test_real_program_keeps_a_truncated_log_private(self):
        case = "mqtt-v2.2.0"
        spec = json.loads(real.RUNDEF.read_text())["cases"][case]
        run_id, started = real.new_run_id(case, 1)

        def transfer(op, *args, **kwargs):
            if op == "pull":
                Path(args[1]).write_bytes(b'{"type":"header"}\n{"type":"res')
            return subprocess.CompletedProcess([], 0, "", "")

        with mock.patch.object(real, "ROOT", self.root), mock.patch.object(real, "OUT", self.root / "out"), \
                mock.patch.object(real, "guest", transfer), mock.patch.object(real, "git", return_value="a" * 40):
            rec = real.one_run(case, spec, run_id, started, "QNX fixture", "qemu", "a" * 40, "/tmp/test")
        self.assertEqual(rec["outcome"], "MISSING")
        self.assertFalse((self.root / rec["log"]).exists())
        self.assertTrue((self.root / ".private/runs" / f"{run_id}.partial.jsonl").is_file())
