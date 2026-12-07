"""VLESS for the bot's users (xui_users.Panel), against a small in-memory 3x-ui that behaves like the
lab entry did on 2026-12-03 (3.11.0): /clients/add puts one client on several inbounds and keeps
Vision only on the TCP one; update and delete act on every inbound the client is on.
  python3 ansible/roles/reach_bot/tests/test_vless.py"""
import json
import os
import sys
import urllib.parse

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "files"))
import xui_users as X  # noqa: E402

REALITY = {"settings": {"publicKey": "PBK", "fingerprint": "chrome"}, "serverNames": ["ya.ru"], "shortIds": ["ab"]}


class FakePanel:
    def __init__(self):
        self.ibs = {
            1: {"id": 1, "tag": "inbound-8443", "port": 8443, "protocol": "vless", "enable": True,
                "settings": {"clients": [{"email": "old-user", "id": "u0", "flow": "", "comment": ""}]},
                "streamSettings": {"network": "tcp", "security": "reality", "realitySettings": REALITY}},
            2: {"id": 2, "tag": "inbound-11139", "port": 11139, "protocol": "vless", "enable": True,
                "settings": {"clients": []},
                "streamSettings": {"network": "xhttp", "security": "reality", "realitySettings": REALITY,
                                   "xhttpSettings": {"path": "/p", "mode": "auto"}}},
            3: {"id": 3, "tag": "inbound-1111", "port": 1111, "protocol": "vless", "enable": True,
                "settings": {"clients": [{"email": "relay", "id": "r", "comment": "wg:inbound-24000"}]},
                "streamSettings": {"network": "xhttp", "security": "reality", "realitySettings": REALITY}},
            4: {"id": 4, "tag": "inbound-24000", "port": 24000, "protocol": "wireguard", "enable": True,
                "remark": "Anna #op200", "settings": {"clients": [{"email": "anna-ab12-dev1"}]}},
        }
        self.calls = []

    def __call__(self, path, body=None):
        self.calls.append(path)
        if path == "/inbounds/list":
            return [dict(i, settings=json.dumps(i["settings"]), streamSettings=json.dumps(i.get("streamSettings", {})))
                    for i in self.ibs.values()]
        if path == "/clients/add":
            for iid in body["inboundIds"]:
                ib = self.ibs[iid]
                c = dict(body["client"])
                if ib["streamSettings"]["network"] != "tcp":
                    c.pop("flow", None)   # what 3.11 did: no Vision on XHTTP
                ib["settings"]["clients"].append(c)
            return None
        if path.startswith("/clients/update/"):
            email = path.rsplit("/", 1)[1]
            hit = 0
            for ib in self.ibs.values():
                for c in ib["settings"].get("clients", []):
                    if c.get("email") == email:   # the whole client is sent; XHTTP drops Vision again
                        c.update({k: v for k, v in body.items() if k != "flow" or ib["streamSettings"]["network"] == "tcp"})
                        hit += 1
            assert hit, "update of an unknown client"
            return None
        if path.startswith("/clients/del/"):
            email = path.rsplit("/", 1)[1]
            for ib in self.ibs.values():
                ib["settings"]["clients"] = [c for c in ib["settings"].get("clients", []) if c.get("email") != email]
            return None
        if path.startswith("/inbounds/update/"):
            iid = int(path.rsplit("/", 1)[1])
            self.ibs[iid]["enable"] = body["enable"]
            self.ibs[iid]["remark"] = body["remark"]
            return None
        if path.startswith("/inbounds/del/"):
            del self.ibs[int(path.rsplit("/", 1)[1])]
            return None
        raise AssertionError(f"unexpected call {path}")


fake = FakePanel()
p = X.Panel("s1", "Server 1", "https://x", "tok", "vpn.example.org", 20000, 29999,
            vless_tags=["inbound-8443", "inbound-11139"])
p._call = fake

# the relay's client (on inbound-1111, not in vless_tags) is never taken for a person's VLESS,
# even with a look-alike comment
assert p.wg_users()[0]["vless"] is None, "only vless_tags inbounds count"

# create: one client on both inbounds, linked by its comment, Vision only on TCP
v = p.create_vless(4, "Anna")
assert v["tags"] == ["inbound-8443", "inbound-11139"], v["tags"]
c8443 = [c for c in fake.ibs[1]["settings"]["clients"] if c.get("comment") == "wg:inbound-24000"][0]
c11139 = [c for c in fake.ibs[2]["settings"]["clients"] if c.get("comment") == "wg:inbound-24000"][0]
assert c8443["flow"] == X.VISION and "flow" not in c11139 and c8443["id"] == c11139["id"]
assert c8443["email"].startswith("anna-") and c8443["email"].endswith("-vless") and c8443["subId"]
assert v["client"].get("flow") == X.VISION, "updates must use the copy that keeps Vision"
try:
    p.create_vless(4, "Anna"); raise SystemExit("a second VLESS client was made")
except RuntimeError:
    pass

# links: TCP with Vision, XHTTP with path and mode and no flow; the server's domain; the name
links = p.vless_links(4, "Anna")
assert [k for k, _ in links] == ["TCP", "XHTTP"], links
for kind, link in links:
    u = urllib.parse.urlparse(link)
    q = dict(urllib.parse.parse_qsl(u.query))
    assert u.scheme == "vless" and u.username == c8443["id"] and u.hostname == "vpn.example.org"
    assert q["security"] == "reality" and q["pbk"] == "PBK" and q["sni"] == "ya.ru" and q["sid"] == "ab"
    assert urllib.parse.unquote(u.fragment) == f"Anna · {kind}"
    if kind == "TCP":
        assert u.port == 8443 and q["type"] == "tcp" and q["flow"] == X.VISION
    else:
        assert u.port == 11139 and q["type"] == "xhttp" and "flow" not in q and q["path"] == "/p" and q["mode"] == "auto"

# the person's VLESS shows in wg_users (bot screens, stats)
u = p.wg_users()[0]
assert u["tag"] == "inbound-24000" and u["vless"]["email"] == c8443["email"]

# subscription (ADR 0015): our URL + the person's subId; a new one replaces it on both inbounds,
# keeps the identity and Vision; no URL configured = no link
assert p.sub_link(4) == "", "no subscription URL on this server"
p.sub_url = "http://10.211.7.10/s/"
old = p.sub_link(4)
assert old == p.sub_url + c8443["subId"], old
new = p.new_sub(4)
assert new != old and new.startswith(p.sub_url) and c8443["subId"] == c11139["subId"] == new.rsplit("/", 1)[1]
assert c8443["flow"] == X.VISION and "flow" not in c11139 and c8443["id"] == c11139["id"]
assert p.sub_link(4) == new
p.sub_url = ""

# disable / enable follow the person on both inbounds; the old client is untouched
p.set_enable(4, False, remark="[del] Anna #op200")
assert c8443["enable"] is False and c11139["enable"] is False and fake.ibs[4]["enable"] is False
p.set_enable(4, True, remark="Anna #op200")
assert c8443["enable"] is True and c11139["enable"] is True and fake.ibs[4]["enable"] is True
assert "enable" not in fake.ibs[1]["settings"]["clients"][0], "another client was changed"
n = len(fake.calls); p.set_enable(4, True)
assert not any(c.startswith("/clients/update/") for c in fake.calls[n:]), "no VLESS call when nothing changes"

# delete: the VLESS client first, then the inbound; the relay and the old client stay
p.delete_user(4)
assert [c for c in fake.calls if c.startswith(("/clients/del/", "/inbounds/del/"))] == [f"/clients/del/{c8443['email']}", "/inbounds/del/4"]
assert all(c.get("comment") != "wg:inbound-24000" for i in (1, 2) for c in fake.ibs[i]["settings"]["clients"])
assert fake.ibs[1]["settings"]["clients"][0]["email"] == "old-user" and fake.ibs[3]["settings"]["clients"][0]["email"] == "relay"

# a server without user VLESS inbounds: no links, and a clear error on create
p2 = X.Panel("s9", "Server 9", "https://x", "tok", "h", 20000, 29999)
p2._call = FakePanel()
assert p2.wg_users()[0]["vless"] is None
try:
    p2.create_vless(4, "Anna"); raise SystemExit("created without VLESS inbounds")
except RuntimeError:
    pass
print("ALL VLESS TESTS PASSED")
