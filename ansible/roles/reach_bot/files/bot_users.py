"""bot_users: the Telegram screens for managing WireGuard users (ADR 0010), for two roles.

Owner (the vault's chat id): everything, on every user.
  /menu        ➕ New user · 👥 Users · 📊 Stats · 🔎 Check a site
  Users        everyone, with traffic and devices; per user: 📱 Add device · 🔁 Send config ·
               🔗 VLESS · ⏸ Disable / ▶️ Enable · 🗑 Delete (asks first); a user an operator marked
               shows ✅ Confirm delete · ↩️ Restore
Operator (invited, approved by the owner; bot_access):
  /menu        ➕ New user · 👥 My users · 📊 Stats
  My users     only users this operator created and has not marked; per user: 📱 Add device ·
               🔁 Send config · 🔗 VLESS · ⏸ / ▶️ · 🏷 Mark for deletion (disables at once; the owner
               confirms or restores). An operator never deletes.

Ownership and marks live in the panel itself, in the inbound's remark ("Anna #op<chat id>",
"[del] Anna #op<chat id>"), so they survive restarts and backups and show in the 3x-ui UI.
Every operator action is checked again against the panel (button data can be forged by a
modified client), and reported to the owner.

🔗 VLESS: the person's one VLESS client on the server (made on the first press, links resent on
the next ones), as direct vless:// links + QR codes, one per transport. It follows the person:
disable, mark, restore and delete act on it too (xui_users.Panel)."""
import html
import json
import re
import unicodedata

import xui_users as X

MARK = "[del] "
TAG = re.compile(r"\s*#op(\d+)$")
OWNER_ONLY = {"del", "delyes", "restore"}


def kb(rows):
    return json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]})


def gb(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{n / 1e6:.0f} MB"


def parse(remark):
    """remark -> (name, operator chat id or None, marked)."""
    r = remark or ""
    marked = r.startswith(MARK)
    if marked:
        r = r[len(MARK):]
    m = TAG.search(r)
    return TAG.sub("", r), (m.group(1) if m else None), marked


def make(name, op=None, marked=False):
    return (MARK if marked else "") + name + (f" #op{op}" if op else "")


NAME_PUNCT = set(" -_.()'")


def clean_name(text):
    """A user or device name typed in Telegram, by allow-list: letters of any alphabet, digits,
    spaces and - _ . ( ) '. Everything else goes: control and invisible characters (zero-width,
    text-direction overrides), HTML, and the tag look-alikes # [ ]. NFKC first, so look-alike
    forms (full-width letters) become plain ones. At most 40 characters."""
    t = unicodedata.normalize("NFKC", text or "")
    t = "".join(ch for ch in t if ch.isalnum() or ch in NAME_PUNCT)
    return re.sub(r"\s+", " ", t).strip()[:40].strip()


def h(text):
    """Any name shown in an HTML message: escaped, so & < > in a remark (also ones typed by hand in
    the panel) cannot break the message."""
    return html.escape(str(text), quote=False)


class UsersUI:
    def __init__(self, tg, send_file, chat, panels, role="owner", owner=None, access=None):
        self.tg, self.send_file, self.chat, self.panels = tg, send_file, str(chat), panels   # panels: key -> X.Panel
        self.role, self.owner, self.access = role, str(owner or chat), access
        self.state = {}

    @property
    def is_owner(self):
        return self.role == "owner"

    # --- helpers ---------------------------------------------------------------------------
    def say(self, text, buttons=None, force_reply=False, chat=None):
        p = {"chat_id": chat or self.chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}
        if buttons:
            p["reply_markup"] = kb(buttons)
        elif force_reply:
            p["reply_markup"] = json.dumps({"force_reply": True})
        self.tg("sendMessage", **p)

    def tell_owner(self, text, buttons=None):
        """Operators' actions, reported to the owner (the audit trail)."""
        if not self.is_owner:
            try:
                self.say(f"👤 <b>{h(self.access.name(self.chat))}</b>: {text}", buttons, chat=self.owner)
            except Exception as e:   # the operator's action is done; a lost report must not look like a failure
                print(f"report to owner failed: {e}", flush=True)

    def send_conf(self, panel, ib, client):
        label = parse(ib.get("remark", ""))[0] or "user"
        conf = panel.conf(ib, client["email"], label=label)
        name = re.sub(r"[^A-Za-z0-9_-]+", "_", label)[:24].strip("_") or "user"
        dev = client["email"].rsplit("-", 1)[-1]
        self.send_file("sendDocument", "document", f"{name}-{dev}.conf", conf.encode(), chat_id=self.chat,
                       caption=f"{label} · {dev} · {panel.title}\nWireSock or WireGuard: import this file.")
        self.send_file("sendPhoto", "photo", "qr.png", X.qr_png(conf), chat_id=self.chat,
                       caption="Phone: WireGuard app → + → Scan from QR code.")

    def send_vless(self, panel, u):
        label = u["name"] or "user"
        links = panel.vless_links(u["id"], label)
        if not links:
            return self.say("No VLESS links for this user.")
        self.say(f"🔗 <b>{h(label)}</b> · VLESS · {panel.title}\n"
                 "Apps: v2rayNG, Hiddify, Happ, Streisand. Copy a link and import it from the clipboard, "
                 "or scan its QR code. Use TCP first; XHTTP when TCP does not connect.")
        for kind, link in links:
            self.say(f"<b>{kind}</b>\n<code>{h(link)}</code>")
            self.send_file("sendPhoto", "photo", "qr.png", X.qr_png(link), chat_id=self.chat,
                           caption=f"{label} · VLESS {kind} · {panel.title}")
        self.send_sub(panel, u)

    def send_sub(self, panel, u, new=False):
        """The subscription link (ADR 0015): one URL that keeps the app's profiles up to date. It
        answers only through the VPN itself, so it comes after the direct links."""
        link = panel.sub_link(u["id"])
        if not link:
            return None
        label = u["name"] or "user"
        self.say(f"{'🔄 New' if new else '📥'} <b>subscription</b> · {h(label)} · {panel.title}\n<code>{h(link)}</code>\n"
                 "1. Connect with a link above first. 2. Add this as a subscription in the same app. "
                 "3. Turn on <i>update through proxy</i> (or similar): the link works only inside the VPN."
                 + ("\nThe old subscription link no longer works." if new else ""),
                 [[("🔄 New subscription link", f"vsnew:{panel.key}:{u['id']}")]])
        return self.send_file("sendPhoto", "photo", "qr.png", X.qr_png(link), chat_id=self.chat,
                              caption=f"{label} · subscription · {panel.title}")

    def users(self, key):
        """This chat's users on one panel, with name/operator/marked parsed from the remark."""
        out = []
        for u in self.panels[key].wg_users():
            u["name"], u["op"], u["marked"] = parse(u["remark"])
            if self.is_owner or (u["op"] == self.chat and not u["marked"]):
                out.append(u)
        return out

    def user(self, key, iid):
        """One user, only if this chat may act on it (checked against the panel, every time)."""
        u = next((x for x in self.users(key) if x["id"] == int(iid)), None)
        if u is None:
            raise RuntimeError("no such user")
        return u

    def op_label(self, op):
        return f" · {self.access.name(op)}" if op and self.access else ""   # button text: not HTML

    # --- entry points ----------------------------------------------------------------------
    def menu(self):
        self.state.pop(self.chat, None)
        if self.is_owner:
            return self.say("Homelab", [[("➕ New user", "new"), ("👥 Users", "users")],
                                        [("📊 Stats", "stats"), ("🔎 Check a site", "checkhelp")]])
        self.say("VPN profiles", [[("➕ New user", "new"), ("👥 My users", "users")], [("📊 Stats", "stats")]])

    def pending(self):
        return self.chat in self.state

    def on_text(self, text):
        st = self.state.pop(self.chat, None)
        name = clean_name(text)
        if not st or not name:
            return self.menu()
        if st[0] == "name":
            self.state[self.chat] = ("server", name)
            self.say(f"Where should <b>{h(name)}</b> connect?",
                     [[(p.title, f"srv:{k}") for k, p in self.panels.items()], [("Cancel", "menu")]])
        elif st[0] == "device":
            _, key, iid = st
            u = self.user(key, iid)
            p = self.panels[key]
            ib, client = p.add_device(iid, name)
            self.say(f"📱 Device <b>{h(name)}</b> added.")
            self.send_conf(p, ib, client)
            self.tell_owner(f"added device <b>{h(name)}</b> to <b>{h(u['name'])}</b> ({p.title}).")

    def on_callback(self, data):
        cmd, *a = data.split(":")
        if cmd in OWNER_ONLY and not self.is_owner:
            return self.menu()
        if cmd == "menu":
            return self.menu()
        if cmd == "checkhelp" and self.is_owner:
            return self.say("Send <code>/check site.com</code>: it is tested from Moscow, for Server 1's users, and from the Netherlands.")
        if cmd == "new":
            self.state[self.chat] = ("name",)
            return self.say("Name of the new user (it becomes the inbound's remark in the panel):", force_reply=True)
        if cmd == "srv":
            st = self.state.pop(self.chat, None)
            if not st or st[0] != "server" or a[0] not in self.panels:
                return self.menu()
            p = self.panels[a[0]]
            ib, client = p.create_user(st[1], remark=make(st[1], None if self.is_owner else self.chat))
            self.say(f"➕ <b>{h(st[1])}</b> created on {p.title} (port {ib['port']}).")
            self.send_conf(p, ib, client)
            return self.tell_owner(f"created <b>{h(st[1])}</b> on {p.title}.")
        if cmd == "users":
            rows, lines = [], []
            for key, p in self.panels.items():
                us = self.users(key)
                lines.append(f"<b>{p.title}</b>: {len(us)} users")
                rows += [[(f"{'🗑 ' if u['marked'] else ('⏸ ' if not u['enable'] else '')}{u['name'][:20]}"
                           f"{self.op_label(u['op']) if self.is_owner else ''} · {gb(u['up'] + u['down'])} · {len(u['devices'])}📱",
                           f"u:{key}:{u['id']}")] for u in us]
            return self.say("\n".join(lines), rows + [[("« Menu", "menu")]])
        if cmd == "stats":
            out = []
            for key, p in self.panels.items():
                us = self.users(key)
                if not us:
                    continue
                out.append(f"<b>{p.title}</b>")
                for u in us:
                    state = "marked" if u["marked"] else ("on" if u["enable"] else "off")
                    out.append(f"• <b>{h(u['name'])}</b>{h(self.op_label(u['op'])) if self.is_owner else ''}: "
                               f"{gb(u['up'] + u['down'])} ({state})")
                    out += [f"   {h(d.rsplit('-', 1)[-1])}: {gb(u['device_traffic'].get(d, 0))}" for d in u["devices"]]
                    if u.get("vless"):
                        out.append(f"   vless: {gb(u['vless']['traffic'])}")
            return self.say("\n".join(out) or "No users yet.", [[("« Menu", "menu")]])
        if cmd == "u":
            key, iid = a[0], int(a[1])
            p = self.panels[key]
            u = self.user(key, iid)
            devs = "\n".join(f"• {h(d.rsplit('-', 1)[-1])}" for d in u["devices"])
            head = (f"<b>{h(u['name'])}</b>{h(self.op_label(u['op'])) if self.is_owner else ''} · {p.title} · port {u['port']}\n"
                    f"{gb(u['up'] + u['down'])} total · "
                    f"{'marked for deletion (disabled)' if u['marked'] else ('enabled' if u['enable'] else 'disabled')}\n"
                    f"Devices:\n{devs}")
            if p.vless_tags:
                v = u.get("vless")
                head += f"\nVLESS: {gb(v['traffic']) if v else 'not made yet'}"
            if u["marked"]:
                return self.say(head, [[("✅ Confirm delete", f"delyes:{key}:{iid}"), ("↩️ Restore", f"restore:{key}:{iid}")],
                                       [("« Users", "users")]])
            last = ("🗑 Delete", f"del:{key}:{iid}") if self.is_owner else ("🏷 Mark for deletion", f"mark:{key}:{iid}")
            vrow = [[("🔗 VLESS", f"vl:{key}:{iid}")]] if p.vless_tags else []
            return self.say(head, [[("📱 Add device", f"dev:{key}:{iid}"), ("🔁 Send config", f"send:{key}:{iid}")]] + vrow +
                                  [[("▶️ Enable" if not u["enable"] else "⏸ Disable",
                                     f"{'ena' if not u['enable'] else 'dis'}:{key}:{iid}"), last],
                                   [("« Users", "users")]])
        if cmd == "vl":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)   # ownership checked against the panel: a forged button stops here
            p = self.panels[key]
            if u["marked"] or not p.vless_tags:
                return self.on_callback(f"u:{key}:{iid}")
            if not u.get("vless"):
                p.create_vless(iid, u["name"] or "user")
                self.say(f"🔗 VLESS made for <b>{h(u['name'])}</b>.")
                self.tell_owner(f"made VLESS for <b>{h(u['name'])}</b> ({p.title}).")
            return self.send_vless(p, u)
        if cmd == "vsnew":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)   # ownership checked against the panel: a forged button stops here
            p = self.panels[key]
            if u["marked"] or not u.get("vless") or not p.sub_url:
                return self.on_callback(f"u:{key}:{iid}")
            p.new_sub(iid)
            self.tell_owner(f"new subscription link for <b>{h(u['name'])}</b> ({p.title}).")
            return self.send_sub(p, u, new=True)
        if cmd == "dev":
            self.user(a[0], a[1])
            self.state[self.chat] = ("device", a[0], int(a[1]))
            return self.say("Name of the device (e.g. phone, laptop):", force_reply=True)
        if cmd == "send":
            key, iid = a[0], int(a[1])
            self.user(key, iid)
            p = self.panels[key]
            ib = p.get(iid)
            clients = X.js(ib["settings"]).get("clients", [])
            if len(a) > 2:
                return self.send_conf(p, ib, clients[int(a[2])])
            if len(clients) == 1:
                return self.send_conf(p, ib, clients[0])
            return self.say("Which device?", [[(c["email"].rsplit("-", 1)[-1], f"send:{key}:{iid}:{i}")] for i, c in enumerate(clients)])
        if cmd in ("dis", "ena"):
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            if u["marked"]:
                return self.on_callback(f"u:{key}:{iid}")
            self.panels[key].set_enable(iid, cmd == "ena")
            self.tell_owner(f"{'enabled' if cmd == 'ena' else 'disabled'} <b>{h(u['name'])}</b>.")
            return self.on_callback(f"u:{key}:{iid}")
        if cmd == "mark":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            return self.say(f"Mark <b>{h(u['name'])}</b> for deletion? Its {len(u['devices'])} device(s) stop working now; "
                            "the owner deletes it or restores it.",
                            [[(f"🏷 Yes, mark {u['name'][:20]}", f"markyes:{key}:{iid}"), ("Cancel", f"u:{key}:{iid}")]])
        if cmd == "markyes":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            self.panels[key].set_enable(iid, False, remark=make(u["name"], u["op"], marked=True))
            self.say(f"🏷 <b>{h(u['name'])}</b> marked for deletion and disabled.")
            self.tell_owner(f"marked <b>{h(u['name'])}</b> ({self.panels[key].title}) for deletion; it is disabled.",
                            [[("✅ Confirm delete", f"delyes:{key}:{iid}"), ("↩️ Restore", f"restore:{key}:{iid}")]])
            return self.on_callback("users")
        if cmd == "restore":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            self.panels[key].set_enable(iid, True, remark=make(u["name"], u["op"], marked=False))
            self.say(f"↩️ <b>{h(u['name'])}</b> restored and enabled.")
            if u["op"] and self.access and self.access.is_operator(u["op"]):
                self.say(f"↩️ <b>{h(u['name'])}</b> was restored by the owner.", chat=u["op"])
            return self.on_callback(f"u:{key}:{iid}")
        if cmd == "del":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            return self.say(f"Delete <b>{h(u['name'])}</b> and all {len(u['devices'])} device(s)? Their configs stop working.",
                            [[(f"🗑 Yes, delete {u['name'][:20]}", f"delyes:{key}:{iid}"), ("Cancel", f"u:{key}:{iid}")]])
        if cmd == "delyes":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            self.panels[key].delete_user(iid)
            self.say(f"🗑 <b>{h(u['name'])}</b> deleted.")
            if u["op"] and self.access and self.access.is_operator(u["op"]):
                self.say(f"🗑 <b>{h(u['name'])}</b> was deleted by the owner.", chat=u["op"])
            return self.on_callback("users")
        return self.menu()
