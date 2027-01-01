#!/usr/bin/env python3
"""homelab-reach-bot: the homelab's Telegram bot (ADR 0007 reachability, ADR 0010 users).

  /menu           buttons: ➕ New user, 👥 Users, 🔎 Check a site

  /check <site>   compare the entry's direct path, its user route and the reference host
  /sites          the watched list, from Prometheus
  /help
/check also says whether the site is on Russia's block lists (runetfreedom: ru-blocked =
antifilter community + re:filter; ru-blocked-all = everything known, incl. the registry),
downloaded every 12 hours into the service's state directory.
  /invite         a one-time link (24 h) for a new operator; the owner approves the request
  /operators      operators and pending requests, with Revoke / Approve / Reject

The owner (CHAT_ID) has everything. Operators (bot_access: invited, then approved by the owner)
manage their own clients and have the same VPS operations as the owner. Everyone else gets no reply
at all. Config /etc/homelab-reach-bot.json, secrets in /etc/homelab-reach-bot.env (BOT_TOKEN,
CHAT_ID). Long polling: no open port."""
import html
import json
import os
import socket
import sys
import threading
import uuid
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

with open(os.path.join(os.environ.get("CREDENTIALS_DIRECTORY", "/etc"), "homelab-reach-bot.json")) as config:
    CFG = json.load(config)

# IPv4 first. The old monitoring host had no working IPv6
# route, so trying IPv6 first made every Telegram call wait for its timeout (minutes per reply).
_gai = socket.getaddrinfo
socket.getaddrinfo = lambda *a, **k: sorted(_gai(*a, **k), key=lambda r: r[0] != socket.AF_INET)
sys.path.insert(0, "/usr/local/lib/homelab-bot")
TOKEN, CHAT = os.environ["BOT_TOKEN"], str(os.environ["CHAT_ID"])
API = f"https://api.telegram.org/bot{TOKEN}"
STATE = os.environ.get("STATE_DIRECTORY", "/var/lib/homelab-reach-bot")
LISTS = {"ru-blocked": "https://github.com/runetfreedom/russia-blocked-geosite/releases/latest/download/ru-blocked.txt",
         "ru-blocked-all": "https://github.com/runetfreedom/russia-blocked-geosite/releases/latest/download/ru-blocked-all.txt"}
_small = {"set": set(), "when": 0}       # ru-blocked kept in memory (~73k names); the big one is scanned on disk
STAGE = {"ok": "opens", "refused": "the site refuses this address (HTTP 403/451, e.g. a country block)",
         "dns": "name does not resolve", "tcp": "no connection",
         "tls": "connects, but TLS stalls (typical block by name)", "http": "no answer after TLS (throttled?)",
         "error": "check failed"}


def get(url, timeout=45):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def tg(method, **params):
    data = urllib.parse.urlencode(params).encode()
    timeout = {"getUpdates": 70, "answerCallbackQuery": 3}.get(method, 10)
    with urllib.request.urlopen(f"{API}/{method}", data=data, timeout=timeout) as r:
        result = json.load(r)
    if not result.get("ok"):
        raise RuntimeError("Telegram request failed")
    return result


def log_failure(stage, error):
    # URLs, exception messages and callback payloads can contain credentials or user data.
    print(f"bot {stage} failed ({type(error).__name__})", flush=True)


_ack_slots = threading.BoundedSemaphore(2)


def acknowledge(query_id):
    try:
        tg("answerCallbackQuery", callback_query_id=query_id)
    except Exception as error:
        log_failure("acknowledgement", error)
    finally:
        _ack_slots.release()


def dispatch_callback(cq, chat, screen, access):
    # Only the spinner is concurrent. Access checks and panel writes stay in update order.
    if _ack_slots.acquire(blocking=False):
        try:
            threading.Thread(target=acknowledge, args=(cq["id"],), daemon=True).start()
        except Exception as error:
            _ack_slots.release()
            log_failure("acknowledgement", error)
    data = cq.get("data", "")
    try:
        if chat == CHAT and data.startswith("acc:"):
            _, action, cid = data.split(":")
            on_access(access, action, cid)
        elif screen:
            if data.startswith("admin:"):
                screen.navigate(data, (cq.get("message") or {}).get("message_id"))
            else:
                screen.on_callback(data)
    except Exception as error:
        deleting = data.startswith("delyes:")
        log_failure("delete" if deleting else "callback", error)
        text = ("Удаление не подтверждено. Проверьте список клиентов перед повтором."
                if deleting else "Запрос не завершён. Проверьте результат перед повтором.")
        say(text, chat=chat, buttons=[[("Клиенты", "users"), ("Меню", "menu")]])


def send_file(method, field, filename, data, **params):
    """Telegram upload (multipart): a .conf document or a QR photo."""
    b = uuid.uuid4().hex
    parts = []
    for k, v in {"chat_id": CHAT, **params}.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                 f'Content-Type: application/octet-stream\r\n\r\n'.encode() + data + b"\r\n")
    body = b"".join(parts) + f"--{b}--\r\n".encode()
    req = urllib.request.Request(f"{API}/{method}", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def make_panels():
    """The panels for the users screens (those with a token in the environment)."""
    if not CFG.get("panels"):
        return {}
    import xui_users
    panels = {}
    for p in CFG["panels"]:
        tok = os.environ.get(f"XUI_TOKEN_{p['key'].upper()}")
        if tok:
            cls = xui_users.DirectPanel if p.get("direct_only") else xui_users.Panel
            panels[p["key"]] = cls(p["key"], p["title"], p["base"], tok, p["endpoint_host"],
                                   int(p["port_lo"]), int(p["port_hi"]), vless_tags=p.get("vless_tags", []),
                                   sub_url=p.get("sub_url", ""), accepting=p.get("accepting") is True and p["key"] != "s2")
    return panels


def say(text, chat=None, buttons=None):
    p = {"chat_id": chat or CHAT, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}
    if buttons:
        p["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row]
                                                             for row in buttons]})
    tg("sendMessage", **p)


def refresh_lists():
    while True:
        for name, url in LISTS.items():
            dst = os.path.join(STATE, name + ".txt")
            try:
                if os.path.exists(dst) and time.time() - os.path.getmtime(dst) < 11 * 3600:
                    continue
                with urllib.request.urlopen(url, timeout=120) as r, open(dst + ".tmp", "wb") as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                if os.path.getsize(dst + ".tmp") > 1000:
                    os.replace(dst + ".tmp", dst)
            except Exception:
                pass
        small = os.path.join(STATE, "ru-blocked.txt")
        if os.path.exists(small) and os.path.getmtime(small) != _small["when"]:
            with open(small) as f:
                _small["set"] = {x.strip() for x in f if x.strip()}
            _small["when"] = os.path.getmtime(small)
        time.sleep(3600)


def listed(site):
    """Which list names the site or one of its parent domains: ru-blocked, ru-blocked-all or None."""
    parts = site.split(".")
    cands = {f"domain:{'.'.join(parts[i:])}" for i in range(len(parts) - 1)} | {f"full:{site}"}
    if cands & _small["set"]:
        return "ru-blocked"
    big = os.path.join(STATE, "ru-blocked-all.txt")
    if os.path.exists(big):
        with open(big) as f:
            if any(x.strip() in cands for x in f):
                return "ru-blocked-all"
    return None if _small["set"] else "unknown"


LIST_TEXT = {"ru-blocked": "📋 On Russia's block list (ru-blocked: community-checked)",
             "ru-blocked-all": "📋 Only on the full block list (ru-blocked-all, incl. the registry)",
             None: "📋 Not on Russia's block lists", "unknown": "📋 Block lists not downloaded yet"}


def line(label, r):
    if not r:
        return f"⚪ {label}: no data"
    mark = "✅" if r["result"] == "ok" else "❌"
    return f"{mark} {label}: {STAGE.get(r['result'], r['result'])}, {r.get('seconds', 0)} s"


def check(site):
    def ask(url):
        try:
            return get(f"{url}/check?site={urllib.parse.quote(site)}")
        except Exception as e:
            return {"error": str(e)[:60]}
    with ThreadPoolExecutor(2) as ex:
        s1, s2 = ex.map(ask, [CFG["agents"]["s1"], CFG["agents"]["s2"]])
    if "error" in s1 and "error" in s2:
        return f"Could not check <b>{site}</b>: {s1['error']}"
    name = s1.get("site") or s2.get("site") or site
    lst = listed(name)
    msk = s1.get("paths", {}).get("direct")
    users = s1.get("paths", {}).get("user")
    lt = s2.get("paths", {}).get("direct")
    ok = lambda r: bool(r) and r["result"] == "ok"
    if ok(users):
        if msk and msk["result"] == "refused":
            verdict = "The site refused the direct request. The user path works."
        elif not ok(msk):
            verdict = "Blocked in Russia; Server 1's users get it through the relay."
        elif lst in ("ru-blocked", "ru-blocked-all"):
            verdict = ("Listed as blocked, yet it opens directly from the Moscow datacenter: home and mobile "
                       "networks may still block or slow it. Server 1's users are fine.")
        else:
            verdict = "Open in Russia; Server 1's users are fine."
    elif users is None:
        verdict = "No user-path check on Server 1 yet."
    elif ok(lt) and msk and msk["result"] == "refused" and users["result"] == "refused":
        verdict = ("The site itself refuses Russian addresses and users reach it from Moscow: "
                   "<b>add it to the relay list</b> to use the exit.")
    elif ok(lt) and not ok(msk):
        verdict = "Blocked in Russia and <b>not on the relay list</b>: add it to Server 1's relay rules."
        if lst is None:
            verdict += " (Not on the block lists yet either: a new or unofficial block.)"
    elif ok(lt) and ok(msk):
        verdict = "Both direct checks passed. Check the entry server's routing for users."
    elif lt and lt["result"] == "dns" and msk and msk["result"] == "dns":
        verdict = "The name does not resolve anywhere: check the spelling."
    else:
        verdict = "The reference check also failed. Check the site and both network paths."
    return "\n".join([f"🔎 <b>{name}</b>", line("Moscow, direct", msk), line("Server 1 users", users),
                      line("Reference server, direct", lt), LIST_TEXT[lst], "", verdict])


def sites():
    q = urllib.parse.quote("homelab_reach_up")
    res = get(f"{CFG['prometheus']}/api/v1/query?query={q}", timeout=10)["data"]["result"]
    table = {}
    entry = CFG.get("entry", "s1-msk")
    reference = CFG.get("reference", "s2-lt")
    columns = {(entry, "direct"): 0, (entry, "user"): 1, (reference, "direct"): 2}
    for x in res:
        m = x["metric"]
        col = columns.get((m.get("host"), m.get("path")))
        if col is not None:
            table.setdefault(m["site"], ["·", "·", "·"])[col] = "✅" if x["value"][1] == "1" else "❌"
    if not table:
        return "No data yet (the agents check every 10 minutes)."
    rows = [f"{''.join(v)}  {s}" for s, v in sorted(table.items())]
    return "Entry · users · reference\n" + "\n".join(rows)


HELP = ("/menu: users and checks (buttons)\n"
        "/check <site>: test the entry, user path and reference server\n"
        "/sites: the watched list\n"
        "/invite: a one-time link for a new operator (24 h)\n/operators: operators and requests\n"
        "/help: this text")


def who(user):
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or "someone"
    return {"name": name[:40], "username": user.get("username")}


def reboot_notice():
    from bot_transport import Transport
    if Transport(CFG).enabled():
        return "Операторам доступна перезагрузка серверов с подтверждением."
    return "Перезагрузка серверов сейчас недоступна."


def operators_screen(access):
    rows, lines = [], []
    for cid, p in access.operators.items():
        lines.append(f"👤 <b>{html.escape(p['name'])}</b>" + (f" (@{html.escape(p['username'])})" if p.get("username") else "") + f", id {cid}")
        rows.append([(f"🚫 Отозвать доступ · {p['name'][:20]}", f"acc:rev:{cid}")])
    for cid, p in access.pending.items():
        lines.append(f"⏳ <b>{html.escape(p['name'])}</b>" + (f" (@{html.escape(p['username'])})" if p.get("username") else "") + f", id {cid} · ждёт подтверждения")
        rows.append([(f"✅ Одобрить · {p['name'][:16]}", f"acc:ok:{cid}"), ("❌ Отклонить", f"acc:no:{cid}")])
    say("\n".join(lines) or "Операторов пока нет. Пригласить через /invite.", buttons=rows or None)


def on_access(access, action, cid):
    """The owner's answers to join requests, and revocations."""
    if action == "ok":
        p = access.approve(cid)
        if p:
            say(f"✅ <b>{html.escape(p['name'])}</b> теперь может управлять своими клиентами. {reboot_notice()}")
            say(f"✅ Доступ открыт. Нажмите /menu для управления профилями. {reboot_notice()}", chat=cid)
        else:
            say("Заявка уже закрыта.")
    elif action == "no":
        p = access.reject(cid)
        say(f"❌ Заявка от <b>{html.escape(p['name'])}</b> отклонена." if p else "Заявка уже закрыта.")
    elif action == "rev":
        p = access.revoke(cid)
        say(f"🚫 <b>{html.escape(p['name'])}</b> больше не имеет доступа. Клиенты сохранены и доступны владельцу."
            if p else "Доступ уже отозван.")


def handle(text):
    cmd, _, arg = text.strip().partition(" ")
    cmd = cmd.split("@")[0].lower()
    if cmd == "/check":
        return check(arg.strip()) if arg.strip() else "Usage: /check youtube.com"
    if cmd == "/sites":
        return sites()
    return HELP


def private_sender(message, sender):
    chat = message.get("chat") or {}
    return (chat.get("type") == "private" and isinstance(chat.get("id"), int)
            and chat["id"] > 0 and chat["id"] == (sender or {}).get("id"))


def operations_for(access):
    import bot_admin
    from bot_reboot import Controller
    from bot_transport import Transport
    transport = Transport(CFG)

    def authorized(chat):
        return chat == CHAT or access.is_operator(chat)

    def recipients():
        return {CHAT, *(chat for chat in access.operators if authorized(chat))}

    def notify_one(event, recipient):
        name = bot_admin.initiator_name(event["chat"], CHAT, access)
        say(bot_admin.describe(event, name), chat=recipient)
        return True

    def announce(event):
        for recipient in recipients():
            try:
                notify_one(event, recipient)
            except Exception as error:
                log_failure("reboot notification", error)

    controller = Controller(os.path.join(STATE, "reboots.json"), authorized, transport.targets,
                            transport.probe, transport.reboot, cooldown=max(60, int(CFG.get("cooldown", 1800))),
                            recipients=recipients, notify_one=notify_one, enabled=transport.enabled)
    return controller, announce


def main():
    import bot_access
    import bot_admin
    threading.Thread(target=refresh_lists, daemon=True).start()
    panels = make_panels()
    access = bot_access.Access(os.path.join(STATE, "operators.json"))
    screens = {}
    controller, announce = operations_for(access)

    def ui(chat):
        """The users screens for this chat in its current role, or None (no role)."""
        role = "owner" if chat == CHAT else ("operator" if access.is_operator(chat) else None)
        if not role:
            screens.pop(chat, None)
            return None
        if chat not in screens or screens[chat].role != role:
            screens[chat] = bot_admin.AdminUI(tg, send_file, chat, panels, role, CHAT, access,
                                             controller=controller, announce=announce)
        return screens[chat]

    try:
        me = tg("getMe")["result"]["username"]
        tg("setMyCommands", commands=json.dumps([{"command": "menu", "description": "панель управления"},
                                                 {"command": "check", "description": "проверить сайт"},
                                                 {"command": "sites", "description": "список сайтов"}]))
    except Exception:
        me = None
    offset = 0
    while True:
        try:
            controller.tick()
            upd = tg("getUpdates", offset=offset, timeout=10 if controller.targets else 50)
            for u in upd.get("result", []):
                offset = u["update_id"] + 1
                cq = u.get("callback_query")
                if cq:
                    if not private_sender(cq.get("message") or {}, cq.get("from")):
                        continue
                    chat = str((cq.get("message") or {}).get("chat", {}).get("id"))
                    screen = ui(chat)
                    if chat != CHAT and screen is None:
                        continue                      # strangers get nothing, not even an answer
                    dispatch_callback(cq, chat, screen, access)
                    if chat == CHAT and cq.get("data", "").startswith("acc:rev:"):
                        revoked = cq["data"].split(":")[-1]
                        screens.pop(revoked, None)
                        controller.invalidate(revoked)
                    continue
                msg = u.get("message") or {}
                chat = str(msg.get("chat", {}).get("id"))
                if "text" not in msg or not private_sender(msg, msg.get("from")):
                    continue
                text = msg["text"]
                cmd = text.split()[0].split("@")[0].lower() if text.strip() else ""
                try:
                    if chat == CHAT:
                        screen = ui(chat)
                        if cmd == "/invite":
                            code = access.new_invite()
                            say(f"Одноразовая ссылка на 24 часа. После одобрения оператор сможет управлять своими клиентами. {reboot_notice()}\nhttps://t.me/{me}?start={code}\n\n"
                                "Передайте ссылку лично. Затем подтвердите заявку."
                                if me else "Не удалось получить имя бота. Попробуйте позже.")
                        elif cmd == "/operators":
                            operators_screen(access)
                        elif screen and cmd in ("/menu", "/start"):
                            screen.menu()
                        elif screen and screen.pending() and not text.startswith("/"):
                            screen.on_text(text)
                        else:
                            say(handle(text))
                    elif access.is_operator(chat):
                        screen = ui(chat)
                        if screen and screen.pending() and not text.startswith("/"):
                            screen.on_text(text)
                        elif screen:
                            screen.menu()
                    elif cmd == "/start" and len(text.split()) == 2:
                        if access.use_invite(text.split()[1], chat, who(msg.get("from") or {})):
                            say("Заявка отправлена. Бот сообщит, когда доступ откроется.", chat=chat)
                            p = access.pending[chat]
                            try:
                                say(f"🔔 <b>{html.escape(p['name'])}</b>"
                                    + (f" (@{html.escape(p['username'])})" if p.get("username") else "")
                                    + f", id {chat} запрашивает доступ к своим клиентам и перезагрузке всех доступных серверов.",
                                    buttons=[[("✅ Одобрить", f"acc:ok:{chat}"), ("❌ Отклонить", f"acc:no:{chat}")]])
                            except Exception as e:
                                log_failure("join notification", e)
                    # anyone else: no reply at all
                except Exception as e:
                    # Errors go only to the owner and operators; a stranger never hears from the bot.
                    if chat == CHAT or access.is_operator(chat):
                        log_failure("message", e)
                        say("Не удалось завершить запрос. Проверьте результат через /menu.", chat=chat)
                    else:
                        log_failure("message", e)
        except Exception as error:
            log_failure("update loop", error)
            time.sleep(10)


if __name__ == "__main__":
    main()
