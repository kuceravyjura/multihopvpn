"""One isolated S3 direct check. Keep client credentials out of argv and logs."""
import ipaddress
import json
import os
import secrets
import socket
import subprocess
import time
from pathlib import Path

XRAY = "/usr/local/x-ui/bin/xray-linux-amd64"
HOST = "www.cloudflare.com"


def client_config(client, port, password):
    return {
        "log": {"loglevel": "none"},
        "inbounds": [{
            "listen": "127.0.0.1", "port": port, "protocol": "socks",
            "settings": {"auth": "password", "accounts": [{"user": "probe", "pass": password}]},
        }],
        "outbounds": [{
            "protocol": "vless",
            "settings": {"vnext": [{
                "address": client["address"], "port": 8443,
                "users": [{"id": client["uuid"], "encryption": "none", "flow": "xtls-rprx-vision"}],
            }]},
            "streamSettings": {
                "network": "tcp", "security": "reality",
                "realitySettings": {
                    "serverName": client["server_name"], "publicKey": client["public_key"],
                    "shortId": client["short_id"], "fingerprint": client["fingerprint"],
                    "spiderX": client["spider_x"],
                },
            },
        }],
    }


def trace(result):
    if result.returncode != 0:
        return 0, 0
    body, _, status = result.stdout.rpartition("\n")
    if status != "200 0":
        return 0, 0
    fields = {}
    for line in body.splitlines():
        key, sep, value = line.partition("=")
        if not sep or key in fields:
            return 0, 0
        fields[key] = value
    if fields["h"] != HOST or fields["warp"] not in ("off", "on", "plus"):
        return 0, 0
    ipaddress.IPv4Address(fields["ip"])
    return 1, int(fields["warp"] != "off")


def check(client):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    # Keep other local clients off the probe. Xray has no direct fallback.
    password = secrets.token_hex(24)
    ipaddress.IPv4Address(client["address"])
    config = json.dumps(client_config(client, port, password)).encode()
    proc = subprocess.Popen(
        [XRAY, "run", "-c", "stdin:"], stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        proc.stdin.write(config)
        proc.stdin.close()
        time.sleep(1)
        if proc.poll() is not None:
            return 0, 0
        result = subprocess.run([
            "/usr/bin/curl", "--disable", "--config", "-", "-4",
            "--proxy", f"socks5://127.0.0.1:{port}", "--noproxy", "",
            "--proto", "=https", "--silent", "--fail", "--connect-timeout", "10",
            "--max-time", "20", "--write-out", "\n%{http_code} %{ssl_verify_result}",
            f"https://{HOST}/cdn-cgi/trace?probe={secrets.token_hex(10)}",
        ], input=f'proxy-user = "probe:{password}"\n', capture_output=True, text=True, timeout=22)
        return trace(result) if proc.poll() is None else (0, 0)
    finally:
        proc.kill()
        proc.wait(timeout=3)


def run(config, metrics):
    started = int(time.time())
    try:
        direct, warp = check(json.loads(config.read_text()))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        direct, warp = 0, 0
    tmp = metrics.with_suffix(".tmp")
    tmp.write_text(
        f"homelab_s3_direct_success {direct}\n"
        f"homelab_s3_warp_success {warp}\n"
        f"homelab_s3_direct_timestamp_seconds {started}\n"
    )
    tmp.replace(metrics)


if __name__ == "__main__":
    run(Path(os.environ["CREDENTIALS_DIRECTORY"]) / "client.json",
        Path(os.environ["STATE_DIRECTORY"]) / "direct.prom")
