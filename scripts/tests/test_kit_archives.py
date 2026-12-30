"""Exercise the installed recovery-kit archive verifier on disposable data."""
import io
import json
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ansible/roles/recovery_kit/files"))
from verify_archives import archive_paths, verify


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.archive = Path(temp.name) / "fixture.tar.gz"
        db = sqlite3.connect(":memory:")
        db.execute("create table inbounds(id integer)")
        self.members = {"x-ui.db": db.serialize()}
        db.close()
        self.folder = "var/lib/private/homelab-reach-bot/"

    def check(self, host="vps3", now=200, strict=False):
        with tarfile.open(self.archive, "w:gz") as tar:
            for path, content in self.members.items():
                member = tarfile.TarInfo("fixture/" + path)
                member.size, member.mtime = len(content), 100
                tar.addfile(member, io.BytesIO(content))
        verify(self.archive, host, now, strict)

    def test_freshness_and_integrity(self):
        self.check("vps2")
        with self.assertRaises(ValueError):
            self.check("vps2", now=200000)
        self.members["x-ui.db"] = b"invalid"
        with self.assertRaises(sqlite3.DatabaseError):
            self.check("vps1")

    def test_administrative_state(self):
        with self.assertRaises(KeyError):
            self.check()
        self.members[self.folder + "operators.json"] = json.dumps(dict(operators={}, pending={}, invites={})).encode()
        with self.assertRaises(KeyError):
            self.check(strict=True)
        self.members[self.folder + "reboots.json"] = b'{"version":1,"events":[]}'
        self.check(strict=True)

    def test_local_selection_ignores_nested_checkouts(self):
        root = self.archive.parent
        direct = root / "backups/2026-12-30/vps2/fixture.tar.gz"
        nested = root / "local/other/backups/2026-12-30/vps2/fixture.tar.gz"
        for path in (direct, nested):
            path.parent.mkdir(parents=True)
            path.touch()
        self.assertEqual(list(archive_paths(root, "vps2", True)), [direct])
        self.assertEqual(set(archive_paths(root, "vps2")), {direct, nested})


if __name__ == "__main__":
    unittest.main()
