"""Content workflows application layer (LLC-058).

Workers fill/update/copy/research/search/preview перенесены из монолитного
`content_editor.py` без изменения поведения. Browser interaction — через
`livelib_compare.infrastructure.content_editor_live.ContentEditor`; facade
`Base/content_editor.py` сохранён для compatibility imports.

Test seams: monkeypatch `ContentEditor`/`send_telegram_notification` как
module globals этого модуля — workers разрешают их здесь.
"""

import re

from browser import BrowserSession
from config import send_telegram_notification
from logging_system import log_info
from parsers import parse_source_content
from text_processing import score_content_option

from livelib_compare.domain.poem_titles import CARD_KINDS
from livelib_compare.application.fill_report import FillReport
from livelib_compare.infrastructure.content_editor_live import (
    ContentEditor,
    _clean_search_query,
    _normalize_title_for_match,
    _is_substr_match,
    _is_prefix_match,
    _word_overlap_match,
)


def _contents_url(book_url):
    """Адрес редактора содержания: сайт принимает только номер книги,
    без латинского названия из адреса (27.12.2026)."""
    m = re.search(r"/book/(\d+)", book_url or "")
    return f"https://www.livelib.ru/book/{m.group(1)}/contents" if m else book_url


def _log_booklink(log_queue, book_url, title):
    """Маркер ссылки на книгу в финале задачи: терминал рендерит её
    кликабельной строкой с названием книги (23.12.2026 — переход на
    книгу-получателя прямо из окна результатов)."""
    log_queue.put('[booklink] %s | %s' % (book_url, (title or '').strip() or book_url))


def _finish_fill(editor, report, log_queue, result_holder, cancel_event):
    """Собирает итоговый отчёт и завершает задачу.

    Отчёт записывается до `__DONE__`: интерфейс читает результаты сразу
    после этого маркера. Сбой отчёта не должен портить само заполнение.
    """
    try:
        report.book_url = getattr(editor, "book_url", "") or report.book_url
        report.book_title = getattr(editor, "book_title", "") or ""
        report.contents_url = _contents_url(report.book_url)
        site_rows = None
        if report.has_activity():
            log_queue.put("[*] Сверяю результат с сайтом...")
            site_rows = _read_saved_rows(editor, log_queue)
        # отметка возвращается и после отмены, и после сбоя: стояла — стоит
        report.content_check = editor.restore_content_check()
        result_holder["fill_report"] = report.build(site_rows, cancel_event.is_set())
        cards = report.check_cards()
        if cards:
            log_queue.put(f"[!] Другие карточки этих стихотворений, проверьте: {len(cards)}")
            for source, card in cards:
                log_queue.put(
                    f"    {source[:60]}: "
                    f"{CARD_KINDS.get(card['kind'], 'полная карточка — дубликат')} — "
                    f"«{card['title'].strip('«»')}» {card['url']}"
                )
    except Exception as e:
        log_queue.put(f"[!] Итоговый отчёт не собран: {e}")
    log_queue.put("__DONE__")


def _read_saved_rows(editor, log_queue):
    """Содержание, как оно сохранено на сайте; None — прочитать не удалось."""
    try:
        # перезагрузка — чтобы читать сохранённое, а не прежнюю разметку
        editor.page.reload(timeout=15000)
        editor._wait_page_ready(timeout=8000)
    except Exception:
        pass
    try:
        return editor.read_existing_rows()
    except Exception as e:
        log_queue.put(f"[!] Контрольное чтение не удалось: {e}")
        return None


# столько отказов подряд означают, что дело не в отдельном произведении
# (нет прав, сайт недоступен): дальше каждая попытка — впустую
_CARD_FAILURES_LIMIT = 3


def _people_outcome(target, outcome):
    """Итог сверки автора и переводчика для строки журнала; пусто — всё совпало."""
    parts = []
    status = outcome.get("author_status", "")
    if status == "replaced":
        parts.append(f"автор изменён: {outcome.get('author_old') or '—'} → {target['author']}")
    elif status == "cleaned":
        parts.append("убрана лишняя запись автора")
    elif status in ("not_found", "multi", "failed"):
        parts.append(f"[!] автор не изменён: {outcome.get('author_detail') or 'ошибка'}")
    status, old = outcome.get("translator_status", ""), outcome.get("translator_old") or "—"
    if status == "replaced":
        parts.append(f"переводчик изменён: {old} → {target['translator']}")
    elif status == "conflict":
        parts.append(f"[!] переводчик не изменён: на сайте другой — {old}")
    elif status == "multi":
        parts.append(f"[!] переводчик не изменён: на сайте их несколько — {old}")
    elif status == "failed":
        parts.append("[!] переводчик не изменён: карточка не сохранилась")
    status, old = outcome.get("title_status", ""), outcome.get("title_old") or "—"
    if status == "replaced":
        _rt = target["rename"]
        parts.append(f"название изменено: {old} → {_rt['to'] if isinstance(_rt, dict) else _rt}")
    elif status == "conflict":
        parts.append(f"[!] название не изменено: на сайте уже другое — {old}")
    elif status == "failed":
        parts.append("[!] название не изменено: карточка не сохранилась")
    return "".join(f"; {part}" for part in parts)


def _log_people_checks(badge_rows, log_queue):
    """Какие сверки автора и переводчика предстоят — в журнал построения плана."""
    authors = sum(1 for r in badge_rows if r.get("author_check"))
    renames = [r["rename"] for r in badge_rows if r.get("rename")]
    if renames:
        log_queue.put(f"[*] Дополнится название при заполнении: {len(renames)}")
        for rename in renames:
            log_queue.put(f"    {rename['from']} → {rename['to']}")
    checks = [(r, r["translator_check"]) for r in badge_rows if r.get("translator_check")]
    if authors:
        log_queue.put(f"[*] Сверка автора при заполнении: {authors}")
    if checks:
        log_queue.put(f"[*] Сверка переводчика при заполнении: {len(checks)}")
    for r, check in checks:
        if check["status"] in ("conflict", "multi"):
            log_queue.put(
                f"[!] {r['source_title'][:60]}: на сайте переводчик {check['site']}, "
                f"в списке {check['want']} — не изменится, проверьте привязку"
            )


def _save_work_cards(editor, report, log_queue, cancel_event):
    """Пересохраняет карточки произведений книги с языком (и формой).

    Без этого LiveLib не показывает язык в изданиях — см.
    `ContentEditor.update_work_card`.
    """
    if cancel_event.is_set() or not report.has_activity():
        return
    from livelib_compare.infrastructure.work_card_store import get_work_card_store

    store = get_work_card_store()
    book_url = getattr(editor, "book_url", "") or report.book_url
    targets = report.card_targets(
        _read_saved_rows(editor, log_queue), store.saved_works(book_url)
    )
    skipped = getattr(report, "cards_cached", 0)
    if skipped:
        log_queue.put(
            f"[*] Карточек пропущено — языки уже записаны программой ранее: {skipped}"
        )
    if not targets:
        return
    log_queue.put("\n[*] Пересохраняю карточки произведений (язык, форма, автор, переводчик)...")
    log_queue.put(
        f"[phase:cards] Карточки произведений: язык, форма, автор, переводчик — {len(targets)}"
    )
    failures = 0
    for n, t in enumerate(targets, 1):
        if cancel_event.is_set():
            log_queue.put("[!] Отменено")
            break
        dry_run = _new_work_test_mode()
        # заголовок — до работы: иначе в журнале видна прошлая карточка, а
        # задержка на текущей выглядит как зависание на ней
        why = ", ".join(t.get("reasons") or []) or "пересохранение"
        log_queue.put(f"[{n}/{len(targets)}] {t['title'][:60]} — {why}")
        if failures >= _CARD_FAILURES_LIMIT:
            outcome = {"status": "failed", "detail": "остановлено после трёх ошибок подряд"}
        elif not t["work_id"]:
            outcome = {"status": "failed", "detail": "номер созданного произведения не определён"}
            if dry_run:
                continue
        else:
            try:
                outcome = editor.update_work_card(
                    t["work_id"], lang=t["lang"], translated=t["translated"],
                    original=t["original"], genre_id=t["genre_id"],
                    force_lang=t["force_lang"], force_original=t["force_original"],
                    author=t.get("author", ""), force_author=t.get("force_author", False),
                    translator=t.get("translator", ""),
                    check_translator=t.get("check_translator", False),
                    translator_manual=t.get("translator_manual", False),
                    rename=t.get("rename", ""),
                    dry_run=dry_run,
                )
            except Exception as e:
                outcome = {"status": "failed", "detail": str(e)[:150]}
            # запрет правки — свойство произведения, а не сбой: три таких
            # подряд не должны останавливать остальные карточки
            if not outcome.get("forbidden"):
                failures = failures + 1 if outcome["status"] == "failed" else 0
        outcome = {"form_status": "", "form": "", "lang": "", "original": "",
                   "changes": [], "translator_status": "", "translator_old": "",
                   **outcome}
        report.card_done(t["idx"], outcome)
        if outcome["status"] == "failed":
            log_queue.put(
                f"  [!] Карточка не изменена: {outcome['detail']}"
                + _people_outcome(t, outcome)
            )
            continue
        # без языка оригинала карточка не закончена: в следующий раз — снова
        if outcome["status"] == "saved" and outcome["original"]:
            store.mark_saved(book_url, t["work_id"])
        form = {"added": "; форма добавлена: ", "exists": "; форма уже указана: "}.get(
            outcome["form_status"], ""
        )
        # реальные изменения против холостого пересохранения — в журнал
        # явно (30.12.2026, просьба пользователя: видеть, что и зачем
        # делалось в карточке). changes — подписи вида «язык оригинала
        # изменён: X → Y» из update_work_card
        # название/переводчика уже выводит _people_outcome — не дублируем
        changes = [
            c for c in (outcome.get("changes") or [])
            if not c.startswith(("название", "переводчик"))
        ]
        if changes:
            done_line = "; " + "; ".join(changes)
        elif outcome["status"] == "dry_run":
            done_line = ""
        else:
            done_line = "; языки на сайте уже были верные — пересохранение для их отображения"
        log_queue.put(
            f"  [+] {'[ТЕСТ, не сохранено] ' if dry_run else ''}"
            f"язык произведения: {outcome['lang'] or '—'}, "
            f"язык оригинала: {outcome['original'] or 'не указан (перевод)'}"
            + (form + outcome["form"] if form else "")
            + _people_outcome(t, outcome)
            + done_line
        )
    log_queue.put(f"[+] Карточки сохранены: {report.cards_saved} из {report.cards_total}")
    if report.authors_changed:
        log_queue.put(f"[+] Автор изменён у {report.authors_changed} произведений")
    if report.titles_changed:
        log_queue.put(f"[+] Название дополнено у {report.titles_changed} произведений")
    if report.translators_changed:
        log_queue.put(f"[+] Переводчик изменён у {report.translators_changed} произведений")


def _report_created(report, idx, editor, dry_run):
    """Итог создания произведения для отчёта."""
    if dry_run:
        report.done(idx, "dry_run", "тестовый режим: форма заполнена, но не сохранена")
        return
    alert = getattr(editor, "last_create_alert", "")
    report.done(idx, "created", alert, attention=bool(alert))


def _force_text_reason(item):
    """Почему строка-произведение пишется текстом; пусто — текст и задуман."""
    if isinstance(item, dict) and item.get("_force_text") and not item.get("is_text"):
        return "совпадение не выбрано при проверке"
    return ""


def _not_saved_reason(ok):
    """Причина отката в текст после `click_option_and_save`."""
    if ok == "duplicate":
        return "это произведение уже есть в содержании — повтор записан текстом"
    return "сайт не сохранил привязку — привяжите вручную"


def _smart_merge_content(
    editor, works, existing_rows, log_queue, cancel_event, result_holder,
    merge_payload=None, report=None,
):
    if report is None:
        report = FillReport("fill", works)
    report.set_existing(existing_rows)
    # merge_payload — подтверждённые пользователем решения preview (LLC fill-merge
    # preview): state_fingerprint для stale-plan protection и overrides
    # delete_cids/skip_convert_cids/skip_pages_cids. None — поведение по умолчанию
    # (консервативное: лишние сохраняются, конвертации и страницы выполняются).
    decisions = (merge_payload or {}).get("decisions", {}) or {}
    delete_cids = {str(c) for c in decisions.get("delete_cids", [])}
    skip_convert_cids = {str(c) for c in decisions.get("skip_convert_cids", [])}
    skip_pages_cids = {str(c) for c in decisions.get("skip_pages_cids", [])}

    fingerprint = (merge_payload or {}).get("state_fingerprint")
    if fingerprint:
        def _fp(rows):
            return [
                (str(er["content_id"]), er["title"], str(er.get("work_id", "") or ""))
                for er in rows
            ]
        plan_fp = [
            (str(e.get("content_id", "")), e.get("title", ""), str(e.get("work_id", "") or ""))
            for e in fingerprint
        ]
        if plan_fp != _fp(existing_rows):
            log_queue.put(
                "[!] Состояние сайта изменилось после построения плана — "
                "заполнение остановлено, перестройте предпросмотр"
            )
            result_holder["stale_plan"] = True
            report.stale_plan = True
            _finish_fill(editor, report, log_queue, result_holder, cancel_event)
            return
        log_queue.put("[+] Состояние сайта совпадает с подтверждённым планом")

    """Smart merge: compare source items with existing content, apply minimal changes.

    1. Fuzzy-match source items to existing rows by normalized title.
    2. KEEP items that match and source has no pages.
    3. REPLACE items that match but source has pages (delete old, add new with pages).
    4. ADD items not found in existing.
    5. DELETE existing items not matched by any source item.
    6. Reorder via drag-and-drop to match source order exactly.
    """
    # LLC-057: snapshot ДО destructive replace/delete actions smart merge
    smart_merge_report = {
        "workflow": "smart_merge_fill",
        "snapshot_path": None,
        "cancelled": False,
        "error": "",
        "phases": {
            "delete": {"executed": [], "failed": []},
            "add": {"executed_count": 0},
        },
    }
    try:
        from livelib_compare.infrastructure.snapshot_store import get_snapshot_store

        book_url = getattr(editor, "book_url", "") or ""
        smart_merge_report["snapshot_path"] = get_snapshot_store().save_snapshot(
            book_url, existing_rows, "smart_merge_fill"
        )
        log_queue.put("[+] Snapshot текущего содержания сохранён")
    except Exception as snap_err:
        log_queue.put(f"[!] Не удалось сохранить snapshot: {snap_err}")

    def _persist_report():
        """Partial report при любом выходе — cancellation не скрывает выполненное."""
        smart_merge_report["cancelled"] = cancel_event.is_set()
        try:
            from livelib_compare.infrastructure.snapshot_store import (
                get_snapshot_store,
            )

            get_snapshot_store().save_report(
                getattr(editor, "book_url", "") or "",
                smart_merge_report,
                "smart_merge_fill",
            )
        except Exception:
            pass  # report persistence не должен ломать worker
    log_queue.put(f"[*] На странице уже {len(existing_rows)} пунктов, сравниваю...")
    for er in existing_rows:
        tag = "Р" if er["is_section"] else "П"
        log_queue.put(f"  [{tag}] {er['title'][:60]} (cid={er['content_id']})")

    # ── PHASE 1: Match source items to existing rows ──
    # Decisions делегированы pure planner Smart Merge (LLC-051): объяснимый
    # MergePlan с reasons/confidence вместо inline matching. Browser execution
    # phases ниже не изменены и читают те же (action, item, row) tuples.
    from livelib_compare.domain.policies import plan_smart_merge
    from livelib_compare.domain.content import MergeActionType
    from livelib_compare.domain.normalization import apply_book_title_lang_vote

    apply_book_title_lang_vote(works, getattr(editor, "book_title", ""))
    merge_plan = plan_smart_merge(works, existing_rows)
    row_by_cid = {er["content_id"]: er for er in existing_rows}

    used_cids = set()
    actions = []  # list of (action, source_item, matched_existing_row_or_None)
    _plan_reasons = {}  # src_idx → объяснение решения planner

    # planner выдаёт actions в порядке source items (target_position=index)
    plan_by_index = {a.target_position: a for a in merge_plan.actions}

    for src_idx, item in enumerate(works):
        if isinstance(item, dict):
            src_title = item.get("search_title", "").strip()
        else:
            src_title = str(item).strip()

        planned = plan_by_index.get(src_idx)
        if planned is None or planned.action is MergeActionType.ADD:
            if planned is not None and planned.reason:
                _plan_reasons[src_idx] = planned.reason
            log_queue.put(f"  [?] Не найдено: «{src_title[:50]}»")
            actions.append(("add", item, None))
            continue

        matched = row_by_cid.get(planned.row.content_id) if planned.row else None
        if matched is None:
            # defense: план ссылается на строку вне existing — не исполняем
            log_queue.put(f"  [?] Не найдено: «{src_title[:50]}»")
            actions.append(("add", item, None))
            continue

        used_cids.add(matched["content_id"])
        # explainability: reason решения сохраняется для merge_report (LLC-051)
        _plan_reasons[src_idx] = planned.reason
        confidence_note = (
            f" ({planned.reason})" if planned.reason else ""
        )
        log_queue.put(
            f"  [=] «{src_title[:40]}» ↔ «{matched['title'][:40]}»{confidence_note}"
        )
        report.match(src_idx, matched)
        cid_str = str(matched["content_id"])
        if planned.action is MergeActionType.CONVERT and cid_str not in skip_convert_cids:
            actions.append(("convert", item, matched))
        elif planned.action is MergeActionType.REPLACE and cid_str not in skip_pages_cids:
            actions.append(("replace", item, matched))
        else:
            # KEEP — confirmed/uncertain conservative, либо действие отклонено
            # пользователем в preview: строка не трогается
            if isinstance(item, dict) and item.get("is_new_work"):
                # тип «новое» для строки, которая уже есть на сайте:
                # в боевом режиме создание дубликата — вандализм, пропускаем
                # с предупреждением (молчаливый keep принят за сбой —
                # инцидент 21.12.2026); в тестовом режиме dry-run безопасен,
                # поэтому форму создания прогоняем — именно так архивариус
                # проверяет заполнение полей на реальных данных без мусора
                if _new_work_test_mode():
                    log_queue.put(
                        f"  [ТЕСТ] «{src_title[:40]}» уже есть на сайте — "
                        "но в тестовом режиме прогоняю форму создания для проверки"
                    )
                    report.match(src_idx, None)
                    actions.append(("add", item, None))
                else:
                    log_queue.put(
                        f"  [!] «{src_title[:40]}» — тип «новое», но строка уже "
                        "есть на сайте: создание дубликата пропущено. Чтобы "
                        "создать произведение вместо существующей строки, "
                        "сначала удалите её с сайта (или в плане), тогда строка "
                        "не совпадёт и создание выполнится"
                    )
                    report.note(
                        src_idx,
                        "тип «новое», но строка уже есть на сайте — дубликат не создан",
                    )
                    actions.append(("keep", item, matched))
            else:
                actions.append(("keep", item, matched))

    for src_idx, (action, _item, matched) in enumerate(actions):
        if action != "keep":
            continue
        report.done(src_idx, "kept")
        if str(matched["content_id"]) in skip_convert_cids:
            report.note(src_idx, "замена текста на произведение отклонена в плане")
        if str(matched["content_id"]) in skip_pages_cids:
            report.note(src_idx, "обновление страниц отклонено в плане")

    extra_items = [er for er in existing_rows if er["content_id"] not in used_cids]
    extras_to_delete = [er for er in extra_items if str(er["content_id"]) in delete_cids]
    if extra_items:
        for er in extra_items:
            if str(er["content_id"]) in delete_cids:
                log_queue.put(f"  [-] Не в исходнике (удаляется по решению): «{er['title'][:50]}»")
            else:
                log_queue.put(f"  [i] Не в исходнике (останется): «{er['title'][:50]}»")

    kept = sum(1 for a, _, _ in actions if a == "keep")
    to_replace = sum(1 for a, _, _ in actions if a == "replace")
    to_convert = sum(1 for a, _, _ in actions if a == "convert")
    to_add = sum(1 for a, _, _ in actions if a == "add")
    log_queue.put(
        f"\n[+] Результат сравнения: без изменений={kept}, "
        f"обновить(стр.)={to_replace}, конвертировать={to_convert}, добавить={to_add}, "
        f"не в исходнике={len(extra_items)}"
    )

    added_works = 0
    added_text = 0
    failed = 0

    if to_replace == 0 and to_add == 0 and to_convert == 0 and not extras_to_delete:
        log_queue.put("[+] Содержание полностью совпадает, проверяю порядок...")
        # Skip to reorder phase
    else:
        # ── PHASE 2: обновление страниц in-place для REPLACE — без удаления
        # строк (idempotent resume: гиперссылка/текст остаются на месте, меняются
        # только страницы). Fallback на delete+re-add только если popup
        # редактирования не дал обновить поле.
        replace_items = [
            (i, item, er) for i, (a, item, er) in enumerate(actions) if a == "replace"
        ]
        replace_delete = []
        in_place_done = set()
        if replace_items:
            log_queue.put(
                f"\n[*] Обновляю страницы у {len(replace_items)} пунктов (in-place)..."
            )
            updated = 0
            for src_idx, item, er in replace_items:
                if cancel_event.is_set():
                    log_queue.put("[!] Отменено")
                    _persist_report()
                    _finish_fill(editor, report, log_queue, result_holder, cancel_event)
                    return
                item_pages = item.get("pages", "") if isinstance(item, dict) else ""
                log_queue.put(f"  [~] {er['title'][:60]} → стр. {item_pages}")
                try:
                    ok = editor.update_row_pages_in_place(er["content_id"], item_pages)
                except Exception as e:
                    log_queue.put(f"  [!] Ошибка обновления {er['content_id']}: {e}")
                    ok = False
                if ok:
                    updated += 1
                    report.done(src_idx, "pages")
                    smart_merge_report["phases"]["delete"]["executed"].append(
                        {
                            "content_id": str(er["content_id"]),
                            "title": er["title"][:120],
                            "in_place_pages": item_pages,
                        }
                    )
                    # обновлено на месте — delete/re-add не нужны, но action
                    # в отчёте остаётся «replace»: решение planner'а не меняется
                    in_place_done.add(er["content_id"])
                else:
                    replace_delete.append(er)
                    report.note(src_idx, "страницы на месте не обновились — строка пересоздаётся")
            log_queue.put(f"[+] Обновлено на месте: {updated} из {len(replace_items)}")
            if replace_delete:
                log_queue.put(
                    f"[!] {len(replace_delete)} пунктов не удалось обновить — "
                    "пересоздаю (delete+add)"
                )

        # конвертация текст→произведение — всегда delete+re-add (тип строки
        # иначе не изменить); лишние строки — только по явному решению пользователя
        # конвертация в новое произведение удаляется не здесь, а после успешного
        # создания (create-first): при сбое создания строка остаётся на месте —
        # содержимое не теряется; в тестовом режиме не удаляется вовсе
        convert_delete = [
            er
            for a, _item, er in actions
            if a == "convert"
            and not (isinstance(_item, dict) and _item.get("is_new_work"))
        ]
        rows_to_delete = replace_delete + convert_delete + extras_to_delete
        if rows_to_delete:
            log_queue.put(
                f"\n[*] Удаляю {len(rows_to_delete)} пунктов "
                f"(обновление={len(replace_delete)}, конвертация={len(convert_delete)}, "
                f"лишние={len(extras_to_delete)})..."
            )
            log_queue.put(f"[phase:delete] Удаление — {len(rows_to_delete)} пунктов")
            deleted = 0
            for er in rows_to_delete:
                if cancel_event.is_set():
                    log_queue.put("[!] Отменено")
                    _persist_report()
                    _finish_fill(editor, report, log_queue, result_holder, cancel_event)
                    return
                try:
                    del_url = (
                        f"https://www.livelib.ru/content/delete/{er['content_id']}"
                    )
                    log_queue.put(f"  [-] {er['title'][:60]}")
                    editor.page.goto(
                        del_url, timeout=30000, wait_until="domcontentloaded"
                    )
                    editor.page.wait_for_timeout(1500)
                    deleted += 1
                    report.removed(er)
                    smart_merge_report["phases"]["delete"]["executed"].append(
                        {"content_id": str(er["content_id"]), "title": er["title"][:120]}
                    )
                except Exception as e:
                    log_queue.put(f"  [!] Ошибка удаления {er['content_id']}: {e}")
                    report.removed(er, str(e)[:200])
                    smart_merge_report["phases"]["delete"]["failed"].append(
                        {"content_id": str(er["content_id"]), "error": str(e)[:200]}
                    )
            log_queue.put(f"[+] Удалено {deleted} пунктов")

            # Return to edit page
            try:
                if not editor.page.locator("#content-add").is_visible(timeout=3000):
                    edit_url = _contents_url(editor.book_url)
                    editor.page.goto(
                        edit_url, timeout=30000, wait_until="domcontentloaded"
                    )
                    editor.page.wait_for_timeout(2000)
            except Exception:
                edit_url = _contents_url(editor.book_url)
                editor.page.goto(edit_url, timeout=30000, wait_until="domcontentloaded")
                editor.page.wait_for_timeout(2000)

        # ── PHASE 3: Add new + replaced + converted items ──
        # replace, обновлённые in-place, в re-add не идут; convert — всегда
        items_to_add = [
            (i, item)
            for i, (action, item, matched_er) in enumerate(actions)
            if action in ("add", "replace", "convert")
            and not (
                action == "replace"
                and matched_er
                and matched_er["content_id"] in in_place_done
            )
        ]

        added_works = 0
        added_text = 0
        failed = 0

        if items_to_add:
            log_queue.put(f"\n[*] Добавляю {len(items_to_add)} пунктов...")
            log_queue.put(f"[phase:add] Добавление — {len(items_to_add)} пунктов")

        for add_i, (_pos, item) in enumerate(items_to_add, 1):
            if cancel_event.is_set():
                log_queue.put("[!] Отменено")
                break

            if isinstance(item, dict):
                search_title = item.get("search_title", "").strip()
                item_author = item.get("author", "")
                item_translator = item.get("translator", "")
                is_separator = item.get("is_separator", False)
                is_work = item.get("is_work", True)
                is_text = item.get("is_text", False)
                is_new_work = item.get("is_new_work", False)
                # выбор премодерации равнозначен work_id: подтверждённый вариант
                # добавляется напрямую, force_text — записывается текстом без поиска
                item_work_id = item.get("work_id", "") or item.get("_premod_value", "")
                item_pages = item.get("pages", "")
                force_text = item.get("_force_text", False)
                score_title = item.get("score_title", search_title).strip()
                search_alt = item.get("search_alt", "").strip()
            else:
                search_title = str(item).strip()
                item_author = ""
                item_translator = ""
                is_separator = False
                is_work = True
                is_text = False
                is_new_work = False
                item_work_id = ""
                item_pages = ""
                force_text = False
                score_title = search_title
                search_alt = ""

            report.start(_pos)
            if not search_title:
                report.done(_pos, "failed", "у пункта нет названия")
                continue

            log_queue.put(f"[{add_i}/{len(items_to_add)}] {search_title[:60]}")

            try:
                if is_separator:
                    editor.ensure_add_popup()
                    sep_text = search_title or (item.get("title", "").strip() if isinstance(item, dict) else "")
                    if not sep_text:
                        # пустой разделитель писал на сайт голое «——————»
                        # (инцидент 23.12.2026, fantlab edition111455) — отказ
                        log_queue.put("  [!] Разделитель без текста — пропускаю")
                        report.done(_pos, "failed", "разделитель без текста")
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                        continue
                    sep_name = sep_text if sep_text.startswith("\u2014\u2014\u2014") else f"\u2014\u2014\u2014{sep_text}\u2014\u2014\u2014"
                    log_queue.put(f"  [Р] Разделитель: {sep_name[:80]}")
                    try:
                        if editor.add_as_text(sep_name, pages=item_pages):
                            report.done(_pos, "separator", title=sep_name)
                        else:
                            report.text_done(_pos, False)
                        added_text += 1
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        report.done(_pos, "failed", str(e2)[:200])
                        failed += 1
                        editor.close_popup()
                    continue


                if is_new_work:
                    # решение архивариуса «новое произведение»: строка идёт в
                    # форму создания независимо от результатов поиска —
                    # премодерация уже показала предупреждение о возможном
                    # существовании. Автор обязателен: без него сайт не
                    # создаст произведение, а пустое создание бессмысленно.
                    editor.ensure_add_popup()
                    # инцидент 22.12.2026: fallback НЕ через get_filter_author —
                    # та функция возвращает только фамилию (фильтр скоринга),
                    # и в поле автора ушло «Навуменка» вместо «Іван Навуменка»:
                    # сайт создал нового автора и привязал к нему 14 произведений.
                    # Автор создания — всегда ПОЛНОЕ имя: inline-автор строки или
                    # полный автор книги (только когда он единственный)
                    create_author = item_author or (
                        editor.page_authors[0]
                        if len(getattr(editor, "page_authors", [])) == 1
                        else ""
                    )
                    if not create_author:
                        log_queue.put(
                            "  [!] Новое произведение без автора — пропускаю; "
                            "произведение без автора невозможно"
                        )
                        report.done(_pos, "failed", "новое произведение без автора — укажите автора")
                        failed += 1
                        editor.close_popup()
                        continue
                    try:
                        dry_run_active = _new_work_test_mode()
                        if editor.create_new_work(
                            item.get("title", "").strip() or search_title,
                            create_author,
                            translator=item_translator,
                            genre_id=item.get("work_form", ""),

                            lang_alias=item.get("work_lang", ""),
                            pages=item_pages,
                            dry_run=dry_run_active,
                        ):
                            added_works += 1
                            _report_created(report, _pos, editor, dry_run_active)
                            # конвертация в новое произведение: прежняя строка
                            # удаляется только ПОСЛЕ успешного создания —
                            # create-first, при неудаче создания строка осталась
                            # бы на месте и содержимое не потерялось. В тестовом
                            # режиме не удаляем никогда: dry-run ничего не создал,
                            # удаление было бы чистой потерей строки
                            conv_action, _ci, conv_row = (
                                actions[_pos] if _pos < len(actions) else (None, None, None)
                            )
                            if conv_action == "convert" and conv_row:
                                if dry_run_active:
                                    log_queue.put(
                                        "  [ТЕСТ] конвертация: прежнюю строку "
                                        "«" + conv_row["title"][:40] + "» НЕ удаляю"
                                    )
                                else:
                                    try:
                                        del_url = (
                                            "https://www.livelib.ru/content/delete/"
                                            + str(conv_row["content_id"])
                                        )
                                        log_queue.put(
                                            "  [-] Конвертация: удаляю прежнюю строку "
                                            f"«{conv_row['title'][:50]}»"
                                        )
                                        editor.page.goto(
                                            del_url, timeout=30000,
                                            wait_until="domcontentloaded",
                                        )
                                        editor.page.wait_for_timeout(1500)
                                        report.removed(conv_row)
                                        smart_merge_report["phases"]["delete"]["executed"].append(
                                            {
                                                "content_id": str(conv_row["content_id"]),
                                                "title": conv_row["title"][:120],
                                                "convert_to_new_work": True,
                                            }
                                        )
                                    except Exception as e3:
                                        report.removed(conv_row, str(e3)[:200])
                                        log_queue.put(
                                            f"  [!] Произведение создано, но прежняя "
                                            f"строка не удалена: {e3} — удалите вручную"
                                        )
                        else:
                            failed += 1
                            report.done(_pos, "failed", getattr(editor, "last_refusal", ""))
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка создания: {e2}")
                        report.done(_pos, "failed", str(e2)[:200])
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                if not is_work or is_text or force_text:
                    editor.ensure_add_popup()
                    try:
                        if editor.add_as_text(
                            search_title, pages=item_pages
                        ):
                            added_text += 1
                            report.text_done(_pos, True, _force_text_reason(item))
                            log_queue.put(f"  [T] Текстом: {search_title[:80]}")
                        else:
                            report.text_done(_pos, False)
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        report.done(_pos, "failed", str(e2)[:200])
                        failed += 1
                        editor.close_popup()
                    continue

                if item_work_id:
                    # Direct add by work_id — open popup here.
                    # Каскад запросов как в простом цикле: узкий «фамилия+название»
                    # первым — при generic-названиях («Хлеб») голый запрос даёт
                    # тысячи результатов, и подтверждённая работа не попадает в
                    # видимые опции попапа (инцидент 23.12.2026: конвертация
                    # «Хлеба» молча ушла текстом — прежняя строка удалена,
                    # привязка не выполнена, а в логе ни слова).
                    editor.ensure_add_popup()
                    editor.page.locator(
                        "input[name='content\\[is_section\\]'][value='0']"
                    ).check()
                    editor.page.wait_for_timeout(500)

                    _wid_queries = _wid_search_queries(
                        item_author, search_title,
                        item.get("_premod_text", "") if isinstance(item, dict) else "",
                    )

                    wid_idx = None
                    for _wq in _wid_queries:
                        editor._clear_search_results()
                        search_inp = editor.page.locator("#search-work")
                        search_inp.wait_for(state="visible", timeout=5000)
                        search_inp.click()
                        search_inp.fill(_clean_search_query(_wq))
                        editor.page.wait_for_timeout(300)
                        editor.page.locator("#searchbtn").click()
                        try:
                            editor.page.locator(
                                "#result-work-holder span.select-option[data-value]"
                                ":not([data-value='0'])"
                            ).first.wait_for(state="attached", timeout=5000)
                        except Exception:
                            editor.page.wait_for_timeout(1500)

                        wid_idx = editor.find_by_work_id(item_work_id)
                        if wid_idx is not None:
                            break

                    if wid_idx is not None:
                        ok = editor.click_option_and_save(
                            item_work_id, pages=item_pages
                        )
                        if ok is True:
                            added_works += 1
                            report.done(_pos, "linked", work_id=item_work_id)
                            pages_info = f" стр.{item_pages}" if item_pages else ""
                            log_queue.put(
                                f"  [+] work/{item_work_id} {search_title[:60]}{pages_info}"
                            )
                        else:
                            # duplicate or not found — add as text, в том же popup
                            log_queue.put(
                                f"  [-] work/{item_work_id} не сохранился — "
                                "записываю текстом (привяжите вручную)"
                            )
                            try:
                                added = editor.add_as_text(
                                    search_title, pages=item_pages
                                )
                                report.text_done(_pos, added, _not_saved_reason(ok))
                                added_text += 1
                                log_queue.put(f"  [T] {search_title[:80]}")
                            except Exception as e2:
                                log_queue.put(f"  [!] Ошибка: {e2}")
                                report.done(_pos, "failed", str(e2)[:200])
                                failed += 1
                                editor.close_popup()
                    else:
                        log_queue.put(
                            f"  [-] work/{item_work_id} не найден в результатах "
                            "поиска — записываю текстом (привяжите вручную)"
                        )
                        editor.ensure_add_popup()
                        try:
                            added = editor.add_as_text(
                                search_title, pages=item_pages
                            )
                            report.text_done(_pos, added, "произведение не нашлось в окне добавления — привяжите вручную")
                            added_text += 1
                            log_queue.put(f"  [T] {search_title[:80]}")
                        except Exception as e2:
                            log_queue.put(f"  [!] Ошибка: {e2}")
                            report.done(_pos, "failed", str(e2)[:200])
                            failed += 1
                            editor.close_popup()
                else:
                    # Search + score — popup left open if best found
                    filter_author = editor.get_filter_author(item_author)
                    options_list, best, win_q = editor.search_and_score(
                        search_title,
                        score_title,
                        filter_author,
                        translator=item_translator,
                        search_alt=search_alt,
                        strict_author=bool(item_author),
                        full_author=item_author or (
                            editor.page_authors[0]
                            if len(getattr(editor, "page_authors", [])) == 1
                            else ""
                        ),
                    )
                    if best:
                        # Popup is already open with results — click directly
                        ok = editor.click_option_and_save(
                            best["value"], pages=item_pages
                        )
                        if ok is True:
                            added_works += 1
                            report.done(
                                _pos, "linked", work_id=best["value"],
                                title=best.get("text", ""),
                            )
                            pages_info = f" стр.{item_pages}" if item_pages else ""
                            log_queue.put(
                                f"  [+] Привязано: {best.get('text', '')[:70]}{pages_info}"
                            )
                        else:
                            # duplicate or not found — add as text, в том же popup
                            try:
                                added = editor.add_as_text(
                                    search_title, pages=item_pages
                                )
                                report.text_done(_pos, added, _not_saved_reason(ok))
                                added_text += 1
                                log_queue.put(
                                    f"  [T] Не привязалось — текстом: {search_title[:70]}"
                                )
                            except Exception as e2:
                                log_queue.put(f"  [!] Ошибка: {e2}")
                                report.done(_pos, "failed", str(e2)[:200])
                                failed += 1
                                editor.close_popup()
                    else:
                        # No matching work found — add as text
                        editor.ensure_add_popup()
                        try:
                            added = editor.add_as_text(
                                search_title, pages=item_pages
                            )
                            report.text_done(_pos, added, "совпадений на LiveLib не найдено")
                            added_text += 1
                            log_queue.put(f"  [T] Не найдено — текстом: {search_title[:70]}")
                        except Exception as e2:
                            log_queue.put(f"  [!] Ошибка: {e2}")
                            report.done(_pos, "failed", str(e2)[:200])
                            failed += 1
                            editor.close_popup()

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                report.done(_pos, "failed", str(e)[:200])
                failed += 1
                try:
                    editor.close_popup()
                except Exception:
                    pass

    # ── PHASE 4: Reorder via drag-and-drop ──
    if not cancel_event.is_set():
        log_queue.put("\n[*] Проверяю порядок строк...")
        log_queue.put("[phase:reorder] Перестановка в нужном порядке")
        current_rows = editor.read_existing_rows()

        # Build desired order: map each source item to a current content_id
        current_wid_map = {}
        current_title_map = {}
        for cr in current_rows:
            if cr["work_id"]:
                current_wid_map[cr["work_id"]] = cr["content_id"]
            norm_t = _normalize_title_for_match(cr["title"])
            if norm_t and norm_t not in current_title_map:
                current_title_map[norm_t] = cr["content_id"]
            # «Ночью («Скоро полночь...»)» на сайте — это пункт «Ночью»:
            # скобочное начало — уточнение, а не часть названия. Без этого
            # снятия свежесозданные строки с коротким названием и началом
            # не находились и оставались в конце содержания (инцидент
            # 28.12.2026: «К***» и «Ночью» уехали за алфавитный указатель)
            bare = re.sub(r"\s*\(«[^»]+»\)", "", cr["title"])
            if bare != cr["title"]:
                norm_b = _normalize_title_for_match(bare)
                if norm_b and norm_b not in current_title_map:
                    current_title_map[norm_b] = cr["content_id"]

        current_cids_set = {cr["content_id"] for cr in current_rows}
        desired_cids = []
        used_reorder_cids = set()
        for action, item, matched_er in actions:
            if isinstance(item, dict):
                wid = item.get("work_id", "") or item.get("_premod_value", "")
                stitle = item.get("search_title", "").strip()
                is_sep = item.get("is_separator", False)
            else:
                wid = ""
                stitle = str(item).strip()
                is_sep = False

            cid = None
            if action == "keep" and matched_er:
                cid = matched_er["content_id"]
                if cid not in current_cids_set:
                    cid = None

            if cid is None:
                if wid and wid in current_wid_map:
                    cid = current_wid_map[wid]
                if cid is None and stitle:
                    src_norm = _normalize_title_for_match(stitle)
                    # Exact match
                    if src_norm in current_title_map:
                        cid = current_title_map[src_norm]
                    # Separator with padding (old ---- and new ——— formats)
                    if cid is None and is_sep:
                        padded = _normalize_title_for_match(f"----{stitle}----")
                        if padded in current_title_map:
                            cid = current_title_map[padded]
                        else:
                            padded2 = _normalize_title_for_match(
                                f"\u2014\u2014\u2014{stitle}\u2014\u2014\u2014"
                            )
                            if padded2 in current_title_map:
                                cid = current_title_map[padded2]
                    # Fuzzy fallback: substr, prefix, word overlap
                    if cid is None and src_norm and len(src_norm) >= 3:
                        for ct_norm, ct_cid in current_title_map.items():
                            if ct_cid in used_reorder_cids:
                                continue
                            if _is_substr_match(src_norm, ct_norm):
                                cid = ct_cid
                                break
                            if _is_prefix_match(src_norm, ct_norm):
                                cid = ct_cid
                                break
                            if _word_overlap_match(src_norm, ct_norm):
                                cid = ct_cid
                                break

            if cid and cid not in used_reorder_cids:
                desired_cids.append(cid)
                used_reorder_cids.add(cid)

        # Insert extra items at their original relative positions
        # so they don't get pushed around during drag operations
        extra_cids = {er["content_id"] for er in extra_items}
        current_cids_list = [cr["content_id"] for cr in current_rows]
        for ecid in current_cids_list:
            if ecid not in extra_cids or ecid not in current_cids_set:
                continue
            # Find the last source cid that was before this extra item originally
            orig_pos = current_cids_list.index(ecid)
            insert_after = -1
            for p in range(orig_pos - 1, -1, -1):
                prev_cid = current_cids_list[p]
                if prev_cid in used_reorder_cids:
                    try:
                        insert_after = desired_cids.index(prev_cid)
                    except ValueError:
                        pass
                    break
            desired_cids.insert(insert_after + 1, ecid)
            used_reorder_cids.add(ecid)

        current_cids = [cr["content_id"] for cr in current_rows]

        if desired_cids == current_cids[: len(desired_cids)]:
            log_queue.put("[+] Порядок строк уже правильный")
        else:
            log_queue.put("[*] Переставляю строки в нужном порядке...")
            reorder_count = 0
            for target_pos, desired_cid in enumerate(desired_cids):
                if cancel_event.is_set():
                    break
                cur_cids = editor.read_current_cids()
                if target_pos >= len(cur_cids):
                    break
                if cur_cids[target_pos] == desired_cid:
                    continue
                try:
                    cur_pos = cur_cids.index(desired_cid)
                except ValueError:
                    continue
                try:
                    source = editor.page.locator(
                        f"#content-tr{desired_cid} .handle-drag-content"
                    )
                    target_cid = cur_cids[target_pos]
                    target = editor.page.locator(
                        f"#content-tr{target_cid} .handle-drag-content"
                    )
                    source.drag_to(target)
                    editor.page.wait_for_timeout(1000)
                    reorder_count += 1
                    report.moved += 1
                except Exception as e:
                    report.move_failed += 1
                    log_queue.put(f"  [!] Ошибка перемещения: {e}")

            if reorder_count:
                log_queue.put(f"[+] Перемещено {reorder_count} строк")
            else:
                log_queue.put("[+] Перестановка не потребовалась")

    _save_work_cards(editor, report, log_queue, cancel_event)
    _log_booklink(log_queue, getattr(editor, "book_url", "") or "", getattr(editor, "book_title", ""))
    log_queue.put(f"\n[+] Умное обновление завершено!")
    log_queue.put(f"    Без изменений: {kept}")
    if to_replace:
        log_queue.put(f"    Обновлено (страницы): {to_replace}")
    if to_add:
        log_queue.put(f"    Добавлено: {to_add}")
    if extra_items:
        log_queue.put(f"    Не в исходнике (осталось): {len(extra_items)}")

    # Build merge report for UI visualization (line-by-line: source ↔ result)
    # Interleave extra items at their original positions relative to matched items
    extra_cids_set = {er["content_id"] for er in extra_items}
    extra_by_cid = {er["content_id"]: er for er in extra_items}
    orig_cid_order = [er["content_id"] for er in existing_rows]

    # Build map: matched_cid → list of extra cids that were between prev match and this
    # Walk original order, collect extras between matched items
    matched_cid_to_action_idx = {}
    for ai, (action, item, matched_er) in enumerate(actions):
        if matched_er:
            matched_cid_to_action_idx[matched_er["content_id"]] = ai

    # For each pair of consecutive matched items in original order,
    # collect extra items between them
    # LLC-088: trailing extras НЕ выделяются отдельно — walk уже привязывает
    # их к последней matched row, отдельный путь дублировал их в report rows
    extras_before_action = {}  # action_index -> list of extra ers
    last_matched_ai = -1
    for cid in orig_cid_order:
        if cid in matched_cid_to_action_idx:
            last_matched_ai = matched_cid_to_action_idx[cid]
        elif cid in extra_cids_set:
            if last_matched_ai >= 0:
                extras_before_action.setdefault(last_matched_ai, []).append(
                    extra_by_cid[cid]
                )
            else:
                # Extra before any matched item — prepend
                extras_before_action.setdefault(-1, []).append(extra_by_cid[cid])

    def _extra_row(er):
        return {
            "original": "",
            "site_title": er["title"],
            "action": "extra",
            "is_separator": er["is_section"],
            "is_text": False,
            "pages": "",
        }

    report_rows = []
    # Extras before any matched item
    for er in extras_before_action.get(-1, []):
        report_rows.append(_extra_row(er))

    for ai, (action, item, matched_er) in enumerate(actions):
        if isinstance(item, dict):
            original = item.get("original", "").strip()
            search_title = item.get("search_title", "").strip()
            is_sep = item.get("is_separator", False)
            is_text = item.get("is_text", False)
            pages = item.get("pages", "")
        else:
            original = str(item).strip()
            search_title = original
            is_sep = False
            is_text = False
            pages = ""
        if action in ("keep", "replace") and matched_er:
            site_title = matched_er["title"]
        else:
            site_title = search_title
        report_rows.append(
            {
                "original": original,
                "site_title": site_title,
                "action": action,
                "is_separator": is_sep,
                "is_text": is_text,
                "pages": pages,
                "reason": _plan_reasons.get(ai, ""),
            }
        )
        # Insert extras that were after this matched item in original order
        for er in extras_before_action.get(ai, []):
            report_rows.append(_extra_row(er))

    result_holder["added_works"] = added_works
    result_holder["added_text"] = added_text
    result_holder["skipped"] = kept
    result_holder["failed"] = failed
    result_holder["merge_report"] = {
        "rows": report_rows,
        "kept": kept,
        "replaced": to_replace,
        "added": to_add,
        "extra": len(extra_items),
    }
    # LLC-057: execution report smart merge — merge_report включён в финальный report
    smart_merge_report["merge_report"] = result_holder.get("merge_report")
    _persist_report()
    send_telegram_notification(
        f"✅ Умное обновление завершено\n"
        f"Без изменений: {kept}, обновлено: {to_replace}, "
        f"добавлено: {to_add}, не в исходнике: {len(extra_items)}"
    )
    _finish_fill(editor, report, log_queue, result_holder, cancel_event)


def run_content_filler(
    book_url, works, log_queue, result_holder, cancel_event, clear_existing=False,
    merge_payload=None,
):
    """Automate filling book contents on LiveLib via visible browser."""
    editor = ContentEditor(book_url, log_queue, cancel_event)
    report = FillReport("replace" if clear_existing else "fill", works, book_url)
    # LLC-057: destructive clear path протоколируется — report пишется в finally
    fill_report = {
        "workflow": "fill_content",
        "book_url": book_url,
        "clear_existing": bool(clear_existing),
        "snapshot_path": None,
        "cancelled": False,
        "error": "",
        "phases": {
            "clear": {"executed_count": 0},
            "add": {"planned": len(works) if isinstance(works, list) else 0},
        },
    }
    try:
        if not editor.start():
            _finish_fill(editor, report, log_queue, result_holder, cancel_event)
            return

        if not editor.open_edit_page() or not editor.remove_content_check():
            _finish_fill(editor, report, log_queue, result_holder, cancel_event)
            return

        # ── SMART MERGE: compare source with existing content ──
        if not clear_existing:
            existing_rows = editor.read_existing_rows()
            if existing_rows:
                _smart_merge_content(
                    editor, works, existing_rows, log_queue, cancel_event, result_holder,
                    merge_payload=merge_payload, report=report,
                )
                editor.close()
                return

        # Clear existing content if requested
        if clear_existing:
            # LLC-057: snapshot ДО destructive deletion (copy workflow использует
            # этот путь с clear_existing=True)
            try:
                from livelib_compare.infrastructure.snapshot_store import (
                    get_snapshot_store,
                )

                pre_clear_rows = editor.read_existing_rows()
                if pre_clear_rows:
                    fill_report["snapshot_path"] = get_snapshot_store().save_snapshot(
                        book_url, pre_clear_rows, "fill_clear_existing"
                    )
                    log_queue.put("[+] Snapshot текущего содержания сохранён")
            except Exception as snap_err:
                log_queue.put(f"[!] Не удалось сохранить snapshot: {snap_err}")
            log_queue.put("[*] Удаляю существующие пункты содержания...")
            cleared = 0
            for _attempt in range(200):
                if cancel_event.is_set():
                    break
                del_links = editor.page.locator(
                    "a[href*='delete_content'], "
                    "a:has-text('удалить'), "
                    "a.content-delete, "
                    "a[onclick*='delete']"
                )
                count = del_links.count()
                if count == 0:
                    break
                editor._last_alert[0] = None
                try:
                    del_links.first.click(timeout=3000)
                    editor.page.wait_for_timeout(2000)
                    cleared += 1
                except Exception:
                    try:
                        editor.page.reload(timeout=10000)
                        editor.page.wait_for_timeout(2000)
                    except Exception:
                        break
            fill_report["phases"]["clear"]["executed_count"] = cleared
            report.cleared = cleared
            if cleared:
                log_queue.put(f"[+] Удалено {cleared} пунктов")

        log_queue.put(f"[*] Начинаю добавление {len(works)} пунктов...\n")
        log_queue.put(f"[phase:add] Добавление — {len(works)} пунктов")

        added_works = 0
        added_text = 0
        skipped = 0
        failed = 0
        total = len(works)

        for idx, item in enumerate(works, 1):
            if cancel_event.is_set():
                log_queue.put("\n[!] Отменено пользователем")
                break

            if isinstance(item, dict):
                search_title = item.get("search_title", "").strip()
                display_title = item.get("title", search_title).strip()
                score_title = item.get("score_title", search_title).strip()
                search_alt = item.get("search_alt", "").strip()
                item_author = item.get("author", "")
                item_translator = item.get("translator", "")
                is_separator = item.get("is_separator", False)
                is_work = item.get("is_work", True)
                is_text = item.get("is_text", False)
                is_new_work = item.get("is_new_work", False)
                item_work_id = item.get("work_id", "")
                item_pages = item.get("pages", "")
                # выбор премодерации (LLC-055): подтверждённый work_id либо
                # решение «записать текстом» — второй браузерный поиск не нужен
                premod_value = item.get("_premod_value", "")
                force_text = item.get("_force_text", False)
            else:
                search_title = str(item).strip()
                display_title = search_title
                score_title = search_title
                search_alt = ""
                item_author = ""
                item_translator = ""
                is_separator = False
                is_work = True
                is_text = False
                is_new_work = False
                item_work_id = ""
                item_pages = ""
                premod_value = ""
                force_text = False

            report.start(idx - 1)
            if not search_title and not display_title:
                report.done(idx - 1, "failed", "у пункта нет названия")
                continue

            log_queue.put(f"[{idx}/{total}] {search_title or display_title}")

            try:
                if is_separator:
                    editor.ensure_add_popup()
                    sep_text = search_title or (item.get("title", "").strip() if isinstance(item, dict) else "")
                    if not sep_text:
                        # пустой разделитель писал на сайт голое «——————»
                        # (инцидент 23.12.2026, fantlab edition111455) — отказ
                        log_queue.put("  [!] Разделитель без текста — пропускаю")
                        report.done(idx - 1, "failed", "разделитель без текста")
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                        continue
                    sep_name = sep_text if sep_text.startswith("\u2014\u2014\u2014") else f"\u2014\u2014\u2014{sep_text}\u2014\u2014\u2014"
                    log_queue.put(f"  [Р] Разделитель: {sep_name[:80]}")
                    try:
                        if editor.add_as_text(sep_name, pages=item_pages):
                            added_text += 1
                            report.done(idx - 1, "separator", title=sep_name)
                        else:
                            skipped += 1
                            report.text_done(idx - 1, False)
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        report.done(idx - 1, "failed", str(e2)[:200])
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                if is_new_work:
                    # решение архивариуса «новое произведение»: строка идёт в
                    # форму создания независимо от результатов поиска — как в
                    # merge-пути. Инцидент 23.12.2026 («Жаранкі над полем»):
                    # в простом цикле пустой книги этой ветки не было, и
                    # автомаркированные строки (is_work=false) уходили текстом
                    # первой же проверкой ниже. Автор — всегда ПОЛНОЕ имя
                    # (инцидент 22.12.2026 — фамилия создавала ложного автора)
                    editor.ensure_add_popup()
                    create_author = item_author or (
                        editor.page_authors[0]
                        if len(getattr(editor, "page_authors", [])) == 1
                        else ""
                    )
                    if not create_author:
                        log_queue.put(
                            "  [!] Новое произведение без автора — пропускаю; "
                            "произведение без автора невозможно"
                        )
                        report.done(idx - 1, "failed", "новое произведение без автора — укажите автора")
                        failed += 1
                        editor.close_popup()
                        continue
                    try:
                        dry_run_active = _new_work_test_mode()
                        if editor.create_new_work(
                            item.get("title", "").strip() or search_title,
                            create_author,
                            translator=item_translator,
                            genre_id=item.get("work_form", ""),

                            lang_alias=item.get("work_lang", ""),
                            pages=item_pages,
                            dry_run=dry_run_active,
                        ):
                            added_works += 1
                            _report_created(report, idx - 1, editor, dry_run_active)
                        else:
                            failed += 1
                            report.done(idx - 1, "failed", getattr(editor, "last_refusal", ""))
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка создания: {e2}")
                        report.done(idx - 1, "failed", str(e2)[:200])
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                if not is_work or is_text or force_text:
                    editor.ensure_add_popup()
                    try:
                        if editor.add_as_text(
                            search_title, pages=item_pages
                        ):
                            added_text += 1
                            report.text_done(idx - 1, True, _force_text_reason(item))
                            pages_info = f" стр.{item_pages}" if item_pages else ""
                            author_info = f" ({item_author})" if item_author else ""
                            log_queue.put(
                                f"  [T] {search_title[:70]}{author_info}{pages_info}"
                            )
                        else:
                            skipped += 1
                            report.text_done(idx - 1, False)
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        report.done(idx - 1, "failed", str(e2)[:200])
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                found_work = False
                item_skipped = False
                text_reason = "совпадений на LiveLib не найдено"

                # подтверждённый премодерацией вариант идёт прямым путём work_id:
                # повторный поиск-скоринг в браузере мог бы выбрать другой
                # вариант, чем утвердил пользователь
                if not item_work_id and premod_value:
                    item_work_id = premod_value

                if item_work_id:
                    # ── Direct add by work_id (copy/premod scenario) ──
                    try:
                        editor.ensure_add_popup()
                        editor.page.locator(
                            "input[name='content\\[is_section\\]'][value='0']"
                        ).check()
                        editor.page.wait_for_timeout(500)
                        # каскад запросов для вызова опции в DOM: узкий
                        # «фамилия+название» первым — при generic-названиях
                        # голый запрос даёт тысячи результатов, и подтверждённая
                        # работа может не попасть в видимые опции попапа
                        _wid_queries = _wid_search_queries(
                            item_author, search_title,
                            item.get("_premod_text", "") if isinstance(item, dict) else "",
                        )

                        wid_idx = None
                        for _wq in _wid_queries:
                            editor._clear_search_results()
                            search_inp = editor.page.locator("#search-work")
                            search_inp.wait_for(state="visible", timeout=5000)
                            search_inp.click()
                            search_inp.fill(_clean_search_query(_wq))
                            editor.page.wait_for_timeout(300)
                            editor.page.locator("#searchbtn").click()
                            try:
                                editor.page.locator(
                                    "#result-work-holder span.select-option[data-value]"
                                    ":not([data-value='0'])"
                                ).first.wait_for(state="attached", timeout=5000)
                            except Exception:
                                editor.page.wait_for_timeout(1500)

                            wid_idx = editor.find_by_work_id(item_work_id)
                            if wid_idx is not None:
                                break

                        if wid_idx is not None:
                            ok = editor.click_option_and_save(
                                item_work_id, pages=item_pages
                            )
                            if ok is True:
                                found_work = True
                                added_works += 1
                                report.done(idx - 1, "linked", work_id=item_work_id)
                                pages_info = f" стр.{item_pages}" if item_pages else ""
                                log_queue.put(
                                    f"  [+] work/{item_work_id} {search_title[:60]}{pages_info}"
                                )
                            else:
                                # duplicate or not found — fall through to add_as_text
                                text_reason = _not_saved_reason(ok)
                        else:
                            log_queue.put(
                                f"  [-] work/{item_work_id} не найден в результатах"
                            )
                            text_reason = "произведение не нашлось в окне добавления — привяжите вручную"
                    except Exception as e:
                        log_queue.put(f"  [!] Ошибка: {e}")
                        text_reason = f"сбой при привязке: {str(e)[:150]}"
                        try:
                            editor.close_popup()
                        except Exception:
                            pass

                    # Fallback: add as text if work_id not found
                    if not found_work and not item_skipped:
                        try:
                            editor.ensure_add_popup()
                            if editor.add_as_text(
                                search_title, pages=item_pages
                            ):
                                added_text += 1
                                report.text_done(idx - 1, True, text_reason)
                                log_queue.put(f"  [T] {search_title[:80]}")
                            else:
                                skipped += 1
                                report.text_done(idx - 1, False)
                        except Exception as e2:
                            log_queue.put(f"  [!] Ошибка: {e2}")
                            report.done(idx - 1, "failed", str(e2)[:200])
                            failed += 1
                            try:
                                editor.close_popup()
                            except Exception:
                                pass
                else:
                    # ── Search + score (autofill scenario, no work_id) ──
                    filter_author = editor.get_filter_author(item_author)

                    try:
                        options_list, best, win_q = editor.search_and_score(
                            search_title,
                            score_title,
                            filter_author,
                            translator=item_translator,
                            search_alt=search_alt,
                            work_id=item_work_id,
                            strict_author=bool(item_author),
                            full_author=item_author or (
                                editor.page_authors[0]
                                if len(getattr(editor, "page_authors", [])) == 1
                                else ""
                            ),
                        )

                        if best:
                            # Popup is already open with results — click directly
                            ok = editor.click_option_and_save(
                                best["value"], pages=item_pages
                            )
                            if ok is True:
                                found_work = True
                                added_works += 1
                                report.done(
                                    idx - 1, "linked", work_id=best["value"],
                                    title=best["text"],
                                )
                                pages_info = f" стр.{item_pages}" if item_pages else ""
                                log_queue.put(f"  [+] {best['text'][:80]}{pages_info}")
                            else:
                                # duplicate or not found — fall through to add_as_text
                                text_reason = _not_saved_reason(ok)
                        elif options_list:
                            log_queue.put(
                                f"  [-] {len(options_list)} вариантов, но нет совпадения"
                            )
                        else:
                            log_queue.put(f"  [-] Ничего не найдено")

                    except Exception as e:
                        log_queue.put(f"  [!] Ошибка поиска: {e}")
                        text_reason = f"сбой поиска: {str(e)[:150]}"
                        try:
                            editor.close_popup()
                        except Exception:
                            pass

                    if not found_work and not item_skipped:
                        try:
                            editor.ensure_add_popup()
                            if editor.add_as_text(
                                search_title, pages=item_pages
                            ):
                                added_text += 1
                                report.text_done(idx - 1, True, text_reason)
                                log_queue.put(f"  [T] Не привязалось — текстом: {search_title[:70]}")
                            else:
                                skipped += 1
                                report.text_done(idx - 1, False)
                        except Exception as e2:
                            log_queue.put(f"  [!] Ошибка: {e2}")
                            report.done(idx - 1, "failed", str(e2)[:200])
                            failed += 1
                            try:
                                editor.close_popup()
                            except Exception:
                                pass

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                report.done(idx - 1, "failed", str(e)[:200])
                failed += 1
                try:
                    editor.close_popup()
                except Exception:
                    pass

        _save_work_cards(editor, report, log_queue, cancel_event)
        _log_booklink(log_queue, getattr(editor, "book_url", "") or "", getattr(editor, "book_title", ""))
        log_queue.put(f"\n[+] Готово!")
        log_queue.put(f"    Произведений добавлено: {added_works}")
        log_queue.put(f"    Как текст: {added_text}")
        if skipped:
            log_queue.put(f"    Пропущено (уже были): {skipped}")
        if failed:
            log_queue.put(f"    Ошибок: {failed}")

        result_holder["added_works"] = added_works
        result_holder["added_text"] = added_text
        result_holder["skipped"] = skipped
        result_holder["failed"] = failed
        send_telegram_notification(
            f"✅ Заполнение завершено\n"
            f"Произведений: {added_works}, текст: {added_text}, пропущено: {skipped}, ошибок: {failed}"
        )
        _finish_fill(editor, report, log_queue, result_holder, cancel_event)

    except Exception as e:
        log_queue.put(f"\n[!] Критическая ошибка: {e}")
        fill_report["error"] = str(e)[:300]
        report.error = str(e)[:300]
        send_telegram_notification(f"❌ Ошибка заполнения: {e}")
        _finish_fill(editor, report, log_queue, result_holder, cancel_event)
    finally:
        # LLC-057: report destructive clear path — partial при cancellation/error
        if clear_existing:
            fill_report["cancelled"] = cancel_event.is_set()
            try:
                from livelib_compare.infrastructure.snapshot_store import (
                    get_snapshot_store,
                )

                path = get_snapshot_store().save_report(
                    book_url, fill_report, "fill_clear_existing"
                )
                result_holder["execution_report_path"] = path
            except Exception:
                pass  # report persistence не должен ломать worker
        editor.close()



def _author_book_warnings(items, page_authors):
    """Сверка распознанных авторов строк со списком авторов книги.

    Неоднозначность «Иван Навуменка. Хлопцы...» против названия
    «Два слова. Два слова» разрешается карточкой книги: кандидат не из
    списка авторов — подозрение на часть названия (21.12.2026). Проверяются
    только явные (не унаследованные) авторы — включая caps-заголовки
    секций. Возвращает {индекс_пункта: текст предупреждения}.
    """
    from livelib_compare.domain.scoring import author_in_book_list

    warnings_map = {}
    if not page_authors:
        return warnings_map
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        it_author = it.get("author", "")
        if not it_author or it.get("author_inherited"):
            continue
        if author_in_book_list(it_author, page_authors) is False:
            warnings_map[i] = (
                f"«{it_author}» не совпадает с авторами книги "
                f"({', '.join(page_authors[:3])}"
                f"{'…' if len(page_authors) > 3 else ''}) — "
                f"возможно, это часть названия"
            )
    return warnings_map

def run_content_search(
    book_url, works, log_queue, result_holder, cancel_event, task_id=None
):
    """Search all items on LiveLib without filling — for pre-moderation.

    Единый use case (LLC-048): весь browser/search/scoring orchestration
    выполняется через `ContentEditor` — без отдельной устаревшей копии
    search/scoring logic. Result keys и thresholds сохранены.
    """
    try:
        # Поиск произведений — прямой HTTP без браузера: endpoint
        # /content/searchwork обслуживает тот же popup редактора, но отвечает
        # за доли секунды и не требует окон. Cookies — из профиля приложения.
        from livelib_compare.application.series_workflows import (
            fetch_livelib_cookies,
        )
        from livelib_compare.infrastructure.work_search_http import (
            make_session,
            searchwork,
        )

        from livelib_compare.application.series_workflows import (
            fetch_livelib_session_data,
        )
        cookies, browser_ua = fetch_livelib_session_data()
        if not cookies:
            log_queue.put(
                "[!] Нет сессии LiveLib (cookies не прочитаны) — "
                "нужен вход в браузерном профиле приложения"
            )
            log_queue.put("__DONE__")
            return
        session = make_session(cookies, user_agent=browser_ua)
        from livelib_compare.infrastructure.work_search_http import (
            _warmup,
            ClearanceSession,
        )
        # inventory cookies (только имена — значения секретны): диагностика
        # «протухшего» vs «отсутствующего» clearance (инцидент 21.12.2026)
        names = {c.get("name", "") for c in cookies}
        ddg = sorted(n for n in names if n.startswith("__ddg"))
        log_queue.put(
            f"  [diag] cookies: {len(cookies)} шт, ddg: {len(ddg)} "
            f"({', '.join(ddg) if ddg else 'нет'}), "
            f"llsid={'да' if 'llsid' in names else 'нет'}, "
            f"LiveLibId={'да' if 'LiveLibId' in names else 'нет'}, "
            f"ua={'профильный' if browser_ua else 'fallback'}"
        )
        _warmup(session)  # прогрев ddos-guard до первого POST
        clearance = ClearanceSession(session, log_queue, cancel_event)

        # авторы книги — для наследования фильтра безавторными строками;
        # название — для кликабельной ссылки на книгу в премодерации (23.12.2026)
        from livelib_compare.infrastructure.work_search_http import (
            fetch_book_head,
            fetch_book_head_browser,
        )
        head = fetch_book_head(book_url, session)
        page_authors = head["authors"]
        book_title = head["title"]
        if not page_authors:
            # ddos-guard отдаёт 403-challenge на GET страниц книги даже когда
            # поисковый POST проходит — авторы добираем браузером (21.12.2026:
            # одноавторная книга Чорны искалась без автора и терялась в шуме)
            head = fetch_book_head_browser(book_url, log_queue, cancel_event)
            page_authors = head["authors"]
            book_title = book_title or head["title"]
        result_holder["book_title"] = book_title
        book_surname = ""
        if page_authors:
            book_surname = page_authors[0].split()[-1]
            if len(page_authors) == 1:
                log_queue.put(f"[+] Автор: {page_authors[0]}")
            else:
                log_queue.put(
                    f"[+] Соавторы ({len(page_authors)}): "
                    f"{', '.join(page_authors[:5])}"
                    f"{'...' if len(page_authors) > 5 else ''}"
                )

        def _filter_author(item_author):
            """Семантика ContentEditor.get_filter_author без браузера."""
            if not item_author:
                if len(page_authors) <= 1:
                    return book_surname
                return ""
            parts = item_author.split()
            surname = parts[-1] if parts else ""
            if surname and book_surname:
                if surname.lower().replace("ё", "е") == book_surname.lower().replace(
                    "ё", "е"
                ):
                    return book_surname
            return surname

        log_queue.put(f"[*] Поиск {len(works)} пунктов (HTTP)...\n")
        log_queue.put(f"[phase:search] Поиск — {len(works)} пунктов")

        search_results = []
        total = len(works)
        author_warnings = _author_book_warnings(works, page_authors)
        if author_warnings:
            log_queue.put(
                f"[!] {len(author_warnings)} строк с автором не из карточки "
                f"книги — помечены в премодерации"
            )

        for idx, item in enumerate(works, 1):
            if cancel_event.is_set():
                break

            if isinstance(item, dict):
                search_title = item.get("search_title", "").strip()
                score_title = item.get("score_title", search_title).strip()
                search_alt = item.get("search_alt", "").strip()
                item_author = item.get("author", "")
                item_translator = item.get("translator", "")
                work_id = str(item.get("work_id", "") or "")
                is_separator = item.get("is_separator", False)
                is_text = item.get("is_text", False)
                is_new_work = item.get("is_new_work", False)
            else:
                search_title = str(item).strip()
                score_title = search_title
                search_alt = ""
                item_author = ""
                item_translator = ""
                work_id = ""
                is_separator = False
                is_text = False
                is_new_work = False

            row_warnings = []
            if (idx - 1) in author_warnings:
                row_warnings.append(author_warnings[idx - 1])

            if is_separator or is_text or not search_title:
                search_results.append(
                    {
                        "idx": idx - 1,
                        "search_title": search_title,
                        "is_separator": is_separator,
                        "is_text": is_text,
                        "options": [],
                        "best_match": None,
                        "searched": False,
                        "warnings": row_warnings,
                    }
                )
                continue

            if idx > 1:
                import time as _time

                _time.sleep(1.0)  # вежливый троттлинг между пунктами
            log_queue.put(f"[{idx}/{total}] {search_title}")

            filter_author = _filter_author(item_author)
            if filter_author:
                log_queue.put(f"  [debug] filter_author={filter_author}")

            try:
                # полное имя для различения тёзок-однофамильцев (22.12.2026 —
                # «Счастье» Алексея Дударева совпало с Дмитрием Дударевым):
                # inline-автор строки либо единственный автор книги
                full_author = item_author or (
                    page_authors[0] if len(page_authors) == 1 else ""
                )
                options_list, best, poem = clearance.run_with_retry(
                    lambda sess: _search_item(
                        sess, searchwork,
                        item.get("title", "") if isinstance(item, dict) else "",
                        search_title, score_title,
                        filter_author, item_translator, search_alt, work_id,
                        log_queue, strict_author=bool(item_author),
                        full_author=full_author,
                    )
                )
                search_results.append(
                    {
                        "idx": idx - 1,
                        "search_title": search_title,
                        "is_separator": False,
                        "is_new_work": is_new_work,
                        "options": options_list[:5],
                        "best_match": best,
                        "poem": poem,
                        "searched": True,
                        "warnings": row_warnings,
                    }
                )

                if best:
                    log_queue.put(
                        f"  [+] {len(options_list)} вариантов, лучший: {best['text'][:60]}"
                    )
                elif options_list:
                    log_queue.put(
                        f"  [-] {len(options_list)} вариантов, но нет совпадения по автору"
                    )
                else:
                    log_queue.put(f"  [-] Ничего не найдено")

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                search_results.append(
                    {
                        "idx": idx - 1,
                        "search_title": search_title,
                        "is_separator": False,
                        "is_new_work": is_new_work,
                        "options": [],
                        "best_match": None,
                        "searched": True,
                    }
                )

        clearance.close()
        result_holder["search_results"] = search_results
        result_holder["book_authors"] = page_authors
        log_queue.put(f"\n[+] Поиск завершён: {len(search_results)} пунктов")
        send_telegram_notification(
            f"✅ Премодерация завершена: {len(search_results)} пунктов"
        )
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"\n[!] Критическая ошибка: {e}")
        send_telegram_notification(f"❌ Ошибка премодерации: {e}")
        log_queue.put("__DONE__")




def _new_work_test_mode():
    """Тестовый режим создания произведений из настроек (21.12.2026).

    Читается при каждой строке, а не один раз на прогон: архивариус может
    выключить режим посреди заполнения, не перезапуская его.
    """
    try:
        from config import load_settings

        return bool(load_settings().get("new_work_test_mode", False))
    except Exception:
        return False

def _wid_search_queries(item_author, search_title, premod_text=""):
    """Запросы для вызова подтверждённой работы в окне добавления.

    Первым идёт название КАРТОЧКИ LiveLib из премодерации, а не название
    источника: они различаются при инципитах и альтернативных названиях
    (инцидент 29.12.2026: источник «I («Музы, рыдать перестаньте...»)»,
    карточка — только первая строка ««Музы, рыдать перестаньте...»»; поиск
    по источнику её не вытаскивал, и подтверждённые произведения уходили
    на сайт текстом). У обрезанного многоточием названия последнее слово
    может быть неполным — AND-матчинг по нему не срабатывает, отбрасываем.
    """
    import re as _re

    card_title = ""
    if premod_text:
        try:
            from livelib_compare.domain.poem_titles import option_card_title

            card_title = option_card_title(premod_text)
        except Exception:
            card_title = ""
    if card_title:
        card_title = card_title.strip("«» ")
        words = card_title.split()
        if card_title.rstrip().endswith(("...", "…")) and len(words) > 1:
            words = words[:-1]
        card_title = " ".join(words).strip("«» ").rstrip("—–-,.;: ").strip()
    surname = (item_author or "").split()[-1] if item_author else ""
    queries = []
    if surname and card_title:
        queries.append(f"{surname} {card_title}")
    if card_title and card_title not in queries:
        queries.append(card_title)
    if surname:
        q = f"{surname} {search_title}"
        if q not in queries:
            queries.append(q)
    if search_title not in queries:
        queries.append(search_title)
    return queries


def _cascade_pick(scored, filter_author, strict_author, score_title, search_alt):
    """Лучший вариант скоренной выдачи по правилам каскада + средний кандидат.

    Выделено из тела цикла (29.12.2026): та же логика применяется и на
    промежуточных итерациях объединённого пула, и после его исчерпания.
    """
    best = scored[0] if scored else None
    sugg = None
    if best and filter_author and strict_author and best["score"] < 1000:
        from livelib_compare.domain.scoring import is_suggestion

        if is_suggestion(best["score"], score_title, best["text"], search_alt):
            sugg = {**best, "suggested": True}
        best = None
    if best and best["score"] < 0:
        best = None
    return best, sugg


def _cascade_certain(best, score_title, filter_author, item_translator,
                     full_author, search_alt):
    """Победитель доказывает полноту выдачи: дальше искать не нужно.

    Инцидент 29.12.2026 («Ночная встреча» Брэдбери): узкий запрос вернул
    НЕПОЛНЫЙ набор — две карточки из трёх, точной не было; префиксная
    «Август 2002. Ночная встреча» набрала 1836 простым вхождением названия
    плюс переводчиком, и каскад остановился, не спросив широкий запрос, где
    точная карточка — первая. Уверенным считается только победитель с
    ТОЧНЫМ названием (+500) или подтверждённым началом (+300 — для стихов
    оно сильнее названия), а при заданном переводчике — ещё и с совпавшим
    переводчиком: иначе точная карточка с нужным переводом может ждать
    в следующем запросе.
    """
    from livelib_compare.domain.scoring import score_content_option_detailed

    det = score_content_option_detailed(
        best["text"], score_title, filter_author, item_translator,
        full_author=full_author, search_alt=search_alt,
    )
    comp = {}
    for c, pts, _n in det["breakdown"]:
        if c not in comp or abs(pts) > abs(comp[c]):
            comp[c] = pts
    if comp.get("title", 0) < 500 and comp.get("incipit", 0) < 300:
        return False
    if item_translator and comp.get("translator", 0) <= 0:
        return False
    return True


def _search_item_cascade(
    session, searchwork, search_title, score_title,
    filter_author, item_translator, search_alt, work_id,
    log_queue, strict_author=True, full_author="",
):
    """Каскад запросов к /content/searchwork: узкий — первый.

    AND-матчинг LiveLib: каждое слово запроса сужает выдачу. Поэтому при
    известном авторе первым идёт «фамилия + название» (точность: 17 вместо
    6323 шумовых результатов — эксперимент 20.12.2026), при неудаче —
    fallback на голое название (отзывчивость), затем search_alt. Полное имя
    автора в текст запроса не подставляется никогда: оно обнуляет выдачу при
    любом расхождении метаданных, а фильтрацию честно выполняет скоринг.
    """
    import time

    from livelib_compare.infrastructure.content_editor_live import (
        _clean_search_query,
    )

    # порядок — от полного названия к сужению (24.12.2026): одноимённые
    # стихотворения различаются началом в скобках, и AND-матчинг LiveLib по
    # словам начала сразу вытаскивает нужное («Выбор («Созидающий башню
    # сорвется...»)»), а не первый попавшийся «Выбор». Тот же принцип у
    # подзаголовков в скобках: целиком точнее, сужение — fallback
    queries = []
    if filter_author and search_alt:
        queries.append(f"{filter_author} {search_alt}")
    if filter_author:
        q_main = f"{filter_author} {search_title}"
        if q_main not in queries:
            queries.append(q_main)
    if search_title not in queries:
        queries.append(search_title)
    if search_alt and search_alt not in queries:
        queries.append(search_alt)
    queries = [_clean_search_query(q) for q in queries]

    # кэш подтверждённых соответствий — как в browser-пути
    cached_wid = None
    try:
        from livelib_compare.infrastructure.match_cache import get_match_cache

        cached_wid = get_match_cache().get(score_title, filter_author)
    except Exception:
        pass

    first_options = []
    query_errors = []
    succeeded = False
    # средний кандидат — запоминается с первого запроса, где нашёлся, и
    # отдаётся, только если ни один запрос не дал уверенного совпадения
    suggestion, suggestion_opts = None, None
    # объединённый пул опций всех запросов (29.12.2026): узкий запрос может
    # вернуть НЕПОЛНЫЙ набор — индекс LiveLib капризен к написанию автора
    # («Брэдбери Ночная встреча» не находил точную карточку, а «Бредбери…»
    # находил). Каскад больше не останавливается на первом правдоподобном
    # score: продолжаем, пока победитель не точный (см. _cascade_certain)
    pool = {}
    final_scored, final_best = [], None
    for qi, query in enumerate(queries):
        if qi:
            time.sleep(1.0)  # троттлинг между fallback-запросами
        log_queue.put(f"  [debug] query='{query}'")
        try:
            options, _total = searchwork(query, session, log_queue=log_queue)
        except Exception as e:
            # сбой одного запроса (транзиентный 404 ddos-guard, сеть) не
            # обрывает каскад: fallback-запросы ещё могут дать результат
            log_queue.put(f"  [!] запрос не удался ({e}) — пробую fallback")
            query_errors.append(e)
            continue
        succeeded = True
        for o in options:
            pool.setdefault(o["value"], o)
        scored = []
        for o in pool.values():
            sc = score_content_option(
                o["text"], score_title, filter_author, item_translator,
                full_author=full_author, search_alt=search_alt,
            )
            scored.append({**o, "score": sc})
        scored.sort(key=lambda x: -x["score"])
        if scored and not first_options:
            first_options = scored
        final_scored = scored

        best, sugg = _cascade_pick(
            scored, filter_author, strict_author, score_title, search_alt
        )
        if sugg is not None and suggestion is None:
            suggestion = sugg
            suggestion_opts = scored

        # прямое попадание по известному work_id
        direct = bool(
            best and work_id and best.get("value") == work_id
        )
        if not best and work_id:
            for o in scored:
                if o["value"] == work_id:
                    best = o
                    direct = True
                    break
        # кэш: подтверждённое АРХИВАРИУСОМ ранее соответствие в этой выдаче.
        # Пишется только с экрана премодерации (source=«confirmed»), поэтому
        # доверие безусловное: архивариус часто выбирает именно слабо
        # скорящиеся варианты, и валидация скорингом сломала бы сам смысл
        # памяти решений. Автозаписи убраны 22.12.2026 — они не экономили
        # ни одного запроса и лишь закрепляли ошибки скоринга (ядовитое
        # «Счастье»→Дмитрий Дударев переживало фиксы скоринга)
        if not best and cached_wid:
            for o in scored:
                if o["value"] == cached_wid:
                    # решение архивариуса из прошлого раза: интерфейс
                    # показывает это и даёт передумать
                    best = {**o, "cached": True}
                    direct = True
                    log_queue.put(
                        f"  [cache] подтверждённое соответствие: work_id={cached_wid}"
                    )
                    break

        if best:
            # автозапись в match_cache убрана 22.12.2026: кэш — память решений
            # Архивариуса, а не автоматики; авто-записи не экономили запросов
            # (кэш-хит проверяется после выдачи) и закрепляли ошибки скоринга
            final_best = best
            if direct:
                return scored, best
            if _cascade_certain(
                best, score_title, filter_author, item_translator,
                full_author, search_alt,
            ):
                return scored, best
            # победитель не точный: выдача может быть неполной, спрашиваем
            # дальше — запасные запросы либо найдут точную карточку, либо
            # подтвердят, что лучшего нет
            log_queue.put(
                "  [debug] лучший вариант не является точным совпадением"
                " — продолжаю поиск запасными запросами"
            )

    if final_best is not None and final_scored:
        return final_scored, final_best

    if suggestion is not None:
        log_queue.put(
            f"  [~] средний кандидат (проверьте): {suggestion['text'][:70]}"
        )
        return suggestion_opts, suggestion

    if not succeeded and query_errors:
        clearance = [
            e for e in query_errors
            if getattr(e, "status", None) in (403, 404)
        ]
        if len(clearance) == len(query_errors):
            raise clearance[-1]
    return first_options, None


# сколько карточек одного названия просматривать: дальше — «решает архивариус»
_POEM_OPTIONS = 40


def _poem_check(
    session, searchwork, title, options, best, filter_author, full_author, log_queue,
):
    """Карточки стихотворения «Название («Первая строка...»)» на LiveLib.

    Возвращает (best, poem). poem: title — полное название, cards — карточки
    этого стихотворения и его тёзок, complete — все ли карточки с этим
    названием просмотрены. None — строка не такого вида или сверка сорвалась.
    Если обычный поиск ничего уверенного не нашёл, а карточка с одной первой
    строкой есть, лучшим вариантом становится она.
    """
    import time

    from livelib_compare.domain.poem_titles import (
        LINE, first_line_query, full_poem_title, poem_cards, split_poem_title,
    )
    from livelib_compare.infrastructure.content_editor_live import _clean_search_query

    parts = split_poem_title(title)
    if not parts or not filter_author:
        return best, None
    name, line = parts
    found, complete = list(options), True

    def _query(text, with_author=True):
        time.sleep(1.0)
        query = _clean_search_query(f"{filter_author} {text}" if with_author else text)
        log_queue.put(f"  [debug] query='{query}' (сверка первой строки)")
        return searchwork(query, session, max_options=_POEM_OPTIONS, log_queue=log_queue)

    try:
        extra, _total = _query(first_line_query(line))
        found += extra
        # вторая попытка БЕЗ автора (1.1.2027, замечание пользователя):
        # комбинированный запрос «Фамилия слова» теряет карточки, чьё
        # название содержит вложенные ёлочки — «Сонет («Как конквистадор
        # в панцире железном...»)» Гумилёва не находился запросом
        # «Гумилёв Как конквистадор», а без фамилии находился; в выдаче
        # оказались обе карточки-дубли. Шум чужих авторов отсекает
        # same_author внутри poem_cards
        extra2, _total2 = _query(first_line_query(line), with_author=False)
        found += extra2
        cards = poem_cards(found, name, line, filter_author, full_author)
        if best is None or best.get("suggested"):
            by_line = next((c for c in cards if c["kind"] == LINE), None)
            if by_line:
                text = next(o["text"] for o in found if str(o["value"]) == by_line["value"])
                best = {"value": by_line["value"], "text": text, "score": 1300}
        # все карточки с этим названием: дополнять можно, только если она одна,
        # а остальные архивариус должен видеть
        extra, total = _query(name)
        found += extra
        complete = max(total or 0, len(extra)) <= len(extra) < _POEM_OPTIONS
        cards = poem_cards(found, name, line, filter_author, full_author)
    except Exception as e:
        log_queue.put(f"  [!] Сверка первой строки не удалась: {e}")
        return best, None
    # варианты карточек — для списка ручного выбора в премодерации
    # (1.1.2027): дубль, найденный только сверкой, раньше показывался
    # предупреждением, но выбрать его было нельзя
    card_ids = {c["value"] for c in cards}
    seen, card_options = set(), []
    for o in found:
        v = str(o.get("value"))
        if v in card_ids and v not in seen:
            seen.add(v)
            card_options.append(o)
    return best, {
        "title": full_poem_title(name, line), "cards": cards,
        "complete": complete, "card_options": card_options,
    }


def _search_item(
    session, searchwork, title, search_title, score_title, filter_author,
    item_translator, search_alt, work_id, log_queue, strict_author, full_author,
):
    """Каскад поиска и сверка первой строки: (options, best, poem)."""
    options, best = _search_item_cascade(
        session, searchwork, search_title, score_title, filter_author,
        item_translator, search_alt, work_id, log_queue,
        strict_author=strict_author, full_author=full_author,
    )
    best, poem = _poem_check(
        session, searchwork, title, options, best, filter_author, full_author, log_queue
    )
    # на экран уходят первые пять вариантов — выбранный обязан быть среди них
    if best and all(str(o["value"]) != str(best["value"]) for o in options[:5]):
        options = [best] + [o for o in options if str(o["value"]) != str(best["value"])]
    # карточки-дубли из сверки первой строки — в список выбора (1.1.2027):
    # «если даже не дубль, то должен был в списке показать для выбора»
    if poem:
        have = {str(o["value"]) for o in options}
        options += [o for o in poem.get("card_options", []) if str(o["value"]) not in have]
    return options, best, poem


def run_fill_preview(book_url, items, log_queue, result_holder, cancel_event, fresh_book=False):
    """Построение fill-merge preview БЕЗ execution.

    Read-only: открывает editor, читает existing rows, строит smart-merge план
    и таблицу бейджей для осознанного решения Архивариуса. Execution идёт
    отдельной задачей fill_content с merge_payload из подтверждённого preview.

    fresh_book=True: книга только что создана самой программой — содержание
    заведомо пустое, браузерная сессия не нужна вовсе (23.12.2026).
    """
    if fresh_book:
        log_queue.put("[*] Книга свежесозданная — содержание заведомо пустое, пропускаю чтение сайта")
        from livelib_compare.application.preview import build_merge_preview, build_fill_badge_rows
        from livelib_compare.domain.policies import plan_smart_merge

        existing_rows = []
        plan = plan_smart_merge(items, existing_rows)
        preview = build_merge_preview("smart_merge", items, existing_rows)
        preview["badge_rows"] = build_fill_badge_rows(plan)
        preview["existing_count"] = 0
        preview["state_fingerprint"] = []
        preview["warnings"] = []
        result_holder["fill_preview"] = preview
        log_queue.put(f"[+] План построен без чтения сайта: {len(preview['badge_rows'])} строк")
        _log_people_checks(preview["badge_rows"], log_queue)
        log_queue.put("__DONE__")
        return

    editor = ContentEditor(book_url, log_queue, cancel_event)
    try:
        if not editor.start():
            result_holder["fill_preview"] = {"error": "не удалось открыть сессию"}
            log_queue.put("__DONE__")
            return

        if not editor.open_edit_page():
            result_holder["fill_preview"] = {"error": "не удалось открыть редактор"}
            log_queue.put("__DONE__")
            return

        if editor._content_check_state() == "on":
            log_queue.put(
                "[*] На книге стоит отметка «Содержание проверено» — "
                "на время заполнения сниму и потом верну"
            )
        if cancel_event.is_set():
            log_queue.put("[!] Отменено пользователем.")
            log_queue.put("__DONE__")
            return

        log_queue.put("[*] Читаю текущее содержание на сайте...")
        existing_rows = editor.read_existing_rows()
        log_queue.put(f"[+] На сайте {len(existing_rows)} пунктов")

        from livelib_compare.application.preview import build_merge_preview, build_fill_badge_rows
        from livelib_compare.domain.policies import plan_smart_merge
        from livelib_compare.domain.normalization import apply_book_title_lang_vote

        # голос названия книги в языковом голосовании: книга на этом этапе
        # уже известна, а при разборе списка не была (22.12.2026)
        apply_book_title_lang_vote(items, getattr(editor, "book_title", ""))
        plan = plan_smart_merge(items, existing_rows)
        preview = build_merge_preview("smart_merge", items, existing_rows)
        preview["badge_rows"] = build_fill_badge_rows(plan)
        preview["existing_count"] = len(existing_rows)
        preview["state_fingerprint"] = [
            {"content_id": er["content_id"], "title": er["title"], "work_id": er.get("work_id", "")}
            for er in existing_rows
        ]

        preview["warnings"] = []

        result_holder["fill_preview"] = preview
        log_queue.put(f"[+] План построен: {len(preview['badge_rows'])} строк в предпросмотре")
        _log_people_checks(preview["badge_rows"], log_queue)
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"[!] Ошибка построения плана: {e}")
        result_holder["fill_preview"] = {"error": str(e)}
        log_queue.put("__DONE__")
    finally:
        editor.close()


def run_update_preview(book_url, items, log_queue, result_holder, cancel_event):
    """Построение Update preview plan БЕЗ execution (LLC-052).

    Read-only: worker только открывает editor, читает existing rows и строит
    план через pure planner. Не выполняет save/delete/reorder — structural
    guarantee: в коде worker'а нет вызовов write primitives.
    """
    editor = ContentEditor(book_url, log_queue, cancel_event)
    try:
        if not editor.start():
            result_holder["update_preview"] = {"error": "не удалось открыть сессию"}
            log_queue.put("__DONE__")
            return

        if not editor.open_edit_page():
            result_holder["update_preview"] = {"error": "не удалось открыть редактор"}
            log_queue.put("__DONE__")
            return

        if editor._content_check_state() == "on":
            log_queue.put(
                "[*] На книге стоит отметка «Содержание проверено» — "
                "на время заполнения сниму и потом верну"
            )
        if cancel_event.is_set():
            log_queue.put("[!] Отменено пользователем.")
            log_queue.put("__DONE__")
            return

        log_queue.put("[*] Читаю текущее содержание на сайте...")
        existing_rows = editor.read_existing_rows()
        log_queue.put(f"[+] На сайте {len(existing_rows)} пунктов")

        from livelib_compare.application.preview import build_merge_preview

        preview = build_merge_preview("update", items, existing_rows)
        warnings = []
        destructive = preview.get("destructive_counts", {})
        if destructive.get("delete"):
            warnings.append(
                f"План содержит {destructive['delete']} удалений — они необратимы"
            )
        if destructive.get("uncertain"):
            warnings.append(
                f"{destructive['uncertain']} действий требуют review из-за uncertain matching"
            )
        preview["warnings"] = warnings
        preview["existing_count"] = len(existing_rows)
        # fingerprint состояния для stale-plan protection при execution (LLC-053)
        preview["state_fingerprint"] = [
            {"content_id": er["content_id"], "title": er["title"], "work_id": er.get("work_id", "")}
            for er in existing_rows
        ]

        result_holder["update_preview"] = preview
        log_queue.put(f"[+] План построен: {len(preview.get('lines', []))} действий")
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"[!] Ошибка построения плана: {e}")
        result_holder["update_preview"] = {"error": str(e)}
        log_queue.put("__DONE__")
    finally:
        editor.close()


def run_update_content(
    book_url, items, log_queue, result_holder, cancel_event, confirmed_plan=None
):
    """Update content with diff: keep unchanged, delete removed, add new, reorder."""
    editor = ContentEditor(book_url, log_queue, cancel_event)
    # LLC-057: execution report инициализируется до любых write operations;
    # finally пишет partial report даже при cancellation/error — выполненные
    # irreversible действия никогда не скрываются
    report = FillReport("update", items, book_url)
    execution_report = {
        "workflow": "update_content",
        "book_url": book_url,
        "snapshot_path": None,
        "cancelled": False,
        "error": "",
        "phases": {
            "delete": {"planned": 0, "executed": [], "failed": []},
            "add": {"planned": 0, "executed": [], "failed": []},
            "reorder": {"planned": False, "executed_count": 0},
        },
    }
    try:
        if not editor.start():
            _finish_fill(editor, report, log_queue, result_holder, cancel_event)
            return

        if not editor.open_edit_page() or not editor.remove_content_check():
            _finish_fill(editor, report, log_queue, result_holder, cancel_event)
            return

        # PHASE 1: Read existing rows
        log_queue.put("[*] Читаю текущее содержание на сайте...")
        existing_rows = editor.read_existing_rows()
        report.set_existing(existing_rows)
        log_queue.put(f"[+] На сайте {len(existing_rows)} пунктов")
        for er in existing_rows:
            tag = "Р" if er["is_section"] else "П"
            log_queue.put(
                f"  [{tag}] {er['title'][:60]} (cid={er['content_id']}, wid={er['work_id']})"
            )

        # LLC-057: snapshot состояния ДО любых write operations
        try:
            from livelib_compare.infrastructure.snapshot_store import get_snapshot_store

            execution_report["snapshot_path"] = get_snapshot_store().save_snapshot(
                book_url, existing_rows, "update_content"
            )
            log_queue.put("[+] Snapshot текущего содержания сохранён")
        except Exception as snap_err:
            log_queue.put(f"[!] Не удалось сохранить snapshot: {snap_err}")

        # -- Confirmed plan protection (LLC-053) --
        # destructive actions only when site state matches plan fingerprint;
        # mismatch = stale plan / concurrent external edit -> stop.
        confirmed_delete_cids = None
        if confirmed_plan:
            def _fp(rows):
                return [
                    (str(er["content_id"]), er["title"], str(er.get("work_id", "") or ""))
                    for er in rows
                ]

            plan_fp = [
                (str(entry.get("content_id", "")), entry.get("title", ""), str(entry.get("work_id", "") or ""))
                for entry in confirmed_plan.get("state_fingerprint", [])
            ]
            current_fp = _fp(existing_rows)
            if plan_fp != current_fp:
                log_queue.put(
                    "[!] Состояние сайта изменилось после построения плана — "
                    "execution остановлен до пересмотра"
                )
                result_holder["stale_plan"] = True
                report.stale_plan = True
                result_holder["update_error"] = "stale_plan"
                _finish_fill(editor, report, log_queue, result_holder, cancel_event)
                return
            log_queue.put("[+] Состояние сайта совпадает с подтверждённым планом")
            confirmed_delete_cids = {
                str(a.get("content_id"))
                for a in confirmed_plan.get("plan", {}).get("actions", [])
                if a.get("action") == "delete" and a.get("content_id")
            }

        # PHASE 2: Match
        log_queue.put("[*] Сравниваю с желаемым содержанием...")

        wid_to_existing = {}
        for er in existing_rows:
            if er["work_id"]:
                wid_to_existing[er["work_id"]] = er

        title_to_existing = {}
        for er in existing_rows:
            if er["is_section"]:
                norm = er["title"].strip().strip("-").strip()
                title_to_existing[norm.lower()] = er

        matched_content_ids = set()
        final_actions = []

        for src_idx, item in enumerate(items):
            if isinstance(item, dict):
                wid = item.get("work_id", "")
                is_sep = item.get("is_separator", False)
                is_txt = item.get("is_text", False)
                search_title = item.get("search_title", "").strip()
            else:
                wid = ""
                is_sep = False
                is_txt = False
                search_title = str(item).strip()

            item_wants_nonwork = is_sep or is_txt
            matched = None

            if wid and not item_wants_nonwork and wid in wid_to_existing:
                er = wid_to_existing[wid]
                if er["content_id"] not in matched_content_ids:
                    matched = er
                    matched_content_ids.add(er["content_id"])

            if matched is None and item_wants_nonwork and search_title:
                norm = search_title.strip().strip("-").strip().lower()
                if norm in title_to_existing:
                    er = title_to_existing[norm]
                    if er["content_id"] not in matched_content_ids:
                        matched = er
                        matched_content_ids.add(er["content_id"])

            if matched:
                # тип «новое» для уже существующей на сайте строки — как и в
                # fill-flow: боевой дубликат не создаём, тестовый режим
                # прогоняет форму для проверки полей (инцидент 21.12.2026)
                if isinstance(item, dict) and item.get("is_new_work"):
                    if _new_work_test_mode():
                        log_queue.put(
                            f"  [ТЕСТ] «{search_title[:40]}» уже есть на сайте — "
                            "но в тестовом режиме прогоняю форму создания для проверки"
                        )
                        final_actions.append(("add", item, None))
                        continue
                    log_queue.put(
                        f"  [!] «{search_title[:40]}» — тип «новое», но строка уже "
                        "есть на сайте: создание дубликата пропущено"
                    )
                    report.note(
                        src_idx,
                        "тип «новое», но строка уже есть на сайте — дубликат не создан",
                    )
                report.match(src_idx, matched)
                report.done(src_idx, "kept")
                final_actions.append(("keep", item, matched))
            else:
                final_actions.append(("add", item, None))

        to_delete = [
            er for er in existing_rows if er["content_id"] not in matched_content_ids
        ]
        if confirmed_delete_cids is not None:
            # confirmed plan: удаляются только явно подтверждённые rows (LLC-053)
            skipped = [
                er for er in to_delete if str(er["content_id"]) not in confirmed_delete_cids
            ]
            for er in skipped:
                log_queue.put(
                    f"  [~] Пропущено (не в плане): «{er['title'][:50]}»"
                )
            to_delete = [
                er for er in to_delete if str(er["content_id"]) in confirmed_delete_cids
            ]


        kept = sum(1 for a, _, _ in final_actions if a == "keep")
        to_add_count = sum(1 for a, _, _ in final_actions if a == "add")
        log_queue.put(
            f"[+] Без изменений: {kept}, добавить: {to_add_count}, удалить: {len(to_delete)}"
        )

        # PHASE 3: Delete
        deleted = 0
        execution_report["phases"]["delete"]["planned"] = len(to_delete)
        if to_delete:
            log_queue.put(f"[*] Удаляю {len(to_delete)} пунктов...")
            log_queue.put(f"[phase:delete] Удаление — {len(to_delete)} пунктов")
            for del_i, er in enumerate(to_delete, 1):
                if cancel_event.is_set():
                    log_queue.put("\n[!] Отменено")
                    _finish_fill(editor, report, log_queue, result_holder, cancel_event)
                    return
                try:
                    del_url = (
                        f"https://www.livelib.ru/content/delete/{er['content_id']}"
                    )
                    log_queue.put(f"[{del_i}/{len(to_delete)}] Удаляю: {er['title'][:60]}")
                    editor.page.goto(
                        del_url, timeout=30000, wait_until="domcontentloaded"
                    )
                    editor.page.wait_for_timeout(1500)
                    deleted += 1
                    report.removed(er)
                    execution_report["phases"]["delete"]["executed"].append(
                        {"content_id": str(er["content_id"]), "title": er["title"][:120]}
                    )
                except Exception as e:
                    log_queue.put(f"  [!] Ошибка удаления {er['content_id']}: {e}")
                    report.removed(er, str(e)[:200])
                    execution_report["phases"]["delete"]["failed"].append(
                        {"content_id": str(er["content_id"]), "error": str(e)[:200]}
                    )

            log_queue.put(f"[+] Удалено {deleted} пунктов")

            # Return to edit page
            try:
                if not editor.page.locator("#content-add").is_visible(timeout=3000):
                    edit_url = _contents_url(book_url)
                    editor.page.goto(
                        edit_url, timeout=30000, wait_until="domcontentloaded"
                    )
                    editor.page.wait_for_timeout(2000)
            except Exception:
                edit_url = _contents_url(book_url)
                editor.page.goto(edit_url, timeout=30000, wait_until="domcontentloaded")
                editor.page.wait_for_timeout(2000)

        # PHASE 4: Add new items
        items_to_add = [
            (i, item)
            for i, (action, item, _) in enumerate(final_actions)
            if action == "add"
        ]
        execution_report["phases"]["add"]["planned"] = len(items_to_add)

        added_works = 0
        added_text = 0
        failed = 0

        if items_to_add:
            log_queue.put(f"\n[*] Добавляю {len(items_to_add)} новых пунктов...")
            log_queue.put(f"[phase:add] Добавление — {len(items_to_add)} пунктов")

        add_i = 0
        for final_pos, item in items_to_add:
            add_i += 1
            if cancel_event.is_set():
                log_queue.put("\n[!] Отменено")
                break

            if isinstance(item, dict):
                search_title = item.get("search_title", "").strip()
                display_title = item.get("title", search_title).strip()
                score_title = item.get("score_title", search_title).strip()
                item_author = item.get("author", "")
                item_translator = item.get("translator", "")
                item_search_alt = item.get("search_alt", "").strip()
                is_separator = item.get("is_separator", False)
                is_text = item.get("is_text", False)
                is_new_work = item.get("is_new_work", False)
                premod_value = item.get("_premod_value", "")
                force_text = item.get("_force_text", False)
                item_work_id = item.get("work_id", "")
                item_pages = item.get("pages", "")
            else:
                search_title = str(item).strip()
                display_title = search_title
                score_title = search_title
                item_author = ""
                item_translator = ""
                item_search_alt = ""
                is_separator = False
                is_text = False
                is_new_work = False
                premod_value = ""
                force_text = False
                item_work_id = ""
                item_pages = ""

            report.start(final_pos)
            if not search_title and not display_title:
                report.done(final_pos, "failed", "у пункта нет названия")
                continue

            log_queue.put(f"[{add_i}/{len(items_to_add)}] Добавляю: {search_title[:60]}")

            try:
                editor.ensure_add_popup()

                if is_separator:
                    sep_text = search_title or (item.get("title", "").strip() if isinstance(item, dict) else "")
                    if not sep_text:
                        # пустой разделитель писал на сайт голое «——————»
                        # (инцидент 23.12.2026, fantlab edition111455) — отказ
                        log_queue.put("  [!] Разделитель без текста — пропускаю")
                        report.done(final_pos, "failed", "разделитель без текста")
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                        continue
                    sep_name = sep_text if sep_text.startswith("\u2014\u2014\u2014") else f"\u2014\u2014\u2014{sep_text}\u2014\u2014\u2014"
                    log_queue.put(f"  [Р] Разделитель: {sep_name[:80]}")
                    try:
                        if editor.add_as_text(sep_name, pages=item_pages):
                            report.done(final_pos, "separator", title=sep_name)
                        else:
                            report.text_done(final_pos, False)
                        added_text += 1
                        execution_report["phases"]["add"]["executed"].append(
                            {"title": search_title[:120], "as": "separator"}
                        )
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        report.done(final_pos, "failed", str(e2)[:200])
                        failed += 1
                        execution_report["phases"]["add"]["failed"].append(
                            {"title": search_title[:120], "error": str(e2)[:200]}
                        )
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue


                if is_new_work:
                    # решение архивариуса «новое произведение»: строка идёт в
                    # форму создания независимо от результатов поиска —
                    # премодерация уже показала предупреждение о возможном
                    # существовании. Автор обязателен: без него сайт не
                    # создаст произведение, а пустое создание бессмысленно.
                    editor.ensure_add_popup()
                    # инцидент 22.12.2026: fallback НЕ через get_filter_author —
                    # та функция возвращает только фамилию (фильтр скоринга),
                    # и в поле автора ушло «Навуменка» вместо «Іван Навуменка»:
                    # сайт создал нового автора и привязал к нему 14 произведений.
                    # Автор создания — всегда ПОЛНОЕ имя: inline-автор строки или
                    # полный автор книги (только когда он единственный)
                    create_author = item_author or (
                        editor.page_authors[0]
                        if len(getattr(editor, "page_authors", [])) == 1
                        else ""
                    )
                    if not create_author:
                        log_queue.put(
                            "  [!] Новое произведение без автора — пропускаю; "
                            "произведение без автора невозможно"
                        )
                        report.done(final_pos, "failed", "новое произведение без автора — укажите автора")
                        failed += 1
                        editor.close_popup()
                        continue
                    try:
                        dry_run_active = _new_work_test_mode()
                        if editor.create_new_work(
                            item.get("title", "").strip() or search_title,
                            create_author,
                            translator=item_translator,
                            genre_id=item.get("work_form", ""),

                            lang_alias=item.get("work_lang", ""),
                            pages=item_pages,
                            dry_run=dry_run_active,
                        ):
                            added_works += 1
                            _report_created(report, final_pos, editor, dry_run_active)
                            execution_report["phases"]["add"]["executed"].append(
                                {"title": search_title[:120], "as": "new_work"}
                            )
                        else:
                            failed += 1
                            report.done(final_pos, "failed", getattr(editor, "last_refusal", ""))
                            execution_report["phases"]["add"]["failed"].append(
                                {"title": search_title[:120], "error": "сайт не принял создание"}
                            )
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка создания: {e2}")
                        report.done(final_pos, "failed", str(e2)[:200])
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                if is_text or force_text:
                    try:
                        added = editor.add_as_text(
                            search_title, pages=item_pages
                        )
                        report.text_done(final_pos, added, _force_text_reason(item))
                        added_text += 1
                        log_queue.put(f"  [T] {search_title[:80]}")
                        execution_report["phases"]["add"]["executed"].append(
                            {"title": search_title[:120], "as": "text"}
                        )
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        report.done(final_pos, "failed", str(e2)[:200])
                        failed += 1
                        execution_report["phases"]["add"]["failed"].append(
                            {"title": search_title[:120], "error": str(e2)[:200]}
                        )
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                # Search for work
                editor.page.locator(
                    "input[name='content\\[is_section\\]'][value='0']"
                ).check()
                editor.page.wait_for_timeout(1000)

                editor._clear_search_results()
                search_inp = editor.page.locator("#search-work")
                search_inp.wait_for(state="visible", timeout=5000)
                search_inp.click()
                search_inp.fill(_clean_search_query(search_title))
                editor.page.wait_for_timeout(300)
                editor.page.locator("#searchbtn").click()
                try:
                    editor.page.locator(
                        "#result-work-holder span.select-option[data-value]"
                        ":not([data-value='0'])"
                    ).first.wait_for(state="attached", timeout=5000)
                except Exception:
                    editor.page.wait_for_timeout(1500)

                filter_author = editor.get_filter_author(item_author)
                found_work = False
                item_skipped = False
                text_reason = "совпадений на LiveLib не найдено"

                try:
                    editor.page.locator(
                        "#result-work-holder span.select-option[data-value]"
                        ":not([data-value='0'])"
                    ).first.wait_for(state="attached", timeout=5000)

                    options = editor.page.locator(
                        "#result-work-holder span.select-option[data-value]"
                        ":not([data-value='0'])"
                    )
                    opt_count = options.count()

                    if opt_count > 0:
                        best_idx = None
                        target_wid = premod_value or item_work_id
                        if target_wid:
                            best_idx = editor.find_by_work_id(target_wid)

                        if best_idx is None:
                            scores = []
                            for oi in range(opt_count):
                                txt = options.nth(oi).text_content() or ""
                                sc = score_content_option(
                                    txt, score_title, filter_author, item_translator,
                                    strict_author=bool(item_author),
                                    full_author=item_author or (
                                        editor.page_authors[0]
                                        if len(getattr(editor, "page_authors", [])) == 1
                                        else ""
                                    ),
                                    search_alt=item_search_alt,
                                )
                                scores.append((sc, oi, txt))
                            scores.sort(key=lambda x: -x[0])
                            bs, bi, bt = scores[0]
                            if filter_author and item_author and bs < 1000:
                                best_idx = None
                            elif bs < 0:
                                best_idx = None
                            else:
                                best_idx = bi

                        if best_idx is not None:
                            sel_wid = options.nth(best_idx).get_attribute("data-value") or ""
                            ok, sel_text = editor.select_option_by_index(
                                best_idx, pages=item_pages
                            )
                            if ok:
                                found_work = True
                                added_works += 1
                                report.done(
                                    final_pos, "linked", work_id=sel_wid, title=sel_text
                                )
                                log_queue.put(f"  [+] {sel_text[:80]}")
                                execution_report["phases"]["add"]["executed"].append(
                                    {"title": search_title[:120], "as": "work"}
                                )
                            else:
                                item_skipped = True
                                report.text_done(final_pos, False)

                except Exception as e:
                    log_queue.put(f"  [!] Ошибка результатов: {e}")
                    text_reason = "результаты поиска пусты или не загрузились"

                if not found_work and not item_skipped:
                    try:
                        added = editor.add_as_text(
                            search_title, pages=item_pages
                        )
                        report.text_done(final_pos, added, text_reason)
                        added_text += 1
                        execution_report["phases"]["add"]["executed"].append(
                            {"title": search_title[:120], "as": "text"}
                        )
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        report.done(final_pos, "failed", str(e2)[:200])
                        failed += 1
                        execution_report["phases"]["add"]["failed"].append(
                            {"title": search_title[:120], "error": str(e2)[:200]}
                        )
                        try:
                            editor.close_popup()
                        except Exception:
                            pass

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                report.done(final_pos, "failed", str(e)[:200])
                failed += 1
                try:
                    editor.close_popup()
                except Exception:
                    pass

        # PHASE 5: Reorder
        execution_report["phases"]["reorder"]["planned"] = True
        if (kept > 0 or added_works + added_text > 0) and not cancel_event.is_set():
            log_queue.put("\n[*] Проверяю порядок строк...")
            log_queue.put("[phase:reorder] Перестановка в нужном порядке")

            current_rows = editor.read_existing_rows()

            desired_cids = []
            current_wid_map = {}
            current_title_map = {}
            for cr in current_rows:
                if cr["work_id"]:
                    current_wid_map[cr["work_id"]] = cr["content_id"]
                norm_t = cr["title"].strip().strip("-").strip().lower()
                if norm_t:
                    current_title_map[norm_t] = cr["content_id"]
                # как и в fill: скобочное начало на сайте — не часть названия
                bare = re.sub(r"\s*\(«[^»]+»\)", "", cr["title"])
                if bare != cr["title"]:
                    norm_b = bare.strip().strip("-").strip().lower()
                    if norm_b and norm_b not in current_title_map:
                        current_title_map[norm_b] = cr["content_id"]

            for action, item, matched_er in final_actions:
                if action == "keep" and matched_er:
                    desired_cids.append(matched_er["content_id"])
                elif action == "add":
                    wid = ""
                    if isinstance(item, dict):
                        wid = item.get("work_id", "") or item.get("_premod_value", "")
                        stitle = item.get("search_title", "").strip()
                    else:
                        stitle = str(item).strip()

                    cid = None
                    if wid and wid in current_wid_map:
                        cid = current_wid_map[wid]
                    if cid is None and stitle:
                        norm = stitle.strip().strip("-").strip().lower()
                        for try_key in [norm, f"----{norm}----"]:
                            if try_key in current_title_map:
                                cid = current_title_map[try_key]
                                break
                    if cid:
                        desired_cids.append(cid)

            current_cids = [cr["content_id"] for cr in current_rows]

            if desired_cids == current_cids[: len(desired_cids)]:
                log_queue.put("[+] Порядок строк уже правильный")
            else:
                log_queue.put("[*] Переставляю строки в нужном порядке...")
                reorder_count = 0
                for target_pos, desired_cid in enumerate(desired_cids):
                    if cancel_event.is_set():
                        break
                    cur_cids = editor.read_current_cids()
                    if target_pos >= len(cur_cids):
                        break
                    if cur_cids[target_pos] == desired_cid:
                        continue
                    try:
                        cur_pos = cur_cids.index(desired_cid)
                    except ValueError:
                        continue
                    try:
                        source = editor.page.locator(
                            f"#content-tr{desired_cid} .handle-drag-content"
                        )
                        target_cid = cur_cids[target_pos]
                        target = editor.page.locator(
                            f"#content-tr{target_cid} .handle-drag-content"
                        )
                        source.drag_to(target)
                        editor.page.wait_for_timeout(1000)
                        reorder_count += 1
                        report.moved += 1
                    except Exception as e:
                        report.move_failed += 1
                        log_queue.put(f"  [!] Ошибка перемещения: {e}")

                execution_report["phases"]["reorder"]["executed_count"] = reorder_count
                if reorder_count:
                    log_queue.put(f"[+] Перемещено {reorder_count} строк")
                else:
                    log_queue.put("[+] Перестановка не потребовалась")

        _save_work_cards(editor, report, log_queue, cancel_event)
        _log_booklink(log_queue, getattr(editor, "book_url", "") or "", getattr(editor, "book_title", ""))
        log_queue.put(f"\n[+] Обновление завершено!")
        log_queue.put(f"    Без изменений: {kept}")
        log_queue.put(f"    Удалено: {deleted}")
        log_queue.put(f"    Добавлено произведений: {added_works}")
        log_queue.put(f"    Добавлено как текст: {added_text}")
        if failed:
            log_queue.put(f"    Ошибок: {failed}")
        send_telegram_notification(
            f"✅ Обновление содержания завершено\n"
            f"Без изменений: {kept}, удалено: {deleted}, произв.: {added_works}, текст: {added_text}, ошибок: {failed}"
        )
        _finish_fill(editor, report, log_queue, result_holder, cancel_event)

    except Exception as e:
        log_queue.put(f"[!] Ошибка: {e}")
        execution_report["error"] = str(e)[:300]
        report.error = str(e)[:300]
        send_telegram_notification(f"❌ Ошибка обновления: {e}")
        _finish_fill(editor, report, log_queue, result_holder, cancel_event)
    finally:
        # LLC-057: partial execution report пишется всегда — cancellation/error
        # не скрывают уже выполненные irreversible действия
        execution_report["cancelled"] = cancel_event.is_set()
        try:
            from livelib_compare.infrastructure.snapshot_store import get_snapshot_store

            path = get_snapshot_store().save_report(
                book_url, execution_report, "update_content"
            )
            result_holder["execution_report_path"] = path
        except Exception:
            pass  # report persistence не должен ломать worker
        editor.close()


def run_load_content(book_url, log_queue, result_holder, cancel_event):
    """Background task: load existing content from book page."""
    sess = BrowserSession(log_queue)
    try:
        log_queue.put("[*] Запускаю браузер...")
        sess.start(interactive=True)

        log_queue.put("[*] Загружаю содержание со страницы книги...")
        items = parse_source_content(sess, book_url, log_queue, cancel_event)

        if cancel_event.is_set():
            log_queue.put("[!] Отменено")
            log_queue.put("__DONE__")
            return

        if not items:
            log_queue.put("[!] Содержание не найдено на странице книги")
            result_holder["items"] = []
            log_queue.put("__DONE__")
            return

        for it in items:
            it.setdefault("author", "")
            it.setdefault("score_title", it["search_title"])
            it.setdefault("translator", "")
            it.setdefault("original", it["title"])
            it.setdefault("work_id", "")
            it.setdefault("full_text", it["title"])
            if not it.get("is_work") and not it.get("is_separator"):
                it["is_text"] = True

        log_queue.put(f"[+] Загружено {len(items)} пунктов содержания")
        result_holder["items"] = items
        log_queue.put("[+] Готово!")

    except Exception as e:
        log_queue.put(f"[!] Ошибка: {e}")
        result_holder["items"] = []
    finally:
        sess.close()

    log_queue.put("__DONE__")


def run_copy_content(source_url, target_url, log_queue, result_holder, cancel_event):
    """Copy active content from source book to target book.

    Thin legacy wiring (LLC-054): последовательность фаз, enrichment items
    и destructive semantics определены в application layer
    (`livelib_compare.application.copy_content.CopyContentOrchestrator`);
    здесь только браузерные реализации портов чтения/заполнения.
    """
    from livelib_compare.application.copy_content import CopyContentOrchestrator
    from parsers import parse_source_content

    def read_source(url, log, cancel):
        sess = BrowserSession(log)
        try:
            sess.start(interactive=False)
            return parse_source_content(sess, url, log, cancel)
        finally:
            try:
                sess.close()
            except Exception:
                pass

    def fill_target(url, items, log, result, cancel, clear_existing):
        run_content_filler(
            url, items, log, result, cancel, clear_existing=clear_existing
        )

    try:
        orchestrator = CopyContentOrchestrator(read_source, fill_target)
        orchestrator.execute(source_url, target_url, log_queue, result_holder, cancel_event)
    except Exception as e:
        log_queue.put(f"\n[!] Критическая ошибка: {e}")
        log_queue.put("__DONE__")


def run_research_items(book_url, items, log_queue, result_holder, cancel_event):
    """Re-search one or more items как background task (LLC-049).

    HTTP-каскад как в премодерационном поиске (без браузера): тот же
    `_search_item_cascade` гарантирует, что перепоиск и первоначальный поиск
    дают согласованные результаты. Logical result сохранён: mapping
    str(idx) → {options[:5], best_match}.
    """
    log_info(f"[run_research_items] url={book_url} items={len(items)}")
    results = {}
    try:
        from livelib_compare.application.series_workflows import (
            fetch_livelib_cookies,
        )
        from livelib_compare.infrastructure.work_search_http import (
            fetch_book_authors,
            make_session,
            searchwork,
        )

        from livelib_compare.application.series_workflows import (
            fetch_livelib_session_data,
        )
        cookies, browser_ua = fetch_livelib_session_data()
        if not cookies:
            log_queue.put("[!] Нет сессии LiveLib (cookies не прочитаны)")
            result_holder["research_results"] = results
            log_queue.put("__DONE__")
            return
        session = make_session(cookies, user_agent=browser_ua)
        from livelib_compare.infrastructure.work_search_http import (
            _warmup,
            ClearanceSession,
        )
        # inventory cookies (только имена — значения секретны): диагностика
        # «протухшего» vs «отсутствующего» clearance (инцидент 21.12.2026)
        names = {c.get("name", "") for c in cookies}
        ddg = sorted(n for n in names if n.startswith("__ddg"))
        log_queue.put(
            f"  [diag] cookies: {len(cookies)} шт, ddg: {len(ddg)} "
            f"({', '.join(ddg) if ddg else 'нет'}), "
            f"llsid={'да' if 'llsid' in names else 'нет'}, "
            f"LiveLibId={'да' if 'LiveLibId' in names else 'нет'}, "
            f"ua={'профильный' if browser_ua else 'fallback'}"
        )
        _warmup(session)  # прогрев ddos-guard до первого POST
        clearance = ClearanceSession(session, log_queue, cancel_event)

        page_authors = fetch_book_authors(book_url, session)
        if not page_authors:
            from livelib_compare.infrastructure.work_search_http import (
                fetch_book_authors_browser,
            )
            page_authors = fetch_book_authors_browser(book_url, log_queue, cancel_event)
        book_surname = page_authors[0].split()[-1] if page_authors else ""

        def _filter_author(item_author):
            if not item_author:
                return book_surname if len(page_authors) <= 1 else ""
            parts = item_author.split()
            return parts[-1] if parts else ""

        log_queue.put(f"[phase:search] Поиск — {len(items)} пунктов")
        import time as _time

        for res_i, item in enumerate(items, 1):
            if cancel_event.is_set():
                log_queue.put("[!] Отменено пользователем.")
                break

            idx = item.get("idx")
            search_title = item.get("search_title", "").strip()
            score_title = item.get("score_title", search_title).strip()
            item_author = item.get("author", "")
            item_translator = item.get("translator", "")

            if not search_title:
                results[str(idx)] = {"options": [], "best_match": None}
                continue

            if res_i > 1:
                _time.sleep(1.0)  # вежливый троттлинг, как в основном поиске
            log_queue.put(f"[{res_i}/{len(items)}] {search_title[:60]}")

            try:
                filter_author = _filter_author(item_author)
                # начало стихотворения и полное имя — как в основном поиске:
                # иначе перепоиск после правки автора терял различие тёзок
                full_author = item_author or (
                    page_authors[0] if len(page_authors) == 1 else ""
                )
                options_list, best, poem = clearance.run_with_retry(
                    lambda sess: _search_item(
                        sess, searchwork, item.get("title", ""), search_title, score_title,
                        filter_author, item_translator, item.get("search_alt", ""), "",
                        log_queue, strict_author=bool(item_author),
                        full_author=full_author,
                    )
                )
                log_info(
                    f"[research] idx={idx} result={'MATCH:'+best['text'][:60] if best else 'NONE'} "
                    f"opts={len(options_list)}"
                )
                results[str(idx)] = {
                    "options": options_list[:5],
                    "best_match": best,
                    "poem": poem,
                }

            except Exception as e:
                log_info(f"[research] idx={idx} error: {e}")
                results[str(idx)] = {"options": [], "best_match": None}

    except Exception as e:
        log_queue.put(f"[!] Ошибка перепоиска: {e}")

    try:
        clearance.close()
    except Exception:
        pass
    result_holder["research_results"] = results
    log_queue.put("__DONE__")

