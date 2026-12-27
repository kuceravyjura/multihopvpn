"""Offline checks for the service handoff. No inventory secrets or SSH."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "handoff-state.py"
spec = importlib.util.spec_from_file_location("handoff", SCRIPT)
handoff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(handoff)


class StateTest(unittest.TestCase):
    def test_transfer(self):
        data = json.dumps({"operators": {"10000": {"name": "lab"}}, "pending": {}, "invites": {}}).encode()
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "operators.json"
            for invalid in [b"", b"{}", b"null", b'{"operators":[]}', b'{"operators":{},"pending":{},"invites":[]}']:
                with self.assertRaises(ValueError):
                    handoff.install(invalid, dst)
                self.assertFalse(dst.exists())
            handoff.install(data, dst)
            self.assertEqual(dst.read_bytes(), data)
            self.assertEqual(dst.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                handoff.install(data, dst)
            self.assertEqual(dst.read_bytes(), data)

    def test_refuse_existing_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "operators.json"
            path.touch()
            with patch.object(handoff, "STATE", path), self.assertRaises(RuntimeError):
                handoff.check_destination()

    def test_running_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(handoff, "STATE", Path(tmp) / "operators.json"), \
                    patch.object(handoff, "property_value", side_effect=["loaded", "active"]), \
                    self.assertRaises(RuntimeError):
                handoff.check_destination()

    def test_transfer_in_memory(self):
        data = b'{"operators":{"10000":{}},"pending":{},"invites":{}}'
        with patch.object(handoff, "remote", side_effect=[b"", data, b""]) as remote:
            handoff.transfer()
        self.assertEqual([call.args[0] for call in remote.call_args_list], ["vps3", "vps2", "vps3"])
        self.assertEqual(remote.call_args.args[2], data)

    def test_missing_relay(self):
        health = importlib.util.spec_from_file_location("health", SCRIPT.with_name("ci-health.py"))
        module = importlib.util.module_from_spec(health)
        health.loader.exec_module(module)
        other = [{"metric": {"probe": "unrelated"}, "value": [0, "1"]}]
        with patch.object(module, "query", side_effect=[other, [], []]):
            self.assertIn("s1-relay-traffic (missing)", module.check("unused")[1])

    def test_fresh_targets(self):
        spec = importlib.util.spec_from_file_location("health", SCRIPT.with_name("ci-health.py"))
        health = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(health)
        jobs = [(job, host) for job in ("node", "reach", "xui") for host in ("s1-msk", "s3-nl")]
        jobs += [(job, "") for job in ("prometheus", "alertmanager", "probe_s1-relay-traffic")]
        targets = [dict(labels=dict(job=job, host=host), health="up",
                        lastScrape="2026-12-21T12:00:00.123456789Z") for job, host in jobs]
        now = health.datetime.fromisoformat("2026-12-21T12:00:35+00:00").timestamp()
        self.assertTrue(health.ready(targets, now))
        self.assertFalse(health.ready(targets[:-1], now))
        self.assertFalse(health.ready(targets[:-1] + targets[:1], now))
        self.assertFalse(health.ready(targets, now + 90))
        self.assertFalse(health.ready(targets, now, since=now - 5))
        for state in ("unknown", "down"):
            self.assertFalse(health.ready([dict(targets[0], health=state)] + targets[1:], now))

    def test_running_or_enabled_source(self):
        for status in ("active", "activating", "failed", "unknown"):
            with self.assertRaises(RuntimeError):
                handoff.check_unit(status, "disabled")
        with self.assertRaises(RuntimeError):
            handoff.check_unit("inactive", "enabled")
        handoff.check_unit("inactive", "disabled")


if __name__ == "__main__":
    unittest.main()
