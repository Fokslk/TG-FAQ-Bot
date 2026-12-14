from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import Settings
from bot.constants import STATUS_CLOSED, STATUS_OPEN, TICKETS_LIST_LIMIT
from bot.db import Database
from bot.handlers.helpers import safe_edit, tail_int
from bot.keyboards import (
    admin_ticket_kb,
    main_menu_kb,
    ticket_cancel_kb,
    ticket_card_kb,
    ticket_created_kb,
    tickets_list_kb,
    user_reply_notification_kb,
)
from bot.services import (
    close_ticket_by_user,
    notify_admins,
    notify_admins_new_ticket,
)
from bot.states import TicketStates
from bot.texts import ticket_card, tickets_list_text
from bot.utils import clean_text, truncate

router = Router(name="tickets")


async def _own_ticket(callback: CallbackQuery, db: Database, prefix: str):
    ticket_id = tail_int(callback.data, prefix)
    ticket = await db.get_ticket(ticket_id) if ticket_id is not None else None
    if not ticket or int(ticket["user_id"]) != callback.from_user.id:
        return None
    return ticket


@router.callback_query(F.data == "ticket:start")
async def start_ticket(
    callback: CallbackQuery, state: FSMContext, db: Database, settings: Settings
) -> None:
    await state.clear()
    user = callback.from_user
    await db.upsert_user(user.id, user.username or "", user.first_name or "")
    active = await db.count_active_tickets(user.id)
    if active >= settings.max_open_tickets:
        await callback.answer(
            f"У вас уже {active} активных обращения (лимит {settings.max_open_tickets}). "
            "Дождитесь ответа оператора — ответ придёт в этот чат.",
            show_alert=True,
        )
        return
    await state.set_state(TicketStates.message)
    await safe_edit(
        callback.message,
        "✉️ <b>Новое обращение</b>\n\n"
        "Опишите ваш вопрос одним сообщением. Оператор ответит вам здесь же в боте.",
        ticket_cancel_kb(),
    )
    await callback.answer()


@router.message(TicketStates.message, F.text, ~F.text.startswith("/"))
async def process_ticket_message(
    message: Message, state: FSMContext, db: Database, settings: Settings, bot: Bot
) -> None:
    text = (message.text or "").strip()[:2000]
    if len(text) < 5:
        await message.answer(
            "Опишите вопрос чуть подробнее (минимум 5 символов).",
            reply_markup=ticket_cancel_kb(),
        )
        return
    user = message.from_user
    active = await db.count_active_tickets(user.id)
    if active >= settings.max_open_tickets:
        await state.clear()
        tickets = await db.list_user_tickets(user.id, TICKETS_LIST_LIMIT)
        await message.answer(
            f"У вас уже {active} активных обращения (лимит {settings.max_open_tickets}). "
            "Дождитесь ответа оператора.",
            reply_markup=tickets_list_kb(tickets),
        )
        return

    await db.upsert_user(user.id, user.username or "", user.first_name or "")
    subject = truncate(clean_text(text, 80), 80)
    ticket_id = await db.create_ticket(
        user_id=user.id,
        username=user.username or "",
        first_name=user.first_name or "",
        subject=subject,
        message=text,
    )
    await state.clear()
    await message.answer(
        f"✅ <b>Обращение №{ticket_id} создано</b>\n\n"
        "Мы получили ваш вопрос и ответим в ближайшее время. Ответ придёт в этот чат.",
        reply_markup=ticket_created_kb(ticket_id),
    )
    await notify_admins_new_ticket(bot, db, settings, ticket_id, "🆕 <b>Новое обращение!</b>")


@router.message(TicketStates.message, ~F.text.startswith("/"))
async def process_ticket_non_text(message: Message) -> None:
    await message.answer(
        "Пожалуйста, опишите вопрос текстом — так оператор быстрее поймёт задачу.",
        reply_markup=ticket_cancel_kb(),
    )


@router.callback_query(F.data == "tickets:list")
async def list_tickets(callback: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    tickets = await db.list_user_tickets(callback.from_user.id, TICKETS_LIST_LIMIT)
    await safe_edit(callback.message, tickets_list_text(tickets), tickets_list_kb(tickets))
    await callback.answer()


@router.callback_query(F.data.startswith("ticket:view:"))
async def view_ticket(callback: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    ticket = await _own_ticket(callback, db, "ticket:view:")
    if not ticket:
        await callback.answer("Обращение не найдено.", show_alert=True)
        return
    messages = await db.get_ticket_messages(int(ticket["id"]))
    await safe_edit(callback.message, ticket_card(ticket, messages), ticket_card_kb(ticket))
    await callback.answer()


@router.callback_query(F.data.startswith("ticket:reply:"))
async def start_reply(callback: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    ticket = await _own_ticket(callback, db, "ticket:reply:")
    if not ticket:
        await callback.answer("Обращение не найдено.", show_alert=True)
        return
    if ticket["status"] == STATUS_CLOSED:
        await callback.answer("Обращение закрыто. Создайте новое обращение.", show_alert=True)
        return
    await state.set_state(TicketStates.reply)
    await state.update_data(reply_ticket_id=int(ticket["id"]))
    await safe_edit(
        callback.message,
        f"✍️ <b>Сообщение в обращение №{ticket['id']}</b>\n\n"
        "Напишите сообщение — оно уйдёт оператору. Ответ придёт в этот чат.",
        ticket_cancel_kb(),
    )
    await callback.answer()


@router.message(TicketStates.reply, F.text, ~F.text.startswith("/"))
async def process_reply(
    message: Message, state: FSMContext, db: Database, settings: Settings, bot: Bot
) -> None:
    data = await state.get_data()
    try:
        ticket_id = int(data.get("reply_ticket_id", 0))
    except (TypeError, ValueError):
        ticket_id = 0
    text = (message.text or "").strip()[:2000]
    if not text:
        await message.answer("Сообщение пустое. Напишите текст.", reply_markup=ticket_cancel_kb())
        return
    ticket = await db.get_ticket(ticket_id) if ticket_id else None
    if not ticket or int(ticket["user_id"]) != message.from_user.id:
        await state.clear()
        await message.answer(
            "Обращение не найдено. Откройте «🎫 Мои обращения».",
            reply_markup=main_menu_kb(),
        )
        return
    if ticket["status"] == STATUS_CLOSED:
        await state.clear()
        await message.answer(
            "Обращение уже закрыто. Если вопрос остался — создайте новое обращение.",
            reply_markup=main_menu_kb(),
        )
        return

    await db.add_ticket_message(ticket_id, "user", text, new_status=STATUS_OPEN)
    await state.clear()
    await message.answer(
        f"✅ Сообщение добавлено в обращение №{ticket_id}. Оператор ответит здесь же.",
        reply_markup=user_reply_notification_kb(ticket_id),
    )
    await notify_admins_new_ticket(
        bot, db, settings, ticket_id, f"💬 <b>Новое сообщение в обращении №{ticket_id}</b>"
    )


@router.message(TicketStates.reply, ~F.text.startswith("/"))
async def process_reply_non_text(message: Message) -> None:
    await message.answer(
        "Пожалуйста, отправьте сообщение текстом.", reply_markup=ticket_cancel_kb()
    )


@router.callback_query(F.data.startswith("ticket:close:"))
async def close_ticket(
    callback: CallbackQuery, state: FSMContext, db: Database, settings: Settings, bot: Bot
) -> None:
    await state.clear()
    ticket = await _own_ticket(callback, db, "ticket:close:")
    if not ticket:
        await callback.answer("Обращение не найдено.", show_alert=True)
        return
    if not await close_ticket_by_user(db, ticket):
        await callback.answer("Обращение уже закрыто.", show_alert=True)
        return
    fresh = await db.get_ticket(int(ticket["id"]))
    messages = await db.get_ticket_messages(int(ticket["id"]))
    assert fresh is not None
    await safe_edit(callback.message, ticket_card(fresh, messages), ticket_card_kb(fresh))
    await callback.answer("Обращение закрыто")
    await notify_admins(
        bot,
        settings.admin_ids,
        f"🔒 <b>Пользователь закрыл обращение №{fresh['id']}</b>\n\n"
        + ticket_card(fresh, messages, for_admin=True),
        reply_markup=admin_ticket_kb(fresh, status_filter="closed", page=0),
    )
