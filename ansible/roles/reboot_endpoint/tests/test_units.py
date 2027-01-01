import configparser
from pathlib import Path
import unittest

import yaml


class EndpointUnits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tasks = Path(__file__).resolve().parents[1] / "tasks/main.yml"
        cls.files = {
            copy["dest"]: copy["content"]
            for task in yaml.safe_load(tasks.read_text())
            if (copy := task.get("ansible.builtin.copy")) and "content" in copy
        }

    def unit(self, name):
        unit = configparser.ConfigParser()
        unit.read_string(self.files[f"/etc/systemd/system/homelab-reboot{name}"])
        return unit

    def test_collect_completed_connections_without_reclassifying_errors(self):
        service = self.unit("@.service")
        self.assertEqual(service["Unit"]["CollectMode"], "inactive-or-failed")
        self.assertEqual(service["Service"]["StandardError"], "journal")
        self.assertNotIn("SuccessExitStatus", service["Service"])
        self.assertFalse(service["Service"]["ExecStart"].startswith("-"))

    def test_per_connection_limits(self):
        socket = self.unit(".socket")["Socket"]
        self.assertTrue(socket.getboolean("Accept"))
        self.assertEqual(socket.getint("MaxConnections"), 4)
        service = self.unit("@.service")["Service"]
        self.assertEqual(service.getint("RuntimeMaxSec"), 30)
        self.assertEqual(service["StandardInput"], "socket")
        self.assertEqual(service["StandardOutput"], "socket")
        self.assertIn("-i", service["ExecStart"].split())


if __name__ == "__main__":
    unittest.main()
