import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "files"))
import probe

CLIENT = {
    "address": "192.0.2.1", "uuid": "00000000-0000-4000-8000-000000000001",
    "public_key": "A" * 43, "short_id": "12ab", "server_name": "example.org",
    "fingerprint": "chrome", "spider_x": "/",
}
TRACE = "h=www.cloudflare.com\nip=192.0.2.2\nwarp=on\n200 0"


class ProbeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "client.json"
        self.config.write_text(json.dumps(CLIENT))
        self.metrics = Path(tmp.name) / "direct.prom"
        self.start = self.mock("subprocess.Popen")
        self.process = self.start.return_value
        self.process.poll.return_value = None
        self.curl = self.mock("subprocess.run")
        self.curl.return_value.returncode = 0
        self.curl.return_value.stdout = TRACE
        self.mock("time.sleep")
        self.mock("time.time", return_value=123.9)

    def mock(self, name, **kwargs):
        ctx = patch("probe." + name, **kwargs)
        self.addCleanup(ctx.stop)
        return ctx.start()

    def check(self, direct, warp):
        probe.run(self.config, self.metrics)
        self.assertEqual(self.metrics.read_text(), (
            f"homelab_s3_direct_success {direct}\n"
            f"homelab_s3_warp_success {warp}\n"
            "homelab_s3_direct_timestamp_seconds 123\n"
        ))

    def test_fresh_isolated_client(self):
        self.check(1, 1)
        self.curl.return_value.stdout = TRACE.replace("warp=on", "warp=plus")
        self.check(1, 1)
        self.assertEqual(self.start.call_count, 2)
        self.assertEqual(self.process.kill.call_count, 2)
        self.assertEqual(self.process.wait.call_count, 2)
        cfg = json.loads(self.process.stdin.write.call_args.args[0])
        inbound, = cfg["inbounds"]
        self.assertEqual(inbound["listen"], "127.0.0.1")
        self.assertEqual(inbound["settings"]["auth"], "password")
        outbound, = cfg["outbounds"]
        self.assertEqual(outbound["protocol"], "vless")
        remote, = outbound["settings"]["vnext"]
        self.assertEqual((remote["address"], remote["port"]), (CLIENT["address"], 8443))
        self.assertEqual(remote["users"][0]["id"], CLIENT["uuid"])
        self.assertEqual(remote["users"][0]["flow"], "xtls-rprx-vision")
        self.assertEqual(outbound["streamSettings"]["security"], "reality")
        self.assertEqual(outbound["streamSettings"]["network"], "tcp")
        reality = outbound["streamSettings"]["realitySettings"]
        self.assertEqual(reality["publicKey"], CLIENT["public_key"])
        self.assertEqual(reality["shortId"], CLIENT["short_id"])
        self.assertEqual(reality["serverName"], CLIENT["server_name"])
        args = self.curl.call_args.args[0]
        self.assertIn(f"socks5://127.0.0.1:{inbound['port']}", args)
        self.assertIn("-4", args)
        self.assertIn(inbound["settings"]["accounts"][0]["pass"], self.curl.call_args.kwargs["input"])
        self.assertIn("--noproxy", args)
        self.assertNotIn("-k", args)
        self.assertNotIn(CLIENT["uuid"], str(self.start.call_args.args))

    def test_warp_off(self):
        self.curl.return_value.stdout = TRACE.replace("warp=on", "warp=off")
        self.check(1, 0)

    def test_client_dies_during_request(self):
        self.process.poll.side_effect = [None, 1]
        self.check(0, 0)
        self.process.wait.assert_called_once()

    def test_timeout_stops_client(self):
        self.curl.side_effect = subprocess.TimeoutExpired("curl", 22)
        self.check(0, 0)
        self.process.kill.assert_called_once()
        self.process.wait.assert_called_once()

    def test_bad_trace_or_tls(self):
        for bad in ["", "warp=on\n200 0", TRACE + "1", TRACE.replace("200", "302"),
                    TRACE.replace("warp=on", "warp=off\nwarp=on"), TRACE.replace("warp=on", "warp=unknown")]:
            with self.subTest(bad=bad):
                self.curl.return_value.stdout = bad
                self.check(0, 0)
        self.curl.return_value.stdout = TRACE
        self.curl.return_value.returncode = 28
        self.check(0, 0)

    def test_failure_replaces_previous_success(self):
        self.check(1, 1)
        self.process.poll.return_value = 1
        self.check(0, 0)
        self.start.side_effect = FileNotFoundError
        self.check(0, 0)
        self.config.write_text("{}")
        self.check(0, 0)


if __name__ == "__main__":
    unittest.main()
