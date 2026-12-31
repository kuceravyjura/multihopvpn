"""Two fixed operations through a pinned management-only OpenSSH endpoint."""
import ipaddress
import json
import os
import subprocess
import time
import urllib.request
import uuid


class Transport:
    def __init__(self, config):
        self.targets = config.get("reboot_targets", {})
        self.prom = config.get("prometheus", "").rstrip("/")
        self.credentials = os.environ.get("CREDENTIALS_DIRECTORY", "")

    def _run(self, target, action):
        if target not in ("s1", "s2", "s3") or action not in ("status", "reboot") or not self.credentials:
            raise ValueError("Управление сервером отключено.")
        route = self.targets[target]
        address = ipaddress.IPv4Address(route["address"])
        if not address.is_private or int(route["port"]) != (19228 if target == "s1" else 9228):
            raise ValueError("Проверьте адрес управления.")
        return subprocess.run([
            "/usr/bin/ssh", "-F", "/dev/null", "-T", "-oBatchMode=yes",
            "-oIdentitiesOnly=yes", "-oIdentityAgent=none", "-oStrictHostKeyChecking=yes",
            "-oGlobalKnownHostsFile=/dev/null", "-oUserKnownHostsFile=/etc/homelab-reboot.hosts",
            "-oHostKeyAlias=" + target, "-oConnectTimeout=4", "-oClearAllForwardings=yes",
            "-i", os.path.join(self.credentials, "reboot_key"), "-p", str(int(route["port"])),
            "bot-reboot@" + str(address), action,
        ], timeout=9, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
           text=True, check=False)

    def reboot(self, target):
        try:
            result = self._run(target, "reboot")
        except subprocess.TimeoutExpired:
            return None
        if result.returncode == 255:
            return None
        return result.returncode == 0

    def fresh(self, since):
        import bot_health
        with urllib.request.urlopen(self.prom + "/api/v1/targets?state=active", timeout=4) as response:
            targets = json.load(response)["data"]["activeTargets"]
        if not bot_health.ready(targets, time.time(), since):
            return False
        samples = bot_health.query(self.prom, 'probe_success{probe="s1-relay-traffic"}')
        stamps = bot_health.query(self.prom, 'timestamp(probe_success{probe="s1-relay-traffic"})')
        now = time.time()
        return (len(samples) == len(stamps) == 1 and samples[0]["value"][1] == "1"
                and max(since, now - 120) <= float(stamps[0]["value"][1]) <= now + 5)

    def probe(self, target):
        result = self._run(target, "status")
        if result.returncode:
            raise ConnectionError()
        data = json.loads(result.stdout)
        boot = str(uuid.UUID(data["boot_id"]))
        uptime = int(data["uptime"])
        if uptime < 0 or data["target"] != target:
            raise ValueError("Неверный ответ сервера.")
        try:
            ok = data["healthy"] is True and (target == "s2" or self.fresh(time.time() - uptime))
        except Exception:
            ok = False
        return {"boot_id": boot, "uptime": uptime, "healthy": ok}
