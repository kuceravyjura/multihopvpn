"""Exercise the release playbook's Python probe without systemd or network access."""
import json
from pathlib import Path
import sys
import textwrap
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "files"))
import xui_users


DIRECT = dict(tag="direct", protocol="vless", port=8443, enable=True,
              streamSettings={"network": "tcp", "security": "reality"})


class PanelPreflightTest(unittest.TestCase):
    def probe(self, keys, candidate=False, fail=None, *, direct=False, accepting=False,
              config=None, token=b"c", inbound=DIRECT):
        play = (Path(__file__).resolve().parents[3] / "release-bot.yml").read_text()
        script = play.split("Verify current poller", 1)[1].split(" |\n", 1)[1].split("      changed_when:", 1)[0]
        panels = [dict(key=k, title=k, base="https://example.invalid", endpoint_host=k,
                       port_lo=1, port_hi=2) for k in keys]
        if "s3" in keys:
            s3 = panels[keys.index("s3")]
            s3.update(direct_only=True, accepting=accepting, vless_tags=["direct"])
            s3.update(config or {})
        argv = ["-c", "/stage", str(int(direct)), str(int(accepting))] if candidate else ["-c"]
        env = b"XUI_TOKEN_S1=a\nXUI_TOKEN_S2=b"
        if candidate and token is not None:
            env += b"\nXUI_TOKEN_S3=" + token
        if not candidate:
            env = env.replace(b"\n", b"\0")
        calls = []

        def read(panel, path, body=None):
            self.assertEqual((path, body), ("/inbounds/list", None))
            calls.append(panel.key)
            if panel.key == "s3":
                self.assertIsInstance(panel, xui_users.DirectPanel)
                self.assertEqual(panel.token, "c")
                self.assertIs(panel.accepting, accepting)
                return [inbound]
            return []

        with patch.object(sys, "argv", argv), patch.object(sys, "path", sys.path.copy()), \
                patch.object(xui_users.Panel, "_call", autospec=True, side_effect=fail or read), \
                patch("subprocess.check_call"), \
                patch("subprocess.check_output", return_value="123\n"), \
                patch.object(Path, "read_bytes", return_value=env), \
                patch.object(Path, "read_text", return_value=json.dumps({"panels": panels})):
            exec(textwrap.dedent(script), {})
        return calls

    def test_live_panels(self):
        self.assertEqual(self.probe(["s1"]), ["s1"])
        self.assertEqual(self.probe(["s1", "s2"]), ["s1", "s2"])
        with self.assertRaises(SystemExit):
            self.probe(["s2"])

    def test_candidate_requires_both(self):
        with self.assertRaises(SystemExit):
            self.probe(["s1"], candidate=True)
        self.assertEqual(self.probe(["s1", "s2"], candidate=True), ["s1", "s2"])
        with self.assertRaises(TimeoutError):
            self.probe(["s1", "s2"], candidate=True, fail=[[], TimeoutError()])

    def test_direct_candidate(self):
        keys = ["s1", "s2", "s3"]
        for accepting in (True, False):
            self.assertEqual(self.probe(keys, candidate=True, direct=True, accepting=accepting), keys)
        with self.assertRaises(TimeoutError):
            self.probe(keys, candidate=True, direct=True, fail=[[], [], TimeoutError()])

    def test_direct_candidate_requires_matching_render(self):
        keys = ["s1", "s2", "s3"]
        with self.assertRaises(SystemExit):
            self.probe(keys[:2], candidate=True, direct=True)
        with self.assertRaises(SystemExit):
            self.probe(keys, candidate=True)
        for config in ({"direct_only": False}, {"accepting": True}, {"accepting": "false"}):
            with self.assertRaises(SystemExit):
                self.probe(keys, candidate=True, direct=True, config=config)
        for token in (None, b"", b" "):
            with self.assertRaises(SystemExit):
                self.probe(keys, candidate=True, direct=True, token=token)

    def test_direct_candidate_requires_enabled_tcp_reality(self):
        for change in (dict(enable=False), dict(port=443), dict(protocol="wireguard"), dict(tag="wrong"),
                       dict(streamSettings={"network": "xhttp", "security": "reality"}),
                       dict(streamSettings={"network": "tcp", "security": "tls"})):
            with self.subTest(change=change), self.assertRaises((SystemExit, RuntimeError)):
                self.probe(["s1", "s2", "s3"], candidate=True, direct=True, inbound={**DIRECT, **change})
