"""Telegram navigation and presentation for Homelab administrators."""

from datetime import datetime, timezone
import logging
import time

from bot_reboot import CONFIRM_TTL
from bot_users import UsersUI, h, kb


SERVERS = {
    "s1": ("Сервер 1 · Москва", "Прервутся подключения через московский вход, включая WireGuard и VLESS. "
           "Обновление подписок через этот вход может временно перестать работать."),
    "s2": ("Сервер 2 · Литва", "Прервутся подключения оставшихся клиентов этого сервера. "
           "Независимая проверка работы мониторинга на сервере 3 временно остановится."),
    "s3": ("Сервер 3 · Нидерланды", "Прервутся подключения через основной выход и прямой VLESS этого сервера. "
           "Мониторинг и сам бот временно отключатся. Результат придёт после запуска бота и проверки."),
}
REBOOT_IMPACT = "На время перезагрузки остановятся все сервисы этого VPS."
STATUS = {
    "verifying": "Проверяем перезагрузку и восстановление",
    "recovered": "Перезагрузка и восстановление подтверждены",
    "partial": "Перезагрузка подтверждена, восстановление сервисов не подтверждено",
    "timeout": "Время проверки истекло, новая загрузка не подтверждена",
    "rejected": "Запрос перезагрузки отклонён",
}
DISPATCH = {
    "accepted": "команда принята сервером",
    "uncertain": "ответ на команду не получен или неоднозначен",
    "unrecorded": "ответ на команду не записан",
    "rejected": "команда отклонена",
}
MENU = ("Главное меню", "menu")
SERVER_LIST = ("Серверы", "admin:servers")
HISTORY = ("Журнал перезагрузок", "admin:history")
LOG = logging.getLogger(__name__)


def duration(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    parts = [(days, "д"), (hours, "ч"), (minutes, "мин"), (seconds, "с")]
    return " ".join(f"{value} {unit}" for value, unit in parts if value) or "0 с"


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).strftime("%d.%m.%Y %H:%M:%S UTC")


def initiator_name(chat, owner, access):
    if str(chat) == str(owner):
        return "Владелец"
    if access and access.is_operator(chat):
        return access.name(chat)
    return "Администратор"


def describe(event, name):
    """Render one public controller event with Telegram HTML escaping."""
    label, _ = SERVERS[event["target"]]
    start = event["started_at"]
    finish = event["finished_at"]
    elapsed = duration((time.time() if finish is None else finish) - start)
    lines = [
        f"<b>{h(label)}</b> · {STATUS[event['status']]}",
        f"Инициатор — {h(str(name)[:80])}",
        f"Отправка — {DISPATCH[event['dispatch']]}",
        f"Начало — {timestamp(start)}",
        f"Прошло — {elapsed}",
    ]
    if event["uptime"] is not None:
        lines.append(f"Время работы сервера — {duration(event['uptime'])}")
    if event["target"] == "s3" and event.get("new_boot_observed") and event["status"] in ("verifying", "partial"):
        lines.append("S3 загрузился. Для подтверждения нужны исправные службы, мониторинг, relay, Direct VLESS и WARP.")
    return "\n".join(lines)


class AdminUI(UsersUI):
    def __init__(self, *args, controller, announce, **kwargs):
        super().__init__(*args, **kwargs)
        self.controller = controller
        self.announce = announce

    def menu(self):
        self.assignment = None
        self.delete_prompt = None
        self.sub_prompt = None
        self.state.pop(self.chat, None)
        rows = [
            [("Новый клиент", "new"), ("Клиенты" if self.is_owner else "Мои клиенты", "users")],
            [SERVER_LIST, ("Трафик клиентов", "stats")],
            [("Профиль администратора", "admin:profile"), ("О VPN-подписке", "admin:subscription")],
        ]
        if self.is_owner:
            rows.append([("Проверить сайт", "checkhelp"), ("Доступ к боту", "admin:access")])
        return self.say("<b>Управление Homelab</b>", rows)

    def navigate(self, data, message_id):
        # Restrict edits to navigation; never replace a delivered profile or its QR code.
        self._edit_id = message_id if data.startswith(("admin:status:", "admin:history", "admin:servers")) else None
        try:
            return self.on_callback(data)
        finally:
            self._edit_id = None

    def say(self, text, buttons=None, force_reply=False, chat=None):
        mid = getattr(self, "_edit_id", None)
        if mid and buttons and not force_reply and chat is None:
            try:
                return self.tg("editMessageText", chat_id=self.chat, message_id=mid, text=text,
                               parse_mode="HTML", reply_markup=kb(buttons))
            except Exception as error:
                LOG.warning("Navigation edit failed (%s)", type(error).__name__)
        return super().say(text, buttons, force_reply, chat)

    def servers(self):
        rows = [[(label, f"admin:status:{target}")]
                for target, (label, _) in SERVERS.items() if target in self.controller.targets]
        text = ("Откройте сервер, чтобы проверить состояние или запросить перезагрузку." if rows
                else "Управление серверами сейчас недоступно.")
        return self.say(f"<b>Серверы</b>\n{text}", rows + [[HISTORY, MENU]])

    def server_status(self, target):
        label, impact = SERVERS[target]
        unavailable = False
        try:
            sample = self.controller.probe(target)
        except Exception as error:
            LOG.warning("Admin status probe failed (%s)", type(error).__name__)
            unavailable = isinstance(error, (ConnectionError, TimeoutError))
            sample = None
        uptime = sample.get("uptime") if isinstance(sample, dict) else None
        healthy = sample.get("healthy") if isinstance(sample, dict) else None
        if type(healthy) is bool and type(uptime) is int and uptime >= 0:
            status = "Сервер отвечает. Сервисы прошли проверку." if healthy else (
                "Сервер отвечает. Один или несколько сервисов не прошли проверку.")
            uptime_text = duration(uptime)
        else:
            status = ("Сервер недоступен по каналу управления. Состояние служб неизвестно." if unavailable
                      else "Состояние сервера не удалось проверить.")
            uptime_text = "нет данных"
        refresh = ("Обновить статус", f"admin:status:{target}")
        return self.say(f"<b>{h(label)}</b>\n{status}\n"
                        f"Время работы — {uptime_text}\nВремя проверки — {timestamp(time.time())}\n\n"
                        f"<b>При перезагрузке</b>\n{REBOOT_IMPACT} {impact}",
                        [[refresh, ("Перезагрузить…", f"admin:request:{target}")], [SERVER_LIST, HISTORY]])

    def request_reboot(self, target):
        label, impact = SERVERS[target]
        try:
            token = self.controller.request(self.chat, target)
        except ValueError as error:
            return self.controller_error(error)
        return self.say(f"<b>Перезагрузить «{h(label)}»?</b>\n{REBOOT_IMPACT} {impact}\n\n"
                        f"Подтвердите действие в течение {CONFIRM_TTL} секунд.",
                        [[("Отменить", f"admin:cancel:{token}")],
                         [("Подтвердить перезагрузку", f"admin:confirm:{token}")]])

    def confirm_reboot(self, token):
        try:
            event = self.controller.confirm(self.chat, token)
        except ValueError as error:
            return self.controller_error(error)
        if event["status"] == "verifying":
            self.announce(event)
        # The controller delivers every final result, including immediate rejection.

    def cancel_reboot(self, token):
        try:
            self.controller.cancel(self.chat, token)
        except ValueError as error:
            return self.controller_error(error)
        return self.say("Запрос перезагрузки отменён.", [[SERVER_LIST, MENU]])

    def controller_error(self, error):
        # The controller's validation messages are user-facing.
        return self.say(h(error), [[SERVER_LIST, HISTORY]])

    def history(self):
        try:
            events = self.controller.history(self.chat)
        except ValueError as error:
            return self.controller_error(error)
        rows = [[("Обновить журнал", "admin:history"), SERVER_LIST]]
        if not events:
            return self.say("<b>Журнал перезагрузок</b>\nЗаписей пока нет.", rows)
        entries = [describe(event, initiator_name(event["chat"], self.owner, self.access)) for event in events[:5]]
        return self.say("<b>Журнал перезагрузок · последние 5 записей</b>\n\n" + "\n\n".join(entries), rows)

    def on_callback(self, data):
        action, *args = data.split(":")
        if action != "admin":
            if action == "users" and not self.panels:
                return self.say("Панели клиентов не настроены.", [[MENU]])
            return super().on_callback(data)

        self.state.pop(self.chat, None)
        self.delete_prompt = self.sub_prompt = None

        if args == ["servers"]:
            return self.servers()
        if args == ["profile"]:
            role = "Владелец" if self.is_owner else "Администратор"
            clients = "Все клиенты" if self.is_owner else "Свои и переданные вам клиенты"
            return self.say(f"<b>Профиль администратора</b>\nРоль — {role}\nДоступ к клиентам — {clients}\n"
                            + ("В разделе «Серверы» доступны проверка состояния, перезагрузка и общий журнал."
                               if self.controller.targets else "Перезагрузка серверов сейчас недоступна."),
                            [[SERVER_LIST, MENU]])
        if args == ["subscription"]:
            return self.say("<b>VPN-подписка</b>\nОткройте клиента и нажмите кнопку VLESS. "
                            "Если сервер поддерживает подписку, бот пришлёт ссылку после прямых ссылок. "
                            "Сначала подключитесь по прямой ссылке, затем добавьте подписку в то же приложение "
                            "и включите обновление через прокси.",
                            [[("Клиенты" if self.is_owner else "Мои клиенты", "users"), MENU]])
        if args == ["access"] and self.is_owner:
            return self.say("<b>Доступ к боту</b>\n<code>/invite</code> — создать одноразовое приглашение.\n"
                            "<code>/operators</code> — просмотреть заявки и управлять доступом.", [[MENU]])
        if args == ["history"]:
            return self.history()
        if len(args) == 2:
            verb, value = args
            if verb in ("status", "request") and value in SERVERS and value in self.controller.targets:
                if verb == "status":
                    return self.server_status(value)
                return self.request_reboot(value)
            if verb == "confirm" and value:
                return self.confirm_reboot(value)
            if verb == "cancel" and value:
                return self.cancel_reboot(value)
        return self.menu()
