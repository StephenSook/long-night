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

    def test_smoke_requires_a_log(self):
        for runner, case in [(single, "table"), (multi, "mp-msg")]:
            with self.subTest(case=case):
                rc, rec = self.simulate(runner, case, lambda *_: subprocess.CompletedProcess([], 0, "", ""),
                                        lambda _: subprocess.CompletedProcess([], 1))
                self.assertEqual(rec["outcome"], "NO_LOG")
                self.assertEqual(rc, 1)

    def test_smoke_requires_the_selected_result_and_exits(self):
        batch = "/tmp/ln/batch-aaaa-01"
        log = f"{batch}/table-1.jsonl"
        for outcome, status, verify, want in [("FAIL_DETECTED", 3, 0, "SMOKE"), ("NO_FAILURE", 3, 0, "VOID"),
                                              ("FAIL_DETECTED", 1, 0, "VOID"), ("VOID", 1, 1, "VOID")]:
            text = (f"run1-hashes {batch} ok\n"
                    f"run1-launch warp-run --lib {batch}/libwarp.so --member 0 --events --one-thread\n"
                    "run1-launch warpd --runmask 8 --admit-only 42 --exit-when-empty\n"
                    "warpd: reader self-test passed\n"
                    f"run1-status {log} ventd={status} warpd=0\n")
            with self.subTest(outcome=outcome, status=status):
                rec = single.runner_verdict("table", log, text, 0, outcome, verify, smoke=True,
                                            members={0}, member_tids={0})
                self.assertEqual(rec["runner_verdict"], want)

    def test_mp_smoke_requires_the_planned_void_and_member_exits(self):
        for source, status, want in [("mp-stall", 137, 0), ("mp-stall", 0, 1), ("mp-ties", 137, 1)]:
            def trial(cmd, manifest):
                _, batch, log, *_ = cmd.split()
                text = (f"runmp-hashes {batch} ok\nwarpd: reader self-test passed\n"
                        f"runmp-status {log} m0={status} m1={status} warpd=0\n")
                return subprocess.CompletedProcess([], 0, text, "")

            def pull(path):
                logs = multi.PLAN.parents[2] / "evidence/counted-mp" / source
                _, body = next(logs.glob("*.jsonl")).read_bytes().split(b"\n", 1)
                header = path.with_name(path.name.replace(".partial.jsonl", ".hdr"))
                path.write_bytes(header.read_bytes() + body)
                return subprocess.CompletedProcess([], 0)

            with self.subTest(source=source, status=status):
                rc, rec = self.simulate(multi, "mp-stall", trial, pull)
                self.assertEqual(rc, want)
                self.assertNotEqual(rec["runner_verdict"], "COUNTED")
