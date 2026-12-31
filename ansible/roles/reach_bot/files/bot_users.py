"""bot_users: the Telegram screens for managing WireGuard users (ADR 0010), for two roles.

Owner (the vault's chat id): everything, on every user.
  /menu        ➕ New user · 👥 Users · 📊 Stats · 🔎 Check a site
  Users        everyone, with traffic and devices; per user: 📱 Add device · 🔁 Send config ·
               🔗 VLESS · ⏸ Disable / ▶️ Enable · 🗑 Delete (asks first); a user an operator marked
               shows Review deletion · Restore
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
import secrets
import time
import unicodedata

import xui_users as X

MARK = "[del] "
TAG = re.compile(r"\s*#op(\d+)$")
OWNER_ONLY = {"assign", "pick", "give", "del", "delyes", "delcancel", "restore"}
PROVISION_TTL = 600


def kb(rows):
    return json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]})


def gb(n):
    return f"{n / 1e9:.1f} ГБ" if n >= 1e8 else f"{n / 1e6:.0f} МБ"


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


def access_mismatch(user):
    """Describe the actual protocol states when they disagree or a marked account is active."""
    if user.get("direct"):
        return "VLESS: включён" if user["marked"] and user["enable"] else ""
    wg_enabled = user["enable"]
    vless = user.get("vless") or {}
    copies = {c.get("enable", True) for c in vless.get("copies", [])}
    if (not copies or copies == {wg_enabled}) and not (user["marked"] and (wg_enabled or True in copies)):
        return ""
    wg_state = "включён" if wg_enabled else "отключён"
    vless_state = ("включён частично" if len(copies) == 2 else
                   "включён" if True in copies else "отключён" if copies else "профиль отсутствует")
    return f"WireGuard: {wg_state}. VLESS: {vless_state}."


class UsersUI:
    def __init__(self, tg, send_file, chat, panels, role="owner", owner=None, access=None):
        self.tg, self.send_file, self.chat, self.panels = tg, send_file, str(chat), panels   # panels: key -> X.Panel
        self.role, self.owner, self.access = role, str(owner or chat), access
        self.assignment = None
        self.state = {}
        self.delete_prompt = None
        self.sub_prompt = None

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
                print(f"owner notification failed ({type(e).__name__})", flush=True)

    def send_conf(self, panel, ib, client):
        label = parse(ib.get("remark", ""))[0] or "user"
        conf = panel.conf(ib, client["email"], label=label)
        name = re.sub(r"[^A-Za-z0-9_-]+", "_", label)[:24].strip("_") or "user"
        dev = client["email"].rsplit("-", 1)[-1]
        self.send_file("sendDocument", "document", f"{name}-{dev}.conf", conf.encode(), chat_id=self.chat,
                       caption=f"{label} · {dev} · {panel.title}\nИмпортируйте этот файл в WireSock или WireGuard.")
        self.send_file("sendPhoto", "photo", "qr.png", X.qr_png(conf), chat_id=self.chat,
                       caption="В WireGuard на телефоне нажмите «+», затем «Сканировать QR-код».")

    def send_vless(self, panel, u):
        label = u["name"] or "user"
        links = panel.vless_links(u["id"], label)
        if not links:
            return self.say("У этого пользователя нет ссылок VLESS.")
        self.say(f"🔗 <b>{h(label)}</b> · VLESS · {panel.title}\n"
                 "Приложения: v2rayNG, Hiddify, Happ, Streisand. Импортируйте ссылку из буфера обмена "
                 "или отсканируйте QR-код. Сначала попробуйте TCP. Если он не подключается, используйте XHTTP.")
        for kind, link in links:
            self.say(f"<b>{kind}</b>\n<code>{h(link)}</code>")
            self.send_file("sendPhoto", "photo", "qr.png", X.qr_png(link), chat_id=self.chat,
                           caption=f"{label} · VLESS {kind} · {panel.title}")
        if panel.sub_url and not panel.direct_only:
            self.send_sub(panel, u)

    def send_sub(self, panel, u, new=False):
        """The subscription link (ADR 0015): one URL that keeps the app's profiles up to date. It
        answers only through the VPN itself, so it comes after the direct links."""
        link, state = panel.subscription(u["id"])
        if not link:
            return None
        label = u["name"] or "user"
        now = time.monotonic()
        prompt = self.sub_prompt
        if not prompt or prompt[:2] != (panel.key, u["id"]) or now >= prompt[3]:
            prompt = (panel.key, u["id"], secrets.token_hex(8), now + PROVISION_TTL, state, secrets.token_hex(8))
            self.sub_prompt = prompt
        buttons = [[("🔄 Новая ссылка подписки", f"vsnew:{panel.key}:{u['id']}:{prompt[2]}")]]
        if len({value for _, value in state[2]}) > 1:
            return self.say("Профили VLESS используют разные ссылки подписки. Обновите подписку, чтобы получить одну ссылку.",
                            buttons)
        title = "🔄 <b>Новая ссылка подписки</b>" if new else "📥 <b>Подписка</b>"
        self.say(f"{title} · {h(label)} · {panel.title}\n<code>{h(link)}</code>\n"
                 "1. Подключитесь по одной из ссылок выше. 2. Добавьте эту подписку в том же приложении. "
                 "3. Включите <i>обновление через прокси</i> или аналогичную настройку. Ссылка работает только через VPN."
                 + ("\nПрежняя ссылка подписки больше не работает." if new else ""),
                 buttons)
        return self.send_file("sendPhoto", "photo", "qr.png", X.qr_png(link), chat_id=self.chat,
                              caption=f"{label} · подписка · {panel.title}")

    def users(self, key):
        """Parse ownership from the inbound remark or the direct VLESS client comment."""
        out = []
        panel = self.panels[key]
        for u in (panel.direct_users() if panel.direct_only else panel.wg_users()):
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
        self.assignment = None
        self.delete_prompt = None
        self.sub_prompt = None
        self.state.pop(self.chat, None)
        if self.is_owner:
            return self.say("Homelab", [[("➕ Новый пользователь", "new"), ("👥 Пользователи", "users")],
                                        [("📊 Статистика", "stats"), ("🔎 Проверить сайт", "checkhelp")]])
        self.say("Профили VPN", [[("➕ Новый пользователь", "new"), ("👥 Мои пользователи", "users")], [("📊 Статистика", "stats")]])

    def pending(self):
        return self.chat in self.state

    def on_text(self, text):
        st = self.state.pop(self.chat, None)
        name = clean_name(text)
        if not st or not name:
            return self.menu()
        if st[0] == "name":
            token = secrets.token_hex(8)
            choices = [[(p.title + (" · только VLESS" if p.direct_only else " · WireGuard"), f"srv:{k}:{token}")]
                       for k, p in self.panels.items() if p.accepting]
            if not choices:
                return self.say("Сейчас нет серверов, на которых можно создать профиль.", [[("Меню", "menu")]])
            self.state[self.chat] = ("server", name, token, time.monotonic() + PROVISION_TTL, None)
            self.say(f"К какому серверу будет подключаться <b>{h(name)}</b>?",
                     choices + [[("Отмена", "menu")]])
        elif st[0] == "device":
            _, key, iid, token, expires = st
            if time.monotonic() < expires:
                return self.add_device(key, iid, name, token, expires)

    def add_device(self, key, iid, name, token, expires):
        u = self.user(key, iid)
        p = self.panels[key]
        if not p.accepting or p.direct_only or u["marked"]:
            return self.on_callback(f"u:{key}:{iid}")
        try:
            ib, client = p.add_device(iid, name, request_id=token)
        except X.PANEL_ERRORS:
            self.state[self.chat] = ("device_retry", key, iid, name, token, expires)
            return self.say("Не удалось подтвердить добавление устройства. Повторите запрос или откройте профиль.",
                            [[("Повторить", f"devretry:{token}"), ("Открыть профиль", f"u:{key}:{iid}")]])
        self.tell_owner(f"устройство <b>{h(name)}</b> добавлено в профиль <b>{h(u['name'])}</b> ({p.title}).")
        self.say(f"📱 Устройство <b>{h(name)}</b> добавлено.")
        return self.send_conf(p, ib, client)

    def change_access(self, key, u, enable, command, remark=None):
        try:
            self.panels[key].set_enable(u["id"], enable, remark=remark)
        except X.PANEL_ERRORS:
            self.say("Не удалось подтвердить изменение доступа. Проверьте состояние профиля или повторите действие.",
                     [[("Повторить", f"{command}:{key}:{u['id']}"), ("Открыть профиль", f"u:{key}:{u['id']}")]])
            return False
        return True

    def assign(self, cmd, args):
        """Bind one owner confirmation to a profile snapshot and a specific operator."""
        prompt, self.assignment = self.assignment, None
        expired = "Назначение отменено. Откройте карточку клиента заново."
        if not self.access or not self.access.available:
            return self.say("Список администраторов недоступен.")
        if cmd == "assign":
            self.delete_prompt = self.sub_prompt = None
            self.state.pop(self.chat, None)
            key, uid = args[0], int(args[1])
            user = self.user(key, uid)
            if user["marked"] or access_mismatch(user):
                return self.say(expired)
            choices = {"pick:" + secrets.token_hex(8): op for op in [None, *self.access.operators]
                       if op != user["op"]}
            if not choices:
                return self.say("Нет других администраторов.")
            self.assignment = (key, uid, deletion_scope(user), time.monotonic() + 120, choices)

            def label(op):
                return f"{self.access.name(op)} · {op}" if op else "Владелец"

            rows = [[(label(op), token)] for token, op in choices.items()]
            return self.say(f"Кому передать профиль «{h(user['name'])}» на {h(self.panels[key].title)}?",
                            rows + [[("Отмена", f"u:{key}:{uid}")]])
        if not prompt or len(args) != 1 or time.monotonic() >= prompt[3]:
            return self.say(expired)
        key, uid, scope, deadline, choices = prompt
        choice = cmd + ":" + args[0]
        if choice not in choices:
            return self.say(expired)
        op = choices[choice]
        user = self.user(key, uid)
        if (deletion_scope(user) != scope or user["marked"] or access_mismatch(user)
                or (op and not self.access.is_operator(op))):
            return self.say(expired)
        card = f"u:{key}:{uid}"
        target = f"{h(self.access.name(op))} · {op}" if op else "Владелец"
        profile = f"{h(user['name'])} · {h(self.panels[key].title)}"
        if cmd == "pick":
            token = secrets.token_hex(8)
            self.assignment = (key, uid, scope, deadline, {"give:" + token: op})
            return self.say(f"{profile} → {target}\nПолучатель сможет просматривать конфиги и управлять "
                            "всеми устройствами профиля. Уже выданные ключи останутся действительными.",
                            [[("Подтвердить передачу", "give:" + token), ("Отмена", card)]])
        remark = make(user["name"], op)
        if parse(remark) != (user["name"], op, False):
            return self.say(expired)
        try:
            self.panels[key].assign_profile(uid, user, remark)
        except X.PANEL_ERRORS:
            return self.say("Не удалось подтвердить передачу. Проверьте карточку клиента.", [[("Открыть", card)]])
        return self.say(f"Профиль передан: {profile} → {target}", [[("Открыть", card)]])

    def on_callback(self, data):
        cmd, *a = data.split(":")
        if cmd in OWNER_ONLY and not self.is_owner:
            return self.menu()
        if cmd in ("assign", "pick", "give"):
            return self.assign(cmd, a)
        self.assignment = None
        if cmd == "menu":
            return self.menu()
        if cmd == "checkhelp" and self.is_owner:
            return self.say("Отправьте <code>/check site.com</code>, чтобы проверить доступ к сайту с входного сервера, через VPN и с контрольного сервера.")
        if cmd == "new":
            if not any(p.accepting for p in self.panels.values()):
                self.state.pop(self.chat, None)
                return self.say("Сейчас нет серверов, на которых можно создать профиль.", [[("Пользователи", "users")]])
            self.state[self.chat] = ("name",)
            return self.say("Какое имя показать в списке пользователей?", force_reply=True)
        if cmd == "srv":
            st = self.state.get(self.chat)
            if not st or st[0] != "server" or len(a) != 2 or a[1] != st[2] \
                    or time.monotonic() >= st[3] or st[4] not in (None, a[0]) or a[0] not in self.panels:
                return self.say("Срок выбора сервера истёк.")
            key, token = a
            p = self.panels[key]
            if not p.accepting:
                return self.say("На этом сервере больше нельзя создавать новые профили.", [[("Выбрать другой", "new")]])
            name = st[1]
            remark = make(name, None if self.is_owner else self.chat)
            self.state[self.chat] = (*st[:4], key)
            try:
                if p.direct_only:
                    uid = p.create_direct(remark, request_id=token)
                else:
                    ib, client = p.create_user(name, remark=remark, request_id=token)
            except X.PANEL_ERRORS:
                return self.say("Не удалось подтвердить создание профиля. Повторите запрос или откройте список пользователей.",
                                [[("Повторить", data), ("Пользователи", "users")]])
            self.state.pop(self.chat, None)
            if p.direct_only:
                self.tell_owner(f"профиль VLESS <b>{h(name)}</b> создан на сервере {h(p.title)}.")
                return self.send_vless(p, self.user(key, uid))
            self.tell_owner(f"профиль <b>{h(name)}</b> создан на сервере {h(p.title)}.")
            self.say(f"➕ Профиль <b>{h(name)}</b> создан на сервере {p.title} (порт {ib['port']}).")
            return self.send_conf(p, ib, client)
        if cmd == "users":
            rows, lines = [], []
            for key, p in self.panels.items():
                try:
                    us = self.users(key)
                except (OSError, RuntimeError, ValueError) as error:
                    print(f"panel list unavailable ({type(error).__name__})", flush=True)
                    lines.append(f"<b>{h(p.title)}</b> · недоступен")
                    continue
                status = "" if p.accepting else " · только действующие профили"
                lines.append(f"<b>{h(p.title)}</b> · профилей: {len(us)}{status}")
                rows += [[(f"{p.title} · {'⚠️ ' if access_mismatch(u) else '🗑 ' if u['marked'] else '⏸ ' if not u['enable'] else ''}{u['name'][:20]}"
                           f"{self.op_label(u['op']) if self.is_owner else ''} · {gb(u['up'] + u['down'])} · "
                           + ("VLESS" if p.direct_only else f"{len(u['devices'])}📱"),
                           f"u:{key}:{u['id']}")] for u in us]
            return self.say("\n".join(lines), rows + [[("Обновить", "users"), ("« Меню", "menu")]])
        if cmd == "stats":
            out = []
            for key, p in self.panels.items():
                us = self.users(key)
                if not us:
                    continue
                out.append(f"<b>{p.title}</b>")
                for u in us:
                    state = access_mismatch(u) or ("к удалению" if u["marked"] else "включён" if u["enable"] else "отключён")
                    out.append(f"• <b>{h(u['name'])}</b>{h(self.op_label(u['op'])) if self.is_owner else ''}: "
                               f"{gb(u['up'] + u['down'])} ({state})")
                    out += [f"   {h(d.rsplit('-', 1)[-1])}: {gb(u['device_traffic'].get(d, 0))}" for d in u["devices"]]
                    if u.get("vless") and not p.direct_only:
                        out.append(f"   VLESS: {gb(u['vless']['traffic'])}")
            return self.say("\n".join(out) or "Пользователей пока нет.", [[("« Меню", "menu")]])
        if cmd == "u":
            key, iid = a[0], int(a[1])
            p = self.panels[key]
            u = self.user(key, iid)
            mismatch = access_mismatch(u)
            if u["marked"]:
                status = "помечен на удаление" if mismatch else "помечен на удаление и отключён"
            else:
                status = "доступ изменён частично" if mismatch else "включён" if u["enable"] else "отключён"
            devs = "\n".join(f"• {h(d.rsplit('-', 1)[-1])}" for d in u["devices"])
            head = (f"<b>{h(u['name'])}</b>{h(self.op_label(u['op'])) if self.is_owner else ''} · {p.title} · порт {u['port']}\n"
                    f"Всего {gb(u['up'] + u['down'])} · {status}\n"
                    + ("VLESS TCP" if p.direct_only else f"Устройства:\n{devs}"))
            if mismatch:
                head += f"\n⚠️ {mismatch}"
            if p.vless_tags and not p.direct_only:
                v = u.get("vless")
                head += f"\nVLESS: {gb(v['traffic']) if v else 'ещё не создан'}"
            if u["marked"]:
                repair = [[("Завершить отключение", f"dis:{key}:{iid}")]] if mismatch else []
                return self.say(head, repair +
                                [[("Проверить перед удалением", f"del:{key}:{iid}"), ("↩️ Восстановить", f"restore:{key}:{iid}")],
                                 [("« Пользователи", "users")]])
            transfer = [[("Назначить администратора", f"assign:{key}:{iid}")]] if self.is_owner and not mismatch else []
            last = ("🗑 Удалить", f"del:{key}:{iid}") if self.is_owner else ("🏷 Пометить на удаление", f"mark:{key}:{iid}")
            if p.direct_only:
                return self.say(head, [[("Повторно отправить VLESS и QR", f"vl:{key}:{iid}")],
                                       [("Отключить" if u["enable"] else "Включить",
                                         f"{'dis' if u['enable'] else 'ena'}:{key}:{iid}"), last]] + transfer + [[("« Пользователи", "users")]])
            if not p.accepting:
                head += "\nНа этом сервере действуют только существующие профили. Добавить профиль или устройство нельзя."
            vrow = [[("🔗 VLESS", f"vl:{key}:{iid}")]] if p.vless_tags and (p.accepting or u.get("vless")) else []
            devices = [("📱 Добавить устройство", f"dev:{key}:{iid}")] if p.accepting else []
            devices.append(("🔁 Отправить конфигурацию", f"send:{key}:{iid}"))
            enable = ("▶️ Включить", f"ena:{key}:{iid}")
            disable = ("⏸ Отключить", f"dis:{key}:{iid}")
            actions = [[enable, disable], [last]] if mismatch else [[disable if u["enable"] else enable, last]]
            return self.say(head, [devices] + vrow + actions + transfer + [[("« Пользователи", "users")]])
        if cmd == "vl":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)   # ownership checked against the panel: a forged button stops here
            p = self.panels[key]
            if u["marked"] or not p.vless_tags:
                return self.on_callback(f"u:{key}:{iid}")
            v = u.get("vless")
            if not v or (p.accepting and not p.direct_only and set(v.get("tags", p.vless_tags)) != set(p.vless_tags)):
                if not p.accepting:
                    return self.on_callback(f"u:{key}:{iid}")
                p.create_vless(iid, u["name"] or "user")
                self.say(f"🔗 Для <b>{h(u['name'])}</b> создан профиль VLESS.")
                self.tell_owner(f"для <b>{h(u['name'])}</b> создан профиль VLESS ({p.title}).")
            return self.send_vless(p, u)
        if cmd == "vsnew":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)   # ownership checked against the panel: a forged button stops here
            p = self.panels[key]
            if p.direct_only or u["marked"] or not u.get("vless") or not p.sub_url:
                return self.on_callback(f"u:{key}:{iid}")
            prompt = self.sub_prompt
            if not prompt or prompt[:2] != (key, iid) or a[2:] != [prompt[2]] or time.monotonic() >= prompt[3]:
                return self.say("Откройте VLESS, чтобы получить действующую ссылку подписки.")
            try:
                p.new_sub(iid, sub_id=prompt[5], expected=prompt[4])
            except X.SubscriptionChanged:
                self.sub_prompt = None
                return self.say("Подписка изменилась. Откройте VLESS, чтобы обновить данные.",
                                [[("VLESS", f"vl:{key}:{iid}")]])
            except X.PANEL_ERRORS:
                return self.say("Не удалось подтвердить обновление подписки. Повторите запрос.",
                                [[("Повторить", data), ("Открыть профиль", f"u:{key}:{iid}")]])
            self.sub_prompt = None
            self.tell_owner(f"обновлена ссылка подписки для <b>{h(u['name'])}</b> ({p.title}).")
            return self.send_sub(p, u, new=True)
        if cmd == "dev":
            u = self.user(a[0], a[1])
            if not self.panels[a[0]].accepting or self.panels[a[0]].direct_only or u["marked"]:
                return self.on_callback(f"u:{a[0]}:{a[1]}")
            self.state[self.chat] = ("device", a[0], int(a[1]), secrets.token_hex(8),
                                     time.monotonic() + PROVISION_TTL)
            return self.say("Введите название устройства, например «Телефон» или «Ноутбук».", force_reply=True)
        if cmd == "devretry":
            st = self.state.get(self.chat)
            if not st or st[0] != "device_retry" or a != [st[4]] or time.monotonic() >= st[5]:
                return self.say("Срок запроса на добавление устройства истёк.")
            self.state.pop(self.chat, None)
            return self.add_device(*st[1:])
        if cmd == "send":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            p = self.panels[key]
            if p.direct_only or u["marked"]:
                return self.on_callback(f"u:{key}:{iid}")
            ib = p.get(iid)
            clients = X.js(ib["settings"]).get("clients", [])
            if len(a) > 2:
                return self.send_conf(p, ib, clients[int(a[2])])
            if len(clients) == 1:
                return self.send_conf(p, ib, clients[0])
            return self.say("Для какого устройства отправить конфигурацию?", [[(c["email"].rsplit("-", 1)[-1], f"send:{key}:{iid}:{i}")] for i, c in enumerate(clients)])
        if cmd in ("dis", "ena"):
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            if u["marked"] and (cmd == "ena" or not access_mismatch(u)):
                return self.on_callback(f"u:{key}:{iid}")
            if not self.change_access(key, u, cmd == "ena", cmd):
                return
            self.tell_owner(f"профиль <b>{h(u['name'])}</b> {'включён' if cmd == 'ena' else 'отключён'}.")
            return self.on_callback(f"u:{key}:{iid}")
        if cmd == "mark":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            return self.say(f"Пометить профиль <b>{h(u['name'])}</b> на удаление? Доступ будет отключён сразу. "
                            "Владелец сможет удалить или восстановить профиль.",
                            [[(f"🏷 Да, пометить {u['name'][:20]}", f"markyes:{key}:{iid}"), ("Отмена", f"u:{key}:{iid}")]])
        if cmd == "markyes":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            if not self.change_access(key, u, False, cmd, remark=make(u["name"], u["op"], marked=True)):
                return
            self.say(f"🏷 Профиль <b>{h(u['name'])}</b> помечен на удаление и отключён.")
            self.tell_owner(f"профиль <b>{h(u['name'])}</b> ({self.panels[key].title}) помечен на удаление и отключён.",
                            [[("Проверить перед удалением", f"del:{key}:{iid}"), ("↩️ Восстановить", f"restore:{key}:{iid}")]])
            return self.on_callback("users")
        if cmd == "restore":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            if not self.change_access(key, u, True, cmd, remark=make(u["name"], u["op"], marked=False)):
                return
            self.say(f"↩️ Профиль <b>{h(u['name'])}</b> восстановлен и включён.")
            if u["op"] and self.access and self.access.is_operator(u["op"]):
                self.say(f"↩️ Владелец восстановил профиль <b>{h(u['name'])}</b>.", chat=u["op"])
            return self.on_callback(f"u:{key}:{iid}")
        if cmd == "del":
            key, iid = a[0], int(a[1])
            u = self.user(key, iid)
            token = secrets.token_hex(8)
            self.delete_prompt = (token, time.monotonic() + 120, key, iid, deletion_scope(u))
            linked = "Связанные профили VLESS тоже будут удалены.\n" if u.get("vless") else ""
            detail = "Прямой профиль VLESS" if u.get("direct") else f"Устройства WireGuard: {len(u['devices'])}\n{linked}"
            return self.say(f"Удалить профиль <b>{h(u['name'])}</b> с сервера <b>{h(self.panels[key].title)}</b>?\n"
                            f"{detail}\n"
                            "Это действие нельзя отменить. Подтвердите удаление в течение 2 минут.",
                            [[("Отмена", f"delcancel:{token}")],
                             [("🗑 Удалить навсегда", f"delyes:{token}")]])
        if cmd in ("delyes", "delcancel"):
            prompt = self.delete_prompt
            if not prompt or a != [prompt[0]] or time.monotonic() >= prompt[1]:
                return self.say("Срок подтверждения истёк. Откройте профиль снова из списка пользователей.",
                                [[("Пользователи", "users")]])
            self.delete_prompt = None
            _, _, key, iid, scope = prompt
            if cmd == "delcancel":
                return self.say("Удаление отменено.", [[("Вернуться к профилю", f"u:{key}:{iid}")]])
            u = self.user(key, iid)
            if deletion_scope(u) != scope:
                return self.say("Профиль изменился. Проверьте его ещё раз перед удалением.", [[("Пользователи", "users")]])
            self.panels[key].delete_user(iid)
            self.say(f"Профиль <b>{h(u['name'])}</b> удалён с сервера {h(self.panels[key].title)}.",
                     [[("Пользователи", "users"), ("Меню", "menu")]])
            if u["op"] and self.access and self.access.is_operator(u["op"]):
                self.say(f"🗑 Владелец удалил профиль <b>{h(u['name'])}</b>.", chat=u["op"])
            return
        return self.menu()


def deletion_scope(user):
    """Traffic changes while a prompt is open. Account and device changes need fresh consent."""
    vless = user.get("vless") or {}
    return (user["remark"], user["port"], user["enable"], user.get("tag"), tuple(sorted(user["devices"])),
            vless.get("email"), (vless.get("client") or {}).get("id"), tuple(sorted(vless.get("tags", []))),
            bool(vless))
