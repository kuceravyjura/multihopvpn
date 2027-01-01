#!/usr/bin/python3
"""Host-local rollback lease for the bot's installed code and config.

Keeps mutable operators, journals and panel databases completely outside its scope.
Run only as root on the selected bot host. State and copies are private.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

FILES = (
    "usr/local/lib/homelab-bot", "usr/local/sbin/homelab-reach-bot",
    "etc/homelab-reach-bot.json", "etc/homelab-reach-bot.env",
    "etc/homelab-reboot.key", "etc/homelab-reboot.hosts",
    "etc/systemd/system/homelab-reach-bot.service",
    "etc/homelab-reboot.committed",
)
UNIT = "homelab-reach-bot.service"


def atomic_json(path, value):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".record-")
    with os.fdopen(fd, "w") as out:
        json.dump(value, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Lease:
    def __init__(self, root, state, run=subprocess.check_call, clock=time.time):
        self.root, self.state = Path(root), Path(state)
        self.run, self.clock = run, clock
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.state.is_symlink() or self.state.stat().st_mode & 0o077:
            raise ValueError("rollback directory must be private")
        self.record = self.state / "current.json"

    def copy(self, source, target):
        self.run(["cp", "-a", "--", str(source), str(target)])

    def service(self, *args):
        self.run(["systemctl", *args])

    def read(self):
        return json.loads(self.record.read_text()) if self.record.exists() else None

    def arm(self, ident, seconds):
        if not re.fullmatch(r"[a-z0-9-]{1,64}", ident) or not 120 <= seconds <= 3600:
            raise ValueError("invalid transaction")
        prior = self.read()
        if prior and prior["status"] in ("armed", "rolling_back", "rollback_failed"):
            raise ValueError("previous lease unfinished")
        snapshot = self.state / ident
        snapshot.mkdir(mode=0o700)
        self.service("is-active", "--quiet", UNIT)
        self.service("is-enabled", "--quiet", UNIT)
        present = []
        for i, name in enumerate(FILES):
            source = self.root / name
            if source.is_symlink():
                raise ValueError("unexpected symlink: " + name)
            if source.exists():
                self.copy(source, snapshot / str(i))
                present.append(i)
        # Persist the complete snapshot before any deployment writes.
        self.run(["sync", "-f", str(snapshot)])
        atomic_json(self.record, dict(id=ident, deadline=self.clock()+seconds, status="armed", present=present))
        (self.root / FILES[7]).unlink(missing_ok=True)

    def check(self, ident=None, action="expire"):
        record = self.read()
        if not record:
            if action == "expire":
                return
            raise ValueError("no lease")
        if ident is not None and record["id"] != ident:
            raise ValueError("transaction mismatch")
        if action == "status":
            print(json.dumps({k: record[k] for k in ("id", "status", "deadline")}))
            return
        if action in ("verify", "activate", "commit"):
            if record["status"] != "armed" or self.clock() >= record["deadline"]:
                raise ValueError("lease not active")
            if action == "verify":
                return
            if action == "activate":
                if record.get("activation_started"):
                    raise ValueError("activation already attempted")
                candidate = self.state / record["id"] / "candidate"
                present = [i for i, name in enumerate(FILES) if (candidate / name).exists()]
                if not {0, 1, 2, 3, 6}.issubset(present) or ((4 in present) != (5 in present)):
                    raise ValueError("incomplete candidate")
                for path in [candidate / FILES[1], *(candidate / FILES[0]).glob("*.py")]:
                    compile(path.read_bytes(), str(path), "exec")
                config = json.loads((candidate / FILES[2]).read_text())
                if not isinstance(config.get("panels"), list) or not config["panels"]:
                    raise ValueError("invalid panel configuration")
                if 7 in present or (config.get("reboot_targets") and config.get("reboot_release") != record["id"]):
                    raise ValueError("invalid reboot activation")
                if bool(config.get("reboot_targets")) != (4 in present):
                    raise ValueError("inconsistent reboot credentials")
                self.run(["sync", "-f", str(candidate)])
                atomic_json(self.record, {**record, "activation_started": True})
                self.install(present, lambda i: candidate / FILES[i])
                atomic_json(self.record, {**record, "activation_started": True, "activated": True})
                return
            if not record.get("activated"):
                raise ValueError("candidate not activated")
            self.service("is-active", "--quiet", UNIT)
            atomic_json(self.record, {**record, "status": "committed"})
            # Only the release ID is public. The bot cannot read the rollback directory.
            if (self.root / FILES[4]).exists():
                marker = self.root / FILES[7]
                atomic_json(marker, ident)
                marker.chmod(0o644)
            return
        if record["status"] == "rollback_failed" and action == "expire":
            return
        if record["status"] not in ("armed", "rolling_back", "rollback_failed"):
            if action == "expire":
                return
            raise ValueError("no active rollback lease")
        if action == "expire" and record["status"] == "armed" and self.clock() < record["deadline"]:
            return
        attempts = record.get("attempts", 0) + 1 if action == "expire" else 1
        if attempts > 3:
            atomic_json(self.record, {**record, "status": "rollback_failed"})
            return
        atomic_json(self.record, {**record, "status": "rolling_back", "attempts": attempts})
        snap = self.state / record["id"]
        self.install(record["present"], lambda i: snap / str(i))
        atomic_json(self.record, {**record, "status": "rolled_back"})

    def install(self, present, source):
        self.service("stop", UNIT)
        for i, name in enumerate(FILES):
            dest = self.root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() or dest.is_symlink():
                # Preserve replaced files for investigation. Use same-filesystem rename.
                holder = Path(tempfile.mkdtemp(prefix=".homelab-rollback-", dir=dest.parent))
                os.chmod(holder, 0o700)
                os.replace(dest, holder / "previous")
            if i in present:
                holder = Path(tempfile.mkdtemp(prefix=".homelab-restore-", dir=dest.parent))
                os.chmod(holder, 0o700)
                self.copy(source(i), holder / "restored")
                os.replace(holder / "restored", dest)
                holder.rmdir()
        self.service("daemon-reload")
        self.service("start", UNIT)
        self.service("is-active", "--quiet", UNIT)


def main():
    import fcntl

    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["arm", "verify", "activate", "commit", "rollback", "expire", "status"])
    p.add_argument("id", nargs="?")
    p.add_argument("--seconds", type=int, default=900)
    args = p.parse_args()
    if os.geteuid() != 0:
        p.error("root required")
    state = Path("/var/lib/homelab-bot-release")
    lease = Lease("/", state)
    with (state / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == "arm":
            lease.arm(args.id or "", args.seconds)
        else:
            if args.action != "expire" and not args.id:
                p.error("transaction id required")
            lease.check(args.id, args.action)


if __name__ == "__main__":
    main()
