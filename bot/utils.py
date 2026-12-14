from __future__ import annotations

import html
from datetime import datetime


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def format_dt(iso_value: str | None) -> str:
    if not iso_value:
        return "—"
    try:
        return datetime.fromisoformat(iso_value).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return iso_value


def clean_text(raw: str, limit: int = 1000) -> str:
    return " ".join((raw or "").split())[:limit]


def truncate(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def esc(value: object) -> str:
    return html.escape(str(value), quote=False)
