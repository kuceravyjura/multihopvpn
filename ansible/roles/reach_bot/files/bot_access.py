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
import tempfile

INVITE_TTL = 24 * 3600


class Access:
    def __init__(self, path):
        self.path = path
        self.available = True
        try:
            with open(path, encoding="utf8") as f:
                state = json.load(f)
        except FileNotFoundError:
            state = {"operators": {}, "pending": {}, "invites": {}}
        if (not isinstance(state, dict) or
                any(not isinstance(state.get(k), dict) for k in ("operators", "pending", "invites")) or
                any(not cid.isdecimal() or not isinstance(record, dict)
                    for key in ("operators", "pending") for cid, record in state[key].items()) or
                any(type(expiry) not in (int, float) for expiry in state["invites"].values())):
            raise ValueError("Invalid operator state")
        self.operators, self.pending, self.invites = (state[k] for k in ("operators", "pending", "invites"))

    def _save(self, **updates):
        if not self.available:
            raise RuntimeError("Operator state unavailable")
        state = dict(operators=self.operators, pending=self.pending, invites=self.invites)
        state.update(updates)
        parent = os.path.dirname(os.path.abspath(self.path))
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=parent, mode="w", encoding="utf8", delete=False) as f:
                tmp = f.name
                json.dump(state, f, allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            tmp = None
            if os.name == "posix":
                directory = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        except Exception:
            # The owner must reconcile storage before any operator can act again.
            self.available = False
            if tmp:
                os.unlink(tmp)
            raise
        self.operators, self.pending, self.invites = (state[k] for k in ("operators", "pending", "invites"))

    def _valid(self):
        now = time.time()
        return {c: t for c, t in self.invites.items() if t > now}

    def is_operator(self, chat):
        return self.available and str(chat) in self.operators

    def name(self, chat):
        p = self.operators.get(str(chat)) or self.pending.get(str(chat)) or {}
        return p.get("name") or "Оператор"

    def new_invite(self):
        code = secrets.token_urlsafe(16)
        self._save(invites={**self._valid(), code: time.time() + INVITE_TTL})
        return code

    def use_invite(self, code, chat, info):
        invites = self._valid()
        if code not in invites:
            return False
        del invites[code]
        pending = self.pending.copy()
        if str(chat) not in self.operators:
            pending[str(chat)] = {**info, "asked": int(time.time())}
        self._save(invites=invites, pending=pending)
        return True

    def approve(self, chat):
        pending = self.pending.copy()
        p = pending.pop(str(chat), None)
        if p is None:
            return None
        record = {"name": p.get("name"), "username": p.get("username"), "since": int(time.time())}
        self._save(pending=pending, operators={**self.operators, str(chat): record})
        return record

    def reject(self, chat):
        pending = self.pending.copy()
        p = pending.pop(str(chat), None)
        self._save(pending=pending)
        return p

    def revoke(self, chat):
        operators = self.operators.copy()
        p = operators.pop(str(chat), None)
        self._save(operators=operators)
        return p
