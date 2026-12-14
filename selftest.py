"""Локальная проверка шаблона TG-FAQ-Bot без Telegram.

Запуск: python selftest.py
Скрипт создаёт временную базу, проверяет загрузку базы знаний, поиск, обращения,
уведомления, статусы, статистику, тексты и клавиатуры.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from bot.config import Settings
from bot.constants import (
    ADMIN_FILTER_TITLES,
    ADMIN_PAGE_SIZE,
    STATUS_ANSWERED,
    STATUS_CLOSED,
    STATUS_OPEN,
)
from bot.db import Database, KbError, load_kb_file
from bot.handlers.admin import _parse_list_callback, _parse_ticket_callback
from bot.keyboards import (
    admin_cancel_kb,
    admin_list_kb,
    admin_panel_kb,
    admin_ticket_kb,
    article_kb,
    article_unhelpful_kb,
    back_menu_kb,
    main_menu_kb,
    search_cancel_kb,
    search_empty_kb,
    search_results_kb,
    section_kb,
    sections_kb,
    ticket_cancel_kb,
    ticket_card_kb,
    ticket_closed_kb,
    ticket_created_kb,
    tickets_list_kb,
    user_reply_notification_kb,
)
from bot.search import normalize, search_articles, tokenize
from bot.services import (
    admin_reply_to_ticket,
    close_ticket_by_admin,
    close_ticket_by_user,
    notify_admins,
    notify_admins_new_ticket,
)
from bot.texts import (
    admin_ticket_list_text,
    article_text,
    greeting_text,
    help_text,
    search_empty_text,
    search_results_text,
    section_text,
    sections_text,
    stats_text,
    ticket_card,
    tickets_list_text,
)
from bot.utils import clean_text, esc, format_dt, truncate

BASE_DIR = Path(__file__).resolve().parent
KB_FILE = BASE_DIR / "kb.json"


class FakeBot:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.fail_for: set[int] = set()

    async def send_message(
        self,
        chat_id: int,
        text: str,
        reply_markup: Any = None,
        **kwargs: Any,
    ) -> Any:
        if int(chat_id) in self.fail_for:
            raise RuntimeError(f"chat {chat_id} недоступен")
        self.sent.append({"chat_id": int(chat_id), "text": text, "reply_markup": reply_markup})
        return SimpleNamespace(message_id=len(self.sent))


def buttons(markup: Any) -> list[Any]:
    result: list[Any] = []
    for row in markup.inline_keyboard:
        result.extend(row)
    return result


def button_texts(markup: Any) -> list[str]:
    return [button.text for button in buttons(markup)]


def callback_datas(markup: Any) -> list[str]:
    return [button.callback_data for button in buttons(markup)]


def assert_callbacks_ok(markup: Any, label: str) -> None:
    for button in buttons(markup):
        data = button.callback_data
        assert data, f"{label}: кнопка «{button.text}» без callback_data"
        assert len(data.encode("utf-8")) <= 64, f"{label}: callback_data длиннее 64 байт: {data}"
        assert " " not in data, f"{label}: пробел в callback_data: {data}"


def expect_kb_error(path: Path) -> None:
    try:
        load_kb_file(path)
    except KbError:
        return
    raise AssertionError(f"Ожидалась ошибка KbError для {path.name}")


def test_kb_validation(tmp: Path) -> None:
    data = load_kb_file(KB_FILE)
    assert len(data["sections"]) == 4
    assert sum(len(section["articles"]) for section in data["sections"]) == 12

    expect_kb_error(tmp / "missing.json")

    bad_json = tmp / "bad.json"
    bad_json.write_text("{не json", encoding="utf-8")
    expect_kb_error(bad_json)

    cases: list[tuple[str, Any]] = [
        ("no_sections.json", {"articles": []}),
        ("sections_not_list.json", {"sections": "x"}),
        ("section_no_title.json", {"sections": [{"key": "a", "articles": []}]}),
        (
            "dup_section.json",
            {"sections": [{"key": "a", "title": "A"}, {"key": "a", "title": "B"}]},
        ),
        (
            "section_articles_not_list.json",
            {"sections": [{"key": "a", "title": "A", "articles": "x"}]},
        ),
        (
            "article_no_content.json",
            {"sections": [{"key": "a", "title": "A", "articles": [{"key": "x", "title": "X"}]}]},
        ),
        (
            "dup_article.json",
            {
                "sections": [
                    {
                        "key": "a",
                        "title": "A",
                        "articles": [
                            {"key": "x", "title": "X", "content": "1"},
                            {"key": "x", "title": "Y", "content": "2"},
                        ],
                    }
                ]
            },
        ),
        (
            "bad_keywords.json",
            {
                "sections": [
                    {
                        "key": "a",
                        "title": "A",
                        "articles": [{"key": "x", "title": "X", "content": "1", "keywords": "нет"}],
                    }
                ]
            },
        ),
    ]
    for name, payload in cases:
        path = tmp / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        expect_kb_error(path)


def test_utils() -> None:
    assert clean_text("  Привет,\n\n  как   дела?  ") == "Привет, как дела?"
    assert clean_text("abcdef", 3) == "abc"
    assert truncate("abcdefgh", 5) == "abcd…"
    assert truncate("abc", 5) == "abc"
    assert esc("<b>&") == "&lt;b&gt;&amp;"
    assert format_dt("2026-12-15T10:30:00+03:00") == "15.12.2026 10:30"
    assert format_dt(None) == "—"
    assert format_dt("не дата") == "не дата"
    assert normalize("Ёлка, ДОСТАВКА!") == "елка доставка"
    assert tokenize("в и на дом") == ["на", "дом"]
    assert _parse_list_callback("adm:list:open:2") == ("open", 2)
    assert _parse_list_callback("adm:list:bad:-1") == ("all", 0)
    assert _parse_list_callback(None) == ("all", 0)
    assert _parse_ticket_callback("adm:reply:12:answered:3") == (12, "answered", 3)
    assert _parse_ticket_callback("adm:view:7:closed:0") == (7, "closed", 0)
    assert _parse_ticket_callback("adm:view:7:unknown:0") == (7, "open", 0)
    assert _parse_ticket_callback("adm:view:x:open:0") is None
    assert _parse_ticket_callback("adm:view") is None


def test_search(articles: list[dict[str, Any]]) -> None:
    expectations = {
        "как вернуть товар": "Условия возврата",
        "сроки доставки": "Сроки и стоимость доставки",
        "доставка": "Сроки и стоимость доставки",
        "оплата не прошла, деньги списались": "Оплата не прошла, но деньги списались",
        "промокод": "Бонусы и промокоды",
        "чеки": "Чек и документы для бухгалтерии",
        "чек": "Чек и документы для бухгалтерии",
        "самовывоз": "Самовывоз",
        "как изменить адрес доставки": "Как изменить данные заказа",
        "вернуть товар со скидкой": "Возврат товара со скидкой",
        "как оплатить картой": "Способы оплаты",
    }
    for query, expected_title in expectations.items():
        results = search_articles(query, articles, limit=5)
        assert results, f"нет результатов по запросу «{query}»"
        assert results[0][0]["title"] == expected_title, (
            f"«{query}»: ожидалась «{expected_title}», получено "
            f"{[article['title'] for article, _ in results]}"
        )
        scores = [score for _article, score in results]
        assert scores == sorted(scores, reverse=True)
        assert all(score > 0 for score in scores)

    results = search_articles("как вернуть товар", articles, limit=5)
    titles = [article["title"] for article, _ in results]
    assert "Как оформить возврат" in titles

    limited = search_articles("оплата", articles, limit=1)
    assert len(limited) == 1
    assert search_articles("оплата", articles, limit=1)[0][0]["title"] == "Способы оплаты"

    for query in ("абракадабра", "   ", "", "и на", "!!!", "ъъъъ"):
        assert search_articles(query, articles, limit=5) == [], f"ложный результат: {query!r}"
    assert search_articles("доставка", [], limit=5) == []


def test_texts_and_keyboards(settings: Settings) -> None:
    user_greeting = greeting_text(settings, is_admin=False)
    admin_greeting = greeting_text(settings, is_admin=True)
    assert settings.company_name in user_greeting
    assert "/admin" not in user_greeting
    assert "/admin" in admin_greeting

    help_block = help_text(settings)
    assert settings.operator_contact in help_block
    for command in ("/start", "/cancel", "/help"):
        assert command in help_block

    assert "пуста" in sections_text([])
    sections = [
        {"id": 1, "key": "delivery", "title": "Доставка", "emoji": "🚚"},
        {"id": 2, "key": "pay", "title": "Оплата", "emoji": "💳"},
    ]
    assert "Выберите тему" in sections_text(sections)
    section_markup = sections_kb(sections)
    assert "🚚 Доставка" in button_texts(section_markup)
    assert "kb:section:1" in callback_datas(section_markup)

    article = {
        "id": 10,
        "section_id": 1,
        "title": "Сроки доставки",
        "content": "Доставим за 1–2 дня.",
        "keywords": ["доставка"],
    }
    section = {"id": 1, "title": "Доставка", "emoji": "🚚"}
    assert any("Сроки доставки" in text for text in button_texts(section_kb([article])))
    section_block = section_text(section, [article])
    assert "Доставка" in section_block and "Выберите вопрос" in section_block
    assert "нет статей" in section_text(section, [])
    article_block = article_text(article)
    assert "Сроки доставки" in article_block and "1–2 дня" in article_block
    assert "полезен" in article_block

    found = search_results_text("доставка <срочно>", [(article, 8)])
    assert "доставка &lt;срочно&gt;" in found and "Сроки доставки" in found
    assert "Ничего не нашлось" in search_empty_text("абракадабра")

    assert "нет обращений" in tickets_list_text([])
    ticket_open = {
        "id": 1,
        "user_id": 777,
        "username": "tutid",
        "first_name": "Дмитрий",
        "subject": "Не пришёл <чек>",
        "status": STATUS_OPEN,
        "created_at": "2026-12-14T10:00:00+03:00",
        "updated_at": "2026-12-14T10:05:00+03:00",
    }
    messages = [
        {"sender": "user", "text": "Оплатил <b>заказ</b>, чек не пришёл.", "created_at": "2026-12-14T10:00:00+03:00"},
        {"sender": "admin", "text": "Проверьте папку «Спам».", "created_at": "2026-12-14T10:05:00+03:00"},
    ]
    user_card = ticket_card(ticket_open, messages, for_admin=False)
    assert "Обращение №1" in user_card
    assert "👤 Вы" in user_card and "💬 Поддержка" in user_card
    assert "&lt;b&gt;заказ&lt;/b&gt;" in user_card
    assert "<b>заказ</b>" not in user_card
    assert "@tutid" not in user_card

    admin_card = ticket_card(ticket_open, messages, for_admin=True)
    assert "👤 Клиент" in admin_card and "💬 Оператор" in admin_card
    assert "Клиент: @tutid (ID <code>777</code>)" in admin_card
    assert "Не пришёл &lt;чек&gt;" in admin_card

    ticket_answered = dict(ticket_open, status=STATUS_ANSWERED)
    ticket_closed = dict(ticket_open, status=STATUS_CLOSED)
    list_block = tickets_list_text([ticket_answered, ticket_closed])
    assert "Есть ответ поддержки" in list_block and "Закрыто" in list_block

    stats = {
        "total": 9,
        "by_status": {STATUS_OPEN: 7, STATUS_ANSWERED: 1, STATUS_CLOSED: 1},
        "open": 7,
        "answered": 1,
        "closed": 1,
        "users": 3,
        "articles": 12,
        "helpful": 4,
        "unhelpful": 1,
    }
    stats_block = stats_text(stats, settings)
    assert settings.company_name in stats_block
    assert "Статей в базе знаний: 12" in stats_block
    assert "Ждут ответа оператора: 7" in stats_block
    assert "👍 4 · 👎 1" in stats_block

    list_text = admin_ticket_list_text([ticket_open], ADMIN_FILTER_TITLES["open"], 0, 2)
    assert "стр. 1/2" in list_text and "№1" in list_text and "@tutid" in list_text
    assert "нет" in admin_ticket_list_text([], ADMIN_FILTER_TITLES["closed"], 0, 1)

    long_article = dict(article, id=12345, title="Очень длинный заголовок статьи " * 3)
    long_ticket = dict(ticket_open, id=98765, subject="Очень длинная тема обращения " * 3)
    long_tickets = [dict(long_ticket, id=98000 + i) for i in range(ADMIN_PAGE_SIZE)]
    markups: list[tuple[str, Any]] = [
        ("main_menu_kb", main_menu_kb()),
        ("back_menu_kb", back_menu_kb()),
        ("sections_kb", sections_kb(sections)),
        ("section_kb", section_kb([long_article])),
        ("article_kb", article_kb(article)),
        ("search_cancel_kb", search_cancel_kb()),
        ("search_results_kb", search_results_kb([(long_article, 5)])),
        ("search_empty_kb", search_empty_kb()),
        ("article_unhelpful_kb", article_unhelpful_kb()),
        ("ticket_cancel_kb", ticket_cancel_kb()),
        ("ticket_created_kb", ticket_created_kb(12345)),
        ("tickets_list_kb", tickets_list_kb([long_ticket])),
        ("ticket_card_kb_open", ticket_card_kb(ticket_open)),
        ("ticket_card_kb_closed", ticket_card_kb(ticket_closed)),
        ("ticket_closed_kb", ticket_closed_kb()),
        ("user_reply_notification_kb", user_reply_notification_kb(12345)),
        ("admin_panel_kb", admin_panel_kb(stats)),
        (
            "admin_list_kb",
            admin_list_kb(long_tickets, status_filter="all", page=1, pages=3),
        ),
        ("admin_ticket_kb_open", admin_ticket_kb(ticket_open, status_filter="open", page=2)),
        ("admin_ticket_kb_closed", admin_ticket_kb(ticket_closed, status_filter="closed", page=0)),
        ("admin_cancel_kb", admin_cancel_kb()),
    ]
    for label, markup in markups:
        assert_callbacks_ok(markup, label)

    assert "adm:reply:1:open:2" in callback_datas(
        admin_ticket_kb(ticket_open, status_filter="open", page=2)
    )
    assert "adm:list:closed:0" in callback_datas(
        admin_ticket_kb(ticket_closed, status_filter="closed", page=0)
    )
    assert "ticket:reply:1" in callback_datas(ticket_card_kb(ticket_open))
    assert "ticket:reply:1" not in callback_datas(ticket_card_kb(ticket_closed))
    assert "adm:reply:1:open:0" not in callback_datas(
        admin_ticket_kb(ticket_closed, status_filter="closed", page=0)
    )


async def test_database(db: Database, kb_data: dict[str, Any], settings: Settings) -> None:
    # --- синхронизация базы знаний
    synced = await db.sync_kb(kb_data)
    assert synced == {"sections": 4, "articles": 12}
    sections = await db.list_sections()
    assert [section["title"] for section in sections] == [
        "Доставка и самовывоз",
        "Оплата и чеки",
        "Возврат и обмен",
        "Аккаунт и заказы",
    ]
    section_ids = {section["key"]: section["id"] for section in sections}
    articles = await db.list_all_articles()
    assert len(articles) == 12
    article_ids = {article["key"]: article["id"] for article in articles}
    assert articles[0]["section_title"] == "Доставка и самовывоз"
    assert isinstance(articles[0]["keywords"], list) and articles[0]["keywords"]

    for section in sections:
        section_articles = await db.list_articles(section["id"])
        assert len(section_articles) == 3
        for article in section_articles:
            assert article["section_id"] == section["id"]

    test_search(articles)

    account_id = section_ids["account"]
    receipt_id = article_ids["receipt"]
    failed_id = article_ids["payment-failed"]
    account_article_id = article_ids["account-change"]

    reduced = copy.deepcopy(kb_data)
    reduced["sections"] = [s for s in reduced["sections"] if s["key"] != "account"]
    for section in reduced["sections"]:
        if section["key"] == "payment":
            section["articles"] = [a for a in section["articles"] if a["key"] != "receipt"]
    assert await db.sync_kb(reduced) == {"sections": 3, "articles": 8}
    assert len(await db.list_sections()) == 3
    assert await db.get_section(account_id) is None
    assert await db.get_article(account_article_id) is None
    assert await db.get_article(receipt_id) is None
    assert await db.get_article(failed_id) is not None
    assert len(await db.list_articles(section_ids["payment"])) == 2
    assert len(await db.list_all_articles()) == 8

    assert await db.sync_kb(kb_data) == {"sections": 4, "articles": 12}
    assert len(await db.list_sections()) == 4
    assert await db.get_article(account_article_id) is not None
    assert len(await db.list_all_articles()) == 12
    assert await db.get_section(999999) is None
    assert await db.get_article(999999) is None

    # --- пользователи
    await db.upsert_user(1, "old_name", "Дмитрий")
    await db.upsert_user(1, "tutid", "Дмитрий")
    await db.upsert_user(2, "petr", "Пётр")
    await db.upsert_user(3, "anna", "Анна")
    user = await db.get_user(1)
    assert user and user["username"] == "tutid" and user["first_name"] == "Дмитрий"
    assert await db.get_user(999) is None

    # --- обратная связь
    await db.add_feedback(failed_id, True)
    await db.add_feedback(receipt_id, False)

    # --- обращения: создание и переписка
    t1 = await db.create_ticket(
        user_id=1,
        username="tutid",
        first_name="Дмитрий",
        subject="Не пришёл чек",
        message="Оплатил заказ, но чек на почту не пришёл. Что делать?",
    )
    t2 = await db.create_ticket(
        user_id=1,
        username="tutid",
        first_name="Дмитрий",
        subject="Когда привезут заказ?",
        message="Оформил доставку вчера, когда ждать курьера?",
    )
    t3 = await db.create_ticket(
        user_id=2,
        username="petr",
        first_name="Пётр",
        subject="Вопрос по оплате",
        message="Можно оплатить наличными курьеру?",
    )
    assert (t1, t2, t3) == (1, 2, 3)
    assert await db.count_active_tickets(1) == 2
    assert await db.count_active_tickets(2) == 1
    assert await db.count_active_tickets(3) == 0
    assert await db.count_tickets("all") == 3
    assert await db.count_tickets(STATUS_OPEN) == 3
    assert await db.count_tickets(STATUS_ANSWERED) == 0
    assert await db.count_tickets(STATUS_CLOSED) == 0

    ticket = await db.get_ticket(t1)
    assert ticket is not None and ticket["status"] == STATUS_OPEN
    messages = await db.get_ticket_messages(t1)
    assert len(messages) == 1 and messages[0]["sender"] == "user"
    assert "чек на почту не пришёл" in messages[0]["text"]

    await db.add_ticket_message(t1, "admin", "Проверьте папку «Спам».", new_status=STATUS_ANSWERED)
    assert (await db.get_ticket(t1))["status"] == STATUS_ANSWERED
    assert await db.count_active_tickets(1) == 2
    assert await db.count_tickets(STATUS_ANSWERED) == 1
    assert [t["id"] for t in await db.list_tickets(STATUS_ANSWERED)] == [t1]
    messages = await db.get_ticket_messages(t1)
    assert [m["sender"] for m in messages] == ["user", "admin"]
    assert messages[-1]["text"] == "Проверьте папку «Спам»."

    await db.add_ticket_message(
        t1,
        "user",
        "Проверил, письма нет.",
        new_status=STATUS_OPEN,
        system_message="Клиент вернул обращение в работу.",
    )
    assert (await db.get_ticket(t1))["status"] == STATUS_OPEN
    messages = await db.get_ticket_messages(t1)
    assert [m["sender"] for m in messages] == ["user", "admin", "user", "system"]
    assert messages[2]["text"] == "Проверил, письма нет."
    assert messages[3]["text"] == "Клиент вернул обращение в работу."

    await db.update_ticket_status(t1, STATUS_CLOSED, system_message="Обращение закрыто оператором.")
    assert (await db.get_ticket(t1))["status"] == STATUS_CLOSED
    messages = await db.get_ticket_messages(t1)
    assert len(messages) == 5 and messages[-1]["sender"] == "system"
    assert await db.count_active_tickets(1) == 1
    assert await db.count_tickets(STATUS_CLOSED) == 1

    t4 = await db.create_ticket(
        user_id=2,
        username="petr",
        first_name="Пётр",
        subject="Не могу войти в личный кабинет",
        message="При входе пишет ошибку 500.",
    )
    await db.add_ticket_message(
        t4, "admin", "Попробуйте войти с другого браузера.", new_status=STATUS_ANSWERED
    )
    extra_ids = []
    for index in range(1, 6):
        extra_ids.append(
            await db.create_ticket(
                user_id=3,
                username="anna",
                first_name="Анна",
                subject=f"Тестовое обращение {index}",
                message="Текст обращения для проверки пагинации и списков.",
            )
        )
    t5, t6, t7, t8, t9 = extra_ids
    assert await db.count_tickets("all") == 9
    assert await db.count_tickets(STATUS_OPEN) == 7
    assert await db.count_tickets(STATUS_ANSWERED) == 1
    assert await db.count_tickets(STATUS_CLOSED) == 1

    page1 = await db.list_tickets(STATUS_OPEN, limit=ADMIN_PAGE_SIZE, offset=0)
    page2 = await db.list_tickets(STATUS_OPEN, limit=ADMIN_PAGE_SIZE, offset=ADMIN_PAGE_SIZE)
    page3 = await db.list_tickets(STATUS_OPEN, limit=ADMIN_PAGE_SIZE, offset=ADMIN_PAGE_SIZE * 2)
    assert len(page1) == 6 and len(page2) == 1 and page3 == []
    assert len({t["id"] for t in page1 + page2}) == 7
    assert len(await db.list_tickets("all")) == 9

    user1_tickets = await db.list_user_tickets(1)
    assert {t["id"] for t in user1_tickets} == {t1, t2}
    user2_tickets = await db.list_user_tickets(2)
    assert {t["id"] for t in user2_tickets} == {t3, t4}
    user3_tickets = await db.list_user_tickets(3)
    assert {t["id"] for t in user3_tickets} == set(extra_ids)
    assert await db.list_user_tickets(999) == []
    assert await db.get_ticket(999999) is None
    assert await db.get_ticket_messages(999999) == []

    stats = await db.get_stats()
    assert stats == {
        "total": 9,
        "by_status": {STATUS_OPEN: 7, STATUS_ANSWERED: 1, STATUS_CLOSED: 1},
        "open": 7,
        "answered": 1,
        "closed": 1,
        "users": 3,
        "articles": 12,
        "helpful": 1,
        "unhelpful": 1,
    }, stats

    # --- сервисы и уведомления
    bot = FakeBot()
    delivered = await notify_admins_new_ticket(
        bot, db, settings, t2, "🆕 <b>Новое обращение!</b>"
    )
    assert delivered == 2
    assert [item["chat_id"] for item in bot.sent] == [100, 200]
    notification = bot.sent[0]
    assert "🆕 <b>Новое обращение!</b>" in notification["text"]
    assert f"Обращение №{t2}" in notification["text"]
    assert "Клиент: @tutid (ID <code>1</code>)" in notification["text"]
    assert "Когда привезут заказ?" in notification["text"]
    assert "оформил доставку вчера" in notification["text"].lower()
    markup = notification["reply_markup"]
    assert button_texts(markup)[:4] == ["💬 Ответить", "🔒 Закрыть", "🔄 Обновить", "⬅️ К списку"]
    datas = callback_datas(markup)
    assert f"adm:reply:{t2}:open:0" in datas
    assert f"adm:close:{t2}:open:0" in datas
    assert f"adm:view:{t2}:open:0" in datas
    assert "adm:list:open:0" in datas
    assert await notify_admins_new_ticket(bot, db, settings, 999999, "Тест") == 0

    bot.sent.clear()
    ticket = await db.get_ticket(t2)
    assert ticket is not None
    reply_text = "Курьер приедет завтра с 10 до 14 часов."
    assert await admin_reply_to_ticket(bot, db, settings, ticket, reply_text) is True
    fresh = await db.get_ticket(t2)
    assert fresh["status"] == STATUS_ANSWERED
    messages = await db.get_ticket_messages(t2)
    assert len(messages) == 2 and messages[-1]["sender"] == "admin"
    assert messages[-1]["text"] == reply_text
    assert len(bot.sent) == 1
    user_notice = bot.sent[0]
    assert user_notice["chat_id"] == 1
    assert f"Ответ по обращению №{t2}" in user_notice["text"]
    assert reply_text in user_notice["text"]
    assert "Мои обращения" in user_notice["text"]
    assert f"ticket:view:{t2}" in callback_datas(user_notice["reply_markup"])
    assert "tickets:list" in callback_datas(user_notice["reply_markup"])

    # ошибка доставки клиенту: ответ всё равно сохраняется
    bot.sent.clear()
    bot.fail_for = {3}
    ticket5 = await db.get_ticket(t5)
    assert ticket5 is not None
    assert await admin_reply_to_ticket(bot, db, settings, ticket5, "Ответ, который не дойдёт.") is False
    bot.fail_for.clear()
    assert bot.sent == []
    fresh5 = await db.get_ticket(t5)
    assert fresh5["status"] == STATUS_ANSWERED
    assert (await db.get_ticket_messages(t5))[-1]["text"] == "Ответ, который не дойдёт."

    # закрытие администратором
    bot.sent.clear()
    ticket3 = await db.get_ticket(t3)
    assert ticket3 is not None
    assert await close_ticket_by_admin(bot, db, settings, ticket3) is True
    fresh3 = await db.get_ticket(t3)
    assert fresh3["status"] == STATUS_CLOSED
    messages3 = await db.get_ticket_messages(t3)
    assert messages3[-1]["sender"] == "system"
    assert messages3[-1]["text"] == "Обращение закрыто оператором."
    assert len(bot.sent) == 1 and bot.sent[0]["chat_id"] == 2
    assert f"Обращение №{t3} закрыто оператором" in bot.sent[0]["text"]
    assert "ticket:start" in callback_datas(bot.sent[0]["reply_markup"])
    assert await close_ticket_by_admin(bot, db, settings, fresh3) is False
    assert len(bot.sent) == 1
    assert len(await db.get_ticket_messages(t3)) == len(messages3)

    # закрытие пользователем (обращение было отвечено)
    message_count = len(await db.get_ticket_messages(t4))
    ticket4 = await db.get_ticket(t4)
    assert ticket4 is not None
    assert await close_ticket_by_user(db, ticket4) is True
    fresh4 = await db.get_ticket(t4)
    assert fresh4["status"] == STATUS_CLOSED
    messages4 = await db.get_ticket_messages(t4)
    assert len(messages4) == message_count + 1
    assert messages4[-1]["text"] == "Обращение закрыто пользователем."
    assert await close_ticket_by_user(db, fresh4) is False
    assert len(await db.get_ticket_messages(t4)) == message_count + 1

    # закрытие пользователем открытого обращения
    ticket6 = await db.get_ticket(t6)
    assert ticket6 is not None
    assert await close_ticket_by_user(db, ticket6) is True
    assert (await db.get_ticket(t6))["status"] == STATUS_CLOSED
    assert await close_ticket_by_user(db, ticket6) is False

    stats = await db.get_stats()
    assert stats == {
        "total": 9,
        "by_status": {STATUS_OPEN: 3, STATUS_ANSWERED: 2, STATUS_CLOSED: 4},
        "open": 3,
        "answered": 2,
        "closed": 4,
        "users": 3,
        "articles": 12,
        "helpful": 1,
        "unhelpful": 1,
    }, stats

    bot.sent.clear()
    assert await notify_admins(bot, settings.admin_ids, "Привет", exclude={100}) == 1
    assert [item["chat_id"] for item in bot.sent] == [200]
    bot.sent.clear()
    bot.fail_for = {100}
    assert await notify_admins(bot, settings.admin_ids, "Привет 2") == 1
    bot.fail_for.clear()
    assert [item["chat_id"] for item in bot.sent] == [200]


async def main() -> None:
    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        test_kb_validation(tmp)
        test_utils()

        kb_data = load_kb_file(KB_FILE)
        settings = Settings(
            bot_token="123456:TEST_TOKEN",
            admin_ids=(100, 200),
            company_name="Сервис «Помощь рядом» (тест)",
            operator_contact="@support_demo",
            max_open_tickets=3,
            search_limit=5,
            db_path=tmp / "faq_test.db",
            kb_path=KB_FILE,
            log_dir=tmp / "logs",
        )
        test_texts_and_keyboards(settings)

        db = Database(tmp / "faq_test.db")
        await db.connect()
        try:
            await test_database(db, kb_data, settings)
        finally:
            await db.close()


if __name__ == "__main__":
    asyncio.run(main())
    print("selftest OK: база знаний, поиск, обращения, ответы, закрытие, статистика, тексты, клавиатуры")
