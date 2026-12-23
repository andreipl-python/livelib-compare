# -*- coding: utf-8 -*-
"""Конвертация структурированного содержания fantlab в item-схему программы.

Расширение Chrome извлекает пункты из DOM fantlab уже структурированными
(автор/название/тип/переводчики/страницы по своим элементам), поэтому здесь
нет регулярной разметки текста — только прямой перенос полей и нормализация
мелочей вроде «стр.»/«с.» у страниц.
"""
import re

from .normalization import FORM_WORD_TO_ID, fold_homoglyph_words

_PAGE_RE = re.compile(r"(\d+)\s*[-–—]\s*(\d+)")
_WS_RE = re.compile(r"\s+")


def _clean(text):
    # складирование омоглифов раскладки прямо здесь: fantlab местами хранит
    # имена/названия с латинскими буквами-двойниками (инцидент 23.12.2026 —
    # «Баравiкова» с латинской i), и опечатка ломала строгий author-фильтр
    return fold_homoglyph_words(_WS_RE.sub(" ", (text or "").strip()))


def convert_items(raw_items):
    """Пункты fantlab → схема normalize_content.

    Входной пункт: {kind, author, title, work_type, translators[], pages,
    fantlab_work_id}. kind: work | section | text.
    """
    out = []
    for raw in raw_items:
        kind = raw.get("kind", "work")
        author = _clean(raw.get("author", ""))
        title = _clean(raw.get("title", ""))
        work_type = _clean(raw.get("work_type", ""))
        translators = [_clean(t) for t in (raw.get("translators") or []) if _clean(t)]
        pages = _clean(raw.get("pages", ""))

        line = _clean(raw.get("line", ""))
        if kind == "section":
            item = {
                "original": line or title, "author": "", "title": title,
                "search_title": "", "score_title": "", "search_alt": "",
                "translator": "", "pages": "", "warnings": [],
                "is_separator": True, "is_new_work": False,
                "work_form": "", "work_lang": "ru", "work_lang_auto": False,
            }
        elif kind == "text":
            item = {
                "original": line or title, "author": author, "title": title,
                "search_title": "", "score_title": "", "search_alt": "",
                "translator": "", "pages": "", "warnings": [],
                "is_separator": False, "is_text": True, "is_new_work": False,
                "work_form": "", "work_lang": "ru", "work_lang_auto": False,
            }
        else:
            # тип произведения НЕ дописывается в название (инцидент 23.12.2026:
            # «Маміна казка (рассказ)» в каталоге) — он идёт только в work_form,
            # причём в формате genre_id списка форм LiveLib: дальше по
            # контуру форма передаётся в селект создания числовым value, и
            # слово там молча не выбиралось бы. Исходная строка fantlab
            # целиком остаётся в original — для глаз архивариуса.
            item = {
                "original": line or title, "author": author, "title": title,
                "search_title": title, "score_title": title, "search_alt": "",
                "translator": ", ".join(translators), "pages": pages,
                "warnings": [], "is_separator": False, "is_new_work": False,
                "work_form": FORM_WORD_TO_ID.get(work_type.lower(), ""),
                "work_lang": "ru", "work_lang_auto": False,
            }
        out.append(item)
    return out
