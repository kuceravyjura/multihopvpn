"""Offline Telegram dispatch tests. No live configuration, requests or panel mutations."""
import contextlib
import io
import os
from pathlib import Path
import runpy
import socket
import sys
import threading
from unittest.mock import Mock, mock_open, patch

files = Path(__file__).resolve().parents[1] / "files"
sys.path.insert(0, str(files))
import xui_users

with patch.dict(os.environ, BOT_TOKEN="dummy", CHAT_ID="100"), patch("socket.getaddrinfo"), \
        patch("builtins.open", mock_open(read_data="{}")):
    bot = runpy.run_path(str(files / "homelab-reach-bot.py"))
assert "недоступна" in bot["reboot_notice"]()
with patch("bot_transport.Transport.enabled", return_value=True):
    assert "с подтверждением" in bot["reboot_notice"]()
dispatch = bot["dispatch_callback"]
screen = Mock()
query = {"id": "test", "data": "del:s1:1"}
release = threading.Event()
started = threading.Event()


def slow_ack(method, **kwargs):
    assert method == "answerCallbackQuery"
    started.set()
    release.wait(2)
    raise TimeoutError("private-token")


log = io.StringIO()
with contextlib.redirect_stdout(log), patch.dict(dispatch.__globals__, tg=slow_ack):
    dispatch(query, "100", screen, None)
    assert started.wait(1)
    screen.on_callback.assert_called_once_with(query["data"])
    assert "failed" not in log.getvalue(), "menu waited for the acknowledgement"
    release.set()
    slots = bot["_ack_slots"]
    assert slots.acquire(timeout=1) and slots.acquire(timeout=1)
    slots.release()
    slots.release()
assert "TimeoutError" in log.getvalue() and "private-token" not in log.getvalue()

with patch.dict(dispatch.__globals__, tg=Mock(), say=Mock(), on_access=Mock()) as env:
    dispatch(dict(query, data="acc:ok:200"), "100", screen, "access")
    env["on_access"].assert_called_once_with("access", "ok", "200")
    screen.on_callback.reset_mock()
    screen.on_callback.side_effect = TimeoutError("private-token")
    with contextlib.redirect_stdout(log):
        dispatch(dict(query, data="delyes:token"), "100", screen, None)
    screen.on_callback.assert_called_once()
    assert "не подтверждено" in env["say"].call_args.args[0]
    assert "private-token" not in str(env["say"].call_args) + log.getvalue()

panel = xui_users.Panel("s1", "Test", "https://example.invalid", "dummy", "h", 20000, 29999)
with patch("urllib.request.urlopen", side_effect=TimeoutError) as request:
    for body, expected_calls in [(None, 2), ({}, 1)]:
        request.reset_mock()
        try:
            panel._call("/example", body)
            raise AssertionError("timeout was ignored")
        except TimeoutError:
            assert request.call_count == expected_calls
print("ALL CALLBACK TESTS PASSED")
