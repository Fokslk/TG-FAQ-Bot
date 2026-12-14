from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import aiosqlite

from bot.constants import STATUS_ANSWERED, STATUS_CLOSED, STATUS_OPEN
from bot.utils import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS sections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    emoji TEXT NOT NULL DEFAULT '',
    sort INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section_id INTEGER NOT NULL REFERENCES sections(id),
    key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    keywords TEXT NOT NULL DEFAULT '[]',
    content TEXT NOT NULL,
    sort INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT NOT NULL DEFAULT '',
    first_name TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    first_name TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    sender TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS article_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id INTEGER NOT NULL,
    helpful INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_articles_section ON articles(section_id, active);
CREATE INDEX IF NOT EXISTS idx_tickets_user ON tickets(user_id);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status, updated_at);
CREATE INDEX IF NOT EXISTS idx_ticket_messages_ticket ON ticket_messages(ticket_id);
"""


class KbError(ValueError):
    """Ошибка в файле базы знаний."""


def load_kb_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise KbError(f"Файл базы знаний не найден: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise KbError(f"Некорректный JSON в {path.name}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("sections"), list):
        raise KbError('В файле базы знаний должна быть структура {"sections": [...]}.')

    seen_sections: set[str] = set()
    seen_articles: set[str] = set()
    for section in data["sections"]:
        if not isinstance(section, dict):
            raise KbError("Раздел должен быть объектом.")
        for field in ("key", "title"):
            if not str(section.get(field, "")).strip():
                raise KbError(f"У раздела не заполнено поле {field}.")
        section_key = str(section["key"]).strip()
        if section_key in seen_sections:
            raise KbError(f"Повторяющийся ключ раздела: {section_key}")
        seen_sections.add(section_key)
        articles = section.get("articles", [])
        if not isinstance(articles, list):
            raise KbError(f"articles раздела {section_key} должен быть списком.")
        for article in articles:
            if not isinstance(article, dict):
                raise KbError("Статья должна быть объектом.")
            for field in ("key", "title", "content"):
                if not str(article.get(field, "")).strip():
                    raise KbError(f"У статьи не заполнено поле {field}.")
            article_key = str(article["key"]).strip()
            if article_key in seen_articles:
                raise KbError(f"Повторяющийся ключ статьи: {article_key}")
            seen_articles.add(article_key)
            keywords = article.get("keywords", [])
            if not isinstance(keywords, list) or not all(isinstance(k, str) for k in keywords):
                raise KbError(f"keywords статьи {article_key} должен быть списком строк.")
    return data


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("База данных не подключена. Вызовите connect().")
        return self._conn

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA foreign_keys = ON")
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @staticmethod
    def _rows(rows: list[aiosqlite.Row]) -> list[dict[str, Any]]:
        return [dict(row) for row in rows]

    @staticmethod
    def _article(row: aiosqlite.Row) -> dict[str, Any]:
        article = dict(row)
        try:
            article["keywords"] = json.loads(article.get("keywords") or "[]")
        except json.JSONDecodeError:
            article["keywords"] = []
        return article

    # ------------------------------------------------------------------ база знаний

    async def sync_kb(self, data: dict[str, Any]) -> dict[str, int]:
        conn = self.conn
        seen_sections: list[str] = []
        seen_articles: list[str] = []
        article_count = 0

        for section_sort, section in enumerate(data.get("sections", [])):
            section_key = str(section["key"]).strip()
            seen_sections.append(section_key)
            await conn.execute(
                """
                INSERT INTO sections (key, title, emoji, sort, active)
                VALUES (?, ?, ?, ?, 1)
                ON CONFLICT(key) DO UPDATE SET
                    title = excluded.title,
                    emoji = excluded.emoji,
                    sort = excluded.sort,
                    active = 1
                """,
                (
                    section_key,
                    str(section["title"]).strip(),
                    str(section.get("emoji", "")).strip(),
                    section_sort,
                ),
            )
            cursor = await conn.execute("SELECT id FROM sections WHERE key = ?", (section_key,))
            section_id = int((await cursor.fetchone())["id"])

            for article_sort, article in enumerate(section.get("articles", [])):
                article_key = str(article["key"]).strip()
                seen_articles.append(article_key)
                article_count += 1
                keywords = [str(keyword).strip() for keyword in article.get("keywords", []) if str(keyword).strip()]
                await conn.execute(
                    """
                    INSERT INTO articles (section_id, key, title, keywords, content, sort, active)
                    VALUES (?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(key) DO UPDATE SET
                        section_id = excluded.section_id,
                        title = excluded.title,
                        keywords = excluded.keywords,
                        content = excluded.content,
                        sort = excluded.sort,
                        active = 1
                    """,
                    (
                        section_id,
                        article_key,
                        str(article["title"]).strip(),
                        json.dumps(keywords, ensure_ascii=False),
                        str(article["content"]).strip(),
                        article_sort,
                    ),
                )

        if seen_sections:
            placeholders = ",".join("?" for _ in seen_sections)
            await conn.execute(
                f"UPDATE sections SET active = 0 WHERE key NOT IN ({placeholders})", seen_sections
            )
        if seen_articles:
            placeholders = ",".join("?" for _ in seen_articles)
            await conn.execute(
                f"UPDATE articles SET active = 0 WHERE key NOT IN ({placeholders})", seen_articles
            )
        await conn.commit()
        return {"sections": len(seen_sections), "articles": article_count}

    async def list_sections(self) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(
            """
            SELECT s.* FROM sections s
            WHERE s.active = 1
              AND EXISTS (SELECT 1 FROM articles a WHERE a.section_id = s.id AND a.active = 1)
            ORDER BY s.sort, s.id
            """
        )
        return self._rows(await cursor.fetchall())

    async def get_section(self, section_id: int) -> dict[str, Any] | None:
        cursor = await self.conn.execute(
            "SELECT * FROM sections WHERE id = ? AND active = 1", (section_id,)
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def list_articles(self, section_id: int) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(
            "SELECT * FROM articles WHERE section_id = ? AND active = 1 ORDER BY sort, id",
            (section_id,),
        )
        return [self._article(row) for row in await cursor.fetchall()]

    async def get_article(self, article_id: int) -> dict[str, Any] | None:
        cursor = await self.conn.execute(
            "SELECT * FROM articles WHERE id = ? AND active = 1", (article_id,)
        )
        row = await cursor.fetchone()
        return self._article(row) if row else None

    async def list_all_articles(self) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(
            """
            SELECT a.*, s.title AS section_title, s.emoji AS section_emoji
            FROM articles a
            JOIN sections s ON s.id = a.section_id
            WHERE a.active = 1 AND s.active = 1
            ORDER BY s.sort, s.id, a.sort, a.id
            """
        )
        return [self._article(row) for row in await cursor.fetchall()]

    # ------------------------------------------------------------------ пользователи

    async def upsert_user(self, user_id: int, username: str, first_name: str) -> None:
        await self.conn.execute(
            """
            INSERT INTO users (user_id, username, first_name, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name
            """,
            (user_id, username or "", first_name or "", now_iso()),
        )
        await self.conn.commit()

    async def get_user(self, user_id: int) -> dict[str, Any] | None:
        cursor = await self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

    # ------------------------------------------------------------------ обращения

    async def create_ticket(
        self,
        *,
        user_id: int,
        username: str,
        first_name: str,
        subject: str,
        message: str,
    ) -> int:
        conn = self.conn
        now = now_iso()
        try:
            await conn.execute("BEGIN IMMEDIATE")
            cursor = await conn.execute(
                """
                INSERT INTO tickets (user_id, username, first_name, subject, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, username or "", first_name or "", subject, STATUS_OPEN, now, now),
            )
            ticket_id = int(cursor.lastrowid)
            await conn.execute(
                "INSERT INTO ticket_messages (ticket_id, sender, text, created_at) VALUES (?, 'user', ?, ?)",
                (ticket_id, message, now),
            )
            await conn.commit()
            return ticket_id
        except Exception:
            await conn.rollback()
            raise

    async def count_active_tickets(self, user_id: int) -> int:
        cursor = await self.conn.execute(
            "SELECT COUNT(*) AS cnt FROM tickets WHERE user_id = ? AND status IN (?, ?)",
            (user_id, STATUS_OPEN, STATUS_ANSWERED),
        )
        return int((await cursor.fetchone())["cnt"])

    async def get_ticket(self, ticket_id: int) -> dict[str, Any] | None:
        cursor = await self.conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_ticket_messages(self, ticket_id: int) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(
            "SELECT * FROM ticket_messages WHERE ticket_id = ? ORDER BY id", (ticket_id,)
        )
        return self._rows(await cursor.fetchall())

    async def add_ticket_message(
        self,
        ticket_id: int,
        sender: str,
        text: str,
        *,
        new_status: str | None = None,
        system_message: str | None = None,
    ) -> None:
        conn = self.conn
        now = now_iso()
        try:
            await conn.execute("BEGIN IMMEDIATE")
            await conn.execute(
                "INSERT INTO ticket_messages (ticket_id, sender, text, created_at) VALUES (?, ?, ?, ?)",
                (ticket_id, sender, text, now),
            )
            if system_message:
                await conn.execute(
                    "INSERT INTO ticket_messages (ticket_id, sender, text, created_at) "
                    "VALUES (?, 'system', ?, ?)",
                    (ticket_id, system_message, now),
                )
            if new_status is not None:
                await conn.execute(
                    "UPDATE tickets SET status = ?, updated_at = ? WHERE id = ?",
                    (new_status, now, ticket_id),
                )
            else:
                await conn.execute(
                    "UPDATE tickets SET updated_at = ? WHERE id = ?", (now, ticket_id)
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    async def update_ticket_status(
        self, ticket_id: int, status: str, *, system_message: str | None = None
    ) -> None:
        conn = self.conn
        now = now_iso()
        try:
            await conn.execute("BEGIN IMMEDIATE")
            await conn.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, ticket_id),
            )
            if system_message:
                await conn.execute(
                    "INSERT INTO ticket_messages (ticket_id, sender, text, created_at) "
                    "VALUES (?, 'system', ?, ?)",
                    (ticket_id, system_message, now),
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    async def list_user_tickets(self, user_id: int, limit: int = 10) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(
            "SELECT * FROM tickets WHERE user_id = ? ORDER BY updated_at DESC, id DESC LIMIT ?",
            (user_id, limit),
        )
        return self._rows(await cursor.fetchall())

    async def list_tickets(
        self, status_filter: str | None = "all", *, limit: int = 10, offset: int = 0
    ) -> list[dict[str, Any]]:
        params: list[Any] = []
        clause = ""
        if status_filter and status_filter != "all":
            clause = "WHERE status = ?"
            params.append(status_filter)
        params.extend([int(limit), int(offset)])
        cursor = await self.conn.execute(
            f"SELECT * FROM tickets {clause} ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
            params,
        )
        return self._rows(await cursor.fetchall())

    async def count_tickets(self, status_filter: str | None = "all") -> int:
        params: list[Any] = []
        clause = ""
        if status_filter and status_filter != "all":
            clause = "WHERE status = ?"
            params.append(status_filter)
        cursor = await self.conn.execute(f"SELECT COUNT(*) AS cnt FROM tickets {clause}", params)
        return int((await cursor.fetchone())["cnt"])

    # ------------------------------------------------------------------ обратная связь

    async def add_feedback(self, article_id: int, helpful: bool) -> None:
        await self.conn.execute(
            "INSERT INTO article_feedback (article_id, helpful, created_at) VALUES (?, ?, ?)",
            (article_id, 1 if helpful else 0, now_iso()),
        )
        await self.conn.commit()

    async def get_stats(self) -> dict[str, Any]:
        cursor = await self.conn.execute("SELECT status, COUNT(*) AS cnt FROM tickets GROUP BY status")
        by_status = {row["status"]: int(row["cnt"]) for row in await cursor.fetchall()}
        cursor = await self.conn.execute("SELECT COUNT(*) AS cnt FROM users")
        users = int((await cursor.fetchone())["cnt"])
        cursor = await self.conn.execute("SELECT COUNT(*) AS cnt FROM articles WHERE active = 1")
        articles = int((await cursor.fetchone())["cnt"])
        cursor = await self.conn.execute(
            "SELECT COALESCE(SUM(helpful), 0) AS yes, COALESCE(SUM(1 - helpful), 0) AS no "
            "FROM article_feedback"
        )
        row = await cursor.fetchone()
        return {
            "total": sum(by_status.values()),
            "by_status": by_status,
            "open": by_status.get(STATUS_OPEN, 0),
            "answered": by_status.get(STATUS_ANSWERED, 0),
            "closed": by_status.get(STATUS_CLOSED, 0),
            "users": users,
            "articles": articles,
            "helpful": int(row["yes"]),
            "unhelpful": int(row["no"]),
        }
