from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class SearchStates(StatesGroup):
    query = State()


class TicketStates(StatesGroup):
    message = State()
    reply = State()


class AdminReplyStates(StatesGroup):
    reply = State()
