"""Copy Telegram operator state once, after the old sender and poller stop."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

STATE = Path("/var/lib/private/homelab-reach-bot/operators.json")


def check_unit(active, enabled):
    if (active, enabled) != ("inactive", "disabled"):
        raise RuntimeError("Source must be stopped and disabled")


def validate(data):
    state = json.loads(data)
    if not isinstance(state, dict) or not all(
        isinstance(state.get(k), dict) for k in ("operators", "pending", "invites")
    ):
        raise ValueError("Invalid operator state")


def install(data, path):
    validate(data)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name, path)
    if path.read_bytes() != data:
        raise RuntimeError("Operator state verification failed")


def remote(host, code, data=b""):
    # WSL may only have the old alias. Use the same management endpoint as Ansible.
    host = {"vps2": "ops@10.99.0.12", "vps3": "ops@10.99.0.13"}[host]
    command = "sudo -n python3 -c " + shlex.quote(code)
    return subprocess.run(["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                           host, command], input=data, stdout=subprocess.PIPE,
                          timeout=30, check=True).stdout


def transfer():
    source = Path(__file__).read_text()
    remote("vps3", source + "\ncheck_destination()")
    data = remote("vps2", source + "\nread_source()")
    validate(data)
    remote("vps3", source + "\ncheck_destination()\ninstall(sys.stdin.buffer.read(), STATE)", data)
    print("Operator state copied and verified. Both bots remain stopped.")


def property_value(unit, name):
    return subprocess.check_output(["systemctl", "show", unit, "-p", name, "--value"],
                                   text=True).strip()


def check_destination():
    unit = "homelab-reach-bot.service"
    if STATE.exists() or (property_value(unit, "LoadState") != "not-found" and
                          property_value(unit, "ActiveState") != "inactive"):
        raise RuntimeError("Destination already has state or a running bot")


def read_source():
    for unit in ("homelab-reach-bot.service", "prometheus-alertmanager.service"):
        check_unit(property_value(unit, "ActiveState"), property_value(unit, "UnitFileState"))
    sys.stdout.buffer.write(STATE.read_bytes())


if __name__ == "__main__" and "__file__" in globals():
    if sys.argv[1:] != ["--copy-stopped"]:
        sys.exit("See runbook 20 before using --copy-stopped")
    transfer()
