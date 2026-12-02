"""bot_access: who may use the bot besides the owner (operators), and how they join.

The owner sends /invite and gets a one-time link (t.me/<bot>?start=<code>) that expires after
INVITE_TTL. Whoever opens it becomes a *pending* request; only the owner's ✅ makes them an
operator. A used, expired or unknown code is ignored without a reply, so strangers learn nothing.

Operators are data, not configuration: kept in the bot's state directory (operators.json, backed up
with the server) and managed from Telegram (/operators: revoke). The owner's chat id stays in the
vault."""
import json
import os
import secrets
import time

INVITE_TTL = 24 * 3600


class Access:
    def __init__(self, path):
        self.path = path
        try:
            with open(path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        self.operators = d.get("operators", {})   # chat id -> {"name", "username", "since"}
        self.pending = d.get("pending", {})       # chat id -> {"name", "username", "asked"}
        self.invites = d.get("invites", {})       # code -> expiry (unix time)

    def _save(self):
        tmp = self.path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"operators": self.operators, "pending": self.pending, "invites": self.invites}, f, indent=1)
        os.replace(tmp, self.path)

    def _prune(self):
        now = time.time()
        self.invites = {c: t for c, t in self.invites.items() if t > now}

    def is_operator(self, chat):
        return str(chat) in self.operators

    def name(self, chat):
        p = self.operators.get(str(chat)) or self.pending.get(str(chat)) or {}
        return p.get("name") or f"operator {chat}"

    def new_invite(self):
        self._prune()
        code = secrets.token_urlsafe(16)      # 22 characters of [A-Za-z0-9_-]: valid in a deep link
        self.invites[code] = time.time() + INVITE_TTL
        self._save()
        return code

    def use_invite(self, code, chat, info):
        """True if the code was valid; it is used up either way it is presented."""
        self._prune()
        if code not in self.invites:
            return False
        del self.invites[code]
        if str(chat) not in self.operators:
            self.pending[str(chat)] = {**info, "asked": int(time.time())}
        self._save()
        return True

    def approve(self, chat):
        p = self.pending.pop(str(chat), None)
        if p is None:
            return None
        self.operators[str(chat)] = {"name": p.get("name"), "username": p.get("username"), "since": int(time.time())}
        self._save()
        return self.operators[str(chat)]

    def reject(self, chat):
        p = self.pending.pop(str(chat), None)
        self._save()
        return p

    def revoke(self, chat):
        p = self.operators.pop(str(chat), None)
        self._save()
        return p
