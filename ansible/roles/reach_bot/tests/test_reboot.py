"""Offline tests for the reboot journal and confirmation workflow."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "files"))
import bot_reboot as reboot


OWNER, ADMIN, SECOND_ADMIN, DENIED = "100", "200", "300", "400"


def sample(boot_id="old-boot", healthy=True, uptime=20_000):
    return {"boot_id": boot_id, "healthy": healthy, "uptime": uptime}


class ProcessStopped(BaseException):
    pass


class ControllerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "reboots.json"
        self.now = 1000
        self.allowed = {OWNER, ADMIN, SECOND_ADMIN}
        self.probe_result = sample()
        self.dispatch_result = True
        self.notify_result = True
        self.probes = []
        self.commands = []
        self.deliveries = []
        self.controller = self.make_controller()

    def make_controller(self, **overrides):
        options = {
            "path": self.path, "authorized": self.allowed.__contains__,
            "targets": ("s1", "s2", "s3", "forged"), "probe": self.probe, "reboot": self.dispatch,
            "notify": self.notify, "cooldown": 200, "timeout": 100, "clock": lambda: self.now,
        }
        return reboot.Controller(**{**options, **overrides})

    def probe(self, target):
        self.probes.append(target)
        if isinstance(self.probe_result, BaseException):
            raise self.probe_result
        return self.probe_result

    def dispatch(self, target):
        self.commands.append(target)
        saved = json.loads(self.path.read_text(encoding="utf-8"))["events"][-1]
        self.assertEqual(saved["target"], target)
        self.assertEqual(saved["status"], "verifying")
        self.assertEqual(saved["dispatch"], "unrecorded")
        if isinstance(self.dispatch_result, BaseException):
            raise self.dispatch_result
        return self.dispatch_result

    def notify(self, event):
        saved = json.loads(self.path.read_text(encoding="utf-8"))["events"][-1]
        self.assertEqual(saved["status"], event["status"])
        self.assertFalse(saved["notified"])
        self.deliveries.append(event)
        if isinstance(self.notify_result, BaseException):
            raise self.notify_result
        return self.notify_result

    def start(self, chat=OWNER, target="s1"):
        return self.controller.confirm(chat, self.controller.request(chat, target))

    def test_owner_and_both_admins_can_reboot_and_read_history(self):
        for chat, target in zip((OWNER, ADMIN, SECOND_ADMIN), ("s1", "s2", "s3")):
            event = self.start(chat, target)
            self.assertEqual(event["target"], target)
            self.assertEqual(event["chat"], chat)
            self.assertEqual(event["dispatch"], "accepted")
            self.assertEqual(event["status"], "verifying")
            self.probe_result = sample(f"new-{target}", uptime=12)
            self.controller.tick()
            self.now += 200

        history = self.controller.history(OWNER)
        self.assertEqual([event["target"] for event in history], ["s3", "s2", "s1"])
        self.assertEqual(self.controller.history(ADMIN), history)
        self.assertEqual(self.controller.history(SECOND_ADMIN), history)
        self.assertEqual([event["status"] for event in self.deliveries], ["recovered"] * 3)
        self.assertEqual(self.commands, ["s1", "s2", "s3"])
        self.assertNotIn("_boot_id", history[0])
        history[0]["status"] = "other"
        self.assertEqual(self.controller.history(OWNER)[0]["status"], "recovered")

    def test_denied_chat_and_unknown_target_never_trigger_io(self):
        for operation, args in (
            (self.controller.request, (DENIED, "s1")),
            (self.controller.confirm, (DENIED, "forged")),
            (self.controller.cancel, (DENIED, "forged")),
            (self.controller.history, (DENIED,)),
        ):
            with self.assertRaisesRegex(ValueError, "нет доступа"):
                operation(*args)
        for invalid_target in ("forged", "s3 reboot", ["s1"], "s0"):
            with self.assertRaisesRegex(ValueError, "сервер недоступен"):
                self.controller.request(OWNER, invalid_target)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.probes, [])
        self.assertEqual(self.commands, [])

    def test_confirmation_binding_cancellation_and_expiry(self):
        token = self.controller.request(OWNER, "s1")
        for operation in (self.controller.confirm, self.controller.cancel):
            with self.assertRaisesRegex(ValueError, "Подтверждение недействительно"):
                operation(ADMIN, token)
        self.controller.cancel(OWNER, token)
        with self.assertRaises(ValueError):
            self.controller.confirm(OWNER, token)

        old = self.controller.request(OWNER, "s1")
        self.now += reboot.CONFIRM_TTL
        with self.assertRaises(ValueError):
            self.controller.confirm(OWNER, old)
        current = self.controller.request(OWNER, "s3")
        with self.assertRaises(ValueError):
            self.controller.confirm(OWNER, old)
        self.controller.confirm(OWNER, current)
        with self.assertRaises(ValueError):
            self.controller.confirm(OWNER, current)
        self.assertEqual(self.commands, ["s3"])

    def test_tokens_do_not_survive_restart(self):
        token = self.controller.request(OWNER, "s1")
        self.controller = self.make_controller()
        with self.assertRaises(ValueError):
            self.controller.confirm(OWNER, token)
        self.assertEqual(self.commands, [])

    def test_revoked_admin_cannot_use_a_pending_confirmation(self):
        token = self.controller.request(ADMIN, "s1")
        self.allowed.remove(ADMIN)
        with self.assertRaisesRegex(ValueError, "нет доступа"):
            self.controller.confirm(ADMIN, token)
        with self.assertRaisesRegex(ValueError, "нет доступа"):
            self.controller.history(ADMIN)
        new_token = self.controller.request(SECOND_ADMIN, "s3")
        self.controller.confirm(SECOND_ADMIN, new_token)
        self.assertEqual(self.commands, ["s3"])

    def test_revocation_during_preflight_and_at_dispatch(self):
        def revoke_during_probe(_target):
            self.allowed.discard(ADMIN)
            return sample()

        self.controller = self.make_controller(probe=revoke_during_probe)
        with self.assertRaisesRegex(ValueError, "нет доступа"):
            self.start(ADMIN)
        self.assertFalse(self.path.exists())

        self.allowed.add(ADMIN)
        self.controller = self.make_controller(
            authorized=lambda chat: (not self.path.exists()) if chat == ADMIN else chat in self.allowed,
        )
        with self.assertRaisesRegex(ValueError, "нет доступа"):
            self.start(ADMIN)
        self.assertEqual(self.controller.history(OWNER)[0]["status"], "rejected")
        self.assertEqual(self.commands, [])

    def test_authorization_failure_is_closed_and_safe(self):
        def failed_access(_chat):
            raise OSError("internal error with secret fields")

        self.controller = self.make_controller(authorized=failed_access)
        with self.assertRaisesRegex(ValueError, "нет доступа"):
            self.controller.request(OWNER, "s1")
        self.assertEqual(self.probes, [])

    def test_one_global_confirmation_and_cooldown_across_targets(self):
        barrier = Barrier(2)

        def request(chat, target):
            barrier.wait()
            try:
                return chat, target, self.controller.request(chat, target)
            except ValueError:
                return chat, target, None

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(request, OWNER, "s2")
            second = pool.submit(request, SECOND_ADMIN, "s3")
            results = [first.result(), second.result()]
        (chat, target, token), = [item for item in results if item[2]]
        self.controller.confirm(chat, token)
        with self.assertRaisesRegex(ValueError, "Уже выполняется"):
            self.controller.request(ADMIN, "s1")
        self.probe_result = sample("new-boot", uptime=9)
        self.controller.tick()
        self.controller = self.make_controller()
        self.now += 199
        with self.assertRaisesRegex(ValueError, "Пауза"):
            self.controller.request(ADMIN, "s1")
        self.now += 1
        self.assertTrue(self.controller.request(ADMIN, "s1"))
        self.assertEqual(self.commands, [target])

    def test_bad_baseline_never_dispatches_and_consumes_confirmation(self):
        for invalid in (OSError("unreachable"), sample(""), sample(uptime=-1), sample(healthy="yes"), sample(healthy=False)):
            self.probe_result = invalid
            token = self.controller.request(OWNER, "s1")
            with self.assertRaisesRegex(ValueError, "текущую загрузку"):
                self.controller.confirm(OWNER, token)
            with self.assertRaisesRegex(ValueError, "Подтверждение недействительно"):
                self.controller.confirm(OWNER, token)
        self.assertEqual(self.commands, [])
        self.assertFalse(self.path.exists())

    def test_unhealthy_dependency_blocks_first_reboot(self):
        self.controller = self.make_controller(probe=lambda target: sample(healthy=target != "s3"))
        with self.assertRaisesRegex(ValueError, "S3"):
            self.start(target="s1")
        self.assertEqual(self.commands, [])

    def test_missing_boot_proof_times_out_even_after_an_outage(self):
        self.start()
        self.probe_result = TimeoutError()
        self.controller.tick()
        self.probe_result = sample("", uptime=5)
        self.now += 100
        self.controller.tick()
        event = self.controller.history(OWNER)[0]
        self.assertEqual(event["status"], "timeout")
        self.assertTrue(event["outage_observed"])
        self.assertFalse(event["new_boot_observed"])
        self.assertEqual(self.commands, ["s1"])

    def test_same_boot_never_reports_recovery(self):
        self.start()
        self.probe_result = sample(uptime=5)
        self.now += 100
        self.controller.tick()
        self.assertEqual(self.controller.history(ADMIN)[0]["status"], "timeout")

    def test_new_boot_with_unhealthy_service_reports_partial(self):
        self.start()
        self.probe_result = sample("new-boot", healthy=False, uptime=5)
        self.controller.tick()
        self.assertEqual(self.controller.history(OWNER)[0]["status"], "verifying")
        self.now += 100
        self.controller.tick()
        event = self.controller.history(OWNER)[0]
        self.assertEqual(event["status"], "partial")
        self.assertTrue(event["new_boot_observed"])
        self.assertFalse(event["healthy"])

    def test_observed_outage_then_new_healthy_boot_recovers(self):
        self.start()
        self.probe_result = OSError("no route")
        self.controller.tick()
        self.probe_result = sample("new-boot", uptime=15)
        self.controller.tick()
        event = self.controller.history(OWNER)[0]
        self.assertEqual(event["status"], "recovered")
        self.assertTrue(event["outage_observed"])
        self.assertTrue(event["new_boot_observed"])
        self.assertTrue(event["notified"])

    def test_definite_rejection_is_final_and_never_retried(self):
        self.dispatch_result = False
        self.assertEqual(self.start()["status"], "rejected")
        self.controller = self.make_controller()
        self.controller.tick()
        self.controller.tick()
        self.assertEqual([event["status"] for event in self.deliveries], ["rejected"])
        self.assertEqual(self.commands, ["s1"])
        self.assertEqual(self.probes, ["s1", "s3"])

    def test_uncertain_dispatch_is_verified_without_retrying_the_command(self):
        self.dispatch_result = ConnectionResetError("connection closed")
        self.assertEqual(self.start()["dispatch"], "uncertain")
        self.probe_result = sample("new-boot", uptime=10)
        self.controller.tick()
        self.assertEqual(self.controller.history(OWNER)[0]["status"], "recovered")
        self.assertEqual(self.commands, ["s1"])

    def test_restored_intent_verifies_and_retries_final_delivery(self):
        self.dispatch_result = ProcessStopped()
        with self.assertRaises(ProcessStopped):
            self.start(OWNER, "s2")
        backup = self.path.with_name("reboots-restored.json")
        shutil.copyfile(self.path, backup)
        self.path = backup
        self.controller = self.make_controller()
        self.probe_result = sample("new-boot", uptime=20)
        self.notify_result = OSError("Telegram unavailable")
        self.controller.tick()
        event = self.controller.history(OWNER)[0]
        self.assertEqual(event["status"], "recovered")
        self.assertEqual(event["dispatch"], "unrecorded")
        self.assertFalse(event["notified"])

        self.controller = self.make_controller()
        self.notify_result = False
        self.controller.tick()
        self.assertEqual(len(self.deliveries), 1)
        self.now += reboot.NOTIFY_RETRY_BASE
        self.controller.tick()
        self.assertFalse(self.controller.history(OWNER)[0]["notified"])
        self.notify_result = True
        self.now += 2 * reboot.NOTIFY_RETRY_BASE
        self.controller.tick()
        self.controller.tick()
        self.assertTrue(self.controller.history(OWNER)[0]["notified"])
        self.assertEqual(self.commands, ["s2"])
        self.assertEqual(self.probes, ["s2", "s2"])
        self.assertEqual([attempt["id"] for attempt in self.deliveries], [event["id"]] * 3)

    def test_crash_before_dispatch_does_not_send_the_command_on_restart(self):
        def stop_after_intent(chat):
            if self.path.exists():
                raise ProcessStopped()
            return chat in self.allowed

        self.controller = self.make_controller(authorized=stop_after_intent)
        with self.assertRaises(ProcessStopped):
            self.start()
        self.controller = self.make_controller()
        self.now += 100
        self.controller.tick()
        event = self.controller.history(OWNER)[0]
        self.assertEqual(event["status"], "timeout")
        self.assertEqual(event["dispatch"], "unrecorded")
        self.assertEqual(self.commands, [])

    def test_late_restore_cannot_attribute_an_unrelated_boot_to_the_command(self):
        self.start()
        self.probe_result = sample("unrelated-boot", uptime=2)
        self.now += 101
        self.controller = self.make_controller()
        self.controller.tick()
        event = self.controller.history(OWNER)[0]
        self.assertEqual(event["status"], "timeout")
        self.assertFalse(event["new_boot_observed"])
        self.assertEqual(self.probes, ["s1", "s3"])

    def test_probe_crossing_a_deadline_does_not_record_new_evidence(self):
        self.start()

        def slow_probe(_target):
            self.now += 2
            return sample("unrelated-boot", uptime=1)

        self.now += 99
        self.controller = self.make_controller(probe=slow_probe)
        self.controller.tick()
        event = self.controller.history(OWNER)[0]
        self.assertEqual(event["status"], "timeout")
        self.assertFalse(event["new_boot_observed"])

    def test_failed_dependency_blocks_cross_host_reboot_after_intervening_s2_operation(self):
        self.start(target="s3")
        self.now += 100
        self.controller.tick()
        self.now += 99
        with self.assertRaisesRegex(ValueError, "Пауза"):
            self.controller.request(OWNER, "s2")
        self.now += 1
        self.start(target="s2")
        self.probe_result = sample("new-s2", uptime=10)
        self.controller.tick()
        self.now += 200

        dependency_sample = sample("old-s3", healthy=False)

        def target_probe(target):
            return dependency_sample if target == "s3" else sample()

        self.controller = self.make_controller(probe=target_probe)
        with self.assertRaisesRegex(ValueError, "S3"):
            self.start(target="s1")
        self.assertEqual(self.commands, ["s3", "s2"])
        dependency_sample = sample("old-s3", healthy=True)
        self.assertEqual(self.start(target="s1")["dispatch"], "accepted")
        self.assertEqual(self.commands, ["s3", "s2", "s1"])

    def test_recipient_snapshot_retries_only_unacknowledged_original_admins(self):
        attempts = []
        send_admin = False

        def notify_one(event, recipient):
            persisted = json.loads(self.path.read_text(encoding="utf-8"))["events"][-1]
            self.assertEqual(persisted["status"], "recovered")
            if recipient == ADMIN:
                self.assertEqual(persisted["_delivery"][OWNER]["status"], "delivered")
            attempts.append((event["id"], recipient))
            return recipient != ADMIN or send_admin

        def recipients():
            return (OWNER, ADMIN, SECOND_ADMIN, *sorted(self.allowed))

        self.controller = self.make_controller(recipients=recipients, notify_one=notify_one)
        event = self.start()
        self.allowed.add(DENIED)
        self.allowed.remove(SECOND_ADMIN)
        self.probe_result = sample("new-boot", uptime=10)
        self.controller.tick()
        self.assertEqual(attempts, [(event["id"], OWNER), (event["id"], ADMIN)])
        self.assertFalse(self.controller.history(OWNER)[0]["notified"])
        self.assertNotIn("_delivery", self.controller.history(OWNER)[0])

        self.allowed.add(SECOND_ADMIN)
        self.controller = self.make_controller(recipients=recipients, notify_one=notify_one)
        send_admin = True
        self.now += reboot.NOTIFY_RETRY_BASE - 1
        self.controller.tick()
        self.assertEqual(len(attempts), 2)
        self.now += 1
        self.controller.tick()
        self.controller.tick()
        self.assertEqual(attempts, [(event["id"], OWNER), (event["id"], ADMIN), (event["id"], ADMIN)])
        self.assertTrue(self.controller.history(OWNER)[0]["notified"])

    def test_explicit_revocation_persists_even_if_admin_is_reapproved_before_delivery(self):
        recipients = lambda: (OWNER, ADMIN)
        delivered = []

        def notify_one(_event, recipient):
            delivered.append(recipient)

        self.controller = self.make_controller(recipients=recipients, notify_one=notify_one)
        self.start()
        self.allowed.remove(ADMIN)
        self.controller.invalidate(ADMIN)
        self.allowed.add(ADMIN)
        self.controller = self.make_controller(recipients=recipients, notify_one=notify_one)
        self.probe_result = sample("new-boot", uptime=10)
        self.controller.tick()
        self.assertEqual(delivered, [OWNER])
        self.assertTrue(self.controller.history(OWNER)[0]["notified"])

    def test_corrupt_journal_and_failed_write_prevent_dispatch(self):
        self.path.write_text("corrupt", encoding="utf-8")
        with self.assertLogs("bot_reboot", "ERROR"):
            self.controller = self.make_controller()
        with self.assertRaisesRegex(ValueError, "Журнал перезагрузок недоступен"):
            self.controller.request(OWNER, "s1")
        self.controller.tick()
        self.assertEqual(self.path.read_text(encoding="utf-8"), "corrupt")

        self.path.unlink()
        self.controller = self.make_controller()
        with patch("bot_reboot.os.replace", side_effect=PermissionError("private paths")):
            with self.assertLogs("bot_reboot", "ERROR"):
                with self.assertRaisesRegex(ValueError, "Журнал перезагрузок недоступен"):
                    self.start()
        self.assertEqual(self.commands, [])
        self.assertEqual(list(self.path.parent.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
