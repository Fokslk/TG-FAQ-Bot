from __future__ import annotations

import math

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import Settings
from bot.constants import ADMIN_FILTER_TITLES, ADMIN_PAGE_SIZE, STATUS_CLOSED
from bot.db import Database
from bot.filters import IsAdmin
from bot.handlers.helpers import safe_edit, split_callback
from bot.keyboards import (
    admin_cancel_kb,
    admin_list_kb,
    admin_panel_kb,
    admin_ticket_kb,
)
from bot.services import (
    admin_reply_to_ticket,
    close_ticket_by_admin,
    notify_admins,
)
from bot.states import AdminReplyStates
from bot.texts import admin_ticket_list_text, stats_text, ticket_card
from bot.utils import esc

router = Router(name="admin")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


def _parse_list_callback(data: str | None) -> tuple[str, int]:
    parts = split_callback(data)
    # adm:list:<filter>:<page>
    status_filter = parts[2] if len(parts) > 2 and parts[2] in ADMIN_FILTER_TITLES else "all"
    page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
    return status_filter, page


def _parse_ticket_callback(data: str | None) -> tuple[int, str, int] | None:
    parts = split_callback(data)
    # adm:<action>:<ticket_id>:<filter>:<page>
    if len(parts) < 3:
        return None
    try:
        ticket_id = int(parts[2])
    except ValueError:
        return None
    status_filter = parts[3] if len(parts) > 3 and parts[3] in ADMIN_FILTER_TITLES else "open"
    page = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0
    return ticket_id, status_filter, page


def _operator_label(callback: CallbackQuery) -> str:
    user = callback.from_user
    if user.username:
        return f"@{esc(user.username)}"
    return esc(user.full_name or str(user.id))


@router.message(Command("admin"))
async def admin_panel(
    message: Message, db: Database, settings: Settings, state: FSMContext
) -> None:
    await state.clear()
    user = message.from_user
    await db.upsert_user(user.id, user.username or "", user.first_name or "")
    stats = await db.get_stats()
    await message.answer(stats_text(stats, settings), reply_markup=admin_panel_kb(stats))


@router.callback_query(F.data == "adm:panel")
async def admin_panel_cb(callback: CallbackQuery, db: Database, settings: Settings) -> None:
    stats = await db.get_stats()
    await safe_edit(callback.message, stats_text(stats, settings), admin_panel_kb(stats))
    await callback.answer()


@router.callback_query(F.data.startswith("adm:list:"))
async def admin_list(callback: CallbackQuery, db: Database) -> None:
    status_filter, page = _parse_list_callback(callback.data)
    total = await db.count_tickets(status_filter)
    pages = max(1, math.ceil(total / ADMIN_PAGE_SIZE))
    page = max(0, min(page, pages - 1))
    tickets = await db.list_tickets(
        status_filter, limit=ADMIN_PAGE_SIZE, offset=page * ADMIN_PAGE_SIZE
    )
    await safe_edit(
        callback.message,
        admin_ticket_list_text(tickets, ADMIN_FILTER_TITLES[status_filter], page, pages),
        admin_list_kb(tickets, status_filter=status_filter, page=page, pages=pages),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm:view:"))
async def admin_view(callback: CallbackQuery, db: Database) -> None:
    parsed = _parse_ticket_callback(callback.data)
    if not parsed:
        await callback.answer("Обращение не найдено.", show_alert=True)
        return
    ticket_id, status_filter, page = parsed
    ticket = await db.get_ticket(ticket_id)
    if not ticket:
        await callback.answer("Обращение не найдено.", show_alert=True)
        return
    messages = await db.get_ticket_messages(ticket_id)
    await safe_edit(
        callback.message,
        ticket_card(ticket, messages, for_admin=True),
        admin_ticket_kb(ticket, status_filter=status_filter, page=page),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm:reply:"))
async def admin_reply_start(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    parsed = _parse_ticket_callback(callback.data)
    if not parsed:
        await callback.answer("Обращение не найдено.", show_alert=True)
        return
    ticket_id, status_filter, page = parsed
    ticket = await db.get_ticket(ticket_id)
    if not ticket:
        await callback.answer("Обращение не найдено.", show_alert=True)
        return
    if ticket["status"] == STATUS_CLOSED:
        await callback.answer(
            "Обращение закрыто — ответить нельзя. Если вопрос остался, попросите клиента "
            "создать новое обращение.",
            show_alert=True,
        )
        return
    await state.set_state(AdminReplyStates.reply)
    await state.update_data(reply_ticket_id=ticket_id, status_filter=status_filter, page=page)
    client = esc(ticket["first_name"] or "без имени")
    if ticket["username"]:
        client += f" (@{esc(ticket['username'])})"
    await safe_edit(
        callback.message,
        f"💬 <b>Ответ на обращение №{ticket_id}</b>\n\n"
        f"Клиент: {client}\n"
        f"Тема: {esc(ticket['subject'])}\n\n"
        "Напишите ответ одним сообщением — он уйдёт клиенту в этот чат. "
        "Обращение перейдёт в статус «💬 Есть ответ поддержки».",
        admin_cancel_kb(),
    )
    await callback.answer()


@router.message(AdminReplyStates.reply, F.text, ~F.text.startswith("/"))
async def admin_reply_message(
    message: Message, state: FSMContext, db: Database, settings: Settings, bot: Bot
) -> None:
    data = await state.get_data()
    try:
        ticket_id = int(data.get("reply_ticket_id", 0))
    except (TypeError, ValueError):
        ticket_id = 0
    status_filter = str(data.get("status_filter") or "open")
    if status_filter not in ADMIN_FILTER_TITLES:
        status_filter = "open"
    try:
        page = int(data.get("page", 0))
    except (TypeError, ValueError):
        page = 0

    raw = (message.text or "").strip()
    truncated = len(raw) > 2000
    reply_text = raw[:2000]
    if not reply_text:
        await message.answer(
            "Ответ пустой. Напишите текст ответа.", reply_markup=admin_cancel_kb()
        )
        return

    ticket = await db.get_ticket(ticket_id) if ticket_id else None
    if not ticket:
        await state.clear()
        stats = await db.get_stats()
        await message.answer(
            "Обращение не найдено. Открыта админ-панель.\n\n" + stats_text(stats, settings),
            reply_markup=admin_panel_kb(stats),
        )
        return
    if ticket["status"] == STATUS_CLOSED:
        await state.clear()
        messages = await db.get_ticket_messages(ticket_id)
        await message.answer(
            "Обращение уже закрыто — ответ не отправлен.\n\n"
            + ticket_card(ticket, messages, for_admin=True),
            reply_markup=admin_ticket_kb(ticket, status_filter=status_filter, page=page),
        )
        return

    delivered = await admin_reply_to_ticket(bot, db, settings, ticket, reply_text)
    await state.clear()
    fresh = await db.get_ticket(ticket_id)
    assert fresh is not None
    messages = await db.get_ticket_messages(ticket_id)
    if delivered:
        heading = "✅ Ответ отправлен клиенту."
    else:
        heading = (
            "⚠️ Ответ сохранён, но доставить его клиенту не удалось — возможно, клиент "
            "заблокировал бота."
        )
    if truncated:
        heading += " Сообщение обрезано до 2000 символов."
    await message.answer(
        heading + "\n\n" + ticket_card(fresh, messages, for_admin=True),
        reply_markup=admin_ticket_kb(fresh, status_filter=status_filter, page=page),
    )


@router.message(AdminReplyStates.reply, ~F.text.startswith("/"))
async def admin_reply_non_text(message: Message) -> None:
    await message.answer(
        "Пожалуйста, отправьте ответ текстом или нажмите «❌ Отмена».",
        reply_markup=admin_cancel_kb(),
    )


@router.callback_query(F.data == "adm:cancel_reply")
async def admin_cancel_reply(
    callback: CallbackQuery, state: FSMContext, db: Database, settings: Settings
) -> None:
    data = await state.get_data()
    await state.clear()
    try:
        ticket_id = int(data.get("reply_ticket_id", 0))
    except (TypeError, ValueError):
        ticket_id = 0
    status_filter = str(data.get("status_filter") or "open")
    if status_filter not in ADMIN_FILTER_TITLES:
        status_filter = "open"
    try:
        page = int(data.get("page", 0))
    except (TypeError, ValueError):
        page = 0
    ticket = await db.get_ticket(ticket_id) if ticket_id else None
    if ticket:
        messages = await db.get_ticket_messages(ticket_id)
        await safe_edit(
            callback.message,
            ticket_card(ticket, messages, for_admin=True),
            admin_ticket_kb(ticket, status_filter=status_filter, page=page),
        )
    else:
        stats = await db.get_stats()
        await safe_edit(callback.message, stats_text(stats, settings), admin_panel_kb(stats))
    await callback.answer("Ответ отменён")


@router.callback_query(F.data.startswith("adm:close:"))
async def admin_close(
    callback: CallbackQuery,
    state: FSMContext,
    db: Database,
    settings: Settings,
    bot: Bot,
) -> None:
    parsed = _parse_ticket_callback(callback.data)
    if not parsed:
        await callback.answer("Обращение не найдено.", show_alert=True)
        return
    ticket_id, status_filter, page = parsed
    ticket = await db.get_ticket(ticket_id)
    if not ticket:
        await callback.answer("Обращение не найдено.", show_alert=True)
        return
    if ticket["status"] == STATUS_CLOSED:
        await callback.answer("Обращение уже закрыто.", show_alert=True)
        return

    data = await state.get_data()
    try:
        replying_to = int(data.get("reply_ticket_id", 0))
    except (TypeError, ValueError):
        replying_to = 0
    if await state.get_state() == AdminReplyStates.reply.state and replying_to == ticket_id:
        await state.clear()

    await close_ticket_by_admin(bot, db, settings, ticket)
    fresh = await db.get_ticket(ticket_id)
    assert fresh is not None
    messages = await db.get_ticket_messages(ticket_id)
    await safe_edit(
        callback.message,
        ticket_card(fresh, messages, for_admin=True),
        admin_ticket_kb(fresh, status_filter=status_filter, page=page),
    )
    await notify_admins(
        bot,
        settings.admin_ids,
        f"🔒 Обращение №{ticket_id} закрыто оператором {_operator_label(callback)}.",
        reply_markup=admin_ticket_kb(fresh, status_filter="closed", page=0),
        exclude={callback.from_user.id},
    )
    await callback.answer("Обращение закрыто")
