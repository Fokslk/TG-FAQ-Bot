from __future__ import annotations

from typing import Any

from bot.constants import STATUS_LABELS, STATUS_SHORT
from bot.utils import esc, format_dt, truncate

SENDER_LABELS_USER = {"user": "👤 Вы", "admin": "💬 Поддержка", "system": "⚙️ Система"}
SENDER_LABELS_ADMIN = {"user": "👤 Клиент", "admin": "💬 Оператор", "system": "⚙️ Система"}


def greeting_text(settings: Any, *, is_admin: bool = False) -> str:
    lines = [
        f"👋 <b>Добро пожаловать в {esc(settings.company_name)}!</b>",
        "",
        "Я — виртуальный помощник. Отвечу на частые вопросы или передам ваше обращение "
        "оператору поддержки.",
        "",
    ]
    if is_admin:
        lines.append("🛠 Вы администратор. Панель управления обращениями: /admin")
        lines.append("")
    lines.append("Выберите действие:")
    return "\n".join(lines)


def help_text(settings: Any) -> str:
    lines = [
        "ℹ️ <b>Помощь</b>",
        "",
        "📚 <b>Темы</b> — готовые ответы по разделам базы знаний.",
        "🔍 <b>Поиск</b> — напишите вопрос своими словами, и я найду подходящую статью.",
        "🎫 <b>Мои обращения</b> — переписка с оператором и статусы обращений.",
        "✉️ <b>Задать вопрос</b> — создать обращение, если готового ответа нет.",
        "",
        "Можно просто написать вопрос сообщением — я сразу поищу ответ в базе знаний.",
    ]
    if settings.operator_contact:
        lines.append(f"\nСвязаться с оператором напрямую: {esc(settings.operator_contact)}")
    lines.append("\nКоманды: /start — меню, /cancel — отменить действие, /help — помощь.")
    return "\n".join(lines)


def sections_text(sections: list[dict[str, Any]]) -> str:
    if not sections:
        return "📚 База знаний пока пуста. Нажмите «✉️ Задать вопрос», и оператор ответит вам."
    return "📚 <b>База знаний</b>\n\nВыберите тему:"


def section_text(section: dict[str, Any], articles: list[dict[str, Any]]) -> str:
    title = f"{section['emoji']} <b>{esc(section['title'])}</b>".strip()
    if not articles:
        return f"{title}\n\nВ этом разделе пока нет статей."
    return f"{title}\n\nВыберите вопрос:"


def article_text(article: dict[str, Any]) -> str:
    return (
        f"📄 <b>{esc(article['title'])}</b>\n\n"
        f"{esc(article['content'])}\n\n"
        "Этот ответ был полезен?"
    )


def search_results_text(query: str, results: list[tuple[dict[str, Any], int]]) -> str:
    lines = [f"🔎 <b>Результаты поиска</b>", "", f"По запросу «{esc(truncate(query, 80))}» нашлось:", ""]
    for article, _score in results:
        lines.append(f"• {esc(article['title'])}")
    lines.append("\nНажмите на статью, чтобы открыть ответ.")
    return "\n".join(lines)


def search_empty_text(query: str) -> str:
    return (
        "🔎 <b>Ничего не нашлось</b>\n\n"
        f"По запросу «{esc(truncate(query, 80))}» подходящих статей нет.\n\n"
        "Попробуйте переформулировать вопрос или создайте обращение — оператор ответит лично."
    )


def tickets_list_text(tickets: list[dict[str, Any]]) -> str:
    if not tickets:
        return (
            "🎫 <b>Мои обращения</b>\n\n"
            "У вас пока нет обращений. Если не нашли ответ в базе знаний — нажмите "
            "«✉️ Новое обращение»."
        )
    lines = ["🎫 <b>Мои обращения</b>", ""]
    for ticket in tickets:
        status = STATUS_LABELS.get(ticket["status"], ticket["status"])
        lines.append(
            f"№{ticket['id']} · {status}\n   {esc(truncate(ticket['subject'], 70))} · "
            f"обновлено {format_dt(ticket['updated_at'])}"
        )
    lines.append("\nНажмите на обращение, чтобы открыть переписку.")
    return "\n".join(lines)


def ticket_card(
    ticket: dict[str, Any], messages: list[dict[str, Any]], *, for_admin: bool = False
) -> str:
    status = STATUS_LABELS.get(ticket["status"], ticket["status"])
    labels = SENDER_LABELS_ADMIN if for_admin else SENDER_LABELS_USER
    lines = [
        f"🎫 <b>Обращение №{ticket['id']}</b>",
        f"Статус: <b>{status}</b>",
        f"Тема: {esc(truncate(ticket['subject'], 90))}",
        f"Создано: {format_dt(ticket['created_at'])}",
    ]
    if for_admin:
        username = f"@{esc(ticket['username'])}" if ticket["username"] else "без username"
        lines.append(f"Клиент: {username} (ID <code>{ticket['user_id']}</code>)")
    lines.append("")
    shown = messages[-10:]
    if len(messages) > len(shown):
        lines.append(f"…показаны последние {len(shown)} сообщений из {len(messages)}.")
        lines.append("")
    for message in shown:
        sender = labels.get(message["sender"], message["sender"])
        lines.append(f"{sender} · {format_dt(message['created_at'])}")
        lines.append(esc(message["text"]))
        lines.append("")
    return "\n".join(lines).strip()


def stats_text(stats: dict[str, Any], settings: Any) -> str:
    return (
        f"📊 <b>Статистика — {esc(settings.company_name)}</b>\n\n"
        f"Статей в базе знаний: {stats['articles']}\n"
        f"Пользователей: {stats['users']}\n"
        f"Всего обращений: {stats['total']}\n"
        f"🟢 Ждут ответа оператора: {stats['open']}\n"
        f"💬 Отвеченные (ждут реакции клиента): {stats['answered']}\n"
        f"⬛ Закрытые: {stats['closed']}\n\n"
        f"Оценки статей: 👍 {stats['helpful']} · 👎 {stats['unhelpful']}"
    )


def admin_ticket_list_text(
    tickets: list[dict[str, Any]], title: str, page: int, pages: int
) -> str:
    lines = [f"{title} · стр. {page + 1}/{pages}", ""]
    if not tickets:
        lines.append("Обращений в этой категории нет.")
        return "\n".join(lines)
    for ticket in tickets:
        username = f"@{esc(ticket['username'])}" if ticket["username"] else esc(ticket["first_name"])
        lines.append(
            f"№{ticket['id']} {STATUS_SHORT.get(ticket['status'], '•')} · {esc(truncate(ticket['subject'], 60))}\n"
            f"   {username} · обновлено {format_dt(ticket['updated_at'])}"
        )
    lines.append("\nНажмите на обращение, чтобы открыть переписку.")
    return "\n".join(lines)
