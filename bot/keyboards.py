from __future__ import annotations

from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.constants import STATUS_CLOSED, STATUS_SHORT
from bot.utils import truncate


def btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def kb(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[row for row in rows if row])


# ------------------------------------------------------------------ пользователь


def main_menu_kb() -> InlineKeyboardMarkup:
    return kb(
        [btn("📚 Темы", "kb:sections"), btn("🔍 Поиск", "kb:search")],
        [btn("🎫 Мои обращения", "tickets:list"), btn("✉️ Задать вопрос", "ticket:start")],
    )


def back_menu_kb() -> InlineKeyboardMarkup:
    return kb([btn("🏠 Меню", "menu:main")])


def sections_kb(sections: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows = [
        [btn(f"{section['emoji']} {section['title']}".strip(), f"kb:section:{section['id']}")]
        for section in sections
    ]
    rows.append([btn("🔍 Поиск", "kb:search"), btn("🏠 Меню", "menu:main")])
    return kb(*rows)


def section_kb(articles: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows = [
        [btn(f"📄 {truncate(article['title'], 40)}", f"kb:article:{article['id']}")]
        for article in articles
    ]
    rows.append([btn("⬅️ Темы", "kb:sections"), btn("🏠 Меню", "menu:main")])
    return kb(*rows)


def article_kb(article: dict[str, Any]) -> InlineKeyboardMarkup:
    article_id = article["id"]
    return kb(
        [btn("👍 Помогло", f"fb:yes:{article_id}"), btn("👎 Не помогло", f"fb:no:{article_id}")],
        [btn("✉️ Задать вопрос", "ticket:start")],
        [btn("⬅️ К разделу", f"kb:section:{article['section_id']}"), btn("🏠 Меню", "menu:main")],
    )


def search_cancel_kb() -> InlineKeyboardMarkup:
    return kb([btn("❌ Отмена", "fsm:cancel")])


def search_results_kb(results: list[tuple[dict[str, Any], int]]) -> InlineKeyboardMarkup:
    rows = [
        [btn(f"📄 {truncate(article['title'], 45)}", f"kb:article:{article['id']}")]
        for article, _score in results
    ]
    rows.append([btn("✉️ Задать вопрос", "ticket:start")])
    rows.append([btn("🔍 Искать ещё", "kb:search"), btn("🏠 Меню", "menu:main")])
    return kb(*rows)


def search_empty_kb() -> InlineKeyboardMarkup:
    return kb(
        [btn("✉️ Создать обращение", "ticket:start")],
        [btn("🔍 Искать ещё", "kb:search"), btn("📚 Темы", "kb:sections")],
        [btn("🏠 Меню", "menu:main")],
    )


def article_unhelpful_kb() -> InlineKeyboardMarkup:
    return kb(
        [btn("✉️ Задать вопрос", "ticket:start")],
        [btn("📚 Темы", "kb:sections"), btn("🏠 Меню", "menu:main")],
    )


def ticket_cancel_kb() -> InlineKeyboardMarkup:
    return kb([btn("❌ Отмена", "fsm:cancel")])


def ticket_created_kb(ticket_id: int) -> InlineKeyboardMarkup:
    return kb(
        [btn("👁 Открыть обращение", f"ticket:view:{ticket_id}")],
        [btn("🎫 Мои обращения", "tickets:list"), btn("🏠 Меню", "menu:main")],
    )


def tickets_list_kb(tickets: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for ticket in tickets:
        short = STATUS_SHORT.get(ticket["status"], "•")
        rows.append(
            [
                btn(
                    f"№{ticket['id']} {short} {truncate(ticket['subject'], 28)}",
                    f"ticket:view:{ticket['id']}",
                )
            ]
        )
    rows.append([btn("✉️ Новое обращение", "ticket:start")])
    rows.append([btn("🏠 Меню", "menu:main")])
    return kb(*rows)


def ticket_card_kb(ticket: dict[str, Any]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if ticket["status"] != STATUS_CLOSED:
        rows.append(
            [
                btn("✍️ Написать в обращение", f"ticket:reply:{ticket['id']}"),
                btn("🔒 Закрыть", f"ticket:close:{ticket['id']}"),
            ]
        )
    rows.append([btn("⬅️ Мои обращения", "tickets:list"), btn("🏠 Меню", "menu:main")])
    return kb(*rows)


def ticket_closed_kb() -> InlineKeyboardMarkup:
    return kb([btn("✉️ Новое обращение", "ticket:start"), btn("🏠 Меню", "menu:main")])


def user_reply_notification_kb(ticket_id: int) -> InlineKeyboardMarkup:
    return kb(
        [btn("👁 Открыть обращение", f"ticket:view:{ticket_id}")],
        [btn("🎫 Мои обращения", "tickets:list"), btn("🏠 Меню", "menu:main")],
    )


# ------------------------------------------------------------------ администратор


def admin_panel_kb(stats: dict[str, Any]) -> InlineKeyboardMarkup:
    return kb(
        [
            btn(f"🟢 Ждут ответа ({stats['open']})", "adm:list:open:0"),
            btn(f"💬 Отвеченные ({stats['answered']})", "adm:list:answered:0"),
        ],
        [
            btn(f"⬛ Закрытые ({stats['closed']})", "adm:list:closed:0"),
            btn(f"📋 Все ({stats['total']})", "adm:list:all:0"),
        ],
        [btn("🏠 Меню", "menu:main")],
    )


def admin_list_kb(
    tickets: list[dict[str, Any]],
    *,
    status_filter: str,
    page: int,
    pages: int,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for ticket in tickets:
        short = STATUS_SHORT.get(ticket["status"], "•")
        author = ticket["username"] or ticket["first_name"] or str(ticket["user_id"])
        rows.append(
            [
                btn(
                    f"№{ticket['id']} {short} {truncate(ticket['subject'], 22)} · {truncate(author, 14)}",
                    f"adm:view:{ticket['id']}:{status_filter}:{page}",
                )
            ]
        )
    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(btn("⬅️ Назад", f"adm:list:{status_filter}:{page - 1}"))
    if page + 1 < pages:
        nav.append(btn("Вперёд ➡️", f"adm:list:{status_filter}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([btn("⬅️ Админ-панель", "adm:panel"), btn("🏠 Меню", "menu:main")])
    return kb(*rows)


def admin_ticket_kb(
    ticket: dict[str, Any], *, status_filter: str = "open", page: int = 0
) -> InlineKeyboardMarkup:
    ticket_id = ticket["id"]
    ctx = f"{status_filter}:{page}"
    rows: list[list[InlineKeyboardButton]] = []
    if ticket["status"] != STATUS_CLOSED:
        rows.append(
            [
                btn("💬 Ответить", f"adm:reply:{ticket_id}:{ctx}"),
                btn("🔒 Закрыть", f"adm:close:{ticket_id}:{ctx}"),
            ]
        )
    rows.append(
        [
            btn("🔄 Обновить", f"adm:view:{ticket_id}:{ctx}"),
            btn("⬅️ К списку", f"adm:list:{ctx}"),
        ]
    )
    return kb(*rows)


def admin_cancel_kb() -> InlineKeyboardMarkup:
    return kb([btn("❌ Отмена", "adm:cancel_reply")])
