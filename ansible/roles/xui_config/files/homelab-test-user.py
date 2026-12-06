#!/usr/bin/env python3
"""One test user on a server built from code (ADR 0011): proves the build ends in something a
person can connect with, and gives the first QR codes.

  homelab-test-user.py --api URL --host PUBLIC_ADDRESS --ports LO-HI [--vless-tag inbound-8443]
  (token from XUI_TOKEN)

Makes, once (kept in /root/.homelab/test-user/, root only; reused on later runs):
  - a VLESS client on the Reality inbound, and its vless:// link + QR (vless.txt, vless.png);
  - with --sub-url, its subscription link (sub.txt; ADR 0015: reachable only through the tunnel);
  - a WireGuard user made the same way the Telegram bot makes them (ADR 0010): its own inbound
    on a free port of the user range, one device; wg.conf + QR (wg.png).
Prints a JSON summary (no keys). Delete the user in the panel and the folder to start over."""
import argparse
import json
import os
import secrets
import sys
import urllib.parse
import uuid

sys.path.insert(0, "/usr/local/lib/homelab")
import xui_users  # noqa: E402  (the bot's panel code, copied next to this script)

DIR = "/root/.homelab/test-user"
NAME = "homelab-test"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--api", required=True)
    p.add_argument("--host", required=True, help="the address clients dial")
    p.add_argument("--ports", required=True, help="WireGuard user port range, e.g. 20000-29999")
    p.add_argument("--vless-tag", default="inbound-8443")
    p.add_argument("--sub-url", default="", help="subscription URL up to the token (ADR 0015), e.g. http://10.211.7.10/s/")
    a = p.parse_args()
    lo, hi = (int(x) for x in a.ports.split("-"))
    panel = xui_users.Panel("lab", "panel", a.api, os.environ["XUI_TOKEN"], a.host, lo, hi)
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    state_file = f"{DIR}/state.json"
    state = json.load(open(state_file)) if os.path.exists(state_file) else {}
    made = []
    inbounds = {i["tag"]: i for i in panel.inbounds()}

    # --- VLESS client on the Reality inbound ---------------------------------------------------
    # 3x-ui 3.11 keeps clients in their own table: an inbound update ignores a new VLESS client in
    # its settings (found 2026-11-30); /clients/add creates it and attaches it to the inbound.
    ib = inbounds[a.vless_tag]
    email = f"{NAME}-vless"
    try:
        have = panel._call(f"/clients/get/{email}")
    except Exception:
        have = None
    if not have:
        c = {"id": str(uuid.uuid4()), "email": email, "flow": "", "enable": True, "limitIp": 0, "totalGB": 0,
             "expiryTime": 0, "tgId": 0, "subId": secrets.token_hex(8), "comment": "build test user"}
        panel._call("/clients/add", {"client": c, "inboundIds": [ib["id"]]})
        made.append("vless client")
        have = panel._call(f"/clients/get/{email}")
    have = have.get("client", have) if isinstance(have, dict) else have
    # In 3.11's clients table `id` is the row number; the VLESS identity is `uuid`.
    vless_id = str(have.get("uuid") or "")
    uuid.UUID(vless_id)                     # fails loudly instead of writing a link that cannot work
    mine = [{"id": vless_id}]
    st = xui_users.js(ib["streamSettings"])
    rs = st["realitySettings"]
    q = {"type": st.get("network", "tcp"), "security": "reality", "pbk": rs["settings"]["publicKey"],
         "fp": rs["settings"].get("fingerprint", "chrome"), "sni": rs["serverNames"][0], "sid": rs["shortIds"][0],
         "spx": "/"}
    link = f"vless://{mine[0]['id']}@{a.host}:{ib['port']}?{urllib.parse.urlencode(q)}#{NAME}"
    open(f"{DIR}/vless.txt", "w").write(link + "\n")
    open(f"{DIR}/vless.png", "wb").write(xui_users.qr_png(link))
    if a.sub_url:
        open(f"{DIR}/sub.txt", "w").write(a.sub_url + str(have.get("subId") or "") + "\n")

    # --- WireGuard user, as the bot makes them --------------------------------------------------
    wg_ib = inbounds.get(state.get("wg_tag", ""))
    if wg_ib is None:
        wg_ib, client = panel.create_user(NAME)
        state.update({"wg_tag": wg_ib["tag"], "wg_email": client["email"]})
        made.append("wireguard user")
        wg_ib = panel.get(wg_ib["id"])
    conf = panel.conf(wg_ib, state["wg_email"])
    open(f"{DIR}/wg.conf", "w").write(conf)
    open(f"{DIR}/wg.png", "wb").write(xui_users.qr_png(conf))

    json.dump(state, open(state_file, "w"))
    for f in os.listdir(DIR):
        os.chmod(f"{DIR}/{f}", 0o600)
    print(json.dumps({"made": made, "vless_port": ib["port"], "wg_port": wg_ib["port"], "folder": DIR}))


if __name__ == "__main__":
    main()
