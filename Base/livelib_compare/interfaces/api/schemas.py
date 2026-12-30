"""Typed payload models и централизованная validation boundary Flask API.

Модуль описывает входные payload contracts в виде dataclasses и единый тип
validation ошибок. Он не меняет существующие ключи/сообщения/статусы ответов:
parse-функции воспроизводят текущие validation правила byte-in-byte, а
`ValidationError` централизованно преобразуется в JSON error response.
"""

import re
from dataclasses import dataclass, field
from typing import Any, List, Optional

from config import RE_AUTHOR_URL, RE_BOOK_URL
from livelib_compare.domain.normalization import WORK_FORM_LABELS
from livelib_compare.domain.poem_titles import CARD_KINDS, split_poem_title


class ValidationError(Exception):
    """Validation ошибка входного payload с contract ответа API."""

    def __init__(self, message, status=400, extra=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = dict(extra or {})

    def response_payload(self):
        payload = {"error": self.message}
        payload.update(self.extra)
        return payload


def strip_url_noise(url):
    """Убирает query/fragment так же, как текущие endpoints."""
    return url.split("?")[0].split("#")[0]


def require_book_url(raw, message="Некорректный URL книги"):
    """Валидирует book URL по существующему regex contract."""
    url = (raw or "").strip()
    if not url or not RE_BOOK_URL.match(strip_url_noise(url)):
        raise ValidationError(message)
    return url


@dataclass
class ParseEditionPayload:
    url: str


@dataclass
class ParseBooksPayload:
    urls: List[str]


@dataclass
class ParseAuthorPayload:
    url: str
    with_series: bool = True


@dataclass
class SeriesIndexPayload:
    url: str


@dataclass
class NormalizeContentPayload:
    text: str
    url: str = ""


@dataclass
class FillContentPayload:
    url: str
    items: List[dict]
    premod_results: List[dict] = field(default_factory=list)
    merge_payload: dict = None  # решения fill-merge preview (state_fingerprint + decisions)
    fresh_book: bool = False  # книга только что создана программой — содержание заведомо пустое


@dataclass
class SearchContentPayload:
    url: str
    items: List[dict]


@dataclass
class ResearchItemsPayload:
    book_url: str
    items: List[dict]


@dataclass
class LoadActiveContentPayload:
    url: str


@dataclass
class UpdateContentPayload:
    url: str
    items: List[dict]
    premod_results: List[dict] = field(default_factory=list)
    confirmed_plan: dict = None  # preview plan из /update_content_preview (LLC-053)


@dataclass
class CopyContentPayload:
    source_url: str
    target_url: str


def parse_parse_edition_payload(body):
    url = (body.get("url", "") or "").strip()
    if not url or "livelib.ru" not in url:
        raise ValidationError("Некорректный URL")
    return ParseEditionPayload(url=url)


def parse_parse_books_payload(body):
    urls = body.get("urls", [])
    clean = []
    bad = []
    for i, u in enumerate(urls, 1):
        u = u.strip()
        if not u:
            continue
        u = strip_url_noise(u)
        if RE_BOOK_URL.match(u):
            clean.append(u)
        else:
            bad.append(str(i))
    if bad:
        raise ValidationError(
            f"Некорректные ссылки (строки {', '.join(bad)}). Формат: https://www.livelib.ru/book/1234567890-название"
        )
    if len(clean) < 2:
        raise ValidationError("Нужно минимум 2 корректные ссылки на книги")
    if len(clean) > 20:
        raise ValidationError("Максимум 20 ссылок")
    return ParseBooksPayload(urls=clean)


def parse_parse_author_payload(body):
    url = (body.get("url", "") or "").strip()
    if not url or not RE_AUTHOR_URL.match(url):
        raise ValidationError(
            "Некорректный URL автора. Формат: https://www.livelib.ru/author/12345/latest/paper-... или /top/paper-..."
        )
    return ParseAuthorPayload(url=url, with_series=bool(body.get("with_series", True)))


def enrich_items_with_premod(items, premod_results):
    """Переносит выбор премодерации в items через legacy keys (LLC-055).

    `_premod_value` — work_id выбранного пользователем варианта;
    `_force_text` — пользовательский поиск не дал совпадения, добавлять текстом;
    `_premod_unsure` — средний кандидат, не подтверждённый архивариусом;
    `_add_form` — форма (genre_id), которую архивариус видел на экране и решил
    дополнить у произведения без формы.
    Возвращает новый list; исходные item dicts не мутируются.
    """
    final_items = []
    for i, item in enumerate(items):
        fi = dict(item)
        if premod_results and i < len(premod_results):
            pr = premod_results[i]
            if isinstance(pr, dict):
                if pr.get("best_match"):
                    fi["_premod_value"] = pr["best_match"].get("value", "")
                    fi["_premod_text"] = pr["best_match"].get("text", "")
                    if pr["best_match"].get("suggested"):
                        fi["_premod_unsure"] = True
                    if str(pr.get("add_form") or "") in WORK_FORM_LABELS:
                        fi["_add_form"] = str(pr["add_form"])
                    rename = pr.get("rename")
                    # виды переименований (29.12.2026): дополнение первой
                    # строкой (стихотворная форма), замена прямых кавычек на
                    # ёлочки, дополнение альтернативным названием в скобках.
                    # Общий критерий — осмысленная непустая пара: предложение
                    # считает машина, но включает его архивариус галочкой
                    if isinstance(rename, dict):
                        _to = str(rename.get("to") or "").strip()
                        _from = str(rename.get("from") or "").strip()
                        if len(_to) >= 3 and _from and _to != _from:
                            fi["_rename"] = {"from": _from, "to": _to}
                # другие неполные карточки этого стихотворения — на вид архивариусу
                fi["_check_cards"] = [
                    {
                        "title": str(c.get("title") or ""), "value": str(c["value"]),
                        "kind": c["kind"],
                    }
                    for c in pr.get("check_cards") or []
                    if isinstance(c, dict) and str(c.get("value") or "").isdigit()
                    and c.get("kind") in (*CARD_KINDS, "full", "fulldupe")
                ]
                if pr.get("rejected") and not pr.get("best_match"):
                    fi["_premod_rejected"] = True
                if pr.get("searched") and not pr.get("best_match"):
                    fi["_force_text"] = True
        if fi.get("is_new_work"):
            # решение архивариуса «создать новое произведение» сильнее любых
            # результатов поиска: ни найденный вариант, ни отсутствие такового
            # не должны превращать строку в существующее произведение или
            # текст — при заполнении она всегда идёт в форму создания
            fi.pop("_premod_value", None)
            fi.pop("_premod_text", None)
            fi.pop("_premod_unsure", None)
            fi.pop("_add_form", None)
            fi.pop("_rename", None)
            fi.pop("_force_text", None)
        if not fi.get("_premod_value") and not fi.get("_force_text"):
            wid = fi.get("work_id", "")
            if wid and fi.get("is_work") and not fi.get("is_new_work"):
                fi["_premod_value"] = wid
        final_items.append(fi)
    return final_items


def parse_normalize_content_payload(body):
    text = body.get("text", "")
    if not text.strip():
        raise ValidationError("Текст пуст")
    return NormalizeContentPayload(text=text, url=(body.get("url") or "").strip())


def parse_fill_content_payload(body):
    url = require_book_url(
        body.get("url", ""),
        message="Некорректный URL книги. Формат: https://www.livelib.ru/book/1234567890-название",
    )
    items = body.get("items", [])
    if not items:
        raise ValidationError("Список произведений пуст")
    premod_results = body.get("premod_results", []) or []
    if premod_results and len(premod_results) != len(items):
        # LLC-055: несовместимые данные — понятная ошибка вместо молчаливого
        # отбрасывания пользовательского выбора премодерации
        raise ValidationError(
            f"premod_results не совпадает по длине с items "
            f"({len(premod_results)} != {len(items)}) — повторите премодерацию"
        )
    merge_payload = body.get("merge_payload") or None
    fresh_book = bool(body.get("fresh_book"))
    return FillContentPayload(
        url=url, items=items, premod_results=premod_results, merge_payload=merge_payload,
        fresh_book=fresh_book,
    )


def parse_search_content_payload(body):
    url = require_book_url(body.get("url", ""))
    items = body.get("items", [])
    if not items:
        raise ValidationError("Список пуст")
    return SearchContentPayload(url=url, items=items)


def parse_research_items_payload(body):
    book_url = (body.get("book_url", "") or "").strip()
    items = body.get("items", [])
    if not book_url or not items:
        # Текущий contract: HTTP 200 с error/results ключами одновременно.
        raise ValidationError(
            "book_url и items обязательны", status=200, extra={"results": {}}
        )
    return ResearchItemsPayload(book_url=book_url, items=items)


def parse_load_active_content_payload(body):
    url = require_book_url(body.get("url", ""))
    return LoadActiveContentPayload(url=url)


def parse_update_content_payload(body):
    url = require_book_url(body.get("url", ""))
    # Empty items list = delete all content (allowed)
    return UpdateContentPayload(
        url=url,
        items=body.get("items", []),
        premod_results=body.get("premod_results", []),
        confirmed_plan=body.get("confirmed_plan"),
    )


def parse_copy_content_payload(body):
    source_url = (body.get("source_url", "") or "").strip()
    target_url = (body.get("target_url", "") or "").strip()
    for label, url in [("источника", source_url), ("получателя", target_url)]:
        if not url or not RE_BOOK_URL.match(strip_url_noise(url)):
            raise ValidationError(
                f"Некорректный URL книги-{label}. Формат: https://www.livelib.ru/book/1234567890-название"
            )
    return CopyContentPayload(source_url=source_url, target_url=target_url)


def parse_series_index_payload(body):
    """Валидация URL издательской серии `/pubseries/<id>` для сбора индекса."""
    url = (body.get("url", "") or "").strip()
    url = strip_url_noise(url)
    from livelib_compare.application.series_workflows import extract_series_id

    if not url or not extract_series_id(url):
        raise ValidationError(
            "Некорректный URL серии. Формат: https://www.livelib.ru/pubseries/12345-..."
        )
    return SeriesIndexPayload(url=url)
