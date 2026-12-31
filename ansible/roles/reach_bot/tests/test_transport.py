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

    def test_pinned_dispatch(self):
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
        with patch.object(self.t, "fresh", side_effect=[False, True, TimeoutError]):
            for ok in (False, True, False):
                self.assertEqual(self.t.probe("s3")["healthy"], ok)
        with self.assertRaises(ValueError):
            self.t.probe("s2")
        self.run.return_value.returncode = 255
        with self.assertRaises(ConnectionError):
            self.t.probe("s3")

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
