"""Blueprint операций над содержанием книг."""

import queue

from flask import Blueprint, jsonify, request

from .dependencies import get_container
from .schemas import (
    parse_normalize_content_payload,
    enrich_items_with_premod,
    parse_fill_content_payload,
    parse_search_content_payload,
    parse_research_items_payload,
    parse_load_active_content_payload,
    parse_update_content_payload,
    parse_copy_content_payload,
)

bp = Blueprint("content", __name__)


def _cache_premod_confirmations(final_items):
    """Запись пользовательского выбора премодерации в match cache (LLC-094).

    Любой `_premod_value` в final_items — вариант, который пользователь
    видел и подтвердил на экране премодерации; это самый надёжный источник
    соответствий. Ошибки кэша не прерывают запуск задачи.
    """
    try:
        from livelib_compare.infrastructure.match_cache import get_match_cache

        cache = get_match_cache()
        for fi in final_items:
            wid = fi.get("_premod_value", "")
            title = fi.get("search_title") or fi.get("title") or ""
            if not title or fi.get("is_separator") or fi.get("is_text"):
                continue
            if fi.get("_premod_rejected"):
                cache.forget(title, fi.get("author", ""))
            # непроверенный средний вариант — ещё не решение архивариуса
            elif wid and not fi.get("_premod_unsure"):
                cache.put(title, fi.get("author", ""), wid)
    except Exception:
        pass


@bp.route("/normalize_content", methods=["POST"])
def api_normalize_content():
    payload = parse_normalize_content_payload(request.json or {})
    items = get_container().normalize_content.execute(payload.text)
    # ручной ввод содержания: ссылка на книгу вставлена руками, а не пришла
    # из расширения — но контекст книги нужен тот же (1.1.2027, замечание
    # пользователя). Читаем авторов/название книги; у одноавторской книги
    # безавторные произведения наследуют этого автора с пометой
    # author_from_book — в предпросмотре видно «· из книги», как у fantlab
    book = None
    url = (payload.url or "").strip()
    if "livelib.ru/book/" in url:
        try:
            from livelib_compare.infrastructure.work_search_http import (
                fetch_book_head,
                make_session,
            )

            # cookies браузерного профиля обязательны: без них ddos-guard
            # отдаёт challenge вместо страницы книги (21.12.2026)
            from livelib_compare.application.series_workflows import (
                fetch_livelib_session_data,
            )

            cookies, ua = fetch_livelib_session_data()
            head = fetch_book_head(url, make_session(cookies or [], user_agent=ua))
            head_err = ""
            if not head.get("authors"):
                # ddos-guard отдаёт 404-challenge на GET страниц книги даже
                # со свежими cookies (инцидент 21.12.2026) — авторы добираем
                # браузерным профилем, как в потоке поиска (1.1.2027)
                import queue as _queue

                from livelib_compare.infrastructure.work_search_http import (
                    fetch_book_head_browser,
                )

                # журнал браузерного чтения больше не выбрасывается (2.1.2027):
                # при сбое из него берётся честная причина для интерфейса —
                # раньше любая ошибка проглатывалась и архивариус видел только
                # «сведения не прочитались» без малейшего намёка, что случилось
                blog = _queue.Queue()
                head2 = fetch_book_head_browser(url, blog)
                head = {
                    "authors": head2.get("authors") or head.get("authors") or [],
                    "title": head.get("title") or head2.get("title") or "",
                    **{
                        k: head2.get(k) or head.get(k) or ""
                        for k in ("publisher", "year", "isbn")
                    },
                }
                if not head["authors"] and not head["title"]:
                    notes = []
                    while not blog.empty():
                        try:
                            note = str(blog.get_nowait())
                        except Exception:
                            break
                        if "[!]" in note:
                            notes.append(note.split("[!]", 1)[1].strip())
                    head_err = "; ".join(notes)[:200] or (
                        "сайт не отдал страницу книги — возможно, "
                        "мешает защита сайта или сеть (VPN)"
                    )
            authors = [a for a in (head.get("authors") or []) if a]
            book = {
                "url": url,
                "title": head.get("title") or "",
                "authors": authors,
                "publisher": head.get("publisher") or "",
                "year": head.get("year") or "",
                "isbn": head.get("isbn") or "",
                "error": head_err,
            }
            if len(authors) == 1:
                for it in items:
                    if it.get("is_separator") or it.get("is_text"):
                        continue
                    if not (it.get("author") or "").strip() and (
                        it.get("search_title") or ""
                    ).strip():
                        it["author"] = authors[0]
                        it["author_inherited"] = "book"
                        it["author_from_book"] = True
        except Exception as exc:
            book = {"url": url, "title": "", "authors": [], "error": str(exc)[:200]}
            try:
                from logging_system import log_info

                log_info(f"[normalize_content] book head failed: {exc}")
            except Exception:
                pass
    return jsonify({"items": items, "book": book})


@bp.route("/fill_content", methods=["POST"])
def start_fill_content():
    payload = parse_fill_content_payload(request.json or {})
    # LLC-055: выбор премодерации больше не отбрасывается — enrichment
    # тем же контрактом, что и update_content
    final_items = enrich_items_with_premod(payload.items, payload.premod_results)
    _cache_premod_confirmations(final_items)
    task_id = get_container().content_tasks.launch_fill(
        payload.url, final_items, merge_payload=payload.merge_payload
    )
    return jsonify({"task_id": task_id})


@bp.route("/fill_content_preview", methods=["POST"])
def api_fill_content_preview():
    """Построение fill-merge preview без execution.

    Read-only browser task: читает existing rows, строит smart-merge план
    и таблицу бейджей. UI показывает её Архивариусу; подтверждённые решения
    возвращаются как merge_payload в /fill_content.
    """
    payload = parse_fill_content_payload(request.json or {})
    final_items = enrich_items_with_premod(payload.items, payload.premod_results)
    task_id = get_container().content_tasks.launch_fill_preview(
        payload.url, final_items, fresh_book=payload.fresh_book
    )
    return jsonify({"task_id": task_id})


@bp.route("/search_content", methods=["POST"])
def start_search_content():
    payload = parse_search_content_payload(request.json or {})
    task_id = get_container().content_tasks.launch_search(payload.url, payload.items)
    return jsonify({"task_id": task_id})


@bp.route("/research_items", methods=["POST"])
def api_research_items():
    """Re-search items как background task через coordinator (LLC-049).

    Синхронный browser endpoint устранён: repeated search участвует в очереди,
    отменяется через generic cancel endpoint и не блокирует Flask request.
    Frontend получает task_id и опрашивает /results/<task_id> до появления
    ключа research_results.
    """
    payload = parse_research_items_payload(request.json or {})
    task_id = get_container().content_tasks.launch_research(
        payload.book_url, payload.items
    )
    return jsonify({"task_id": task_id})


@bp.route("/load_active_content", methods=["POST"])
def api_load_active_content():
    """Start background task to load existing content from book page."""
    payload = parse_load_active_content_payload(request.json or {})
    task_id = get_container().content_tasks.launch_load(payload.url)
    return jsonify({"task_id": task_id})


@bp.route("/update_content_preview", methods=["POST"])
def api_update_content_preview():
    """Построение Update preview plan без execution (LLC-052).

    Read-only browser task через coordinator: читает existing rows и строит
    план; save/delete/reorder не выполняются. Результат — polling
    /results/<task_id> до появления ключа update_preview.
    """
    payload = parse_update_content_payload(request.json or {})
    task_id = get_container().content_tasks.launch_update_preview(
        payload.url, payload.items
    )
    return jsonify({"task_id": task_id})


@bp.route("/update_content", methods=["POST"])
def start_update_content():
    """Update content with diff algorithm."""
    payload = parse_update_content_payload(request.json or {})

    # Build final items using premod_results — shared contract (LLC-055)
    final_items = enrich_items_with_premod(payload.items, payload.premod_results)
    _cache_premod_confirmations(final_items)

    task_id = get_container().content_tasks.launch_update(
        payload.url, final_items, confirmed_plan=payload.confirmed_plan
    )
    return jsonify({"task_id": task_id})


@bp.route("/copy_content", methods=["POST"])
def start_copy_content():
    payload = parse_copy_content_payload(request.json or {})
    task_id = get_container().content_tasks.launch_copy(
        payload.source_url, payload.target_url
    )
    return jsonify({"task_id": task_id})


@bp.route("/content_snapshots", methods=["POST"])
def api_content_snapshots():
    """Список сохранённых snapshots книги для restore UI (LLC-093).

    Read-only filesystem operation — browser не нужен. Input: {"url": book_url};
    пустой url → все snapshots newest-first.
    """
    from livelib_compare.infrastructure.snapshot_store import get_snapshot_store

    data = request.json or {}
    book_url = (data.get("url") or "").strip()
    entries = get_snapshot_store().list_snapshots(book_url or None)
    # abs paths не отдаём в list API — клиент оперирует индексами/timestamps;
    # path возвращается для последующего snapshot_items запроса
    return jsonify({"snapshots": entries})


@bp.route("/snapshot_items", methods=["POST"])
def api_snapshot_items():
    """Items для restore из конкретного snapshot (LLC-093).

    Security: path валидируется через is_path_inside — arbitrary file read
    недопустим даже в local-first приложении. Клиент передаёт path из
    /content_snapshots ответа; update pipeline далее работает как обычно:
    preview → confirm → execution.
    """
    from livelib_compare.application.restore_items import rows_to_items
    from livelib_compare.infrastructure.snapshot_store import get_snapshot_store

    data = request.json or {}
    path = (data.get("path") or "").strip()
    store = get_snapshot_store()
    if not path or not store.is_path_inside(path):
        return jsonify({"error": "недопустимый путь snapshot"}), 400
    snapshot = store.load(path)
    if not snapshot or snapshot.get("kind") != "content_snapshot":
        return jsonify({"error": "snapshot не найден или повреждён"}), 404
    rows = snapshot.get("rows") or []
    return jsonify(
        {
            "items": rows_to_items(rows),
            "created_at": snapshot.get("created_at", ""),
            "row_count": len(rows),
        }
    )
