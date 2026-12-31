"""xui_users: manage WireGuard and direct VLESS users through 3x-ui (ADR 0010).

One WireGuard inbound per person (remark = the person's name), one client per device, sniffing
on, a free UDP port from the user range. 3x-ui applies new and changed inbounds live (no Xray
restart; tested 2026-11-24 on 3.11.0), so other users are not interrupted.

The token is a 3x-ui API token with scope "node-sync": it may only list, add, update and delete
inbounds and clients (and restart Xray), not touch panel settings or logins.

VLESS (ADR 0010, 2026-12-03): a person may also get one VLESS client, attached to every user VLESS
inbound of the server (vless_tags) and linked to the person by its comment ("wg:<inbound tag>").
It follows the person: set_enable and delete_user act on it too. Proven on the lab entry
(3x-ui 3.11.0, node-sync token): /clients/add with several inboundIds, /clients/update/:email and
/clients/del/:email apply live; the panel keeps Vision only on the TCP inbound and drops it on
XHTTP by itself. The share links are built here (/clients/links is not in node-sync's scope)."""
from http.client import HTTPException
import ipaddress
import json
import random
import re
import secrets
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid

SNIFFING = {"enabled": True, "destOverride": ["http", "tls", "quic"], "metadataOnly": False, "routeOnly": False}
# Tunnel MTU for new users, on both ends (inbound and .conf). With the default 1420 the outer
# packets reach 1500 bytes, and on paths with less room (PPPoE, mobile) big ones are dropped
# silently: text works, photos and downloads over TCP stall (seen 2026-12-02 on Server 2).
WG_MTU = 1280
VISION = "xtls-rprx-vision"   # only on TCP (RAW) links; XHTTP links carry no flow
LINK = "wg:"                  # a VLESS client's comment: "wg:<the person's WireGuard inbound tag>"
PANEL_ERRORS = (OSError, RuntimeError, ValueError, HTTPException)


class SubscriptionChanged(RuntimeError):
    """The client or a subscription assignment changed since the button was issued."""


def wg_keys():
    priv = subprocess.run(["wg", "genkey"], capture_output=True, text=True, check=True).stdout.strip()
    return priv, wg_pub(priv)


def wg_pub(priv):
    return subprocess.run(["wg", "pubkey"], input=priv, capture_output=True, text=True, check=True).stdout.strip()


def js(v):
    """The API returns settings/sniffing either as JSON text or already decoded."""
    return v if isinstance(v, dict) else json.loads(v or "{}")


def jtext(v):
    return v if isinstance(v, str) else json.dumps(v)


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (s or "user")[:24]


class Panel:
    """One server's panel. base = https://<tunnel-ip>:<port><secret path> (over the management tunnel)."""
    direct_only = False

    def __init__(self, key, title, base, token, endpoint_host, port_lo, port_hi, dns="1.1.1.1, 1.0.0.1",
                 vless_tags=(), sub_url="", accepting=True):
        self.accepting = accepting is True and key != "s2"
        self.key, self.title, self.base, self.token = key, title, base.rstrip("/"), token
        self.endpoint_host, self.port_lo, self.port_hi, self.dns = endpoint_host, port_lo, port_hi, dns
        self.vless_tags = list(vless_tags)   # user VLESS inbounds, in link order
        self.sub_url = sub_url               # subscription URL up to the token (ADR 0015), "" = none
        # The panel's certificate is for its public name; the call goes over the management tunnel
        # to the tunnel address, so the name cannot match. The tunnel itself is the trust anchor.
        self._ctx = ssl.create_default_context()
        self._ctx.check_hostname = False
        self._ctx.verify_mode = ssl.CERT_NONE

    def _call(self, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.base}/panel/api{path}", data=data,
                                     method="POST" if data is not None else "GET",
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        # Only reads can be repeated after a lost response.
        for attempt in range(2):
            try:
                with urllib.request.urlopen(req, timeout=5 if data is None else 20, context=self._ctx) as r:
                    d = json.load(r)
                break
            except urllib.error.HTTPError:
                raise
            except (TimeoutError, ConnectionError, urllib.error.URLError):
                if data is not None or attempt:
                    raise
        if not d.get("success"):
            raise RuntimeError(f"{self.title}: {d.get('msg', 'panel refused')}"[:200])
        return d.get("obj")

    def _write_verified(self, path, body, verify):
        """A lost response can be resolved from inventory without resending the write."""
        try:
            self._call(path, body)
        except PANEL_ERRORS:
            result = verify()
            if result is None:
                raise
            return result
        result = verify()
        if result is None:
            raise RuntimeError("Panel write unconfirmed")
        return result

    # --- reading -------------------------------------------------------------------------
    def inbounds(self):
        rows = self._call("/inbounds/list")
        if not isinstance(rows, list):
            raise RuntimeError("Missing panel inventory")
        return [i for i in rows if not i.get("nodeId")]

    def wg_users(self):
        ibs = self.inbounds()
        vl = self._vless(ibs)
        out = []
        for i in ibs:
            if i.get("protocol") != "wireguard":
                continue
            s = js(i.get("settings"))
            stats = {c.get("email"): c.get("up", 0) + c.get("down", 0) for c in (i.get("clientStats") or [])}
            out.append({"id": i["id"], "tag": i.get("tag", ""), "vless": vl.get(i.get("tag", "")),
                        "remark": i.get("remark", ""), "port": i["port"], "enable": i.get("enable", True),
                        "up": i.get("up", 0), "down": i.get("down", 0),
                        "devices": [c.get("email", "") for c in s.get("clients", [])],
                        "device_traffic": {c.get("email", ""): stats.get(c.get("email"), 0) for c in s.get("clients", [])}})
        return sorted(out, key=lambda u: u["remark"].lower())

    def get(self, inbound_id, rows=None):
        # /inbounds/get/:id is not in the node-sync token's allow-list; the list is.
        if self.direct_only:
            raise RuntimeError("WireGuard unavailable")
        ib = next((i for i in (self.inbounds() if rows is None else rows)
                   if i["id"] == int(inbound_id) and i.get("protocol") == "wireguard"), None)
        if ib is None:
            raise RuntimeError(f"{self.title}: no inbound {inbound_id}")
        return ib

    # --- writing -------------------------------------------------------------------------
    def _free_port(self):
        rows = self.inbounds()
        used = {i["port"] for i in rows}
        tags = {i.get("tag") for i in rows}
        # A surviving VLESS comment reserves its WireGuard tag even when the inbound is gone.
        for i in rows:
            if i.get("protocol") == "vless":
                tags.update(c["comment"][len(LINK):] for c in js(i.get("settings")).get("clients", [])
                            if (c.get("comment") or "").startswith(LINK))
        free = [p for p in range(self.port_lo, self.port_hi + 1) if p not in used and f"inbound-{p}" not in tags]
        if not free:
            raise RuntimeError(f"{self.title}: no free port left in {self.port_lo}-{self.port_hi}")
        return random.choice(free)

    def _require_wireguard_onboarding(self):
        if self.direct_only or not self.accepting:
            raise RuntimeError("WireGuard onboarding unavailable")

    def create_user(self, name, remark=None, request_id=None):
        """New person: a WireGuard inbound with one device. Returns (inbound, client). remark defaults
        to the name (the bot adds an owner tag for operators' users)."""
        self._require_wireguard_onboarding()
        remark = remark or name
        email = f"{slug(name)}-{request_id or secrets.token_hex(8)}-dev1"

        def find_user():
            matches = [(ib, c) for ib in self.inbounds() if ib.get("protocol") == "wireguard"
                       for c in js(ib["settings"]).get("clients", []) if c.get("email") == email]
            if len(matches) > 1 or (matches and matches[0][0]["remark"] != remark):
                raise RuntimeError("WireGuard request identity changed")
            return matches[0] if matches else None

        if request_id:
            existing = find_user()
            if existing:
                return existing

        port = self._free_port()
        sk, _ = wg_keys()
        cpriv, cpub = wg_keys()
        client = {"email": email, "enable": True, "privateKey": cpriv,
                  "publicKey": cpub, "allowedIPs": ["10.0.0.2/32"], "keepAlive": 0}
        body = {"up": 0, "down": 0, "total": 0, "remark": remark, "enable": True, "expiryTime": 0, "listen": "",
                "port": port, "protocol": "wireguard", "tag": f"inbound-{port}",
                "settings": json.dumps({"secretKey": sk, "clients": [client], "mtu": WG_MTU, "noKernelTun": False}),
                "streamSettings": "", "sniffing": json.dumps(SNIFFING)}
        return self._write_verified("/inbounds/add", body, find_user)

    def _update(self, ib, settings=None, enable=None, remark=None, verify=None):
        body = {k: ib[k] for k in ("up", "down", "total", "remark", "enable", "expiryTime", "listen", "port",
                                   "protocol", "tag") if k in ib}
        body["streamSettings"] = jtext(ib.get("streamSettings") or "")
        body["sniffing"] = jtext(ib.get("sniffing") or SNIFFING)
        body["settings"] = jtext(settings if settings is not None else ib["settings"])
        if enable is not None:
            body["enable"] = enable
        if remark is not None:
            body["remark"] = remark
        path = f"/inbounds/update/{ib['id']}"
        if verify is not None:
            return self._write_verified(path, body, verify)
        return self._call(path, body)

    def assign_profile(self, uid, expected, remark):
        ib = self.get(uid)
        if (ib["remark"], ib.get("tag", ""), ib["port"]) != (expected["remark"], expected["tag"], expected["port"]):
            raise RuntimeError("Profile changed")

        def verify():
            current = self.get(uid)
            if current["remark"] == remark and js(current["settings"]) == js(ib["settings"]):
                return True

        self._update(ib, remark=remark, verify=verify)

    def add_device(self, inbound_id, device, request_id=None):
        self._require_wireguard_onboarding()
        ib = self.get(inbound_id)
        if ib.get("remark", "").startswith("[del] "):
            raise RuntimeError("WireGuard account marked for deletion")
        base = slug(ib.get("remark", "user"))
        email = f"{base}-{request_id or secrets.token_hex(8)}-{slug(device)}"

        def find_device(current):
            if current.get("tag") != ib.get("tag") or current.get("remark") != ib.get("remark"):
                raise RuntimeError("WireGuard account changed")
            for c in js(current["settings"]).get("clients", []):
                if c.get("email") == email:
                    return current, c
            return None

        existing = find_device(ib)
        if existing:
            return existing
        s = js(ib["settings"])
        taken = {ipaddress.ip_interface(a).ip for c in s.get("clients", []) for a in c.get("allowedIPs", [])}
        addr = next((ip for ip in ipaddress.ip_network("10.0.0.0/24").hosts()
                     if int(ip) % 256 >= 2 and ip not in taken), None)
        if addr is None:
            raise RuntimeError("No free WireGuard device addresses")
        cpriv, cpub = wg_keys()
        client = {"email": email, "enable": True, "privateKey": cpriv,
                  "publicKey": cpub, "allowedIPs": [f"{addr}/32"], "keepAlive": 0}
        s.setdefault("clients", []).append(client)
        return self._update(ib, s, verify=lambda: find_device(self.get(inbound_id)))

    def remove_device(self, inbound_id, email):
        ib = self.get(inbound_id)
        s = js(ib["settings"])
        s["clients"] = [c for c in s.get("clients", []) if c.get("email") != email]
        if not s["clients"]:
            raise RuntimeError("that is the last device: delete the user instead")
        self._update(ib, s)

    def set_enable(self, inbound_id, enable, remark=None):
        """The person's WireGuard inbound, and their VLESS client if they have one."""
        rows = self.inbounds()
        ib = self.get(inbound_id, rows)
        tag = ib["tag"]
        v = self._vless(rows).get(tag)
        change_vless = v and any(c.get("enable", True) != enable for c in v["copies"])
        if change_vless:
            self._check_client_scope(rows, v)
        if enable and (remark if remark is not None else ib["remark"]).startswith("[del] "):
            raise RuntimeError("Restore the marked account before enabling access")

        def update_vless():
            if not change_vless:
                return

            def verify():
                current = self._vless().get(tag)
                if current and set(current["tags"]) == set(v["tags"]) and current["email"] == v["email"] \
                        and current["client"]["id"] == v["client"]["id"] \
                        and all(c.get("enable", True) == enable for c in current["copies"]):
                    return True
                return None

            self._write_verified(f"/clients/update/{v['email']}", {**v["client"], "enable": enable}, verify)

        def update_wg(new_remark):
            if ib.get("enable", True) == enable and (new_remark is None or ib["remark"] == new_remark):
                return

            def verify():
                current = self.get(inbound_id)
                if current["tag"] == tag and current.get("enable", True) == enable \
                        and (new_remark is None or current["remark"] == new_remark):
                    return True
                return None

            self._update(ib, enable=enable, remark=new_remark, verify=verify)

        if enable:
            # Commit the restored remark and WireGuard access before enabling linked VLESS.
            update_wg(remark)
            update_vless()
            return
        try:
            update_vless()
        except PANEL_ERRORS:
            # Disable WireGuard independently, leaving an operator's account visible for retry.
            update_wg(None)
            raise
        update_wg(remark)

    def delete_user(self, inbound_id):
        """VLESS client first: if the inbound's delete then fails, the person is still there."""
        rows = self.inbounds()
        target = next((i for i in rows if i["id"] == int(inbound_id) and i["protocol"] == "wireguard"), None)
        if not target:
            raise RuntimeError("WireGuard account no longer available")
        tag = target["tag"]
        v = self._vless(rows).get(tag)
        if v:
            self._check_client_scope(rows, v)
            self._write_verified(f"/clients/del/{v['email']}", {},
                                 lambda: True if tag not in self._vless() else None)

        def verify():
            remaining = self.inbounds()
            if any(i["id"] == int(inbound_id) or i.get("tag") == tag for i in remaining) or tag in self._vless(remaining):
                return None
            return True

        self._write_verified(f"/inbounds/del/{inbound_id}", {}, verify)

    # --- VLESS ---------------------------------------------------------------------------
    def _vless(self, ibs=None):
        """WireGuard inbound tag -> its person's VLESS client: email, enable, traffic, the inbounds it
        is on, and the client itself (for /clients/update)."""
        out = {}
        for i in (ibs if ibs is not None else self.inbounds()):
            if i.get("tag") not in self.vless_tags or i.get("protocol") != "vless":
                continue
            stats = {c.get("email"): c.get("up", 0) + c.get("down", 0) for c in (i.get("clientStats") or [])}
            for c in js(i.get("settings")).get("clients", []):
                link = c.get("comment") or ""
                if not link.startswith(LINK):
                    continue
                v = out.setdefault(link[len(LINK):], {"email": c.get("email", ""), "client": c, "enable": c.get("enable", True),
                                                      "traffic": stats.get(c.get("email"), 0), "tags": [], "copies": []})
                if not c.get("email") or c.get("email") != v["email"] or not c.get("id") \
                        or c["id"] != v["client"]["id"] or i["tag"] in v["tags"]:
                    raise RuntimeError("Conflicting VLESS account identity")
                v["tags"].append(i["tag"])
                v["copies"].append(c)
                if c.get("flow"):
                    v["client"] = c   # the copy with the flow (the TCP inbound's): updates keep Vision there
        return out

    def create_vless(self, inbound_id, name):
        """Create the linked client or attach the same identity to missing user inbounds."""
        self._require_wireguard_onboarding()
        rows = self.inbounds()
        ib = self.get(inbound_id, rows)
        if ib.get("remark", "").startswith("[del] "):
            raise RuntimeError("WireGuard account marked for deletion")
        tag = ib["tag"]
        targets = [i for i in rows if i.get("tag") in self.vless_tags and i.get("protocol") == "vless"]
        tags = {i["tag"] for i in targets}
        if not tags or tags != set(self.vless_tags) or len(tags) != len(targets):
            raise RuntimeError(f"{self.title}: no VLESS inbound for users")
        current = self._vless(rows).get(tag)
        attached = set(current["tags"]) if current else set()
        if attached == tags:
            return current
        if current:
            self._check_client_scope(rows, current)
            enabled = ib.get("enable", True) and all(c.get("enable", True) for c in current["copies"])
            c = {**current["client"], "flow": VISION, "enable": enabled}
        else:
            c = {"id": str(uuid.uuid4()), "email": f"{slug(name)}-{secrets.token_hex(8)}-vless", "flow": VISION,
                 "enable": bool(ib.get("enable", True)), "limitIp": 0, "totalGB": 0, "expiryTime": 0, "tgId": 0,
                 "subId": secrets.token_hex(8), "comment": LINK + tag}
        missing = [i for i in targets if i["tag"] not in attached]
        for i in missing:
            st = js(i.get("streamSettings"))
            if not i.get("enable") or st.get("security") != "reality" or st.get("network") not in ("tcp", "raw", "xhttp"):
                raise RuntimeError("User VLESS inbound unavailable")
        ids = [i["id"] for i in missing]

        def verify():
            found = self._vless().get(tag)
            if found and set(found["tags"]) == tags and found["client"]["id"] == c["id"]:
                return found
            return None

        return self._write_verified("/clients/add", {"client": c, "inboundIds": ids}, verify)

    def _check_client_scope(self, rows, v):
        """Global client API calls must not affect a matching email outside this user's inbounds."""
        for i in rows:
            if i.get("protocol") != "vless":
                continue
            for c in js(i.get("settings")).get("clients", []):
                if c.get("email") != v["email"]:
                    continue
                primary = v.get("client", {})
                if i.get("tag") not in v["tags"] or c.get("id") != primary.get("id") \
                        or c.get("comment") != primary.get("comment"):
                    raise RuntimeError("VLESS client exists outside its managed inbounds")

    def subscription(self, inbound_id):
        """Read the current link and the subscription IDs of every VLESS attachment together."""
        if self.direct_only or not self.sub_url:
            return "", None
        rows = self.inbounds()
        v = self._vless(rows).get(self.get(inbound_id, rows)["tag"])
        if not v:
            return "", None
        state = self._subscription_state(v)
        sub_id = v["client"].get("subId") or next((value for _, value in state[2] if value), "")
        return (self.sub_url + sub_id if sub_id else ""), state

    def sub_link(self, inbound_id):
        return self.subscription(inbound_id)[0]

    @staticmethod
    def _subscription_state(v):
        return (v["email"], v["client"]["id"],
                tuple(sorted((tag, c.get("subId") or "") for tag, c in zip(v["tags"], v["copies"]))))

    def new_sub(self, inbound_id, sub_id=None, expected=None):
        """A new subId for the person: the old subscription link stops answering. Returns the new link."""
        if self.direct_only or not self.sub_url:
            raise RuntimeError("Subscription unavailable")
        rows = self.inbounds()
        ib = self.get(inbound_id, rows)
        tag = ib["tag"]
        v = self._vless(rows).get(tag)
        if not v or ib.get("remark", "").startswith("[del] "):
            raise RuntimeError("Subscription unavailable")
        self._check_client_scope(rows, v)
        sub_id = sub_id or secrets.token_hex(8)
        state = self._subscription_state(v)
        current = dict(state[2])
        if expected is not None:
            previous = dict(expected[2])
            if state[:2] != expected[:2] or current.keys() != previous.keys() \
                    or any(value not in (previous[tag], sub_id) for tag, value in current.items()):
                raise SubscriptionChanged("Subscription changed")
        link = self.sub_url + sub_id
        if set(current.values()) == {sub_id}:
            return link

        def verify():
            found = self._vless().get(tag)
            if found and found["email"] == v["email"] and found["client"]["id"] == v["client"]["id"] \
                    and set(found["tags"]) == set(v["tags"]) \
                    and all(c.get("subId") == sub_id for c in found["copies"]):
                return link
            return None

        return self._write_verified(f"/clients/update/{v['email']}", {**v["client"], "subId": sub_id}, verify)

    def vless_links(self, inbound_id, label):
        """[(transport, vless:// link)] for the person's client, one per inbound, in vless_tags order."""
        tag = self.get(inbound_id).get("tag", "")
        v = self._vless().get(tag)
        if not v:
            return []
        return self._links(v, label)

    def _links(self, v, label):
        uid, out = v["client"]["id"], []
        ibs = {i["tag"]: i for i in self.inbounds()}
        for t in self.vless_tags:
            i = ibs.get(t)
            if not i or t not in v["tags"]:
                continue
            st = js(i.get("streamSettings"))
            rs = st.get("realitySettings") or {}
            net = st.get("network", "tcp")
            if net == "raw":
                net = "tcp"
            q = {"type": net, "encryption": "none", "security": "reality", "pbk": rs["settings"]["publicKey"],
                 "fp": rs["settings"].get("fingerprint", "chrome"), "sni": rs["serverNames"][0],
                 "sid": rs["shortIds"][0], "spx": "/"}
            if net == "tcp":
                q["flow"] = VISION
            elif net == "xhttp":
                x = st.get("xhttpSettings") or {}
                q.update({"path": x.get("path", "/"), "mode": x.get("mode", "auto")})
            kind = {"tcp": "TCP", "xhttp": "XHTTP"}.get(net, net)
            out.append((kind, f"vless://{uid}@{self.endpoint_host}:{i['port']}?{urllib.parse.urlencode(q)}"
                              f"#{urllib.parse.quote(f'{label} · {kind}')}"))
        return out

    # --- handing out ---------------------------------------------------------------------
    def conf(self, ib, email, label=None):
        """The .conf for one device, in the same shape the panel itself produces. label: the name in
        its comment (default: the remark; the bot passes the name without its tags)."""
        s = js(ib["settings"]) if isinstance(ib["settings"], str) else ib["settings"]
        c = next(c for c in s["clients"] if c.get("email") == email)
        lines = ["[Interface]", f"PrivateKey = {c['privateKey']}", f"Address = {', '.join(c['allowedIPs'])}",
                 f"DNS = {self.dns}", f"MTU = {s.get('mtu') or WG_MTU}", "", f"# {label or ib.get('remark', '')}", "[Peer]", f"PublicKey = {wg_pub(s['secretKey'])}",
                 "AllowedIPs = 0.0.0.0/0, ::/0", f"Endpoint = {self.endpoint_host}:{ib['port']}"]
        if c.get("preSharedKey"):
            lines.append(f"PresharedKey = {c['preSharedKey']}")
        if c.get("keepAlive"):
            lines.append(f"PersistentKeepalive = {c['keepAlive']}")
        return "\n".join(lines) + "\n"


class DirectPanel(Panel):
    """One shared VLESS TCP inbound. The bot owns only clients it explicitly marked."""
    direct_only = True
    prefix = "bot-vless:"

    def _inbound(self, rows=None):
        if len(self.vless_tags) != 1:
            raise RuntimeError("Expected one direct VLESS tag")
        matches = [i for i in (self.inbounds() if rows is None else rows) if i.get("tag") == self.vless_tags[0]
                   and i["protocol"] == "vless"]
        if len(matches) != 1:
            raise RuntimeError("Direct VLESS inbound unavailable")
        ib = matches[0]
        if ib.get("port") != 8443:
            raise RuntimeError("Unexpected direct VLESS port")
        st = js(ib["streamSettings"])
        if st.get("network") not in ("tcp", "raw") or st.get("security") != "reality":
            raise RuntimeError("Direct VLESS TCP/REALITY inbound unavailable")
        return ib

    def direct_users(self, rows=None):
        ib = self._inbound(rows)
        stats = {s["email"]: s for s in ib.get("clientStats") or []}
        users = []
        for c in js(ib["settings"]).get("clients", []):
            comment = c.get("comment") or ""
            match = re.fullmatch(r"bot-vless-([0-9a-f]{16})", c.get("email", ""))
            if not match or not comment.startswith(self.prefix):
                continue
            usage = stats.get(c["email"], {})
            up, down = usage.get("up", 0), usage.get("down", 0)
            users.append({"id": int(match[1], 16), "remark": comment[len(self.prefix):],
                          "port": ib["port"], "enable": c.get("enable", True), "devices": [],
                          "device_traffic": {}, "up": up, "down": down, "direct": True,
                          "vless": {"client": c, "email": c["email"], "tags": [ib["tag"]], "traffic": up + down}})
        return sorted(users, key=lambda u: u["remark"].lower())

    def _direct_user(self, uid, rows=None):
        matches = [u for u in self.direct_users(rows) if u["id"] == int(uid)]
        if len(matches) != 1:
            raise RuntimeError("Direct VLESS user unavailable")
        return matches[0]

    def assign_profile(self, uid, expected, remark):
        rows = self.inbounds()
        user = self._direct_user(uid, rows)
        self._check_client_scope(rows, user["vless"])
        client = user["vless"]["client"]
        if client != expected["vless"]["client"]:
            raise RuntimeError("Profile changed")
        updated = {**client, "comment": self.prefix + remark}

        def verify():
            current = self._direct_user(uid)
            if current["remark"] == remark and current["vless"]["client"]["id"] == client["id"]:
                return True

        self._write_verified(f"/clients/update/{client['email']}", updated, verify)

    def create_direct(self, remark, request_id=None):
        if not self.accepting:
            raise RuntimeError("Direct VLESS onboarding unavailable")
        rows = self.inbounds()
        ib = self._inbound(rows)
        if not ib["enable"]:
            raise RuntimeError("Direct VLESS onboarding unavailable")
        suffix = request_id or secrets.token_hex(8)
        uid = int(suffix, 16)
        email = "bot-vless-" + suffix

        def verify(current_rows=None):
            matches = [u for u in self.direct_users(current_rows) if u["id"] == uid]
            if len(matches) > 1 or (matches and matches[0]["remark"] != remark):
                raise RuntimeError("Direct VLESS request identity changed")
            return uid if matches else None

        existing = verify(rows)
        if existing is not None:
            return existing
        self._check_client_scope(rows, {"email": email, "tags": []})
        client = {"id": str(uuid.uuid4()), "email": email, "flow": VISION,
                  "enable": True, "limitIp": 0, "totalGB": 0, "expiryTime": 0, "tgId": 0,
                  "subId": secrets.token_hex(8), "comment": self.prefix + remark}
        return self._write_verified("/clients/add", {"client": client, "inboundIds": [ib["id"]]}, verify)

    def set_enable(self, inbound_id, enable, remark=None):
        rows = self.inbounds()
        v = self._direct_user(inbound_id, rows)["vless"]
        self._check_client_scope(rows, v)
        c = v["client"]
        update = {**c, "enable": enable}
        if remark is not None:
            update["comment"] = self.prefix + remark

        def verify():
            current = self._direct_user(inbound_id)
            if current["enable"] == enable and (remark is None or current["remark"] == remark):
                return True
            return None

        self._write_verified(f"/clients/update/{c['email']}", update, verify)

    def delete_user(self, inbound_id):
        rows = self.inbounds()
        v = self._direct_user(inbound_id, rows)["vless"]
        self._check_client_scope(rows, v)
        c = v["client"]

        def verify():
            if any(x.get("id") == c["id"] or x.get("email") == c["email"]
                   for x in js(self._inbound()["settings"])["clients"]):
                return None
            return True

        self._write_verified(f"/clients/del/{c['email']}", {}, verify)

    def vless_links(self, inbound_id, label):
        return self._links(self._direct_user(inbound_id)["vless"], label)


def qr_png(text):
    """PNG bytes of a QR code (qrencode)."""
    return subprocess.run(["qrencode", "-o", "-", "-t", "PNG", "-s", "6", "-m", "2"], input=text.encode(),
                          capture_output=True, check=True).stdout
