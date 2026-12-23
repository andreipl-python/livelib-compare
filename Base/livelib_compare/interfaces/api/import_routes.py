# -*- coding: utf-8 -*-
"""Blueprint приёма содержания из браузерного расширения (fantlab → программа).

Поток: расширение POST'ит структурированное содержание → программа ищет
книгу на LiveLib по ISBN → при строгом совпадении ISBN сразу запускает
поиск произведений (та же задача search_content, что и из мастера) →
событие сохраняется в pending_import, и интерфейс поднимает Архивариусу
готовую премодерацию. Без ISBN-совпадения (ISBN нет, битый или не найден)
поиск не запускается: в pending уходит статус book_not_found с похожими
по названию+автору изданиями для ручного выбора и кнопкой создания книги.
"""
import threading

from flask import Blueprint, jsonify, request

from .dependencies import get_container

bp = Blueprint("import_content", __name__)


def _validate_payload(body):
    if not isinstance(body, dict):
        return None, "некорректное тело запроса"
    items = body.get("items") or []
    if not items:
        return None, "список содержания пуст — нечего импортировать"
    if not (body.get("book_title") or "").strip():
        return None, "нет названия книги"
    return body, None


def _resolve_book_and_launch(payload, items):
    """Обёртка с журналированием: поток daemon, под pythonw stderr теряется —
    без явного логирования любое падение здесь невидимо и импорт молча
    не доезжает (инцидент 23.12.2026: клик по кнопке расширения без эффекта).
    """
    import traceback

    from logging_system import log_error, log_info

    log_info("импорт fantlab: резолв книги «%s» (%d пунктов)"
             % (payload.get("book_title", "?"), len(items)))
    try:
        _resolve_impl(payload, items)
        log_info("импорт fantlab: резолв завершён — «%s»" % payload.get("book_title", "?"))
    except Exception as exc:
        log_error(
            "импорт fantlab: резолв книги «%s»" % payload.get("book_title", "?"),
            "%s: %s\n%s" % (type(exc).__name__, exc, traceback.format_exc()),
        )


def _resolve_impl(payload, items):
    """Фоновый этап: поиск книги на LiveLib и запуск поиска произведений.

    HTTP-запросы к LiveLib неспешные — выносим из request thread, чтобы
    расширение получало ответ мгновенно, а статус доезжал через pending.
    """
    from logging_system import log_info
    from livelib_compare.domain.book_matcher import pick_book
    from livelib_compare.domain.fantlab_import import convert_items
    from livelib_compare.infrastructure.book_search_http import find_books
    from livelib_compare.infrastructure.import_store import save_pending

    converted = convert_items(items)
    title = payload.get("book_title", "").strip()
    authors = payload.get("book_authors") or []

    # Каскад запросов: полный заголовок fantlab часто слишком специфичен
    # для /find/ («Собрание сочинений в двенадцати томах. Том 11-12» — 0 хитов).
    # Сужаем до ядра названия и фамилии автора, объединяя выдачи без дублей.
    def _core(text):
        # ядро названия: первые значимые слова без «в N томах»/«Том X»
        import re as _re
        t = _re.sub(r"\s+в\s+\S+\s+томах?", "", text, flags=_re.I)
        t = _re.sub(r"[.。]\s*Том\s+[\d\-–—]+$", "", t, flags=_re.I)
        words = t.split()
        return " ".join(words[:4])

    def _surname(name):
        words = [w for w in name.replace(".", " ").split() if len(w) > 2]
        return words[-1] if words else ""

    queries = [" ".join([title] + authors[:1]).strip()]
    core = _core(title)
    if authors:
        queries.append((core + " " + _surname(authors[0])).strip())
    if core != title:
        queries.append(core)
    candidates, seen = [], set()

    def _collect(query_list, enough=3):
        for q in query_list:
            if not q:
                continue
            for c in find_books(q):
                if c["url"] not in seen:
                    seen.add(c["url"])
                    candidates.append(c)
            if len(candidates) >= enough:
                break

    # ISBN-контур (22.12.2026): при валидном ISBN — он первый и главный.
    # Хит по ISBN точен сам по себе, матчер по названию не нужен; LiveLib
    # может хранить любую из форм 10/13 — ищем обе. Битая контрольная цифра
    # (опечатка fantlab) = ISBN нет. Похожие по названию собираются всегда,
    # но только для выбора архивариусом — не для автоматического решения.
    from livelib_compare.domain.isbn import both_forms, valid_checksum

    isbn = (payload.get("isbn") or "").strip()
    isbn_hit = None
    isbn_rejected = False
    if isbn:
        if valid_checksum(isbn):
            forms = both_forms(isbn)
            for form in forms:
                hits = find_books(form, max_results=2)
                if hits:
                    isbn_hit = hits[0]
                    break
            if isbn_hit is None:
                # похожие по названию+автору — только для ВЫБОРА архивариусом:
                # у книги на LiveLib ISBN может быть не заполнен, но это может
                # быть и другое издание того же произведения (23.12.2026)
                _collect(queries)
        else:
            isbn_rejected = True
            _collect(queries)
    else:
        _collect(queries)
    log_info("импорт fantlab: кандидатов %d, isbn-хит %s"
             % (len(candidates), "есть" if isbn_hit else "нет"))

    pending = {
        "source": payload.get("source", "fantlab"),
        "source_url": payload.get("source_url", ""),
        "book_title": title,
        "book_authors": authors,
        "isbn": isbn,
        "edition": payload.get("edition") or {},
        "items": converted,
    }
    if isbn_rejected:
        pending["isbn_rejected"] = isbn  # опечатка на fantlab — видно в UI

    # Автоматически принимается ТОЛЬКО строгое совпадение по ISBN (23.12.2026):
    # совпадение по названию+автору не отличает издания одного произведения —
    # сборник 1997 года с ISBN 5-7880-0686-4 молча сопоставился с изданием
    # 2006 года (ISBN 985-02-0874-0), которое нашлось по названию. Без
    # ISBN-хита — экран выбора: похожие издания + создание новой книги.
    if isbn_hit is None:
        if isbn and not isbn_rejected:
            reason = "isbn_not_found"
        elif isbn_rejected:
            reason = "isbn_invalid"
        else:
            reason = "no_isbn"
        # лучший по матчеру — первым в списке похожих: подсказка, не решение
        best, _score = pick_book(title, authors, candidates)
        if best is not None:
            candidates = [best] + [c for c in candidates if c["url"] != best["url"]]
        log_info("импорт fantlab: ISBN-совпадения нет (%s) — экран выбора, похожих %d"
                 % (reason, len(candidates)))
        pending["status"] = "book_not_found"
        pending["not_found_reason"] = reason
        pending["candidates"] = candidates[:5]
        save_pending(pending)
        return

    hit, score = isbn_hit, 1000
    pending["match_method"] = "isbn"

    log_info("импорт fantlab: книга найдена %s (score %s) — запуск поиска"
             % (hit["url"], score))
    task_id = get_container().content_tasks.launch_search(hit["url"], converted)
    log_info("импорт fantlab: поиск запущен, задача %s — пишу pending" % task_id)
    pending.update({
        "status": "searching",
        "book_url": hit["url"],
        "book_match_score": score,
        "task_id": task_id,
    })
    save_pending(pending)


@bp.route("/api/import_content", methods=["POST"])
def api_import_content():
    body, error = _validate_payload(request.json or {})
    if error:
        return jsonify({"ok": False, "error": error}), 400
    items = body.get("items") or []
    # переход пользователя в программу: app-окно живёт в отдельном браузерном
    # профиле, расширение его не видит в принципе — активируем сами через
    # Win32 (23.12.2026). Обычную вкладку (dev-режим) активирует расширение.
    try:
        from appwindow import activate_existing_window

        activate_existing_window()
    except Exception:
        pass  # активация — best effort, импорт от неё не зависит
    threading.Thread(
        target=_resolve_book_and_launch,
        args=(body, items),
        daemon=True,
    ).start()
    return jsonify({"ok": True, "accepted": len(items)})


@bp.route("/api/import_content/pending", methods=["GET", "POST"])
def api_import_pending():
    from livelib_compare.infrastructure.import_store import read_pending

    data = read_pending(clear=(request.method == "POST"))
    return jsonify({"pending": data})

@bp.route("/api/create_book", methods=["POST"])
def api_create_book():
    """Запуск создания книги на LiveLib из данных, проверенных Архивариусом.

    UI показывает все поля перед запуском; здесь — только валидация
    минимума и запуск write-задачи. dry_run для проверки автоматики.
    """
    data = request.json or {}
    if not (data.get("title") or "").strip():
        return jsonify({"error": "нет названия книги"}), 400
    dry_run = bool(data.get("dry_run"))
    payload = {
        "title": data.get("title", "").strip(),
        "author_string": (data.get("author_string") or "").strip(),
        "isbn": (data.get("isbn") or "").strip(),
        "year": (data.get("year") or "").strip(),
        "publisher": (data.get("publisher") or "").strip(),
        "series": (data.get("series") or "").strip(),
        "details": (data.get("details") or "").strip(),
        "cover_url": (data.get("cover_url") or "").strip(),
        "age": str(data.get("age") or "12").strip(),
        "lang": (data.get("lang") or "").strip(),
        # по умолчанию привязываем тех же авторов, что идут в author_string;
        # «без автора» функция привязки сама пропустит
        "link_authors": (data.get("author_string") or "").strip(),
    }
    if dry_run:
        from functools import partial

        from livelib_compare.application.create_book_workflow import run_create_book

        task_id = get_container().task_launcher.launch(
            "create_book_dry",
            partial(run_create_book, dry_run=True),
            (payload,),
        )
    else:
        task_id = get_container().content_tasks.launch_create_book(payload)
    return jsonify({"task_id": task_id})

