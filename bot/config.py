from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=True)


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(
            f"Не задана переменная {name}. Скопируйте .env.example в .env и заполните его."
        )
    return value


def _parse_admin_ids(raw: str) -> tuple[int, ...]:
    ids: list[int] = []
    for chunk in raw.replace(";", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            ids.append(int(chunk))
        except ValueError as exc:
            raise RuntimeError(f"ADMIN_IDS: «{chunk}» не является числом.") from exc
    if not ids:
        raise RuntimeError("ADMIN_IDS пуст. Укажите хотя бы один Telegram user ID.")
    return tuple(dict.fromkeys(ids))


def _resolve_path(raw: str, default: str) -> Path:
    path = Path(raw.strip() or default)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def _int_env(name: str, default: int, minimum: int = 1, maximum: int | None = None) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        value = default
    else:
        try:
            value = int(raw)
        except ValueError as exc:
            raise RuntimeError(f"{name} должен быть целым числом.") from exc
    if value < minimum:
        raise RuntimeError(f"{name} не может быть меньше {minimum}.")
    if maximum is not None and value > maximum:
        raise RuntimeError(f"{name} не может быть больше {maximum}.")
    return value


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    admin_ids: tuple[int, ...]
    company_name: str
    operator_contact: str
    max_open_tickets: int
    search_limit: int
    db_path: Path
    kb_path: Path
    log_dir: Path

    @property
    def admins(self) -> tuple[int, ...]:
        return self.admin_ids


def load_settings() -> Settings:
    settings = Settings(
        bot_token=_required("BOT_TOKEN"),
        admin_ids=_parse_admin_ids(_required("ADMIN_IDS")),
        company_name=os.getenv("COMPANY_NAME", "Сервис «Помощь рядом»").strip()
        or "Сервис «Помощь рядом»",
        operator_contact=os.getenv("OPERATOR_CONTACT", "").strip(),
        max_open_tickets=_int_env("MAX_OPEN_TICKETS", 3, minimum=1, maximum=50),
        search_limit=_int_env("SEARCH_LIMIT", 5, minimum=1, maximum=15),
        db_path=_resolve_path(os.getenv("DB_PATH", ""), "data/faq.db"),
        kb_path=_resolve_path(os.getenv("KB_PATH", ""), "kb.json"),
        log_dir=_resolve_path(os.getenv("LOG_DIR", ""), "logs"),
    )
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    return settings
