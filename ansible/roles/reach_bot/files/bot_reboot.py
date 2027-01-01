"""One in-flight reboot and a durable record for verification and delivery."""

import json
import logging
import math
import os
from pathlib import Path
import secrets
import tempfile
import threading
import time
from dataclasses import dataclass


CONFIRM_TTL = 60
NOTIFY_RETRY_BASE = 15
NOTIFY_RETRY_MAX = 300
TARGETS = frozenset({"s1", "s2", "s3"})
DEPENDENCIES = {"s1": "s3", "s3": "s1"}
DISPATCH_RESULTS = frozenset({"unrecorded", "accepted", "uncertain", "rejected"})
FINAL_STATUSES = frozenset({"recovered", "partial", "timeout", "rejected"})
DELIVERY_STATUSES = frozenset({"pending", "delivered", "revoked"})
STATE_ERROR = "Журнал перезагрузок недоступен."
ACCESS_ERROR = "У вас нет доступа к перезагрузке серверов."
TOKEN_ERROR = "Подтверждение недействительно или срок его действия истёк."
LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Confirmation:
    token: str
    chat: str
    target: str
    expires_at: float
    generation: str | None


def _timestamp(value):
    return type(value) in (int, float) and math.isfinite(value)


def _valid_uptime(value):
    return type(value) is int and value >= 0


def _valid_deliveries(deliveries):
    return isinstance(deliveries, dict) and all(
        isinstance(item, dict) and item.get("status") in DELIVERY_STATUSES
        and _valid_uptime(item.get("failures")) and _timestamp(item.get("retry_at"))
        for item in deliveries.values()
    )


def _valid_event(event):
    if not isinstance(event, dict):
        return False
    try:
        active = event["status"] == "verifying"
        return (
            isinstance(event["id"], str) and bool(event["id"])
            and isinstance(event["chat"], str) and bool(event["chat"])
            and event["target"] in TARGETS
            and event["dispatch"] in DISPATCH_RESULTS
            and (active or event["status"] in FINAL_STATUSES)
            and _timestamp(event["started_at"])
            and _timestamp(event["_deadline"])
            and (event["finished_at"] is None if active else _timestamp(event["finished_at"]))
            and isinstance(event["_boot_id"], str) and bool(event["_boot_id"])
            and type(event["outage_observed"]) is bool
            and type(event["new_boot_observed"]) is bool
            and (event["healthy"] is None or type(event["healthy"]) is bool)
            and (event["uptime"] is None or _valid_uptime(event["uptime"]))
            and type(event["notified"]) is bool
            and not (active and event["notified"])
            and ("_delivery" not in event or _valid_deliveries(event["_delivery"]))
        )
    except (KeyError, TypeError, OverflowError):
        return False


def _sample(data):
    if not isinstance(data, dict):
        return None
    boot_id, healthy, uptime = data.get("boot_id"), data.get("healthy"), data.get("uptime")
    if not isinstance(boot_id, str) or type(healthy) is not bool or not _valid_uptime(uptime):
        return None
    return boot_id.strip(), healthy, uptime


def _public(event):
    return {key: value for key, value in event.items() if not key.startswith("_")}


class Controller:
    def __init__(self, path, authorized, targets, probe, reboot, notify=None,
                 cooldown=1800, timeout=600, clock=time.time, *, recipients=None, notify_one=None, enabled=None):
        if (recipients is None) != (notify_one is None):
            raise ValueError("Configure both recipients and notify_one")
        self.path = Path(path)
        self.authorized = authorized
        self._targets = TARGETS.intersection(targets)
        self.enabled = enabled
        self.probe = probe
        self.reboot = reboot
        self.notify = notify
        self.recipients = recipients
        self.notify_one = notify_one
        self.cooldown = cooldown
        self.timeout = timeout
        self.clock = clock
        self._lock = threading.Lock()
        self._pending = None
        self._events = self._load()

    def _load(self):
        try:
            with self.path.open(encoding="utf-8") as source:
                state = json.load(source)
            events = state.get("events")
            if (state.get("version") != 1 or not isinstance(events, list)
                    or not all(_valid_event(event) for event in events)
                    or any(event["status"] == "verifying" for event in events[:-1])
                    or len({event["id"] for event in events}) != len(events)):
                raise ValueError("invalid reboot journal")
            return events
        except FileNotFoundError:
            return []
        except (AttributeError, OSError, ValueError, RecursionError):
            LOG.error("Cannot read reboot journal")
            return None

    def _save(self, events):
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent,
                prefix=self.path.name + ".", suffix=".tmp", delete=False,
            ) as destination:
                temporary = Path(destination.name)
                json.dump({"version": 1, "events": events}, destination, allow_nan=False)
                destination.flush()
                os.fsync(destination.fileno())
            os.replace(temporary, self.path)
            if os.name == "posix":
                directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        except (OSError, ValueError):
            self._events = None
            LOG.error("Cannot write reboot journal")
            raise ValueError(STATE_ERROR) from None
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    LOG.warning("Cannot remove temporary reboot journal")
        self._events = events

    @property
    def targets(self):
        return self._targets if self.enabled is None or self.enabled() else frozenset()

    def _can_reboot(self, chat):
        try:
            return self.authorized(chat) is True
        except Exception:
            return False

    def _check_access(self, chat):
        if not self._can_reboot(chat):
            raise ValueError(ACCESS_ERROR)

    def _check_state(self):
        if self._events is None:
            raise ValueError(STATE_ERROR)

    def _generation(self):
        return self._events[-1]["id"] if self._events else None

    def _check_available(self, now):
        if self._events:
            last = self._events[-1]
            if last["status"] == "verifying":
                raise ValueError("Уже выполняется проверка перезагрузки.")
            if now < last["started_at"] + self.cooldown:
                raise ValueError("Пауза между перезагрузками ещё не закончилась.")

    def request(self, chat, target):
        chat = str(chat)
        with self._lock:
            self._check_access(chat)
            self._check_state()
            if not isinstance(target, str) or target not in self.targets:
                raise ValueError("Этот сервер недоступен для перезагрузки.")
            now = self.clock()
            self._check_available(now)
            pending = self._pending
            if pending and pending.expires_at > now and self._can_reboot(pending.chat):
                raise ValueError("Уже ожидается подтверждение перезагрузки.")
            token = secrets.token_urlsafe(12)
            self._pending = Confirmation(token, chat, target, now + CONFIRM_TTL, self._generation())
            return token

    def _consume(self, chat, token):
        self._check_access(chat)
        self._check_state()
        pending = self._pending
        if pending is None or pending.chat != chat or pending.token != token:
            raise ValueError(TOKEN_ERROR)
        self._pending = None
        if pending.expires_at <= self.clock() or pending.generation != self._generation():
            raise ValueError(TOKEN_ERROR)
        return pending.target

    def invalidate(self, chat):
        chat = str(chat)
        with self._lock:
            if self._pending and self._pending.chat == chat:
                self._pending = None
            if not chat or self._events is None:
                return
            events = self._events.copy()
            for index, event in enumerate(events):
                record = event.get("_delivery", {}).get(chat)
                if record and record["status"] == "pending":
                    events[index] = self._with_receipt(event, chat, {**record, "status": "revoked"})
            if events != self._events:
                self._save(events)

    def cancel(self, chat, token):
        with self._lock:
            self._consume(str(chat), token)

    def _check_dependency(self, target):
        dependency = DEPENDENCIES.get(target)
        if not dependency:
            return
        try:
            current = _sample(self.probe(dependency))
        except Exception:
            current = None
        if not current or not current[0] or not current[1]:
            raise ValueError(f"Не удалось подтвердить работу сервера {dependency.upper()} перед перезагрузкой.")

    def _snapshot_recipients(self, now):
        if self.recipients is None:
            return {"": {"status": "pending", "failures": 0, "retry_at": now}}
        try:
            candidates = self.recipients()
            if isinstance(candidates, (str, bytes)):
                raise ValueError("invalid recipient list")
            candidates = tuple(candidates)
            if any(not isinstance(chat, str) or not chat for chat in candidates):
                raise ValueError("invalid recipient")
            return {chat: {"status": "pending", "failures": 0, "retry_at": now}
                    for chat in dict.fromkeys(candidates) if self.authorized(chat) is True}
        except Exception:
            raise ValueError("Не удалось определить получателей уведомления.") from None

    def confirm(self, chat, token):
        chat = str(chat)
        with self._lock:
            target = self._consume(chat, token)
            self._check_available(self.clock())
            try:
                baseline = _sample(self.probe(target))
            except Exception:
                baseline = None
            if not baseline or not baseline[0] or not baseline[1]:
                raise ValueError("Не удалось проверить текущую загрузку сервера.")
            self._check_dependency(target)
            delivery = self._snapshot_recipients(self.clock())
            self._check_access(chat)
            now = self.clock()
            event = {
                "id": secrets.token_hex(12), "chat": chat, "target": target,
                "started_at": now, "finished_at": None, "status": "verifying",
                "dispatch": "unrecorded", "outage_observed": False,
                "new_boot_observed": False, "healthy": None, "uptime": None,
                "notified": False, "_boot_id": baseline[0], "_deadline": now + self.timeout,
                "_delivery": delivery,
            }
            self._save([*self._events, event])

            authorized = target in self.targets and self._can_reboot(chat)
            if authorized:
                try:
                    result = self.reboot(target)
                except Exception:
                    result = None
            else:
                result = False
            if result is False:
                event = {**event, "dispatch": "rejected", "status": "rejected", "finished_at": self.clock()}
            else:
                event = {**event, "dispatch": "accepted" if result is True else "uncertain"}
            self._save([*self._events[:-1], event])
            if not authorized:
                raise ValueError(ACCESS_ERROR)
            return _public(event)

    def _verify(self, event):
        now = self.clock()
        if now >= event["_deadline"]:
            return self._timed_out(event, now)
        health = None
        uptime = None
        outage = event["outage_observed"]
        new_boot = False
        try:
            response = self.probe(event["target"])
        except Exception:
            outage = True
        else:
            sample = _sample(response)
            if sample:
                boot_id, health, uptime = sample
                new_boot = bool(boot_id) and boot_id != event["_boot_id"]

        now = self.clock()
        if now >= event["_deadline"]:
            return self._timed_out(event, now)
        updated = {
            **event, "outage_observed": outage, "new_boot_observed": event["new_boot_observed"] or new_boot,
            "healthy": health, "uptime": uptime,
        }
        if new_boot and health:
            updated.update(status="recovered", finished_at=now)
        return updated

    def _timed_out(self, event, now):
        status = "partial" if event["new_boot_observed"] else "timeout"
        return {**event, "status": status, "finished_at": now}

    def _with_receipt(self, event, recipient, record):
        return self._with_delivery(event, {**event["_delivery"], recipient: record})

    def _with_delivery(self, event, delivery):
        complete = all(record["status"] != "pending" for record in delivery.values())
        return {**event, "_delivery": delivery, "notified": event["status"] != "verifying" and complete}

    def _replace_event(self, index, event):
        events = self._events.copy()
        events[index] = event
        self._save(events)

    def _delivery_result(self, event, recipient):
        try:
            if self.recipients is None:
                if recipient:
                    return None
                delivered = self.notify(_public(event))
            else:
                if not recipient or self.authorized(recipient) is not True:
                    return "revoked"
                delivered = self.notify_one(_public(event), recipient)
        except Exception:
            return None
        return "delivered" if delivered is not False else None

    def _deliver(self):
        for index, event in enumerate(self._events):
            if event["status"] == "verifying" or event["notified"]:
                continue
            if "_delivery" not in event:
                # Older records do not identify individual approved recipients.
                delivery = self._snapshot_recipients(self.clock()) if self.recipients is None else {}
                event = self._with_delivery(event, delivery)
                self._replace_event(index, event)
            if event["notified"]:
                continue
            prepared = self._with_delivery(event, event["_delivery"])
            if prepared["notified"]:
                self._replace_event(index, prepared)
                continue
            for recipient, record in event["_delivery"].items():
                if record["status"] != "pending" or self.clock() < record["retry_at"]:
                    continue
                status = self._delivery_result(event, recipient)
                if status is not None:
                    record = {**record, "status": status}
                else:
                    failures = record["failures"]
                    delay = min(NOTIFY_RETRY_MAX, NOTIFY_RETRY_BASE * 2 ** min(failures, 5))
                    record = {**record, "failures": failures + 1, "retry_at": self.clock() + delay}
                event = self._with_receipt(event, recipient, record)
                self._replace_event(index, event)

    def tick(self):
        with self._lock:
            if self._events is None:
                return
            try:
                if self._events and self._events[-1]["status"] == "verifying":
                    event = self._events[-1]
                    updated = self._verify(event)
                    if updated != event:
                        self._save([*self._events[:-1], updated])
                self._deliver()
            except ValueError:
                # Keep the controller closed until a restart can reload the on-disk journal.
                return

    def history(self, chat):
        with self._lock:
            self._check_access(str(chat))
            self._check_state()
            return [_public(event) for event in reversed(self._events)]
