#!/usr/bin/env python3
"""xui_apply: bring a 3x-ui panel's structure in line with code (ADR 0011).

  xui_apply.py facts  --db x-ui.db | --api URL --token T
      Generated values the panel already has, as JSON: per managed inbound its Reality public key,
      short IDs, XHTTP path and (relay) client UUID; the WARP outbound's account.
  xui_apply.py check  SPEC.json  --db x-ui.db | --api URL --token T
      What would change. Exit 0 = nothing, 2 = differences. Changes nothing.
  xui_apply.py warp   --api URL --token T
      The WARP account as JSON: the one in the Xray template if there is one, else a new
      registration through the panel (keys made by Xray). "registered" on stderr when new.
  xui_apply.py test   [TAG]  --api URL --token T
      Send a request through outbound TAG (default warp) with the panel's own test. Exit 0 = it answered.
  xui_apply.py apply  SPEC.json  --api URL --token T
      Create missing inbounds (new keys), correct the managed fields of existing ones (keys,
      paths and clients kept), replace the Xray template if it differs (then restart Xray).

The token can come from the environment (XUI_TOKEN) instead of --token, to keep it out of ps.
SPEC = {"inbounds": [{tag, kind, port, ...}], "template": {...} | null}
kinds: vless-reality-tcp, vless-reality-xhttp, socks-local.
Never touched: inbounds not in SPEC (users' WireGuard inbounds), any inbound's client list
(except the one relay client a new relay inbound starts with), panel logins."""
import argparse
import base64
import json
import secrets
import sqlite3
import os
import ssl
import subprocess
import sys
import urllib.parse
import urllib.request
import uuid

SNIFF_DEFAULT = ["http", "tls", "quic", "fakedns"]
SECRET_KEYS = {"privateKey", "publicKey", "secretKey", "shortIds", "shortId", "id", "path", "address",
               "serverName", "serverNames", "target", "dest", "domain", "ip", "hosts", "servers"}


# --- panel access -------------------------------------------------------------------------------
class Db:
    """Read-only view of a panel database (a backup): for facts and check without a server."""

    def __init__(self, path):
        self.con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)

    def inbounds(self):
        cols = ["id", "port", "protocol", "listen", "tag", "remark", "settings", "stream_settings", "sniffing"]
        rows = self.con.execute(f"select {','.join(cols)} from inbounds where node_id is null").fetchall()
        return [_inbound(dict(zip(cols, r))) for r in rows]

    def template(self):
        r = self.con.execute("select value from settings where key='xrayTemplateConfig'").fetchone()
        return json.loads(r[0]) if r else None


class Api:
    """The panel's own API (Bearer token), normally https://127.0.0.1:<port><path> on the server."""

    def __init__(self, base, token):
        self.base, self.token = base.rstrip("/"), token
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname, self.ctx.verify_mode = False, ssl.CERT_NONE   # loopback/tunnel only

    def call(self, path, body=None, form=False):
        if form:
            data = urllib.parse.urlencode(body).encode()
            ctype = "application/x-www-form-urlencoded"
        else:
            data, ctype = (json.dumps(body).encode() if body is not None else None), "application/json"
        req = urllib.request.Request(self.base + "/panel/api" + path, data=data,
                                     method="POST" if data is not None else "GET",
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": ctype})
        with urllib.request.urlopen(req, timeout=30, context=self.ctx) as r:
            d = json.load(r)
        if not d.get("success"):
            raise RuntimeError(f"{path}: {d.get('msg', 'panel refused')}"[:300])
        return d.get("obj")

    def inbounds(self):
        out = []
        for i in self.call("/inbounds/list") or []:
            if i.get("nodeId"):
                continue
            out.append(_inbound({"id": i["id"], "port": i["port"], "protocol": i["protocol"], "listen": i.get("listen", ""),
                                 "tag": i["tag"], "remark": i.get("remark", ""), "settings": i.get("settings"),
                                 "stream_settings": i.get("streamSettings"), "sniffing": i.get("sniffing")}))
        return out

    def template(self):
        o = self.call("/xray/", {})
        o = json.loads(o) if isinstance(o, str) else o
        x = o.get("xraySetting")
        return json.loads(x) if isinstance(x, str) else x

    def x25519(self):
        k = self.call("/server/getNewX25519Cert")
        return k["privateKey"], k["publicKey"]


def _js(v):
    return v if isinstance(v, dict) else json.loads(v or "{}")


def _inbound(r):
    r["settings"], r["stream"], r["sniffing"] = _js(r.pop("settings")), _js(r.pop("stream_settings")), _js(r["sniffing"])
    return r


XRAY = "/usr/local/x-ui/bin/xray-linux-amd64"


def wg_keys():
    """WireGuard key pair from Xray (`xray wg`: first line private, second public)."""
    out = subprocess.run([XRAY, "wg"], capture_output=True, text=True, check=True).stdout
    vals = [ln.split(":", 1)[1].strip() for ln in out.splitlines() if ":" in ln]
    return vals[0], vals[1]


# --- what the code wants ------------------------------------------------------------------------


def short_ids():
    return [secrets.token_hex(n) for n in (4, 3, 8, 2, 6, 1, 7, 5)]


def sniffing(spec):
    return {"enabled": bool(spec.get("sniffing", True)), "destOverride": spec.get("sniffing_dest", SNIFF_DEFAULT),
            "metadataOnly": bool(spec.get("sniffing_route_only", False)), "routeOnly": bool(spec.get("sniffing_route_only", False))}


def build(spec, have=None, keygen=None):
    """Full inbound for spec. Generated values come from `have` (the existing inbound) if present."""
    k = spec["kind"]
    if k == "socks-local":
        return {"port": spec["port"], "protocol": "mixed", "listen": "127.0.0.1", "tag": spec["tag"],
                "settings": {"auth": "noauth", "accounts": [], "udp": False, "ip": "127.0.0.1"}, "stream": {},
                "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"], "metadataOnly": False, "routeOnly": False}}
    old = (have or {}).get("stream", {}).get("realitySettings", {})
    if old.get("privateKey"):
        priv, pub, sids = old["privateKey"], old.get("settings", {}).get("publicKey", ""), old.get("shortIds", [])
    else:
        (priv, pub), sids = keygen(), short_ids()
    stream = {"network": "tcp" if k == "vless-reality-tcp" else "xhttp", "security": "reality", "externalProxy": [],
              "realitySettings": {"show": False, "xver": 0, "target": spec["target"], "serverNames": spec["names"],
                                  "privateKey": priv, "minClientVer": "", "maxClientVer": "", "maxTimediff": 0,
                                  "shortIds": sids, "mldsa65Seed": "",
                                  "settings": {"publicKey": pub, "fingerprint": spec.get("fingerprint", "chrome"),
                                               "serverName": "", "spiderX": "/", "mldsa65Verify": ""}}}
    if k == "vless-reality-tcp":
        stream["tcpSettings"] = {"acceptProxyProtocol": False, "header": {"type": "none"}}
    else:
        path = (have or {}).get("stream", {}).get("xhttpSettings", {}).get("path") or "/" + secrets.token_hex(8)
        stream["xhttpSettings"] = {"path": path, "host": "", "headers": {}, "scMaxBufferedPosts": 30,
                                   "scMaxEachPostBytes": "1000000", "scStreamUpServerSecs": "20-80",
                                   "noSSEHeader": False, "xPaddingBytes": "100-1000", "mode": "auto"}
    clients = (have or {}).get("settings", {}).get("clients")
    if clients is None:
        clients = [{"id": str(uuid.uuid4()), "email": spec.get("relay_client", "relay"), "flow": "", "enable": True,
                    "limitIp": 0, "totalGB": 0, "expiryTime": 0, "tgId": "", "subId": secrets.token_hex(8),
                    "comment": "relay from the entry server", "reset": 0}] if spec.get("relay") else []
        clients += [reverse_client(e) for e in spec.get("reverse_clients", [])]
    return {"port": spec["port"], "protocol": "vless", "listen": "", "tag": spec["tag"],
            "settings": {"clients": clients, "decryption": "none", "encryption": "none"},
            "stream": stream, "sniffing": sniffing(spec)}


def reverse_client(email):
    """A client that only carries a VLESS reverse tunnel (roadmap 4.7): Xray's `reverse` field makes
    its connections register the tunnel and refuses them as a normal proxy. Tag = email."""
    return {"id": str(uuid.uuid4()), "email": email, "flow": "", "enable": True, "limitIp": 0, "totalGB": 0,
            "expiryTime": 0, "tgId": 0, "subId": secrets.token_hex(8), "reverse": {"tag": email},
            "comment": "reverse tunnel: the entry server's management through the relay", "reset": 0}


def missing_reverse(spec, cur):
    have = {c.get("email") for c in (cur or {}).get("settings", {}).get("clients", [])}
    return [e for e in spec.get("reverse_clients", []) if e not in have]


# --- comparing ----------------------------------------------------------------------------------
def view(ib):
    """The fields the code manages; everything else (keys, clients, panel extras) is not compared."""
    st, rs = ib.get("stream", {}), ib.get("stream", {}).get("realitySettings", {})
    sn = ib.get("sniffing", {})
    v = {"port": ib["port"], "protocol": ib["protocol"], "listen": ib.get("listen") or "",
         "network": st.get("network", ""), "security": st.get("security", ""),
         "target": rs.get("target") or rs.get("dest", ""), "serverNames": rs.get("serverNames", []),
         "fingerprint": rs.get("settings", {}).get("fingerprint", ""),
         "xhttp.mode": st.get("xhttpSettings", {}).get("mode", ""),
         "tcp.header": st.get("tcpSettings", {}).get("header", {}).get("type", ""),
         "sniffing": sn.get("enabled", False)}
    if v["sniffing"]:
        v.update({"sniffing.dest": sn.get("destOverride", []), "sniffing.routeOnly": sn.get("routeOnly", False)})
    return v


def norm(x):
    """Drop empty values ("", [], {}, null): the panel adds and drops them on its own."""
    if isinstance(x, dict):
        d = {k: norm(v) for k, v in x.items()}
        return {k: v for k, v in d.items() if v not in ("", [], {}, None)}
    if isinstance(x, list):
        return [norm(v) for v in x]
    return x


def ours(t):
    """The template without the routing rules the panel adds by itself (ruleTag "xui-...", e.g.
    "xui-dns-allow" when the DNS server is a private address): it puts them back after every
    update, so comparing them would report a change on every run."""
    if not isinstance(t, dict) or not isinstance(t.get("routing"), dict):
        return t
    rules = [r for r in t["routing"].get("rules", [])
             if not str((r or {}).get("ruleTag", "")).startswith("xui-")]
    return {**t, "routing": {**t["routing"], "rules": rules}}


def diff(a, b, path=""):
    """Paths where a (have) and b (want) differ. Secret values are masked in the output."""
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            out += diff(a.get(k), b.get(k), f"{path}.{k}" if path else str(k))
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and all(isinstance(i, dict) for i in a + b):
        for i, (x, y) in enumerate(zip(a, b)):
            out += diff(x, y, f"{path}[{i}]")
    elif a != b:
        leaf = path.rsplit(".", 1)[-1].split("[")[0]
        show = (lambda v: "<hidden>" if v is not None else None) if leaf in SECRET_KEYS else (lambda v: json.dumps(v)[:120])
        out.append(f"{path}: {show(a)} -> {show(b)}")
    return out


def plan(spec, panel):
    have = {i["tag"]: i for i in panel.inbounds()}
    ports = {i["port"]: i["tag"] for i in have.values()}
    changes = []
    for s in spec["inbounds"]:
        cur = have.get(s["tag"])
        if cur is None:
            if s["port"] in ports:
                raise SystemExit(f"port {s['port']} is used by {ports[s['port']]}, not by {s['tag']}")
            changes.append(("add", s, None, [f"new {s['kind']} on {s['port']}"]))
            continue
        d = diff(view(cur), view(build(s, cur)))
        if d:
            changes.append(("update", s, cur, d))
        for e in missing_reverse(s, cur):
            changes.append(("client", s, cur, [f"new reverse-tunnel client {e}"]))
    if spec.get("template") is not None:
        d = diff(norm(ours(panel.template())), norm(ours(spec["template"])))
        if d:
            changes.append(("template", None, None, d))
    return changes


def facts(panel, spec_tags=None):
    out = {"inbounds": {}, "warp": None}
    for i in panel.inbounds():
        rs = i["stream"].get("realitySettings")
        if not rs:
            continue
        out["inbounds"][i["tag"]] = {
            "port": i["port"], "public_key": rs.get("settings", {}).get("publicKey", ""),
            "short_ids": rs.get("shortIds", []), "server_names": rs.get("serverNames", []),
            "path": i["stream"].get("xhttpSettings", {}).get("path", ""),
            "clients": [{"email": c.get("email"), "id": c.get("id")} for c in i["settings"].get("clients", [])]}
    t = panel.template() or {}
    for o in t.get("outbounds", []):
        if o.get("tag") == "warp" and o.get("protocol") == "wireguard":
            s = o["settings"]
            out["warp"] = {"address": s.get("address", []), "secret_key": s.get("secretKey", ""),
                           "peer_public_key": (s.get("peers") or [{}])[0].get("publicKey", ""),
                           "reserved": s.get("reserved") or []}
    return out


# --- applying -----------------------------------------------------------------------------------
def to_api(ib, old=None):
    body = {"up": 0, "down": 0, "total": 0, "remark": (old or {}).get("remark") or ib["tag"], "enable": True,
            "expiryTime": 0, "listen": ib["listen"], "port": ib["port"], "protocol": ib["protocol"], "tag": ib["tag"],
            "settings": json.dumps(ib["settings"]), "streamSettings": json.dumps(ib["stream"]),
            "sniffing": json.dumps(ib["sniffing"])}
    return body


def apply(spec, api):
    changes = plan(spec, api)
    restart = False
    for what, s, cur, d in changes:
        if what == "add":
            api.call("/inbounds/add", to_api(build(s, None, api.x25519)))
        elif what == "update":
            want = build(s, cur)
            # keep everything the code does not manage (e.g. the panel's own extra fields)
            merged = {**cur, "port": want["port"], "listen": want["listen"], "sniffing": want["sniffing"],
                      "stream": {**cur["stream"], **{k: v for k, v in want["stream"].items() if k != "realitySettings"},
                                 "realitySettings": {**cur["stream"].get("realitySettings", {}),
                                                     **{k: v for k, v in want["stream"]["realitySettings"].items()
                                                        if k in ("target", "serverNames")},
                                                     "settings": {**cur["stream"].get("realitySettings", {}).get("settings", {}),
                                                                  "fingerprint": s.get("fingerprint", "chrome")}}}}
            api.call(f"/inbounds/update/{cur['id']}", to_api(merged, cur))
        elif what == "client":
            for e in missing_reverse(s, cur):
                api.call("/clients/add", {"client": reverse_client(e), "inboundIds": [cur["id"]]})
            restart = True      # a reverse client is taken up when Xray starts (lab, 2026-12-04)
        elif what == "template":
            api.call("/xray/update", {"xraySetting": json.dumps(spec["template"], indent=2)}, form=True)
            restart = True
    if restart:
        api.call("/server/restartXrayService", {})
    return changes


def warp(api, dry=False):
    """The WARP account; dry: never register a new one (check mode), report it instead."""
    have = facts(api)["warp"]
    if have and have.get("secret_key"):
        if not have.get("reserved"):
            # An account in the template from before reserved was kept: take it from the panel's
            # stored WARP data (client_id), as the panel's own WARP button does.
            data = api.call("/xray/warp/data", {}, form=True)
            data = json.loads(data) if isinstance(data, str) and data else (data or {})
            if data.get("private_key") == have["secret_key"]:
                have["reserved"] = reserved_for(data.get("client_id"))
        return have
    # Registered before but not in the template yet: the panel keeps the account (warp/data) and
    # fetches its config from Cloudflare (warp/config). Reuse it instead of registering again.
    data = api.call("/xray/warp/data", {}, form=True)
    data = json.loads(data) if isinstance(data, str) and data else (data or {})
    client_id = data.get("client_id")
    if data.get("private_key"):
        priv = data["private_key"]
        r = api.call("/xray/warp/config", {}, form=True)
        r = json.loads(r) if isinstance(r, str) else r
        cfg = r.get("config", r)
    elif dry:
        print("would register a new WARP account", file=sys.stderr)
        return {"address": [], "secret_key": "", "peer_public_key": "", "reserved": [], "pending": True}
    else:
        priv, pub = wg_keys()
        r = api.call("/xray/warp/reg", {"privateKey": priv, "publicKey": pub}, form=True)
        r = json.loads(r) if isinstance(r, str) else r
        cfg = r["config"]
        print("registered a new WARP account", file=sys.stderr)
    cfg = cfg.get("config", cfg)          # the account object holds the WireGuard part under "config"
    a = cfg["interface"]["addresses"]
    return {"address": [a["v4"] + "/32", a["v6"] + "/128"], "secret_key": priv,
            "peer_public_key": cfg["peers"][0]["public_key"],
            "reserved": reserved_for(cfg.get("client_id") or client_id)}


def reserved_for(client_id):
    """WARP's 'reserved' bytes: the account's client_id, base64-decoded (reservedFor in 3x-ui's
    WarpModal.tsx). Cloudflare uses them to route the device's traffic."""
    if not client_id:
        return []
    return list(base64.b64decode(client_id + "=" * (-len(client_id) % 4)))


def test_outbound(api, tag):
    """The panel's own outbound test (a request through that outbound). True if it answered."""
    t = api.template() or {}
    ob = [o for o in t.get("outbounds", []) if o.get("tag") == tag]
    if not ob:
        raise SystemExit(f"no outbound {tag} in the template")
    r = api.call("/xray/testOutbound", {"outbound": json.dumps(ob[0])}, form=True)
    r = json.loads(r) if isinstance(r, str) else r
    egress = (r or {}).get("egress") or {}
    print(json.dumps({"success": bool(r and r.get("success")), "delay": r.get("delay") if r else None,
                      "warp": egress.get("warp"), "error": (r or {}).get("error", "")[:120]}))
    return bool(r and r.get("success"))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=["facts", "check", "apply", "warp", "test"])
    p.add_argument("spec", nargs="?")
    p.add_argument("--db")
    p.add_argument("--api")
    p.add_argument("--token")
    p.add_argument("--dry", action="store_true", help="warp: never register (check mode)")
    a = p.parse_args()
    panel = Db(a.db) if a.db else Api(a.api, a.token or os.environ.get("XUI_TOKEN", ""))
    if a.mode == "warp":
        print(json.dumps(warp(panel, dry=a.dry)))
        return
    if a.mode == "test":
        sys.exit(0 if test_outbound(panel, a.spec or "warp") else 1)
    if a.mode == "facts":
        print(json.dumps(facts(panel)))
        return
    spec = json.load(open(a.spec))
    if a.mode == "apply" and a.db:
        sys.exit("apply needs --api (the panel must make the change itself)")
    changes = apply(spec, panel) if a.mode == "apply" else plan(spec, panel)
    for what, s, _, d in changes:
        print(f"{what} {s['tag'] if s else 'xray template'}:")
        for line in d:
            print("   ", line)
    print("no differences" if not changes else f"{len(changes)} change(s)" + (" applied" if a.mode == "apply" else ""))
    sys.exit(2 if changes and a.mode == "check" else 0)


if __name__ == "__main__":
    main()
