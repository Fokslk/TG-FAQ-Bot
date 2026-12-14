from __future__ import annotations

import re
from typing import Any

STOPWORDS = {
    "как", "что", "где", "для", "или", "мне", "мой", "моя", "мои", "это", "при", "без",
    "под", "про", "все", "всё", "если", "можно", "нужно", "почему", "когда", "какой",
    "какая", "какие", "какое", "есть", "нет", "ли", "вы", "вас", "вам", "мы", "нас",
    "нам", "он", "она", "они", "оно", "по", "до", "из", "на", "в", "с", "к", "у", "о",
    "об", "от", "за", "не", "ни", "а", "и", "но", "да", "же", "бы", "то", "так", "там",
    "тут", "вот", "уже", "ещё", "еще", "этот", "эта", "эти", "того", "чтобы", "чем",
    "кто", "кого", "кому", "был", "была", "было", "были", "будет", "будут", "ваш", "ваша",
    "ваши", "свой", "своя", "свои", "него", "нее", "ним", "ней", "них", "них",
}

_WORD_RE = re.compile(r"[a-zа-я0-9]+", re.IGNORECASE)


def normalize(text: str) -> str:
    return " ".join(_WORD_RE.findall((text or "").lower().replace("ё", "е")))


def tokenize(text: str) -> list[str]:
    return [token for token in normalize(text).split() if len(token) >= 2]


def stem(word: str) -> str:
    """Простое отсечение окончания: первые max(4, len-2) символа."""
    return word[: max(4, len(word) - 2)]


def _match(query_stem: str, candidate: str) -> bool:
    candidate_stem = stem(candidate)
    if query_stem == candidate_stem:
        return True
    if query_stem.startswith(candidate_stem) or candidate_stem.startswith(query_stem):
        # Короткие слова вроде «чек» / «чеки» тоже считаем совпадением,
        # но требуем общий префикс хотя бы из трёх букв.
        return min(len(query_stem), len(candidate_stem)) >= 3
    return False


def score_article(query_tokens: set[str], query_norm: str, article: dict[str, Any]) -> int:
    keywords = [normalize(str(keyword)) for keyword in article.get("keywords", [])]
    keywords = [keyword for keyword in keywords if keyword]
    title_tokens = tokenize(article.get("title", ""))
    content_tokens = tokenize(article.get("content", ""))

    score = 0
    padded_query = f" {query_norm} "
    for keyword in keywords:
        if " " in keyword:
            # фраза из ключевых слов целиком встречается в запросе
            if f" {keyword} " in padded_query or keyword in query_norm:
                score += 4
        elif keyword in query_tokens:
            score += 3

    keyword_tokens = [token for keyword in keywords for token in keyword.split() if len(token) >= 2]
    for token in query_tokens:
        token_stem = stem(token)
        matched = False
        if any(_match(token_stem, keyword_token) for keyword_token in keyword_tokens):
            score += 3
            matched = True
        if any(_match(token_stem, title_token) for title_token in title_tokens):
            score += 2
            matched = True
        if any(_match(token_stem, content_token) for content_token in content_tokens):
            score += 1
            matched = True
        if not matched:
            score -= 1
    return score


def search_articles(
    query: str, articles: list[dict[str, Any]], limit: int = 5
) -> list[tuple[dict[str, Any], int]]:
    """Ищет статьи по запросу. Возвращает список (статья, вес) по убыванию веса."""
    query_norm = normalize(query)
    all_tokens = [token for token in query_norm.split() if len(token) >= 2]
    tokens = [token for token in all_tokens if token not in STOPWORDS]
    if not tokens:
        # Запрос состоит только из служебных слов — искать нечего.
        return []
    query_tokens = set(tokens)

    scored: list[tuple[dict[str, Any], int]] = []
    for article in articles:
        score = score_article(query_tokens, query_norm, article)
        if score > 0:
            scored.append((article, score))
    scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("sort", 0)), int(pair[0]["id"])))
    # Оставляем только результаты, близкие к лучшему весу (не больше половины лидера)
    if scored:
        best = scored[0][1]
        scored = [pair for pair in scored if pair[1] >= max(1, best // 2)]
    return scored[:limit]
