from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import Settings
from bot.db import Database
from bot.handlers.helpers import safe_edit
from bot.keyboards import (
    back_menu_kb,
    main_menu_kb,
    search_empty_kb,
    search_results_kb,
)
from bot.search import search_articles
from bot.texts import (
    greeting_text,
    help_text,
    search_empty_text,
    search_results_text,
)
from bot.utils import clean_text

router = Router(name="common")


@router.message(CommandStart())
async def cmd_start(
    message: Message, state: FSMContext, db: Database, settings: Settings
) -> None:
    await state.clear()
    user = message.from_user
    await db.upsert_user(user.id, user.username or "", user.first_name or "")
    await message.answer(
        greeting_text(settings, is_admin=user.id in settings.admin_ids),
        reply_markup=main_menu_kb(),
    )


@router.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext, settings: Settings) -> None:
    await state.clear()
    await message.answer(help_text(settings), reply_markup=back_menu_kb())


@router.message(Command("cancel"))
async def cmd_cancel(
    message: Message, state: FSMContext, db: Database, settings: Settings
) -> None:
    was_active = await state.get_state() is not None
    await state.clear()
    user = message.from_user
    await db.upsert_user(user.id, user.username or "", user.first_name or "")
    text = "❌ Действие отменено.\n\n" if was_active else ""
    await message.answer(
        text
        + greeting_text(settings, is_admin=user.id in settings.admin_ids),
        reply_markup=main_menu_kb(),
    )


@router.callback_query(F.data == "menu:main")
async def menu_main(
    callback: CallbackQuery, state: FSMContext, db: Database, settings: Settings
) -> None:
    await state.clear()
    user = callback.from_user
    await db.upsert_user(user.id, user.username or "", user.first_name or "")
    await safe_edit(
        callback.message,
        greeting_text(settings, is_admin=user.id in settings.admin_ids),
        main_menu_kb(),
    )
    await callback.answer()


@router.callback_query(F.data == "fsm:cancel")
async def cancel_fsm(
    callback: CallbackQuery, state: FSMContext, db: Database, settings: Settings
) -> None:
    await state.clear()
    user = callback.from_user
    await db.upsert_user(user.id, user.username or "", user.first_name or "")
    await safe_edit(
        callback.message,
        "❌ Действие отменено.\n\n"
        + greeting_text(settings, is_admin=user.id in settings.admin_ids),
        main_menu_kb(),
    )
    await callback.answer("Отменено")


async def _answer_with_search(
    message: Message, query: str, db: Database, settings: Settings
) -> None:
    articles = await db.list_all_articles()
    results = search_articles(query, articles, settings.search_limit)
    if results:
        await message.answer(
            search_results_text(query, results), reply_markup=search_results_kb(results)
        )
    else:
        await message.answer(search_empty_text(query), reply_markup=search_empty_kb())


@router.message(F.text)
async def fallback_text(message: Message, db: Database, settings: Settings) -> None:
    text = (message.text or "").strip()
    if text.startswith("/"):
        command = text.split()[0].split("@")[0].lower()
        if command == "/admin":
            await message.answer(
                "Команда /admin доступна только администратору сервиса.",
                reply_markup=main_menu_kb(),
            )
        else:
            await message.answer(
                "Неизвестная команда. Доступны: /start — меню, /help — помощь, /cancel — отмена.",
                reply_markup=main_menu_kb(),
            )
        return

    query = clean_text(text, 200)
    if len(query) < 2:
        await message.answer(
            "Напишите вопрос чуть подробнее — например, «как вернуть товар» или «сроки доставки».",
            reply_markup=main_menu_kb(),
        )
        return
    await _answer_with_search(message, query, db, settings)


@router.message()
async def fallback_other(message: Message) -> None:
    await message.answer(
        "Пожалуйста, отправьте вопрос текстом или выберите действие кнопками.",
        reply_markup=main_menu_kb(),
    )


@router.callback_query()
async def fallback_callback(callback: CallbackQuery) -> None:
    await callback.answer(
        "Кнопка устарела или недоступна. Откройте меню /start.", show_alert=True
    )
