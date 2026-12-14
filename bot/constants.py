from __future__ import annotations

STATUS_OPEN = "open"
STATUS_ANSWERED = "answered"
STATUS_CLOSED = "closed"

STATUS_LABELS: dict[str, str] = {
    STATUS_OPEN: "🟢 Открыто — ждёт ответа оператора",
    STATUS_ANSWERED: "💬 Есть ответ поддержки",
    STATUS_CLOSED: "⬛ Закрыто",
}

STATUS_SHORT: dict[str, str] = {
    STATUS_OPEN: "🟢",
    STATUS_ANSWERED: "💬",
    STATUS_CLOSED: "⬛",
}

ADMIN_FILTER_TITLES: dict[str, str] = {
    "open": "🟢 Ждут ответа оператора",
    "answered": "💬 Отвеченные (ждут реакции клиента)",
    "closed": "⬛ Закрытые",
    "all": "📋 Все обращения",
}

ADMIN_PAGE_SIZE = 6
TICKETS_LIST_LIMIT = 10
