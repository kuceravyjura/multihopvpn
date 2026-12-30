"""Release failure injection with a temporary Git checkout and local subprocesses."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "release-runner.py"
MODULE = importlib.util.spec_from_file_location("release_runner", SCRIPT)
runner = importlib.util.module_from_spec(MODULE)
MODULE.loader.exec_module(runner)


@unittest.skipUnless(sys.platform in ("linux", "win32"), "controller fixture needs Linux or Windows")
class ReleaseRunnerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.checkout = self.base / "checkout"
        self.checkout.mkdir()
        self.root = self.base / "release-state"
        self.effects = self.base / "effects"
        self.plan_file = self.base / "plan.json"
        self.git("init", "-q")
        self.git("config", "user.name", "Release Test")
        self.git("config", "user.email", "release-test@example.invalid")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "commit.gpgsign", "false")
        (self.checkout / "tracked.txt").write_text("fixture\n", encoding="utf-8")
        (self.checkout / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
        scripts = self.checkout / "scripts"
        scripts.mkdir()
        (scripts / SCRIPT.name).write_bytes(SCRIPT.read_bytes())
        self.git("add", ".")
        self.git("commit", "-qm", "Fixture checkout")
        self.git("checkout", "--detach", "-q")
        self.plan = {
            "version": 1, "id": "fixture", "environment": "staging", "checkout": str(self.checkout),
            "revision": self.git("rev-parse", "HEAD"),
            "phases": [
                {"id": "baseline", "check": self.command("baseline")},
                {
                    "id": "canary", "apply": self.command("apply-canary"), "check": self.command("check-canary"),
                    "rollback_check": self.command("check-rollback"),
                },
                {"id": "remaining", "apply": self.command("apply-remaining"), "check": self.command("check-remaining")},
            ],
        }

    def git(self, *argv):
        return subprocess.run(
            ["git", *argv], cwd=self.checkout, check=True, capture_output=True, text=True, timeout=15,
        ).stdout.strip()

    def command(self, marker, script="", timeout=5):
        code = (
            "from pathlib import Path\n"
            f"with Path({str(self.effects)!r}).open('a', encoding='utf-8') as output:\n"
            f"    output.write({marker!r} + '\\n')\n"
            "print('private fixture output')\n"
            + script
        )
        return {"argv": [sys.executable, "-c", code], "cwd": ".", "timeout_seconds": timeout}

    def cli(self, *argv, succeeds=True):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--state-root", str(self.root), *argv],
            capture_output=True, text=True, timeout=25,
        )
        self.assertEqual(result.returncode == 0, succeeds, f"{result.stdout}\n{result.stderr}")
        self.assertNotIn("private fixture output", result.stdout + result.stderr)
        return result

    def prepare(self):
        self.plan_file.write_text(json.dumps(self.plan), encoding="utf-8")
        return self.cli("prepare", str(self.plan_file))

    def status(self):
        return json.loads(self.cli("status", self.plan["id"]).stdout)

    def markers(self):
        if not self.effects.exists():
            return []
        return self.effects.read_text(encoding="utf-8").splitlines()

    def reconcile(self, outcome, succeeds=True):
        return self.cli(
            "reconcile", self.plan["id"], "--outcome", outcome, "--reference", "verified in fixture",
            succeeds=succeeds,
        )

    def test_success_and_snapshot_are_independent_of_draft(self):
        self.prepare()
        self.plan_file.write_text("draft edited after preparation", encoding="utf-8")
        self.cli("run-local", "fixture")
        self.assertEqual(self.markers(), ["baseline", "apply-canary", "check-canary", "apply-remaining", "check-remaining"])
        state = self.status()
        self.assertEqual(state["status"], "complete")
        self.assertEqual([event["outcome"] for event in state["attempts"]], ["succeeded"] * 5)
        self.assertIsNone(state["next_phase_id"])
        for attempt in state["attempts"]:
            log = Path(state["private_logs"]) / attempt["log"]
            self.assertIn("private fixture output", log.read_text(encoding="utf-8"))
            if os.name == "posix":
                self.assertEqual(log.stat().st_mode & 0o777, 0o600)
        self.cli("run-local", "fixture", succeeds=False)

    def test_failed_apply_stops_and_rollback_is_only_verified(self):
        self.plan["phases"][1]["apply"] = self.command("apply-canary", "raise SystemExit(7)\n")
        self.prepare()
        self.cli("run-local", "fixture", succeeds=False)
        self.assertEqual(self.status()["attempts"][-1]["returncode"], 7)
        self.assertEqual(self.markers(), ["baseline", "apply-canary"])
        self.cli("run-local", "fixture", succeeds=False)
        self.reconcile("rolled-back")
        self.assertEqual(self.status()["status"], "rolled-back")
        self.assertEqual(self.markers(), ["baseline", "apply-canary", "check-rollback"])
        self.cli("run-local", "fixture", succeeds=False)

    def test_timeout_has_no_implicit_retry_and_blocks_a_second_release(self):
        self.plan["phases"][1]["apply"] = self.command("apply-canary", "import time\ntime.sleep(20)\n", timeout=1)
        self.prepare()
        self.cli("run-local", "fixture", succeeds=False)
        self.assertEqual(self.status()["attempts"][-1]["outcome"], "timed-out")
        self.plan["id"] = "second"
        self.prepare()
        self.assertIn("holds this environment", self.cli("run-local", "second", succeeds=False).stderr)
        self.assertEqual(self.markers(), ["baseline", "apply-canary"])

    def test_crash_preserves_intent_and_requires_verified_reconciliation(self):
        self.plan["phases"][1]["apply"] = self.command(
            "apply-canary", "import os, signal\nos.kill(os.getppid(), signal.SIGTERM)\n",
        )
        self.prepare()
        self.cli("run-local", "fixture", succeeds=False)
        state = self.status()
        self.assertEqual(state["status"], "interrupted")
        self.assertEqual((state["next_phase_id"], state["attempts"][-1]["outcome"]), ("canary", "interrupted"))
        self.cli("run-local", "fixture", succeeds=False)
        self.assertEqual(self.markers(), ["baseline", "apply-canary"])
        self.reconcile("verified")
        self.assertEqual(self.status()["status"], "ready")
        self.assertEqual(self.markers(), ["baseline", "apply-canary", "check-canary"])
        self.cli("run-local", "fixture")
        self.assertEqual(self.markers(), ["baseline", "apply-canary", "check-canary", "apply-remaining", "check-remaining"])

    def test_failed_postcheck_cannot_be_overridden_as_verified(self):
        self.plan["phases"][1]["check"] = self.command("check-canary", "raise SystemExit(9)\n")
        self.prepare()
        self.cli("run-local", "fixture", succeeds=False)
        self.reconcile("verified", succeeds=False)
        self.assertEqual(self.status()["next_phase_id"], "canary")
        self.assertEqual(self.status()["status"], "failed")
        self.assertEqual(self.markers(), ["baseline", "apply-canary", "check-canary", "check-canary"])

    def test_failed_baseline_cannot_be_reported_as_rolled_back(self):
        self.plan["phases"][0]["check"] = self.command("baseline", "raise SystemExit(1)\n")
        self.prepare()
        self.cli("run-local", "fixture", succeeds=False)
        self.reconcile("rolled-back", succeeds=False)
        self.reconcile("abort")
        self.assertEqual(self.status()["status"], "aborted")
        self.assertEqual(self.markers(), ["baseline"])

    def test_rollback_check_failure_leaves_release_held(self):
        self.plan["phases"][1]["apply"] = self.command("apply-canary", "raise SystemExit(7)\n")
        self.plan["phases"][1]["rollback_check"] = self.command("check-rollback", "raise SystemExit(8)\n")
        self.prepare()
        self.cli("run-local", "fixture", succeeds=False)
        self.reconcile("rolled-back", succeeds=False)
        self.assertEqual(self.status()["status"], "failed")
        self.cli("run-local", "fixture", succeeds=False)
        self.assertEqual(self.markers(), ["baseline", "apply-canary", "check-rollback"])

    def test_lock_prevents_a_competing_controller(self):
        self.plan["phases"][0]["check"] = self.command("baseline", "import time\ntime.sleep(2)\n")
        self.prepare()
        with subprocess.Popen([
            sys.executable, str(SCRIPT), "--state-root", str(self.root), "run-local", "fixture",
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
            try:
                deadline = time.monotonic() + 10
                while "baseline" not in self.markers() and first.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertIn("baseline", self.markers())
                self.assertIn("holds the lock", self.cli("run-local", "fixture", succeeds=False).stderr)
                self.assertEqual(first.wait(timeout=10), 0)
            finally:
                if first.poll() is None:
                    first.kill()
        self.assertEqual(self.markers().count("apply-canary"), 1)

    def test_changed_git_revision_is_refused_before_any_command(self):
        self.prepare()
        self.git("commit", "--allow-empty", "-qm", "Different revision")
        result = self.cli("run-local", "fixture", succeeds=False)
        self.assertIn("differs from the approved plan", result.stderr)
        self.assertEqual(self.markers(), [])

    def test_ignored_inputs_and_hidden_index_entries_are_refused(self):
        self.prepare()
        ignored = self.checkout / "ignored.txt"
        ignored.touch()
        result = self.cli("run-local", "fixture", succeeds=False)
        self.assertIn("ignored files", result.stderr)
        ignored.unlink()
        self.git("update-index", "--assume-unchanged", "tracked.txt")
        result = self.cli("run-local", "fixture", succeeds=False)
        self.assertIn("hidden index entries", result.stderr)
        self.assertEqual(self.markers(), [])

    def test_snapshot_tampering_is_refused(self):
        self.prepare()
        plan = self.root / "fixture" / "plan.json"
        if os.name == "posix":
            self.assertEqual(plan.stat().st_mode & 0o777, 0o400)
        plan.chmod(0o600)
        with plan.open("ab") as output:
            output.write(b" ")
        result = self.cli("run-local", "fixture", succeeds=False)
        self.assertIn("snapshot differs", result.stderr)
        self.assertEqual(self.markers(), [])

    def test_schema_requires_a_baseline_and_distinct_apply_verification(self):
        self.plan["phases"][0]["apply"] = self.command("unexpected-write")
        self.plan_file.write_text(json.dumps(self.plan), encoding="utf-8")
        self.assertIn("first phase", self.cli("prepare", str(self.plan_file), succeeds=False).stderr)
        del self.plan["phases"][0]["apply"]
        self.plan["phases"][1]["check"] = self.plan["phases"][1]["apply"]
        self.plan_file.write_text(json.dumps(self.plan), encoding="utf-8")
        self.assertIn("distinct commands", self.cli("prepare", str(self.plan_file), succeeds=False).stderr)
        self.assertEqual(self.markers(), [])

    def test_production_reconciliation_requires_a_stopped_service(self):
        self.plan["environment"] = "production"
        unit = b"homelab-release-fixture.service loaded "
        for returncode, stdout in ((0, unit + b"active running\n"), (0, unit + b"deactivating stop\n"), (1, b"")):
            with self.subTest(returncode=returncode, stdout=stdout), patch.object(
                runner.subprocess, "run", return_value=subprocess.CompletedProcess([], returncode, stdout=stdout),
            ):
                with self.assertRaisesRegex(runner.ReleaseError, "service has stopped"):
                    runner.check_unit_stopped(self.plan)
        for stdout in (b"", unit + b"inactive dead\n", unit + b"failed failed\n"):
            with self.subTest(stdout=stdout), patch.object(
                runner.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=stdout),
            ):
                runner.check_unit_stopped(self.plan)

    def test_production_needs_operator_approval_and_dispatches_to_systemd(self):
        self.plan["environment"] = "production"
        self.plan_file.write_text(json.dumps(self.plan), encoding="utf-8")
        real_run = subprocess.run
        dispatched = []

        def dispatch(argv, **kwargs):
            if argv[0] == "systemd-run":
                dispatched.append(argv)
                return subprocess.CompletedProcess(argv, 0)
            return real_run(argv, **kwargs)

        with patch.object(runner, "DEFAULT_ROOT", self.root), patch.object(runner.sys, "platform", "linux"), \
                patch.object(runner.subprocess, "run", side_effect=dispatch):
            _, digest = runner.prepare(self.root, self.plan_file)
            with self.assertRaisesRegex(runner.ReleaseError, "staging only"):
                runner.run_worker(self.root, "fixture", local=True)
            with self.assertRaisesRegex(runner.ReleaseError, "explicit owner approval"):
                runner.start(self.root, "fixture")
            with patch.object(runner.sys.stdin, "isatty", return_value=False):
                with self.assertRaisesRegex(runner.ReleaseError, "interactive terminal"):
                    runner.approve(self.root, "fixture", "operator ticket")
            with patch.object(runner.sys.stdin, "isatty", return_value=True), \
                    patch.object(runner.sys.stdout, "isatty", return_value=True), \
                    patch("builtins.print"), patch("builtins.input", return_value=f"approve fixture {digest}"):
                runner.approve(self.root, "fixture", "operator ticket")
            self.assertEqual(runner.start(self.root, "fixture"), "homelab-release-fixture.service")
        self.assertEqual(self.markers(), [])
        self.assertEqual(len(dispatched), 1)
        self.assertIn("--user", dispatched[0])
        self.assertIn("--property=Restart=no", dispatched[0])
        self.assertIn("--property=KillMode=control-group", dispatched[0])
        self.assertEqual(dispatched[0][-2:], ["_worker", "fixture"])


if __name__ == "__main__":
    unittest.main()
