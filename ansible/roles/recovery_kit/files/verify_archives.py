"""Inspect restored kit members in memory. No extraction, network or service startup."""
import argparse
import gzip
import json
from pathlib import Path
import sqlite3
import tarfile
import time


def verify(archive, host, now, require_journal=False):
    with gzip.open(archive, "rb") as stream:
        while stream.read(1024 * 1024):
            pass
    with tarfile.open(archive, "r:gz") as tar:
        members = {m.name.split("/", 1)[-1]: m for m in tar if m.isfile()}
        db = members["x-ui.db"]
        if not 0 <= now - db.mtime <= 48 * 3600:
            raise ValueError("database outside freshness window")
        data = bytearray(tar.extractfile(db).read())
        # SQLite's standalone backup has no sidecar. Use rollback mode in the memory copy only.
        if data[18:20] == b"\x02\x02":
            data[18:20] = b"\x01\x01"
        con = sqlite3.connect(":memory:")
        try:
            con.deserialize(bytes(data))
            con.execute("pragma trusted_schema=off")
            con.execute("pragma query_only=on")
            if con.execute("pragma integrity_check").fetchall() != [("ok",)]:
                raise ValueError("panel integrity check failed")
            con.execute("select count(*) from inbounds").fetchone()
        finally:
            con.close()
        if host == "vps3":
            folder = "var/lib/private/homelab-reach-bot/"
            acl = json.load(tar.extractfile(members[folder + "operators.json"]))
            if not all(isinstance(acl.get(key), dict) for key in ("operators", "pending", "invites")):
                raise ValueError("invalid operator data")
            journal = folder + "reboots.json"
            if require_journal or journal in members:
                state = json.load(tar.extractfile(members[journal]))
                if state.get("version") != 1 or not isinstance(state.get("events"), list):
                    raise ValueError("invalid operation history")
            else:
                print("  WARN no reboot history; require it after the first operation")


def archive_paths(root, host, local_archives=False):
    prefix = "" if local_archives else "**/"
    return root.glob(f"{prefix}backups/20*/{host}/*.tar.gz")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--require-journal", action="store_true")
    parser.add_argument("--local-archives", action="store_true",
                        help="select only the permanent checkout's direct backups directory")
    args = parser.parse_args()
    failed = False
    for host in ("vps1", "vps2", "vps3"):
        try:
            paths = archive_paths(args.root, host, args.local_archives)
            latest = max(paths, key=lambda p: (p.parent.parent.name, p.stat().st_mtime))
            verify(latest, host, time.time(), args.require_journal)
            print(f"  OK   {host} panel archive")
        except Exception as error:
            print(f"  FAIL {host} archive ({type(error).__name__})")
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
