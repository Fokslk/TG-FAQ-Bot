from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup

from bot.config import Settings
from bot.constants import STATUS_ANSWERED, STATUS_CLOSED
from bot.db import Database
from bot.keyboards import (
    admin_ticket_kb,
    ticket_closed_kb,
    user_reply_notification_kb,
)
from bot.texts import ticket_card
from bot.utils import esc

logger = logging.getLogger(__name__)


async def notify_admins(
    bot: Bot,
    admin_ids: tuple[int, ...] | list[int],
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    *,
    exclude: set[int] | None = None,
) -> int:
    delivered = 0
    for admin_id in admin_ids:
        if exclude and admin_id in exclude:
            continue
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup)
            delivered += 1
        except Exception:  # noqa: BLE001
            logger.exception("Не удалось отправить уведомление администратору %s", admin_id)
    return delivered


async def notify_admins_new_ticket(
    bot: Bot, db: Database, settings: Settings, ticket_id: int, heading: str
) -> int:
    ticket = await db.get_ticket(ticket_id)
    if not ticket:
        return 0
    messages = await db.get_ticket_messages(ticket_id)
    text = f"{heading}\n\n" + ticket_card(ticket, messages, for_admin=True)
    return await notify_admins(
        bot,
        settings.admin_ids,
        text,
        reply_markup=admin_ticket_kb(ticket, status_filter="open", page=0),
    )


async def admin_reply_to_ticket(
    bot: Bot, db: Database, settings: Settings, ticket: dict[str, Any], reply_text: str
) -> bool:
    """Сохраняет ответ оператора, переводит обращение в «Отвечено» и уведомляет клиента.

    Возвращает True, если сообщение клиенту доставлено.
    """
    ticket_id = int(ticket["id"])
    await db.add_ticket_message(ticket_id, "admin", reply_text, new_status=STATUS_ANSWERED)
    delivered = True
    try:
        await bot.send_message(
            int(ticket["user_id"]),
            f"💬 <b>Ответ по обращению №{ticket_id}</b>\n\n{esc(reply_text)}\n\n"
            "Чтобы ответить или закрыть обращение, откройте «🎫 Мои обращения».",
            reply_markup=user_reply_notification_kb(ticket_id),
        )
    except Exception:  # noqa: BLE001
        delivered = False
        logger.exception("Не удалось доставить ответ клиенту по обращению %s", ticket_id)
    return delivered


async def close_ticket_by_admin(
    bot: Bot, db: Database, settings: Settings, ticket: dict[str, Any]
) -> bool:
    ticket_id = int(ticket["id"])
    fresh = await db.get_ticket(ticket_id)
    if not fresh or fresh["status"] == STATUS_CLOSED:
        return False
    await db.update_ticket_status(
        ticket_id, STATUS_CLOSED, system_message="Обращение закрыто оператором."
    )
    try:
        await bot.send_message(
            int(fresh["user_id"]),
            f"🔒 Обращение №{ticket_id} закрыто оператором. "
            "Если вопрос остался — создайте новое обращение.",
            reply_markup=ticket_closed_kb(),
        )
    except Exception:  # noqa: BLE001
        logger.exception("Не удалось уведомить клиента о закрытии обращения %s", ticket_id)
    return True


async def close_ticket_by_user(db: Database, ticket: dict[str, Any]) -> bool:
    ticket_id = int(ticket["id"])
    fresh = await db.get_ticket(ticket_id)
    if not fresh or fresh["status"] == STATUS_CLOSED:
        return False
    await db.update_ticket_status(
        ticket_id, STATUS_CLOSED, system_message="Обращение закрыто пользователем."
    )
    return True
