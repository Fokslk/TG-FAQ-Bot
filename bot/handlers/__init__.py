from __future__ import annotations

from aiogram import Dispatcher

from bot.handlers import admin, common, kb, tickets


def setup_routers(dp: Dispatcher) -> None:
    """Порядок важен: FSM-сценарии и админка раньше fallback-обработчиков."""
    dp.include_router(kb.router)
    dp.include_router(tickets.router)
    dp.include_router(admin.router)
    dp.include_router(common.router)
