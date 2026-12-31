"""Role and security rules of the bot's users screens (bot_users, bot_access), with a fake panel and
Telegram: python3 ansible/roles/reach_bot/tests/test_roles.py"""
import importlib.util
import sys, os, json, tempfile, types
from pathlib import Path

files_dir = Path(__file__).resolve().parents[1] / "files"
sys.path.insert(0, str(files_dir))
import bot_access as A

spec = importlib.util.spec_from_file_location("roles_test_bot_users", files_dir / "bot_users.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
fake_x = types.ModuleType("xui_users")
fake_x.js = lambda v: v if isinstance(v, dict) else json.loads(v or "{}")
fake_x.qr_png = lambda t: b"png"
fake_x.PANEL_ERRORS = (OSError, RuntimeError, ValueError)
B.X = fake_x

class Panel:
    direct_only = False
    accepting = True
    key, title = "s1", "Server 1"
    vless_tags = ["inbound-8443"]
    sub_url = "http://10.211.7.10/s/"
    def __init__(s): s.ibs = {}; s.n = 0; s.vl = {}
    def wg_users(s):
        return [{"id": i, "remark": ib["remark"], "port": 20000 + i, "enable": ib["enable"], "up": 10, "down": 5,
                 "vless": s.vl.get(i), "devices": [c["email"] for c in ib["settings"]["clients"]], "device_traffic": {}}
                for i, ib in s.ibs.items()]
    def create_vless(s, i, name): s.vl[int(i)] = {"traffic": 0, "name": name}
    def vless_links(s, i, label): return [("TCP", f"vless://uuid@h:8443?type=tcp#{label}")]
    def sub_link(s, i): return s.sub_url + s.vl[int(i)].get("sub", "sub1") if int(i) in s.vl else ""
    def subscription(s, i):
        link = s.sub_link(i)
        return link, ("user", str(i), (("tcp", link.removeprefix(s.sub_url)),)) if link else None
    def new_sub(s, i, sub_id=None, expected=None): s.vl[int(i)]["sub"] = sub_id; return s.sub_link(i)
    def create_user(s, name, remark=None, request_id=None):
        s.n += 1; c = {"email": f"{name.lower()}-ab12-dev1"}
        s.ibs[s.n] = {"id": s.n, "remark": remark or name, "enable": True, "port": 20000 + s.n, "settings": {"clients": [c]}}
        return s.ibs[s.n], c
    def get(s, i): return s.ibs[int(i)]
    def set_enable(s, i, en, remark=None):
        s.ibs[int(i)]["enable"] = en
        if remark is not None: s.ibs[int(i)]["remark"] = remark
    def delete_user(s, i): del s.ibs[int(i)]
    def add_device(s, i, d):
        c = {"email": f"x-ab12-{d}"}; s.ibs[int(i)]["settings"]["clients"].append(c); return s.ibs[int(i)], c
    def conf(s, ib, email, label=None): return f"# {label}\n"

sent = []
buttons = []
def tg(method, **params):
    sent.append((params.get("chat_id"), params.get("text", "")))
    if "inline_keyboard" in params.get("reply_markup", ""):
        buttons.append(json.loads(params["reply_markup"])["inline_keyboard"])

def button(prefix):
    return next(b["callback_data"] for row in buttons[-1] for b in row if b["callback_data"].startswith(prefix))

files = []
send_file = lambda m, f, fn, data, **p: files.append((p["chat_id"], fn, data))
OWNER, OP, OP2 = "100", "200", "300"
acc = A.Access(os.path.join(tempfile.mkdtemp(), "operators.json"))
p = Panel(); panels = {"s1": p}
owner = B.UsersUI(tg, send_file, OWNER, panels, "owner", OWNER, acc)
p.create_user("Mama")                                    # owner's existing user, id 1

# invite flow
code = acc.new_invite()
assert acc.use_invite(code, OP, {"name": "Petr", "username": "petr"})
assert not acc.use_invite(code, OP2, {"name": "Eve"}), "a code must work once"
assert not acc.is_operator(OP), "pending is not an operator"
acc.approve(OP); assert acc.is_operator(OP)
assert A.Access(acc.path).is_operator(OP), "operators survive a restart"
op = B.UsersUI(tg, send_file, OP, panels, "operator", OWNER, acc)

# operator creates a user: tagged in the panel, owner told, config shows the clean name
op.on_callback("new"); op.on_text("Anna"); op.on_callback(button("srv:s1:"))
assert p.ibs[2]["remark"] == "Anna #op200", p.ibs[2]["remark"]
assert files[-2][0] == OP and files[-2][1] == "Anna-dev1.conf" and b"#op" not in files[-2][2]
assert any(c == OWNER and "профиль <b>Anna</b> создан" in t for c, t in sent)

# visibility: operator sees only Anna; owner sees both
assert [u["name"] for u in op.users("s1")] == ["Anna"]
assert len(owner.users("s1")) == 2

# forged callbacks on the owner's user are refused
p.create_vless(1, "Mama")                                # the owner's user has VLESS too
for forged in ("send:s1:1", "dis:s1:1", "mark:s1:1", "markyes:s1:1", "dev:s1:1", "u:s1:1", "vl:s1:1", "vsnew:s1:1"):
    try: op.on_callback(forged); raise SystemExit(f"FORGED ALLOWED: {forged}")
    except RuntimeError: pass
assert p.ibs[1]["enable"] and p.ibs[1]["remark"] == "Mama"
assert p.vl[1] == {"traffic": 0, "name": "Mama"}, "no new subscription link for the owner's user by a forged button"

# VLESS: the operator makes it for his own user once; links and QR go to him; the owner is told
sent.clear(); files.clear()
op.on_callback("vl:s1:2")
assert p.vl[2]["name"] == "Anna"
assert any(c == OP and "vless://" in t for c, t in sent) and any(f[0] == OP and f[1] == "qr.png" for f in files)
assert any(c == OWNER and "для <b>Anna</b> создан профиль VLESS" in t for c, t in sent)
assert any(c == OP and "http://10.211.7.10/s/sub1" in t for c, t in sent), "the subscription link follows the direct links"
# a new subscription link: the old one is cut, the operator gets the new one, the owner is told
sent.clear(); op.on_callback(button("vsnew:s1:2:"))
assert any(c == OP and p.sub_link(2) in t and "больше не работает" in t for c, t in sent)
assert any(c == OWNER and "обновлена ссылка подписки для <b>Anna</b>" in t for c, t in sent)
p.vl[2]["traffic"] = 123; op.on_callback("vl:s1:2")
assert p.vl[2]["traffic"] == 123, "a second press resends, it does not make a new client"
sent.clear(); op.on_callback("u:s1:2")
assert any("VLESS: 0 МБ" in t for c, t in sent), "the user screen shows the VLESS line"
# owner-only commands are refused for the operator
op.on_callback("delyes:s1:2"); op.on_callback("del:s1:2"); op.on_callback("restore:s1:2")
assert 2 in p.ibs, "operator must never delete"

# name sanitising (allow-list): tag look-alikes, HTML, invisible and direction-control characters
assert B.clean_name("Bob #op100 [del]<b>") == "Bob op100 delb"
assert B.clean_name("Мама Таня") == "Мама Таня", "other alphabets stay"
assert B.clean_name("An\u202ena") == "Anna", "right-to-left override removed"
assert B.clean_name("A\u200bn\u200dna") == "Anna", "zero-width characters removed"
assert B.clean_name("Mom & Dad \U0001F600\n\tx") == "Mom Dad x", "& emoji newline tab removed, spaces collapsed"
assert B.clean_name("Ａnna") == "Anna", "full-width look-alike normalised (NFKC)"
assert B.clean_name("O'Brien (laptop)") == "O'Brien (laptop)"
assert B.clean_name("x" * 100) == "x" * 40
assert B.clean_name("\u202e\u200b   ") == "", "nothing left: the bot goes back to the menu"
# a remark typed by hand in the panel with & < > is escaped in HTML messages, not sent raw
sent.clear(); p.create_user("Mom & <Dad>"); owner.on_callback("users"); owner.on_callback(f"u:s1:{p.n}")
assert any("Mom &amp; &lt;Dad&gt;" in t for c, t in sent) and not any("Mom & <Dad>" in t for c, t in sent)
p.delete_user(p.n)

# mark: disabled at once, hidden from him, owner gets confirm/restore
op.on_callback("markyes:s1:2")
assert p.ibs[2]["enable"] is False and p.ibs[2]["remark"] == "[del] Anna #op200"
assert op.users("s1") == []
assert any(c == OWNER and "профиль <b>Anna</b> (Server 1) помечен на удаление" in t for c, t in sent)
# owner restores, then the operator sees it again; then mark + owner confirms delete
owner.on_callback("restore:s1:2"); assert p.ibs[2]["enable"] and p.ibs[2]["remark"] == "Anna #op200"
assert [u["name"] for u in op.users("s1")] == ["Anna"]
op.on_callback("markyes:s1:2")
def review(i):
    owner.on_callback(f"del:s1:{i}")
    assert "Server 1" in sent[-1][1] and i in p.ibs
    return buttons[-1][-1][0]["callback_data"]
owner.on_callback("delyes:s1:2")
assert 2 in p.ibs, "a pre-upgrade confirmation must expire"
old = review(2)
owner.on_callback(buttons[-1][0][0]["callback_data"])
owner.on_callback(old)
assert 2 in p.ibs, "cancel invalidates the confirmation"
choice = review(2)
op.on_callback(choice)
assert 2 in p.ibs
owner.on_callback(choice)
assert 2 not in p.ibs
assert any(c == OP and "Владелец удалил профиль" in t for c, t in sent)
owner.on_callback(choice)
assert 1 in p.ibs
choice = review(1)
p.add_device(1, "tablet")
owner.on_callback(choice)
assert 1 in p.ibs, "changed devices require a new confirmation"
from unittest.mock import patch
with patch.object(B.time, "monotonic", return_value=100):
    expired = review(1)
with patch.object(B.time, "monotonic", return_value=221):
    owner.on_callback(expired)
assert 1 in p.ibs
offline = Panel()
offline.title = "Server 2"
with patch.dict(panels, s2=offline), patch.object(offline, "wg_users", side_effect=TimeoutError):
    owner.on_callback("users")
    assert "недоступен" in sent[-1][1] and "Server 1" in buttons[-1][0][0]["text"]
    assert buttons[-1][-1][0]["callback_data"] == "users"

# A retiring server stays manageable, even through old Telegram messages.
old_panel = Panel()
old_panel.title = "Existing only"
old_panel.accepting = False
old_panel.create_user("Existing")
with patch.dict(panels, s2=old_panel):
    owner.on_callback("new")
    owner.on_text("Test")
    choices = [b["callback_data"].split(":")[1] for row in buttons[-1] for b in row if b["callback_data"].startswith("srv:")]
    assert choices == ["s1"]
    owner.on_callback("srv:s2")
    assert old_panel.n == 1
    owner.on_callback("menu")
    owner.on_callback("u:s2:1")
    assert not any(b["callback_data"].startswith(("dev:", "vl:")) for row in buttons[-1] for b in row)
    owner.on_callback("vl:s2:1")
    owner.on_callback("dev:s2:1")
    assert not old_panel.vl and not owner.pending()
    owner.on_callback("dis:s2:1")
    assert not old_panel.ibs[1]["enable"]
    with patch.object(p, "accepting", False):
        owner.on_callback("new")
        assert not owner.pending() and "Сейчас нет серверов" in sent[-1][1]

# revoke: a revoked operator's screens stop (main() rebuilds by role); his users stay
acc.revoke(OP); assert not acc.is_operator(OP)
print("ALL ROLE TESTS PASSED")
