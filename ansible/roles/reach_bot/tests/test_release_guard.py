"""Exercise the rollback lease against disposable paths; no systemd or network calls."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "files"))
import bot_release_guard as guard


@unittest.skipUnless(os.name == "posix", "POSIX ownership and fsync require Linux")
class ReleaseGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.now = 100
        self.commands = []
        self.fail = None
        self.installed = self.root / guard.FILES[1]
        self.installed.parent.mkdir(parents=True)
        self.installed.write_text("original")
        self.mutable = self.root / "var/lib/private/homelab-reach-bot/operators.json"
        self.mutable.parent.mkdir(parents=True)
        self.mutable.write_text("old state")
        self.lease = guard.Lease(self.root, self.root / "private", self.run_command, lambda: self.now)

    def run_command(self, argv):
        self.commands.append(argv)
        if argv[:2] == ["cp", "-a"]:
            source, target = Path(argv[-2]), Path(argv[-1])
            if source.is_dir():
                shutil.copytree(source, target)
            else:
                shutil.copy2(source, target)
        if self.fail and self.fail == argv[:2]:
            raise RuntimeError("injected")

    def test_expiry_restores_code_not_mutable_state(self):
        self.lease.arm("test", 120)
        self.installed.write_text("new")
        self.mutable.write_text("new state")
        self.now = 221
        self.lease.check()
        self.assertEqual(self.installed.read_text(), "original")
        self.assertEqual(self.mutable.read_text(), "new state")
        self.assertEqual(self.lease.read()["status"], "rolled_back")
        self.lease.check()
        self.assertEqual(self.lease.read()["status"], "rolled_back")

    def candidate(self):
        candidate = self.root / "private/test/candidate"
        for i in (0, 1, 2, 3, 6):
            path = candidate / guard.FILES[i]
            if i == 0:
                path.mkdir(parents=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text({1: "new", 2: '{"panels":[{}],"reboot_targets":{}}'}.get(i, "fixture"))
        return candidate

    def test_reboot_permission_tracks_committed_version(self):
        from bot_transport import Transport
        transport = Transport({"reboot_release": "test", "reboot_targets": {"s1": {}}})
        transport.marker = self.root / guard.FILES[7]
        self.lease.arm("test", 120)
        candidate = self.candidate()
        for i in (4, 5):
            (candidate / guard.FILES[i]).write_text("fixture")
        (candidate / guard.FILES[2]).write_text('{"panels":[{}],"reboot_targets":{"s1":{}},"reboot_release":"test"}')
        self.lease.check("test", "activate")
        self.assertFalse(transport.enabled())
        self.lease.check("test", "commit")
        self.assertTrue(transport.enabled())
        transport.release = "other"
        self.assertFalse(transport.enabled())
        transport.release = "test"
        self.lease.arm("next", 120)
        self.assertFalse(transport.enabled())
        self.lease.check("next", "rollback")
        self.assertTrue(transport.enabled())

    def test_commit_prevents_later_rollback(self):
        self.lease.arm("test", 120)
        self.candidate()
        self.lease.check("test", "activate")
        self.lease.check("test", "commit")
        self.now = 221
        self.lease.check()
        self.assertEqual(self.installed.read_text(), "new")

    def test_late_candidate_never_mutates_live_files(self):
        self.lease.arm("test", 120)
        self.candidate()
        self.now = 221
        self.lease.check()
        with self.assertRaises(ValueError):
            self.lease.check("test", "activate")
        self.assertEqual(self.installed.read_text(), "original")

    def test_failed_candidate_activation_recovers(self):
        self.lease.arm("test", 120)
        self.candidate()
        self.fail = ["systemctl", "start"]
        with self.assertRaises(RuntimeError):
            self.lease.check("test", "activate")
        self.fail = None
        self.now = 221
        self.lease.check()
        self.assertEqual(self.installed.read_text(), "original")

    def test_controller_disappears_with_unfinished_apply(self):
        self.lease.arm("test", 120)
        self.installed.write_text("partial")
        self.lease = guard.Lease(self.root, self.root / "private", self.run_command, lambda: self.now)
        with self.assertRaises(ValueError):
            self.lease.arm("next", 120)
        self.now = 221
        self.lease.check()
        self.assertEqual(self.installed.read_text(), "original")

    def test_failed_recovery_remains_visible_and_can_retry(self):
        self.lease.arm("test", 120)
        self.installed.write_text("broken")
        self.now = 221
        self.fail = ["systemctl", "start"]
        with self.assertRaises(RuntimeError):
            self.lease.check()
        self.assertEqual(self.lease.read()["status"], "rolling_back")
        self.fail = None
        self.lease.check()
        self.assertEqual(self.lease.read()["status"], "rolled_back")

    def test_expired_commit_and_wrong_id_rejected(self):
        self.lease.arm("test", 120)
        self.lease.check("test", "verify")
        with self.assertRaises(ValueError):
            self.lease.check("other", "commit")
        self.now = 221
        with self.assertRaises(ValueError):
            self.lease.check("test", "commit")
        with self.assertRaises(ValueError):
            self.lease.check("test", "verify")


if __name__ == "__main__":
    unittest.main()
