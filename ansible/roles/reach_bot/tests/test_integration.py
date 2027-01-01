"""Run the actual poller against temporary state and synthetic private Telegram updates."""
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch, mock_open

files = Path(__file__).resolve().parents[1] / "files"
sys.path.insert(0, str(files))
from bot_access import Access
from bot_transport import Transport


class EndOfPoll(BaseException):
    pass


class BotCycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "operators.json"
        self.access = Access(str(self.path))
        for chat in ("200", "300"):
            self.access.use_invite(self.access.new_invite(), chat, {"name": "Test " + chat})
            self.access.approve(chat)
        cfg = {"reboot_targets": {"s1": {}, "s2": {}, "s3": {}}}
        with patch.dict(os.environ, BOT_TOKEN="synthetic", CHAT_ID="100", STATE_DIRECTORY=tmp.name), \
                patch("socket.getaddrinfo"), patch("builtins.open", mock_open(read_data=json.dumps(cfg))):
            self.main = runpy.run_path(str(files / "homelab-reach-bot.py"))["main"]
        self.sent = []

    def poll(self, steps, probe, reboot):
        queue = iter(steps)
        def tg(method, **params):
            if method == "sendMessage":
                self.sent.append(params)
            elif method == "getUpdates":
                item = next(queue, None)
                if item is None:
                    raise EndOfPoll()
                actor, action = item[:2]
                if action == "confirm":
                    action = self.confirm
                msg = {"chat": {"type": "private", "id": int(actor)}}
                query = {"message": msg, "from": {"id": int(item[2] if len(item) > 2 else actor)},
                         "data": action, "id": "fixture"}
                return {"result": [{"update_id": 1, "callback_query": query}]}
            if "reply_markup" in params:
                for row in json.loads(params["reply_markup"])["inline_keyboard"]:
                    for button in row:
                        if button["callback_data"].startswith("admin:confirm:"):
                            self.confirm = button["callback_data"]
            return {"result": {"username": "fixture"}}

        with patch.dict(self.main.__globals__, tg=tg), patch("threading.Thread.start"), \
                patch.object(Transport, "enabled", return_value=True), patch.object(Transport, "probe", side_effect=probe), \
                patch.object(Transport, "reboot", side_effect=reboot) as command, \
                patch("time.sleep", side_effect=AssertionError("unexpected loop error")), self.assertRaises(EndOfPoll):
            self.main()
        return command

    def test_management_restart_and_all_recipients(self):
        for chat in ("100", "200", "300"):
            with self.subTest(chat=chat):
                self.sent.clear()
                log = self.dir / "reboots.json"
                if log.exists():
                    log.unlink()
                def old(target):
                    return dict(boot_id="old", healthy=True, uptime=600)
                def shutdown(target):
                    raise EndOfPoll()
                command = self.poll([(chat, "admin:request:s3"), (chat, "confirm")], old, shutdown)
                command.assert_called_once_with("s3")
                self.assertEqual(json.loads(log.read_text())["events"][0]["dispatch"], "unrecorded")
                self.sent.clear()
                command = self.poll([(chat, "confirm")],
                                    lambda t: dict(boot_id="new", healthy=True, uptime=42), lambda t: True)
                command.assert_not_called()
                event = json.loads(log.read_text())["events"][0]
                self.assertEqual((event["status"], event["chat"], event["notified"]), ("recovered", chat, True))
                self.assertEqual({str(m["chat_id"]) for m in self.sent[:3]}, {"100", "200", "300"})

    def test_no_group_commands_or_mismatched_senders(self):
        valid = self.main.__globals__["private_sender"]
        self.assertFalse(valid({"chat": {"type": "group", "id": 100}}, {"id": 100}))
        self.assertFalse(valid({"chat": {"type": "private", "id": 100}}, {"id": 200}))
        self.assertFalse(valid({}, {}))

    def test_storage_failure_never_grants_permissions(self):
        self.access.use_invite(self.access.new_invite(), "400", {"name": "Test"})
        with patch("os.replace", side_effect=OSError), self.assertRaises(OSError):
            self.access.approve("400")
        self.assertFalse(self.access.is_operator("400"))
        self.assertFalse(Access(str(self.path)).is_operator("400"))
        self.access = Access(str(self.path))
        with patch("os.fsync", side_effect=OSError), self.assertRaises(OSError):
            self.access.revoke("200")
        self.assertFalse(self.access.is_operator("200"))
        self.path.write_text("{}")
        with self.assertRaises(ValueError):
            Access(str(self.path))

    def test_identity_revocation_and_denial(self):
        steps = [("400", "admin:request:s2"), ("100", "acc:rev:200", "300"),
                 ("300", "acc:rev:200"), ("200", "admin:request:s2"),
                 ("100", "acc:rev:200"), ("200", "confirm")]
        command = self.poll(steps, lambda t: None, lambda t: True)
        command.assert_not_called()
        self.assertTrue(self.confirm)
        self.assertFalse(Access(str(self.path)).is_operator("200"))
        self.assertFalse(any(str(m["chat_id"]) == "400" for m in self.sent))


if __name__ == "__main__":
    unittest.main()
