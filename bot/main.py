from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, ErrorEvent

from bot.config import Settings, load_settings
from bot.db import Database, KbError, load_kb_file
from bot.handlers import setup_routers
from bot.logging_setup import setup_logging
from bot.services import notify_admins
from bot.utils import esc

logger = logging.getLogger("bot")


async def main() -> None:
    try:
        settings: Settings = load_settings()
    except RuntimeError as exc:
        print(f"Ошибка конфигурации: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    setup_logging(settings.log_dir)

    try:
        kb_data = load_kb_file(settings.kb_path)
    except KbError as exc:
        logger.error("Ошибка базы знаний: %s", exc)
        print(f"Ошибка базы знаний: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    db = Database(settings.db_path)
    await db.connect()
    try:
        synced = await db.sync_kb(kb_data)
        logger.info(
            "База знаний загружена: разделов %s, статей %s",
            synced["sections"],
            synced["articles"],
        )
    except Exception:
        await db.close()
        raise

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp["settings"] = settings
    dp["db"] = db
    setup_routers(dp)

    @dp.errors()
    async def on_error(event: ErrorEvent) -> bool:
        if isinstance(event.exception, TelegramNetworkError):
            # Сеть до api.telegram.org может моргнуть — не пытаемся сразу отправлять
            # уведомление администраторам, чтобы не ждать таймаут повторно.
            logger.warning("Сетевая ошибка Telegram: %s", event.exception)
            return True
        logger.exception("Необработанная ошибка: %s", event.exception, exc_info=event.exception)
        await notify_admins(
            bot,
            settings.admin_ids,
            f"⚠️ <b>Ошибка бота</b>\n<code>{esc(event.exception)}</code>",
        )
        return True

    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Главное меню"),
                BotCommand(command="help", description="Помощь"),
                BotCommand(command="cancel", description="Отменить действие"),
            ]
        )
        await bot.delete_webhook(drop_pending_updates=True)
        logger.info(
            "Бот запущен. Сервис: %s. Администраторы: %s. Статей: %s",
            settings.company_name,
            settings.admin_ids,
            synced["articles"],
        )
        await dp.start_polling(bot)
    except TelegramUnauthorizedError as exc:
        logger.error("Telegram отклонил BOT_TOKEN: %s", exc)
        print(
            "Ошибка: Telegram отклонил токен бота. Проверьте BOT_TOKEN в .env.",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc
    finally:
        await db.close()
        await bot.session.close()
        logger.info("Бот остановлен.")


def run() -> None:
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
