"""Host tests for the counted multi-process runs (tools/verify_evidence.py --counted-mp,
engine/run_mp_counted.py) and the multi-process log rules."""
import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from engine.run_mp_counted import parse_guest_output, runner_verdict
from tools.verify_evidence import (MP_AMENDMENT, MP_RECEIPT_FORMAT, MP_STALL_REASON, UNCOVERED_REASON, WARPD_MEMBER,
                                   mp_expected, mp_rule_problem, read_run, verify_counted_mp, verify_logs)

ROOT = Path(__file__).resolve().parents[2]
S = 10**9
PLAN = json.loads((ROOT / "scenarios" / "runs" / "mp-counted.json").read_text(encoding="utf-8"))


def records_from(members, warpd=()):
    """Events in log order from (vns, member, tid, kind, detail) tuples; warpd ones are (vns, kind, detail)."""
    rows = [(vns, m, t, k, d) for vns, m, t, k, d in members] + [(vns, WARPD_MEMBER, 0, k, d) for vns, k, d in warpd]
    rows.sort(key=lambda r: r[0])
    return [dict(type="event", seq=i, vns=vns, member=m, tid=t, kind=k, detail=d)
            for i, (vns, m, t, k, d) in enumerate(rows)]


def ordered(events_tuples):
    return [dict(type="event", seq=i, vns=vns, member=m, tid=t, kind=k, detail=d)
            for i, (vns, m, t, k, d) in enumerate(events_tuples)]


class MpTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write_log(self, rel, run_id, case, records, outcome, code_sha="0" * 40, prereg_sha="a" * 40):
        header = dict(type="header", format="longnight-evidence/1", run_id=run_id, case=case, scenario="mp_group",
                      seed=0, code_sha=code_sha, guest_uname="QNX fixture", qemu_cmd="qemu-system-x86_64 -smp 4",
                      prereg_sha=prereg_sha, started_utc="2026-12-11T18:00:00Z")
        body = "\n".join(json.dumps(e, sort_keys=True, separators=(",", ":")) for e in records)
        footer = dict(type="result", outcome=outcome, failure_vns=None, events=len(records),
                      normalized_sha256=hashlib.sha256(body.encode("ascii")).hexdigest())
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(r) for r in [header, *records, footer]) + "\n", encoding="utf-8")
        return path

    # --- the rules -----------------------------------------------------------

    def test_expected_ties_and_threads_order(self):
        ties = mp_expected("ties", 2)
        self.assertEqual(len(ties), 8)
        self.assertEqual(ties[0], (S, 0, 0, "tick", {"k": 1, "role": "lead"}))
        self.assertEqual(ties[1], (S, 1, 0, "tick", {"k": 1, "role": "follow"}))
        self.assertEqual(ties[2], (S + S // 2, 0, 0, "half", {"k": 1, "role": "lead"}))
        threads = mp_expected("threads", 1)
        self.assertEqual([(m, t) for _, m, t, _, _ in threads], [(0, 0), (0, 1), (0, 0), (0, 1)])

    def test_expected_message_rounds(self):
        msg = mp_expected("msg", 2)
        self.assertEqual([(vns, m, k) for vns, m, _, k, _ in msg],
                         [(0, 1, "send"), (0, 0, "got"), (S // 2, 0, "reply"), (S // 2, 1, "back"),
                          (3 * S // 2, 1, "send"), (3 * S // 2, 0, "got"), (2 * S, 0, "reply"), (2 * S, 1, "back")])

    def test_ties_rule_accepts_the_expected_log_and_refuses_a_swapped_tie(self):
        good = ordered(mp_expected("ties", 3))
        log = self.write_log("a.jsonl", "r", "mp-ties", good, "NO_FAILURE")
        self.assertIsNone(mp_rule_problem("mp-ties", 3, read_run(log), good))
        swapped = list(mp_expected("ties", 3))
        swapped[2], swapped[3] = swapped[3], swapped[2]  # follow released first at 1.5 s
        bad = ordered(swapped)
        log = self.write_log("b.jsonl", "r", "mp-ties", bad, "NO_FAILURE")
        self.assertIn("member event 2", mp_rule_problem("mp-ties", 3, read_run(log), bad))
        short = ordered(mp_expected("ties", 2))
        log = self.write_log("c.jsonl", "r", "mp-ties", short, "NO_FAILURE")
        self.assertIn("member events", mp_rule_problem("mp-ties", 3, read_run(log), short))

    def test_a_void_ties_run_never_meets_the_rule(self):
        recs = ordered(mp_expected("ties", 1) + [(S + S // 2, WARPD_MEMBER, 0, "void", {"reason": "x"})])
        log = self.write_log("a.jsonl", "r", "mp-ties", recs, "VOID")
        self.assertIn("NO_FAILURE", mp_rule_problem("mp-ties", 1, read_run(log), recs))

    def test_refuse_rule_needs_exactly_the_one_uncovered_wait(self):
        base = mp_expected("ties", 1)
        good = ordered(base[:2] + [(S, WARPD_MEMBER, 0, "uncovered", {"member": 1, "state": "SIGWAITINFO", "tid": 0}),
                                   (S, WARPD_MEMBER, 0, "void", {"reason": UNCOVERED_REASON})] + base[2:])
        log = self.write_log("a.jsonl", "r", "mp-refuse", good, "VOID")
        self.assertIsNone(mp_rule_problem("mp-refuse", 1, read_run(log), good))
        wrong = ordered(base[:2] + [(S, WARPD_MEMBER, 0, "uncovered", {"member": 0, "state": "SEM", "tid": 0}),
                                    (S, WARPD_MEMBER, 0, "void", {"reason": UNCOVERED_REASON})] + base[2:])
        log = self.write_log("b.jsonl", "r", "mp-refuse", wrong, "VOID")
        self.assertIn("uncovered", mp_rule_problem("mp-refuse", 1, read_run(log), wrong))
        clean = ordered(base)
        log = self.write_log("c.jsonl", "r", "mp-refuse", clean, "NO_FAILURE")
        self.assertIn("VOID", mp_rule_problem("mp-refuse", 1, read_run(log), clean))

    def stall_records(self, blocked="member 0 thread 0 SEM; member 1 thread 0 SEM", vns=2 * S):
        return ordered([(S, 0, 0, "step", {"k": 1, "role": "a"}), (2 * S, 1, 0, "step", {"k": 2, "role": "b"}),
                        (vns, WARPD_MEMBER, 0, "void", {"blocked": blocked, "reason": MP_STALL_REASON})])

    def test_stall_rule(self):
        good = self.stall_records()
        log = self.write_log("a.jsonl", "r", "mp-stall", good, "VOID")
        self.assertIsNone(mp_rule_problem("mp-stall", 1, read_run(log), good))
        one = self.stall_records(blocked="member 0 thread 0 SEM")
        log = self.write_log("b.jsonl", "r", "mp-stall", one, "VOID")
        self.assertIn("stall", mp_rule_problem("mp-stall", 1, read_run(log), one))

    def test_mp_logs_are_never_checked_by_the_ventd_rules(self):
        recs = ordered(mp_expected("ties", 1))
        log = self.write_log("a.jsonl", "r", "mp-ties", recs, "NO_FAILURE")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertFalse(verify_logs([log], counted=True, receipts=None))
        self.assertIn("--counted-mp", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertTrue(verify_logs([log]))
        self.assertIn("multi-process log", out.getvalue())

    # --- the runner ----------------------------------------------------------

    def test_runner_reads_the_launch_and_status_lines(self):
        batch = "/tmp/ln/batch-mp-0123456789ab-0123456789ab"
        out = "\n".join([
            f"runmp-hashes {batch} ok",
            "runmp-launch warpd --runmask 8 --hold --closed-group --admit-only 11 --admit-only 12 --exit-when-empty ",
            f"runmp-launch warp-run0 --lib {batch}/libwarp.so --member 0 --events -- mp_group ties lead r 20",
            f"runmp-launch warp-run1 --lib {batch}/libwarp.so --member 1 --events -- mp_group ties follow r 20",
            "warpd: reader self-test passed (park on warpd, condvar, condvar with a timeout)",
            "warpd: mode hold=1 closed_group=1 quiescence_check=1 real_clock_ties=0 allow_threads=0 admitted=2",
            f"runmp-status {batch}/r.jsonl m0=0 m1=0 warpd=0"])
        parsed = parse_guest_output(out, f"{batch}/r.jsonl", batch)
        self.assertEqual(parsed["warpd_argv"][-1], "--exit-when-empty")
        self.assertEqual(parsed["member_exits"], [0, 0])
        self.assertEqual(len(parsed["member_argv"]), 2)
        self.assertEqual(runner_verdict(parsed, 0, True, "", False), ("COUNTED", ""))
        self.assertEqual(runner_verdict(parsed, 0, True, "", True)[0], "SMOKE")
        self.assertEqual(runner_verdict(parsed, 124, True, "", False)[0], "VOID")
        threads = out.replace(" m1=0 ", " m1=- ")
        self.assertEqual(parse_guest_output(threads, f"{batch}/r.jsonl", batch)["member_exits"], [0])

    # --- the whole check, in a fixture repository -----------------------------

    def git(self, *args):
        cmd = ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
               "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args]
        return subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, *paths, message="fixture"):
        self.git("add", "--", *paths)
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def receipt(self, log, case, run_id, code_sha, batch, pids=("101", "102")):
        spec = PLAN["cases"][case]
        roles = spec["roles"]
        warpd = ["--runmask", "8", "--hold", "--closed-group"]
        for pid in pids[:len(roles)]:
            warpd += ["--admit-only", pid]
        warpd.append("--exit-when-empty")
        members = [["--lib", f"{batch}/libwarp.so", "--member", str(i), "--events", "--", "mp_group", spec["mode"],
                    role, run_id, str(spec["rounds"])] for i, role in enumerate(roles)]
        run = read_run(log)
        return {"run_id": run_id, "case": case, "log": log.relative_to(self.root).as_posix(), "batch": batch,
                "outcome": run.outcome, "normalized_sha256": run.digest,
                "log_sha256": hashlib.sha256(log.read_bytes()).hexdigest(), "guest_uname": "QNX fixture",
                "qemu_cmd_sha256": hashlib.sha256(b"qemu-system-x86_64 -smp 4").hexdigest(),
                "binary_sha256": {n: "1" * 64 for n in ("warpd", "warp-run", "libwarp.so", "mp_group")},
                "code_sha": code_sha, "warpd_argv": warpd, "member_argv": members,
                "member_exits": spec["member_exits"], "warpd_exit": 0, "guest_rc": 0, "warpd_selftest": "passed",
                "warpd_mode": f"hold=1 closed_group=1 quiescence_check=1 real_clock_ties=0 allow_threads=0 "
                              f"admitted={len(roles)}",
                "runner_verdict": "COUNTED", "runner_note": ""}

    def build_set(self, mutate=None, add_logs_before_amendment=False, commit_logs=True):
        """A fixture repo: PREREG with the section, the plan, five runs of each case, receipts."""
        self.git("init", "-q")
        (self.root / "docs").mkdir()
        (self.root / "scenarios" / "runs").mkdir(parents=True)
        shutil.copy(ROOT / "scenarios" / "runs" / "mp-counted.json", self.root / "scenarios" / "runs")
        (self.root / "docs" / "PREREG.md").write_text("rules\n")
        self.commit("docs/PREREG.md", "scenarios/runs/mp-counted.json")
        if not add_logs_before_amendment:
            (self.root / "docs" / "PREREG.md").write_text(f"rules\n\n{MP_AMENDMENT}\nwhat runs\n")
            self.commit("docs/PREREG.md")
        code_sha = self.git("rev-parse", "HEAD")
        prereg_sha = code_sha
        batch = f"/tmp/ln/batch-mp-{code_sha[:12]}-0123456789ab"
        bodies = {"mp-ties": (ordered(mp_expected("ties", 20)), "NO_FAILURE"),
                  "mp-threads": (ordered(mp_expected("threads", 20)), "NO_FAILURE"),
                  "mp-msg": (ordered(mp_expected("msg", 10)), "NO_FAILURE"),
                  "mp-refuse": (ordered(mp_expected("ties", 1)[:2] + [
                      (S, WARPD_MEMBER, 0, "uncovered", {"member": 1, "state": "SIGWAITINFO", "tid": 0}),
                      (S, WARPD_MEMBER, 0, "void", {"reason": UNCOVERED_REASON})] + mp_expected("ties", 3)[2:]),
                      "VOID"),
                  "mp-stall": (self.stall_records(), "VOID")}
        receipts = []
        for case, (recs, outcome) in bodies.items():
            for i in range(1, 6):
                run_id = f"{case}-{i}"
                log = self.write_log(f"evidence/counted-mp/{case}/{run_id}.jsonl", run_id, case, recs, outcome,
                                     code_sha, prereg_sha)
                receipts.append(self.receipt(log, case, run_id, code_sha, batch))
        if mutate:
            mutate(receipts)
        path = self.root / "evidence" / "counted-mp" / "runs.json"
        path.write_text(json.dumps({"format": MP_RECEIPT_FORMAT, "runs": receipts}, indent=1))
        if add_logs_before_amendment:
            self.commit("evidence")
            (self.root / "docs" / "PREREG.md").write_text(f"rules\n\n{MP_AMENDMENT}\nwhat runs\n")
            self.commit("docs/PREREG.md")
        elif commit_logs:
            self.commit("evidence")
        return path

    def check(self, path, committed=True):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ok = verify_counted_mp(path, self.root, committed=committed)
        return ok, out.getvalue()

    def test_a_complete_set_passes(self):
        ok, out = self.check(self.build_set())
        self.assertTrue(ok, out)
        self.assertIn("mp-ties 5/5 meet the rule", out)

    def test_a_planted_flag_on_the_warpd_line_fails(self):
        def add_flag(receipts):
            receipts[0]["warpd_argv"] = receipts[0]["warpd_argv"][:-1] + ["--real-clock-ties", "--exit-when-empty"]
        ok, out = self.check(self.build_set(add_flag))
        self.assertFalse(ok)
        self.assertIn("is not exactly", out)

    def test_a_missing_run_fails_its_case(self):
        ok, out = self.check(self.build_set(lambda r: r.pop(0)))
        self.assertFalse(ok)
        self.assertIn("mp-ties 4/4", out)

    def test_a_receipt_that_does_not_bind_the_log_fails(self):
        def edit(receipts):
            receipts[6]["log_sha256"] = "0" * 64
        ok, out = self.check(self.build_set(edit))
        self.assertFalse(ok)
        self.assertIn("log_sha256", out)

    def test_wrong_member_exits_fail(self):
        def edit(receipts):
            receipts[-1]["member_exits"] = [0, 0]
        ok, out = self.check(self.build_set(edit))
        self.assertFalse(ok)
        self.assertIn("member exits", out)

    def test_one_log_named_five_ways_is_one_run(self):
        def alias(receipts):
            first = receipts[0]
            for i, r in enumerate(receipts[1:5], 1):
                r.update({k: first[k] for k in ("log", "log_sha256", "normalized_sha256", "run_id")})
                r["log"] = "./" * i + first["log"]
        ok, out = self.check(self.build_set(alias))
        self.assertFalse(ok)
        self.assertIn("named by another receipt", out)

    def test_the_plan_is_read_from_the_prereg_commit(self):
        path = self.build_set()
        plan = json.loads((self.root / "scenarios" / "runs" / "mp-counted.json").read_text())
        plan["runs_per_case"] = 0
        (self.root / "scenarios" / "runs" / "mp-counted.json").write_text(json.dumps(plan))
        ok, out = self.check(path)
        self.assertTrue(ok, out)  # the working-tree edit is ignored

    def test_uncommitted_logs_pass_only_with_the_runner_flag(self):
        path = self.build_set(commit_logs=False)
        ok, out = self.check(path)
        self.assertFalse(ok)
        self.assertIn("not a regular file committed at HEAD", out)
        ok, out = self.check(path, committed=False)
        self.assertTrue(ok, out)

    def test_a_json_true_is_not_round_one(self):
        recs = ordered([(vns, m, t, k, dict(d, k=True) if d["k"] == 1 else d)
                        for vns, m, t, k, d in mp_expected("msg", 2)])
        log = self.write_log("t.jsonl", "r", "mp-msg", recs, "NO_FAILURE")
        self.assertIn("member event 0", mp_rule_problem("mp-msg", 2, read_run(log), recs))

    def test_committed_mode_checks_the_committed_bytes(self):
        path = self.build_set()
        log = self.root / "evidence" / "counted-mp" / "mp-ties" / "mp-ties-1.jsonl"
        log.write_text(log.read_text().replace('"role": "follow"', '"role": "follow" ', 1))
        ok, out = self.check(path)
        self.assertFalse(ok)
        self.assertIn("differs from the copy committed at HEAD", out)

    def test_exit_statuses_must_be_integers(self):
        def edit(receipts):
            receipts[0]["warpd_exit"] = False
            receipts[1]["member_exits"] = [0.0, 0]
        ok, out = self.check(self.build_set(edit))
        self.assertFalse(ok)
        self.assertIn("want the integers 0 and 0", out)
        self.assertIn("member exits", out)

    def test_runs_whose_code_predates_the_prereg_section_fail(self):
        ok, out = self.check(self.build_set(add_logs_before_amendment=True))
        self.assertFalse(ok)
        self.assertIn("PREREG section", out)


if __name__ == "__main__":
    unittest.main()
