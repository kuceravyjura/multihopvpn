"""Exercise the release playbook's Python probe without systemd or network access."""
import json
from pathlib import Path
import sys
import textwrap
import unittest
from unittest.mock import Mock, patch


class PanelPreflightTest(unittest.TestCase):
    def probe(self, keys, candidate=False, fail=None):
        play = (Path(__file__).resolve().parents[3] / "release-bot.yml").read_text()
        script = play.split("Verify current poller", 1)[1].split(" |\n", 1)[1].split("      changed_when:", 1)[0]
        panels = [dict(key=k, title=k, base="https://example.invalid", endpoint_host=k,
                       port_lo=1, port_hi=2) for k in keys]
        api = Mock()
        api.Panel.return_value.wg_users.side_effect = fail
        root = "/stage" if candidate else ""
        with patch.object(sys, "argv", ["-c", root] if candidate else ["-c"]), patch.object(sys, "path", sys.path.copy()), \
                patch.dict(sys.modules, xui_users=api), patch("subprocess.check_call"), \
                patch("subprocess.check_output", return_value="123\n"), \
                patch.object(Path, "read_bytes", return_value=b"XUI_TOKEN_S1=a\nXUI_TOKEN_S2=b" if candidate else b"XUI_TOKEN_S1=a\0XUI_TOKEN_S2=b\0"), \
                patch.object(Path, "read_text", return_value=json.dumps({"panels": panels})):
            exec(textwrap.dedent(script), {})
        return [call.args[0] for call in api.Panel.call_args_list]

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
