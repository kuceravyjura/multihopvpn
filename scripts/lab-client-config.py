#!/usr/bin/env python3
"""Xray client config from the lab test user's files (runbook 15): SOCKS 1080 -> the vless:// link,
SOCKS 1081 -> the WireGuard config. Used by scripts/lab-client-test.sh.

  lab-client-config.py <folder with vless.txt and wg.conf> <output.json>"""
import json
import re
import sys
import urllib.parse

if len(sys.argv) != 3:
    sys.exit(__doc__)
d, out = sys.argv[1], sys.argv[2]
link = open(f"{d}/vless.txt").read().strip()
u = urllib.parse.urlparse(link)
q = dict(urllib.parse.parse_qsl(u.query))
vless = {"tag": "vless", "protocol": "vless",
         "settings": {"vnext": [{"address": u.hostname, "port": u.port,
                                 "users": [{"id": u.username, "encryption": "none", "flow": ""}]}]},
         "streamSettings": {"network": q["type"], "security": "reality",
                            "realitySettings": {"serverName": q["sni"], "publicKey": q["pbk"], "shortId": q["sid"],
                                                "fingerprint": q["fp"], "spiderX": q.get("spx", "/")}}}
conf = open(f"{d}/wg.conf").read()


def get(k):
    return re.search(rf"^{k}\s*=\s*(.+)$", conf, re.M).group(1).strip()


wg = {"tag": "wg", "protocol": "wireguard",
      # MTU 1200, not the config's 1420: this test client runs in WSL, whose network carries 1280-byte
      # packets and (with segmentation offload off, runbook 16) drops the fragments of bigger UDP
      # packets. Tested 2026-12-01: 1420 -> no answer, 1200 -> 200. Users' own devices are unaffected.
      "settings": {"secretKey": get("PrivateKey"), "address": [a.strip() for a in get("Address").split(",")],
                   "mtu": 1200, "noKernelTun": True,
                   "peers": [{"publicKey": get("PublicKey"), "endpoint": get("Endpoint"), "allowedIPs": ["0.0.0.0/0"]}]}}
cfg = {"log": {"loglevel": "warning"},
       "inbounds": [{"tag": "s-vless", "listen": "127.0.0.1", "port": 1080, "protocol": "socks", "settings": {"udp": False}},
                    {"tag": "s-wg", "listen": "127.0.0.1", "port": 1081, "protocol": "socks", "settings": {"udp": False}}],
       "outbounds": [vless, wg],
       "routing": {"rules": [{"type": "field", "inboundTag": ["s-vless"], "outboundTag": "vless"},
                             {"type": "field", "inboundTag": ["s-wg"], "outboundTag": "wg"}]}}
json.dump(cfg, open(out, "w"))
