"""Offline admin screen checks: python3 ansible/roles/reach_bot/tests/test_admin.py."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "files"))

from bot_access import Access
from bot_admin import AdminUI, describe
from bot_reboot import CONFIRM_TTL, Controller


OWNER, FIRST, SECOND, STRANGER = "100", "200", "300", "400"


class Panel:
    title = "Сервер 1"
    accepting = True
    direct_only = False

    def wg_users(self):
        remarks = ["Владельца", f"Ольга #op{FIRST}", f"Елена #op{SECOND}"]
        return [{"id": index, "remark": remark, "enable": True, "up": 0, "down": 0, "devices": []}
                for index, remark in enumerate(remarks, 1)]


class AdminTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        state = Path(temporary.name)
        self.access = Access(str(state / "operators.json"))
        for chat, name in ((FIRST, "Ольга <VPN> & Co"), (SECOND, "Елена")):
            self.assertTrue(self.access.use_invite(self.access.new_invite(), chat, {"name": name}))
            self.access.approve(chat)
        self.now = 1_800_000_000
        self.sample = {"healthy": True, "uptime": 3661, "boot_id": "private-boot-id"}
        self.sent = []
        self.requested = []
        self.started = []
        self.finished = []
        self.result = True
        self.controller = Controller(
            state / "reboots.json", self.authorized, {"s1", "s2", "s3"}, self.probe, self.reboot,
            self.finished.append, cooldown=0, timeout=30, clock=lambda: self.now,
        )

    def authorized(self, chat):
        return chat == OWNER or self.access.is_operator(chat)

    def probe(self, target):
        if self.sample is None:
            raise RuntimeError("private-address secret")
        return self.sample

    def reboot(self, target):
        self.requested.append(target)
        return self.result

    def screen(self, chat):
        def tg(method, **payload):
            self.assertEqual(method, "sendMessage")
            self.sent.append(payload)

        return AdminUI(tg, None, chat, {"s1": Panel()}, "owner" if chat == OWNER else "operator",
                       OWNER, self.access, controller=self.controller, announce=self.started.append)

    def test_navigation_edits_and_denied_management_path(self):
        screen = self.screen(FIRST)
        sent = []
        screen.tg = lambda method, **payload: sent.append((method, payload))
        def unavailable(target):
            raise ConnectionError("private endpoint")
        self.controller.probe = unavailable
        with self.assertLogs("bot_admin", level="WARNING"):
            screen.navigate("admin:status:s3", 71)
        method, payload = sent[-1]
        self.assertEqual((method, payload["message_id"]), ("editMessageText", 71))
        self.assertIn("недоступен", payload["text"])
        self.assertNotIn("private", payload["text"])
        screen.menu()
        self.assertEqual(sent[-1][0], "sendMessage")

    def callbacks(self):
        rows = json.loads(self.sent[-1]["reply_markup"])["inline_keyboard"]
        return [button["callback_data"] for row in rows for button in row]

    def open_prompt(self, screen, target):
        screen.on_callback(f"admin:request:{target}")
        cancel, confirm = self.callbacks()
        self.assertTrue(cancel.startswith("admin:cancel:"))
        self.assertTrue(confirm.startswith("admin:confirm:"))
        self.assertLessEqual(len(confirm.encode()), 64)
        return cancel, confirm

    def test_identical_server_actions_and_scoped_client_lists(self):
        chats = (OWNER, FIRST, SECOND)
        for chat, target in zip(chats, ("s1", "s2", "s3")):
            with self.subTest(chat=chat):
                screen = self.screen(chat)
                screen.delete_prompt = screen.sub_prompt = object()
                screen.menu()
                self.assertIsNone(screen.delete_prompt)
                self.assertIsNone(screen.sub_prompt)
                self.assertEqual("admin:access" in self.callbacks(), chat == OWNER)
                self.assertIn("admin:subscription", self.callbacks())
                screen.on_callback("admin:profile")
                self.assertIn("Все клиенты" if chat == OWNER else "Свои и переданные вам клиенты", self.sent[-1]["text"])
                screen.on_callback("users")
                clients = {callback for callback in self.callbacks() if callback.startswith("u:")}
                expected = {"u:s1:1", "u:s1:2", "u:s1:3"} if chat == OWNER else {f"u:s1:{chats.index(chat) + 1}"}
                self.assertEqual(clients, expected)
                screen.on_callback("admin:servers")
                self.assertTrue({f"admin:status:{key}" for key in ("s1", "s2", "s3")} <= set(self.callbacks()))
                screen.on_callback(f"admin:status:{target}")
                status = self.sent[-1]["text"]
                self.assertIn("1 ч 1 мин 1 с", status)
                self.assertIn("UTC", status)
                self.assertNotIn("private-boot-id", status)
                self.assertIn(f"admin:status:{target}", self.callbacks())
                _, confirm = self.open_prompt(screen, target)
                self.assertIn("остановятся все сервисы этого VPS", self.sent[-1]["text"])
                if target == "s2":
                    self.assertIn("Независимая проверка", self.sent[-1]["text"])
                if target == "s3":
                    self.assertIn("сам бот временно отключатся", self.sent[-1]["text"])
                self.assertEqual(len(self.requested), chats.index(chat))
                screen.on_callback(confirm)
                self.assertEqual(self.requested[-1], target)
                self.assertEqual(self.started[-1]["chat"], chat)
                self.assertEqual(self.started[-1]["status"], "verifying")
                self.sample = {**self.sample, "boot_id": target}
                self.now += 5
                self.controller.tick()
                self.assertEqual(self.finished[-1]["status"], "recovered")
                self.assertEqual(self.finished[-1]["chat"], chat)
        self.screen(SECOND).on_callback("admin:history")
        history = self.sent[-1]["text"]
        self.assertLess(history.index("Нидерланды"), history.index("Литва"))
        self.assertLess(history.index("Литва"), history.index("Москва"))
        self.assertIn("Ольга &lt;VPN&gt; &amp; Co", history)
        self.assertIn("Прошло — 5 с", history)

    def test_invalid_expired_cancelled_cross_chat_and_revoked_requests(self):
        owner, first, second, stranger = map(self.screen, (OWNER, FIRST, SECOND, STRANGER))
        first.on_callback("admin:access")
        self.assertNotIn("/invite", self.sent[-1]["text"])
        first.on_callback("admin:request:invalid-target")
        self.assertFalse(any("admin:confirm:" in callback for callback in self.callbacks()))
        stranger.on_callback("admin:request:s1")
        self.assertIn("нет доступа", self.sent[-1]["text"])
        cancel, confirm = self.open_prompt(first, "s2")
        second.on_callback(confirm)
        self.assertIn("недействительно", self.sent[-1]["text"])
        owner.on_callback(cancel)
        self.assertIn("недействительно", self.sent[-1]["text"])
        first.on_callback(cancel)
        self.assertIn("отменён", self.sent[-1]["text"])
        first.on_callback(confirm)
        self.assertIn("недействительно", self.sent[-1]["text"])
        _, confirm = self.open_prompt(second, "s3")
        self.now += CONFIRM_TTL
        second.on_callback(confirm)
        self.assertIn("истёк", self.sent[-1]["text"])
        _, confirm = self.open_prompt(first, "s1")
        self.access.revoke(FIRST)
        first.on_callback(confirm)
        self.assertIn("нет доступа", self.sent[-1]["text"])
        self.assertEqual(self.requested, [])
        self.assertEqual(self.started, [])
        self.assertEqual(self.finished, [])

    def test_probe_and_dispatch_failure_are_distinct(self):
        owner = self.screen(OWNER)
        self.sample = {**self.sample, "healthy": False}
        owner.on_callback("admin:status:s1")
        self.assertIn("не прошли проверку", self.sent[-1]["text"])
        self.sample = None
        with self.assertLogs("bot_admin", level="WARNING"):
            owner.on_callback("admin:status:s1")
        self.assertIn("Состояние сервера не удалось проверить", self.sent[-1]["text"])
        self.assertIn("Время работы — нет данных", self.sent[-1]["text"])
        self.assertNotIn("secret", self.sent[-1]["text"])
        _, confirm = self.open_prompt(owner, "s1")
        owner.on_callback(confirm)
        self.assertIn("Не удалось проверить", self.sent[-1]["text"])
        self.assertEqual(self.requested, [])
        self.sample = {"healthy": True, "uptime": 0, "boot_id": "first-boot"}
        self.result = False
        _, confirm = self.open_prompt(owner, "s1")
        owner.on_callback(confirm)
        self.assertEqual(self.started, [])
        self.controller.tick()
        self.assertEqual(len(self.finished), 1)
        self.assertIn("Запрос перезагрузки отклонён", describe(self.finished[0], "<владелец>"))
        self.assertIn("&lt;владелец&gt;", describe(self.finished[0], "<владелец>"))
        self.result = None
        _, confirm = self.open_prompt(owner, "s1")
        owner.on_callback(confirm)
        progress = describe(self.started[-1], "Владелец")
        self.assertIn("не получен или неоднозначен", progress)
        self.now += 31
        self.controller.tick()
        result = describe(self.finished[-1], "Владелец")
        self.assertIn("новая загрузка не подтверждена", result)
        self.assertNotIn("first-boot", result)


if __name__ == "__main__":
    unittest.main()
