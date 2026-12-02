#!/usr/bin/env python3
"""The fleet's structure in the Remnawave panel, from a spec (ADR 0014 step 3).

    rw_apply.py apply|check <spec.json>

Makes the panel match the spec and changes nothing else:
  config profiles  fleet-entry, fleet-exit (whole Xray configs, built here from the spec)
  internal squads  fleet-relay (the exits' relay inbound), fleet-users (the entries' user inbound)
  users            the relay user (the entries' credential at the exits); the test user (lab)
  nodes            one per inventory host, on its profile and inbound, reached over wg-fleet
  hosts            one subscription entry per entry node
Users other than those two, and anything the spec does not name, are left alone.

Keys are made once (the panel's own x25519 tool) and kept in the state file, root only; they
are never replaced, so clients keep working across runs. Exit 0: nothing to change. Exit 2 in
check mode: something would change. Lines starting with "applied" or "would" list the changes.
"""
import json
import os
import sys
import urllib.error
import urllib.request
import uuid as uuidlib

API = "http://127.0.0.1:{port}"
HEADERS = {"X-Forwarded-For": "127.0.0.1", "X-Forwarded-Proto": "https",
           "Content-Type": "application/json"}


class Panel:
    def __init__(self, port, token, dry):
        self.base, self.token, self.dry, self.changes = API.format(port=port), token, dry, []

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={**HEADERS, "Authorization": f"Bearer {self.token}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read() or b"{}").get("response")
        except urllib.error.HTTPError as e:
            sys.exit(f"{method} {path}: HTTP {e.code}: {e.read()[:500].decode(errors='replace')}")

    def write(self, what, method, path, body):
        """A change: made in apply mode, only reported in check mode."""
        self.changes.append(what)
        print(("would " if self.dry else "applied: ") + what)
        if self.dry:
            return {"uuid": f"dry-{uuidlib.uuid4()}"}
        return self.call(method, path, body)


def canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"))


def load_state(path):
    return json.load(open(path)) if os.path.exists(path) else {}


def save_state(path, state, dry):
    if dry:
        return
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def keys(panel, state, dry):
    """Reality key pairs, short IDs and the relay user's UUID: made once, then kept."""
    need = [k for k in ("entry", "exit") if k not in state.get("reality", {})]
    if need:
        pairs = [] if dry else panel.call("GET", "/api/system/tools/x25519/generate")["keypairs"]
        for i, k in enumerate(need):
            state.setdefault("reality", {})[k] = (
                {"privateKey": "dry", "publicKey": "dry", "shortId": "00"} if dry else
                {**pairs[i], "shortId": os.urandom(4).hex()})
            print(("would generate" if dry else "applied: generated") + f" the {k} Reality key pair")
            panel.changes.append(f"{k} keys")
    if "relay_uuid" not in state:
        state["relay_uuid"] = str(uuidlib.uuid4())
    return state


def reality_inbound(tag, port, side, key):
    return {
        "tag": tag, "listen": "0.0.0.0", "port": port, "protocol": "vless",
        "settings": {"clients": [], "decryption": "none"},
        "streamSettings": {"network": "tcp", "security": "reality", "realitySettings": {
            "show": False, "target": side["target"], "serverNames": side["server_names"],
            "privateKey": key["privateKey"], "shortIds": [key["shortId"]]}},
        "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"]}}


def exit_config(spec, st):
    ex = spec["exit"]
    return {"log": {"loglevel": "warning"},
            "inbounds": [reality_inbound("relay-in", ex["port"], ex, st["reality"]["exit"])],
            "outbounds": [{"tag": "direct", "protocol": "freedom"},
                          {"tag": "block", "protocol": "blackhole"}],
            "routing": {"rules": [{"type": "field", "protocol": ["bittorrent"], "outboundTag": "block"}]}}


def entry_config(spec, st):
    en, ex, key = spec["entry"], spec["exit"], st["reality"]["exit"]
    relays = [{
        "tag": f"relay-{n['name']}", "protocol": "vless",
        "settings": {"vnext": [{"address": n["address"], "port": ex["port"], "users": [
            {"id": st["relay_uuid"], "encryption": "none", "flow": "xtls-rprx-vision"}]}]},
        "streamSettings": {"network": "tcp", "security": "reality", "realitySettings": {
            "serverName": ex["server_names"][0], "publicKey": key["publicKey"],
            "shortId": key["shortId"], "fingerprint": "chrome"}}} for n in spec["exits"]]
    return {"log": {"loglevel": "warning"},
            "inbounds": [reality_inbound("user-in", en["port"], en, st["reality"]["entry"])],
            "outbounds": relays + [{"tag": "direct", "protocol": "freedom"},
                                   {"tag": "block", "protocol": "blackhole"}],
            "observatory": {"subjectSelector": ["relay-"], "probeUrl": spec["probe_url"],
                            "probeInterval": spec["probe_interval"], "enableConcurrency": True},
            "routing": {
                "balancers": [{"tag": "exits", "selector": ["relay-"], "strategy": {"type": "leastPing"}}],
                "rules": [{"type": "field", "protocol": ["bittorrent"], "outboundTag": "block"},
                          {"type": "field", "inboundTag": ["user-in"], "balancerTag": "exits"}]}}


def ensure_profile(panel, name, config):
    found = {p["name"]: p for p in panel.call("GET", "/api/config-profiles")["configProfiles"]}
    if name not in found:
        return panel.write(f"profile {name} created", "POST", "/api/config-profiles",
                           {"name": name, "config": config})["uuid"]
    p = found[name]
    if canon(p["config"]) != canon(config):
        panel.write(f"profile {name} updated", "PATCH", "/api/config-profiles",
                    {"uuid": p["uuid"], "config": config})
    return p["uuid"]


def inbound_uuid(panel, profile_uuid, tag):
    if profile_uuid.startswith("dry-"):
        return f"dry-{tag}"
    for i in panel.call("GET", f"/api/config-profiles/{profile_uuid}/inbounds")["inbounds"]:
        if i["tag"] == tag:
            return i["uuid"]
    sys.exit(f"inbound {tag} missing in profile {profile_uuid}")


def ensure_squad(panel, name, inbound):
    found = {s["name"]: s for s in panel.call("GET", "/api/internal-squads")["internalSquads"]}
    if name not in found:
        return panel.write(f"squad {name} created", "POST", "/api/internal-squads",
                           {"name": name, "inbounds": [inbound]})["uuid"]
    s = found[name]
    if sorted(i["uuid"] for i in s["inbounds"]) != [inbound]:
        panel.write(f"squad {name} updated", "PATCH", "/api/internal-squads",
                    {"uuid": s["uuid"], "inbounds": [inbound]})
    return s["uuid"]


def ensure_user(panel, username, squad, vless_uuid=None, expire="2099-12-31T00:00:00.000Z"):
    req = urllib.request.Request(f"{panel.base}/api/users/by-username/{username}",
                                 headers={**HEADERS, "Authorization": f"Bearer {panel.token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            u = json.loads(r.read())["response"]
    except urllib.error.HTTPError as e:
        if e.code != 404:
            sys.exit(f"user {username}: HTTP {e.code}")
        body = {"username": username, "expireAt": expire, "activeInternalSquads": [squad]}
        if vless_uuid:
            body["vlessUuid"] = vless_uuid
        return panel.write(f"user {username} created", "POST", "/api/users", body)
    have = sorted(s["uuid"] for s in u["activeInternalSquads"])
    if have != [squad] or (vless_uuid and u["vlessUuid"] != vless_uuid):
        body = {"uuid": u["uuid"], "activeInternalSquads": [squad]}
        if vless_uuid:
            body["vlessUuid"] = vless_uuid
        panel.write(f"user {username} updated", "PATCH", "/api/users", body)
    return u


def ensure_node(panel, node, profile, inbound, port):
    want = {"name": node["name"], "address": node["agent_address"], "port": port,
            "configProfile": {"activeConfigProfileUuid": profile, "activeInbounds": [inbound]}}
    found = {n["name"]: n for n in panel.call("GET", "/api/nodes")}
    if node["name"] not in found:
        return panel.write(f"node {node['name']} created", "POST", "/api/nodes", want)
    n = found[node["name"]]
    have = {"name": n["name"], "address": n["address"], "port": n["port"], "configProfile": {
        "activeConfigProfileUuid": n["configProfile"]["activeConfigProfileUuid"],
        "activeInbounds": [i["uuid"] for i in n["configProfile"]["activeInbounds"]]}}
    if canon(have) != canon(want):
        panel.write(f"node {node['name']} updated", "PATCH", "/api/nodes", {"uuid": n["uuid"], **want})


def ensure_host(panel, node, profile, inbound, spec):
    want = {"inbound": {"configProfileUuid": profile, "configProfileInboundUuid": inbound},
            "remark": node["name"], "address": node["public_address"], "port": spec["entry"]["port"],
            "sni": spec["entry"]["server_names"][0], "fingerprint": "chrome"}
    found = {h["remark"]: h for h in panel.call("GET", "/api/hosts")}
    if node["name"] not in found:
        return panel.write(f"host {node['name']} created", "POST", "/api/hosts", want)
    h = found[node["name"]]
    have = {k: h[k] for k in ("remark", "address", "port", "sni", "fingerprint")}
    have["inbound"] = {k: h["inbound"][k] for k in ("configProfileUuid", "configProfileInboundUuid")}
    if canon(have) != canon(want):
        panel.write(f"host {node['name']} updated", "PATCH", "/api/hosts", {"uuid": h["uuid"], **want})


def main():
    mode, spec_path = sys.argv[1], sys.argv[2]
    dry = mode == "check"
    spec = json.load(open(spec_path))
    for k in ("api_port", "node_port"):
        spec[k] = int(spec[k])
    for side in ("entry", "exit"):
        spec[side]["port"] = int(spec[side]["port"])
    token = open(spec["token_file"]).read().strip()
    panel = Panel(spec["api_port"], token, dry)

    state = keys(panel, load_state(spec["state_file"]), dry)
    save_state(spec["state_file"], state, dry)

    p_exit = ensure_profile(panel, "fleet-exit", exit_config(spec, state))
    p_entry = ensure_profile(panel, "fleet-entry", entry_config(spec, state))
    i_relay = inbound_uuid(panel, p_exit, "relay-in")
    i_user = inbound_uuid(panel, p_entry, "user-in")

    s_relay = ensure_squad(panel, "fleet-relay", i_relay)
    s_users = ensure_squad(panel, "fleet-users", i_user)

    ensure_user(panel, "fleet-relay", s_relay, vless_uuid=state["relay_uuid"])
    if spec.get("test_user"):
        u = ensure_user(panel, spec["test_user"], s_users)
        if not dry and u and u.get("shortUuid"):
            with open(os.open(spec["test_user_file"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                f.write(u["shortUuid"] + "\n")

    for n in spec["entries"]:
        ensure_node(panel, n, p_entry, i_user, spec["node_port"])
        ensure_host(panel, n, p_entry, i_user, spec)
    for n in spec["exits"]:
        ensure_node(panel, n, p_exit, i_relay, spec["node_port"])

    if not panel.changes:
        print("no changes")
    sys.exit(2 if (dry and panel.changes) else 0)


if __name__ == "__main__":
    main()
