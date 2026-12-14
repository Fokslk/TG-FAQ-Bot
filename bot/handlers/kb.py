from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import Settings
from bot.db import Database
from bot.handlers.helpers import safe_edit, tail_int
from bot.keyboards import (
    article_kb,
    article_unhelpful_kb,
    search_cancel_kb,
    search_empty_kb,
    search_results_kb,
    section_kb,
    sections_kb,
)
from bot.search import search_articles
from bot.states import SearchStates
from bot.texts import (
    article_text,
    search_empty_text,
    search_results_text,
    section_text,
    sections_text,
)
from bot.utils import clean_text

router = Router(name="kb")


@router.callback_query(F.data == "kb:sections")
async def show_sections(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    await state.clear()
    sections = await db.list_sections()
    await safe_edit(callback.message, sections_text(sections), sections_kb(sections))
    await callback.answer()


@router.callback_query(F.data.startswith("kb:section:"))
async def show_section(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    await state.clear()
    section_id = tail_int(callback.data, "kb:section:")
    section = await db.get_section(section_id) if section_id is not None else None
    if not section:
        await callback.answer("Раздел не найден. Откройте темы заново.", show_alert=True)
        return
    articles = await db.list_articles(section_id)
    await safe_edit(callback.message, section_text(section, articles), section_kb(articles))
    await callback.answer()


@router.callback_query(F.data.startswith("kb:article:"))
async def show_article(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    await state.clear()
    article_id = tail_int(callback.data, "kb:article:")
    article = await db.get_article(article_id) if article_id is not None else None
    if not article:
        await callback.answer("Статья не найдена. Откройте темы заново.", show_alert=True)
        return
    await safe_edit(callback.message, article_text(article), article_kb(article))
    await callback.answer()


@router.callback_query(F.data.startswith("fb:yes:"))
async def feedback_yes(callback: CallbackQuery, db: Database) -> None:
    article_id = tail_int(callback.data, "fb:yes:")
    article = await db.get_article(article_id) if article_id is not None else None
    if not article:
        await callback.answer("Статья не найдена.", show_alert=True)
        return
    await db.add_feedback(article_id, True)
    await callback.answer("👍 Спасибо! Рады, что помогли.")


@router.callback_query(F.data.startswith("fb:no:"))
async def feedback_no(callback: CallbackQuery, db: Database) -> None:
    article_id = tail_int(callback.data, "fb:no:")
    article = await db.get_article(article_id) if article_id is not None else None
    if not article:
        await callback.answer("Статья не найдена.", show_alert=True)
        return
    await db.add_feedback(article_id, False)
    await callback.answer("Жаль, что не помогло 😕")
    await callback.message.answer(
        "Не нашли ответ на свой вопрос? Напишите оператору — он ответит прямо в этом чате.",
        reply_markup=article_unhelpful_kb(),
    )


@router.callback_query(F.data == "kb:search")
async def start_search(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(SearchStates.query)
    await safe_edit(
        callback.message,
        "🔍 <b>Поиск по базе знаний</b>\n\n"
        "Напишите вопрос или ключевые слова — например, «как вернуть товар» или «сроки доставки».",
        search_cancel_kb(),
    )
    await callback.answer()


@router.message(SearchStates.query, F.text, ~F.text.startswith("/"))
async def process_search(
    message: Message, state: FSMContext, db: Database, settings: Settings
) -> None:
    query = clean_text(message.text or "", 200)
    if len(query) < 2:
        await message.answer(
            "Слишком короткий запрос. Напишите хотя бы пару слов, например: «доставка» или «возврат товара».",
            reply_markup=search_cancel_kb(),
        )
        return
    articles = await db.list_all_articles()
    results = search_articles(query, articles, settings.search_limit)
    await state.clear()
    if results:
        await message.answer(
            search_results_text(query, results),
            reply_markup=search_results_kb(results),
        )
    else:
        await message.answer(search_empty_text(query), reply_markup=search_empty_kb())


@router.message(SearchStates.query, ~F.text.startswith("/"))
async def process_search_non_text(message: Message) -> None:
    await message.answer(
        "Пожалуйста, напишите поисковый запрос текстом.", reply_markup=search_cancel_kb()
    )
