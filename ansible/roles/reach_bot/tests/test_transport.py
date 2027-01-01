"""Exercise the installed control path without opening a socket or running a command."""
from pathlib import Path
from unittest.mock import patch, Mock
import importlib.util
import io
import json
import os
import sys
import unittest
import uuid

role = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(role / "files"))
from bot_transport import Transport

spec = importlib.util.spec_from_file_location("bot_health", role.parents[2] / "scripts/ci-health.py")
health = importlib.util.module_from_spec(spec)
spec.loader.exec_module(health)
sys.modules["bot_health"] = health


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.routes = {s: {"address": "10.0.0.2", "port": 19228 if s == "s1" else 9228}
                       for s in ("s1", "s2", "s3")}
        with patch.dict(os.environ, CREDENTIALS_DIRECTORY="/run/credentials/bot"):
            self.t = Transport({"reboot_targets": self.routes, "prometheus": "http://monitor.invalid"})
        self.mock = patch("bot_transport.subprocess.run")
        self.run = self.mock.start()
        self.addCleanup(self.mock.stop)

    def test_no_commit_no_dispatch(self):
        self.assertFalse(self.t.reboot("s1"))
        self.run.assert_not_called()

    @patch.object(Transport, "enabled", return_value=True)
    def test_pinned_dispatch(self, enabled):
        for target in self.routes:
            for code, expected in ((0, True), (255, None), (1, False)):
                self.run.return_value.returncode = code
                self.assertIs(self.t.reboot(target), expected)
                argv = self.run.call_args.args[0]
                self.assertIn("-oHostKeyAlias=" + target, argv)
                self.assertIn("-oStrictHostKeyChecking=yes", argv)
                self.assertEqual(argv[-1], "reboot")
                self.assertNotIn("shell", self.run.call_args.kwargs)

    def test_deny(self):
        for name in ("s1;id", "s4", ""):
            with self.assertRaises(ValueError):
                self.t.reboot(name)
        self.routes["s1"]["port"] = 22
        with self.assertRaises(ValueError):
            self.t.probe("s1")
        self.run.assert_not_called()

    def test_observed_health(self):
        data = dict(boot_id=str(uuid.uuid4()), healthy=True, target="s3", uptime=32)
        self.run.return_value = Mock(returncode=0, stdout=json.dumps(data))
        with patch.object(self.t, "direct_ready", return_value=True), patch.object(self.t, "fresh", side_effect=[False, True, TimeoutError]):
            for ok in (False, True, False):
                self.assertEqual(self.t.probe("s3")["healthy"], ok)
        with self.assertRaises(ValueError):
            self.t.probe("s2")
        self.run.return_value.returncode = 255
        with self.assertRaises(ConnectionError):
            self.t.probe("s3")

    @patch("time.time", return_value=1000)
    def test_s3_needs_post_boot_direct_and_warp(self, clock):
        data = dict(boot_id=str(uuid.uuid4()), healthy=True, target="s3", uptime=32)
        self.run.return_value = Mock(returncode=0, stdout=json.dumps(data))

        def row(name, value, instance="one"):
            return {"metric": {"__name__": "homelab_s3_" + name, "instance": instance},
                    "value": [1000, str(value)]}

        direct = row("direct_success", 1)
        warp = row("warp_success", 1)
        stamp = row("direct_timestamp_seconds", 980)
        good = [direct, warp, stamp]
        with patch.object(self.t, "fresh", return_value=True), patch.object(health, "query") as query:
            for rows in ([], [direct, stamp], [warp, stamp], good + [stamp],
                         [direct, row("warp_success", 0), stamp],
                         [row("direct_success", 0), warp, stamp],
                         [direct, row("warp_success", 1, "other"), stamp]):
                query.return_value = rows
                self.assertFalse(self.t.probe("s3")["healthy"])
            for t in (950, 968, 1005, "NaN", "bad"):
                query.return_value = [direct, warp, row("direct_timestamp_seconds", t)]
                self.assertFalse(self.t.probe("s3")["healthy"])
            query.return_value = good
            self.assertTrue(self.t.probe("s3")["healthy"])
            self.assertIn('host="s1-msk"', query.call_args.args[1])
            self.assertFalse(self.t.direct_ready(0, 1200))
            query.side_effect = TimeoutError
            self.assertFalse(self.t.probe("s3")["healthy"])
            for target in ("s1", "s2"):
                data["target"] = target
                self.run.return_value.stdout = json.dumps(data)
                self.assertTrue(self.t.probe(target)["healthy"])

    @patch("time.time", return_value=1000)
    def test_uncertain_dispatch_and_delayed_warp_after_bot_restart(self, clock):
        import tempfile
        from bot_reboot import Controller
        from bot_admin import describe
        old, new = str(uuid.uuid4()), str(uuid.uuid4())

        def status(target, action):
            if action == "reboot":
                return Mock(returncode=255)
            return Mock(returncode=0, stdout=json.dumps(dict(
                boot_id=new if clock() > 1000 else old, healthy=True, target=target,
                uptime=clock() - 1001 if clock() > 1000 else 500)))

        with tempfile.TemporaryDirectory() as d, patch.object(self.t, "fresh", return_value=True), \
                patch.object(self.t, "enabled", return_value=True), patch.object(self.t, "_run", side_effect=status) as run, \
                patch.object(health, "query") as query:
            def controller():
                return Controller(Path(d) / "events.json", lambda chat: True, self.routes,
                                  self.t.probe, self.t.reboot, notify=lambda e: True, clock=clock)
            for now, stamp, warp in [(1000, 990, 1), (1020, 990, 1), (1050, 1040, 0), (1100, 1090, 1)]:
                clock.return_value = now
                query.return_value = [{"metric": {"instance": "one", "__name__": "homelab_s3_" + k},
                                       "value": [now, str(v)]} for k, v in
                                      (("direct_success", 1), ("warp_success", warp), ("direct_timestamp_seconds", stamp))]
                if now == 1000:
                    c = controller()
                    self.assertEqual(c.confirm("100", c.request("100", "s3"))["dispatch"], "uncertain")
                    c = controller()
                    continue
                c.tick()
                event = c.history("100")[0]
                self.assertEqual(event["status"], "recovered" if now == 1100 else "verifying")
                if now < 1100:
                    self.assertIn("WARP", describe(event, "operator"))
            self.assertEqual(sum(call.args[1] == "reboot" for call in run.call_args_list), 1)

    def test_stale_relay_and_missing_targets(self):
        def response(*args, **kwargs):
            return io.BytesIO(b'{"data":{"activeTargets":[]}}')
        with patch("urllib.request.urlopen", response), patch("time.time", return_value=1000):
            self.assertFalse(self.t.fresh(980))
            with patch.object(health, "ready", return_value=True):
                for stamp, ok in [(977, False), (990, True), (1100, False)]:
                    with patch.object(health, "query", side_effect=[
                            [{"value": [1000, "1"]}], [{"value": [1000, str(stamp)]}]]):
                        self.assertIs(self.t.fresh(980), ok)


if __name__ == "__main__":
    unittest.main()
