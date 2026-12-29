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

# Ход резолва книги для интерфейса (24.12.2026): после клика по кнопке
# расширения окно программы выходит на передний план, а резолв идёт в фоне
# секунды (cookies профиля, поиск, иногда браузер) — пользователь видел
# «ничего не происходит». Интерфейс опрашивает это состояние вместе с
# pending и сразу показывает затемнение с текущим этапом.
_progress = {}
_progress_lock = threading.Lock()


def _set_progress(stage, book_title=None):
    with _progress_lock:
        if book_title is not None:
            _progress.clear()
            _progress["book_title"] = book_title
        _progress["stage"] = stage


def _clear_progress():
    with _progress_lock:
        _progress.clear()


def get_progress():
    with _progress_lock:
        return dict(_progress) or None


def _isbn_entries(payload, valid_checksum):
    """Список ISBN издания: [{isbn, note, valid}] в исходном порядке fantlab.

    Источник — поле isbns расширения 1.1.3 ({isbn, note}); старые версии
    шлют одиночную строку isbn — оборачивается в один элемент.
    """
    entries = []
    raw = payload.get("isbns")
    if isinstance(raw, list):
        for e in raw:
            if isinstance(e, dict):
                digits = (e.get("isbn") or "").strip()
                if digits:
                    entries.append({"isbn": digits, "note": (e.get("note") or "").strip()})
            elif isinstance(e, str) and e.strip():
                entries.append({"isbn": e.strip(), "note": ""})
    if not entries:
        single = (payload.get("isbn") or "").strip()
        if single:
            entries.append({"isbn": single, "note": ""})
    for e in entries:
        e["valid"] = bool(valid_checksum(e["isbn"]))
    return entries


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
        # без pending интерфейс снял бы затемнение молча — сообщаем о сбое
        from livelib_compare.infrastructure.import_store import save_pending

        save_pending({"status": "failed", "book_title": payload.get("book_title", ""),
                      "error": "%s: %s" % (type(exc).__name__, exc)})
    finally:
        _clear_progress()


def _suggest_original_langs(items):
    """Подсказка языка оригинала с fantlab; её сбой импорту не мешает."""
    try:
        from livelib_compare.domain.fantlab_import import fill_original_langs
        from livelib_compare.infrastructure import fantlab_langs

        if any(it.get("fantlab_id") for it in items):
            _set_progress("Уточняю языки оригиналов на fantlab")
            fill_original_langs(items, fantlab_langs.original_langs)
    except Exception:
        pass


def _resolve_impl(payload, items):
    """Фоновый этап: поиск книги на LiveLib и запуск поиска произведений.

    HTTP-запросы к LiveLib неспешные — выносим из request thread, чтобы
    расширение получало ответ мгновенно, а статус доезжал через pending.
    """
    from logging_system import log_info
    from livelib_compare.domain.book_matcher import is_plausible, pick_book
    from livelib_compare.domain.fantlab_import import convert_items
    from livelib_compare.infrastructure.book_search_http import find_books_verbose
    from livelib_compare.infrastructure.import_store import save_pending

    converted = convert_items(items, (payload.get("edition") or {}).get("lang", ""))
    _suggest_original_langs(converted)
    title = payload.get("book_title", "").strip()
    authors = payload.get("book_authors") or []
    # год издания с fantlab (28.12.2026, edition72645): одноимённые издания
    # разных лет неотличимы по названию+автору — год единственный различитель.
    # Идёт в скоринг кандидатов, у которых удалось дочитать страницу книги
    import re as _rey
    _ym = _rey.search(r"\d{4}", str((payload.get("edition") or {}).get("year") or ""))
    fl_year = _ym.group() if _ym else ""
    # издательство fantlab (29.12.2026): у книг без ISBN — второй различитель
    # изданий после года; частичное совпадение слов («Аврора») — бонус в скоринге
    fl_publisher = str((payload.get("edition") or {}).get("publisher") or "").strip()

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
    # название без автора — всегда: индекс LiveLib может хранить имя автора
    # в другом написании (24.12.2026: «Чэрці ў коміне Павел Місько» — пусто,
    # автор в индексе «Мисько», а по одному названию книга находится первой);
    # раньше голое название искалось только у длинных заголовков
    for q in (title, core):
        if q and q not in queries:
            queries.append(q)

    # ISBN-контур (22.12.2026): при валидном ISBN — он первый и главный.
    # Хит по ISBN точен сам по себе, матчер по названию не нужен; LiveLib
    # может хранить любую из форм 10/13 — ищем обе. Битая контрольная цифра
    # (опечатка fantlab) = ISBN нет.
    from livelib_compare.domain.isbn import both_forms, repair_forms, valid_checksum

    isbn = (payload.get("isbn") or "").strip()
    # ISBN бывает несколько (24.12.2026, edition263279): первый — комплект,
    # помеченный «(Т. 6)» — сам том. Поиск в приоритете помеченного тома,
    # затем остальных в исходном порядке: комплект тоже валидная находка,
    # но том важнее. Битые контрольные цифры (опечатка fantlab) пропускаются.
    isbn_entries = _isbn_entries(payload, valid_checksum)
    # битая контрольная ISBN-10 ремонтируется (24.12.2026, edition263276):
    # ищем по пересчитанным формам, первые 9 цифр несут идентичность
    for e in isbn_entries:
        if not e["valid"] and repair_forms(e["isbn"]):
            e["repaired"] = True
    ordered = sorted(isbn_entries, key=lambda e: 0 if e["note"] else 1)
    usable = [e for e in ordered if e["valid"] or e.get("repaired")]
    valid_isbns = [e["isbn"] for e in usable]
    # ISBN без пометы при наличии помеченного тома — ISBN КОМПЛЕКТА: его
    # несут карточки всех томов, одиночный хит по нему не доказывает, что
    # это нужный том (24.12.2026: том 8 молча сопоставился с томом 6)
    has_volume_isbn = any(e["note"] for e in usable)
    # ремонт — лишь попытка поиска: опечатка может сидеть в любой цифре,
    # поэтому ISBN считается битым, пока исправленная форма не нашлась
    isbn_rejected = bool(isbn_entries) and not any(e["valid"] for e in isbn_entries)

    def _collect_all(sess):
        """Весь каскад (ISBN + похожие) через одну сессию.

        Возвращает (isbn_hit, candidates, errors). Вынесено ради двухэтапной
        схемы: сначала HTTP с cookies профиля, при блокировке — тот же
        каскад внутри браузера (инцидент 23.12.2026).
        """
        errors = [0]

        def _search(query, max_results=20, max_pages=1, stop_if=None):
            if errors[0]:
                # после блокировки остальные запросы этой сессии бесполезны
                # и лишь продлевают rate-limit LiveLib — сразу к следующему
                # этапу (24.12.2026)
                return []
            res = find_books_verbose(query, session=sess, max_results=max_results,
                                     max_pages=max_pages, stop_if=stop_if)
            if res["error"]:
                errors[0] += 1
                log_info("импорт fantlab: запрос «%s» — ошибка %s" % (query, res["error"]))
            return res["hits"]

        candidates, seen = [], set()

        def _collect(query_list, enough=3):
            # глубокий обход выдачи (29.12.2026, edition199176): при частом
            # названии («Стихи») точное издание стоит 16-й…45-й позицией —
            # первая страница из 20 карточек его не содержит. Идём вглубь до
            # 5 страниц, но останавливаемся, как только в выдаче появилось
            # название, оканчивающееся на искомое («Николай Гумилев. Стихи»
            # — автор вынесен в начало названия карточки): дальше уже шум
            from livelib_compare.domain.book_matcher import (
                _author_prefixed,
                _norm as _bnorm,
                _strip_tail_paren,
            )
            want_t = _bnorm(title)

            def _exact_seen(hit):
                # точное название или автор, вынесенный в начало названия;
                # «Лучшие стихи» точным не считается — иначе обход вглубь
                # остановился бы на посторонней книге раньше времени
                got = _bnorm(_strip_tail_paren(hit.get("title", "")))
                return bool(want_t) and (
                    got == want_t
                    or _author_prefixed(got, want_t, hit.get("author", "")))

            for q in query_list:
                if not q:
                    continue
                for c in _search(q, max_results=100, max_pages=5, stop_if=_exact_seen):
                    if not is_plausible(title, authors, c):
                        continue
                    if c["url"] not in seen:
                        seen.add(c["url"])
                        candidates.append(c)
                if len(candidates) >= enough:
                    break

        hit = None
        if usable:
            for entry in usable:
                one = entry["isbn"]
                isbn_hits = []
                forms = repair_forms(one) if entry.get("repaired") else both_forms(one)
                if entry.get("repaired"):
                    log_info("импорт fantlab: ISBN %s с неверной контрольной цифрой — "
                             "ищу по исправленным формам %s" % (one, ", ".join(forms)))
                for form in forms:
                    hits = _search(form, max_results=5)
                    if hits:
                        isbn_hits = hits
                        break
                if not isbn_hits:
                    continue
                if entry.get("repaired"):
                    # исправленная форма нашлась на LiveLib — подтверждена:
                    # в диалог создания книги идёт она, а не опечатка
                    entry["fixed"] = forms[1]
                    entry["valid"] = True
                set_isbn = has_volume_isbn and not entry["note"]
                if len(isbn_hits) == 1 and not set_isbn:
                    hit = isbn_hits[0]
                else:
                    # ISBN разделяют несколько карточек (24.12.2026,
                    # edition263279): комплект несёт в метаданных ISBN
                    # каждого тома, поэтому первым хитом ISBN тома идёт
                    # КОМПЛЕКТ, а нужный том — вторым. Первый результат
                    # брать нельзя: неоднозначность решает матчер по
                    # названию+автору («Сочинения. Том шестой» точно
                    # совпадает с томом и не совпадает с комплектом).
                    # Без уверенного победителя автопринятия нет — все
                    # карточки уходят на экран выбора архивариусу
                    best, sc = pick_book(title, authors, isbn_hits)
                    if best is not None:
                        hit = best
                        log_info(
                            "импорт fantlab: ISBN %s — %d карточек, выбрана "
                            "по названию: %s (score %s)"
                            % (one, len(isbn_hits), best["url"], sc))
                    else:
                        for c in isbn_hits:
                            if c["url"] not in seen:
                                seen.add(c["url"])
                                candidates.append(dict(c, _by_isbn=True))
                        log_info(
                            "импорт fantlab: ISBN %s — %d карточек без "
                            "уверенного победителя, все на экран выбора"
                            % (one, len(isbn_hits)))
                break
            # ISBN-карточки нашлись, но без уверенного победителя — они и
            # есть кандидаты; поиск по названию лишь подмешал бы шум
            # (24.12.2026, edition263274: Дюма и Достоевский в «похожих»)
            if hit is None and not candidates:
                # похожие по названию+автору — только для ВЫБОРА архивариусом:
                # у книги на LiveLib ISBN может быть не заполнен, но это может
                # быть и другое издание того же произведения (23.12.2026)
                _collect(queries)
        else:
            _collect(queries)
        return hit, candidates, errors[0]

    # Этап 1 — HTTP с cookies браузерного профиля: голый requests ddos-guard
    # блокирует (404 на всё), и поиск молча возвращает ноль кандидатов —
    # инцидент 23.12.2026: «Полесские были» есть на LiveLib, а контур
    # предлагал создать новую книгу. Та же механика, что у контура поиска
    # произведений: headless-подъём профиля на секунды только ради cookie-
    # хранилища. Профиль занят (идёт заполнение) → cookies пусты → голая
    # сессия → почти наверняка эскалация в браузер.
    # заставка показывает РЕАЛЬНЫЙ порядок поиска (24.12.2026): ISBN тома
    # в приоритете, а не первый по списку — иначе «веду поиск по <isbn
    # комплекта>» вводило архивариуса в заблуждение
    _set_progress("Ищу книгу на LiveLib "
                  + ("по ISBN " + ", ".join(valid_isbns) if valid_isbns else "по названию и автору"))
    http_session = None
    try:
        from livelib_compare.application.series_workflows import fetch_livelib_session_data
        from livelib_compare.infrastructure.work_search_http import _warmup, make_session

        cookies, ua = fetch_livelib_session_data()
        if cookies:
            http_session = make_session(cookies, ua)
            _warmup(http_session)
            log_info("импорт fantlab: сессия LiveLib с cookies профиля (%d шт)" % len(cookies))
    except Exception as exc:
        log_info("импорт fantlab: cookies профиля не поднялись (%s) — голая сессия" % exc)

    isbn_hit, candidates, query_errors = _collect_all(http_session)

    # Этап 2 — эскалация в браузер: если HTTP бессилен (запросы падают,
    # ничего не найдено), единственное окружение, которому ddos-guard
    # доверяет, — сам браузер: fetch() из контекста страницы неотличим от
    # запросов живого пользователя. Та же механика, что «переезд в браузер»
    # у контура поиска произведений (инцидент 21.12.2026). Без этого шага
    # на машине с блокировкой контур ВСЕГДА предлагает создать дубликат.
    if isbn_hit is None and not candidates and query_errors:
        log_info("импорт fantlab: HTTP-поиск заблокирован — переезжаю в браузер")
        _set_progress("LiveLib ограничил запросы — ищу через браузер "
                      "(может открыться окно проверки)")
        browser_sess = None
        try:
            from livelib_compare.infrastructure.work_search_http import (
                BrowserSearchSession,
            )

            class _LogShim:
                # BrowserSearchSession хочет log_queue с .put — журналируем
                def put(self, item, *a, **kw):
                    log_info("импорт fantlab [browser]: %s" % item)

            browser_sess = BrowserSearchSession(_LogShim())
            hit2, cand2, err2 = _collect_all(browser_sess)
            if hit2 is not None or cand2:
                isbn_hit, candidates = hit2, cand2
            query_errors = err2  # статус блокировки — по финальной попытке
        except Exception as exc:
            log_info("импорт fantlab: браузерный поиск не поднялся (%s)" % exc)
        finally:
            try:
                if browser_sess is not None:
                    browser_sess.close()
            except Exception:
                pass
    log_info("импорт fantlab: кандидатов %d, isbn-хит %s"
             % (len(candidates), "есть" if isbn_hit else "нет"))

    # дочитка года и ISBN карточек кандидатов (28.12.2026, edition72645):
    # в выдаче /find/books ни года, ни ISBN нет, а без них одноимённые
    # издания разных лет неотличимы, и архивариусу нечем свериться на
    # экране выбора. Каскад как у поиска: сначала дешёвый HTTP (на машинах
    # без блокировки ddos-guard он работает), затем — за непрочитанными —
    # браузер, которому одному ddos-guard доверяет страницы книг (на машине
    # пользователя /book/ отдаёт 403 даже с cookies профиля — TLS
    # fingerprint requests не проходит). Best-effort: любой сбой оставляет
    # кандидата без года — это ноль в скоринге, не штраф. Найденной по
    # ISBN книге дочитка не нужна — она уже точная
    if isbn_hit is None and candidates:
        import re as _re2

        def _parse_details(cand, html_text):
            m = _re2.search(r"Год издания:\s*(?:<[^>]+>\s*)*(\d{4})", html_text)
            if m:
                cand["year"] = m.group(1)
            # у span бывают атрибуты/пробел — «<span >» (29.12.2026: regex
            # требовал точное «<span>», и ISBN не читался ни с одной страницы)
            m = _re2.search(r"ISBN:\s*(?:<[^>]+>\s*)*<span[^>]*>([^<]+)</span>", html_text)
            if m:
                cand["isbn"] = m.group(1).strip()
            # издательство: «Издательство:</span> <ul …> <li…><a …>Аврора</a>…
            # издателей бывает несколько — все через запятую (29.12.2026)
            pm = _re2.search(r"Издательство:</span>\s*<ul[^>]*>(.*?)</ul>", html_text, _re2.S)
            if pm:
                pubs = _re2.findall(r"<a[^>]*>([^<]+)</a>", pm.group(1))
                pubs = [x.strip() for x in pubs if x.strip()]
                if pubs:
                    cand["publisher"] = ", ".join(pubs)

        def _fetch_details(sess, cand):
            try:
                resp = sess.get(cand["url"], timeout=20, headers={
                    "X-Requested-With": None,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                })
                if resp.status_code == 200:
                    _parse_details(cand, resp.text)
            except Exception:
                pass

        # дочитываем ЛУЧШИХ по скорингу, а не первых в порядке сбора
        # (29.12.2026, edition199176): точное издание стоит 16-й позицией
        # выдачи — первые пять собранных заняты шумом, и правильная карточка
        # оставалась без года/издательства, не добирая баллов к сортировке.
        # Браузерная сессия одна на оба захода: подъём chromium — секунды
        from livelib_compare.domain.book_matcher import score_candidate as _sc0

        _browser_holder = []

        def _enrich(group):
            if http_session is not None:
                import concurrent.futures as _cf
                with _cf.ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(lambda c: _fetch_details(http_session, c), group))
            missing = [c for c in group if not c.get("year")]
            if not missing:
                return
            log_info("импорт fantlab: HTTP не дочитал карточки (%d шт) — за годами в браузер"
                     % len(missing))
            _set_progress("Уточняю годы изданий через браузер")
            try:
                from livelib_compare.infrastructure.work_search_http import (
                    BrowserSearchSession,
                )

                if not _browser_holder:
                    class _LogShim2:
                        def put(self, item, *a, **kw):
                            log_info("импорт fantlab [browser]: %s" % item)

                    _browser_holder.append(BrowserSearchSession(_LogShim2()))
                bs = _browser_holder[0]
                for cand in missing:
                    try:
                        resp = bs.get(cand["url"], timeout=30)
                        if resp.status_code == 200:
                            _parse_details(cand, resp.text)
                    except Exception:
                        pass
            except Exception as exc:
                log_info("импорт fantlab: браузерная дочитка не поднялась (%s)" % exc)

        # один заход по ВОСЬМИ лучшим (29.12.2026): двухзаходная схема не
        # сходилась — дочитанные карточки с чужим годом получали −40 и
        # выпадали из первой пятёрки, а на их место вставали недочитанные:
        # показываемые строки снова оказывались без атрибутов. Теперь пул
        # дочитки шире показываемой пятёрки, и показываем только его
        try:
            todo = sorted(candidates,
                          key=lambda c: _sc0(title, authors, c),
                          reverse=True)[:8]
            for _c in todo:
                _c["_details"] = True
            _enrich(todo)
        finally:
            try:
                if _browser_holder:
                    _browser_holder[0].close()
            except Exception:
                pass
        got = sum(1 for c in todo if c.get("year"))
        log_info("импорт fantlab: годы кандидатов дочитаны %d из %d (ищем %s)"
                 % (got, len(todo), fl_year or "—"))

    pending = {
        "source": payload.get("source", "fantlab"),
        "source_url": payload.get("source_url", ""),
        "book_title": title,
        "book_authors": authors,
        "isbn": isbn,
        "isbns": isbn_entries,
        "edition": payload.get("edition") or {},
        "items": converted,
    }
    # исправленная форма могла найтись — тогда ISBN уже не битый
    isbn_rejected = bool(isbn_entries) and not any(e["valid"] for e in isbn_entries)
    if isbn_rejected:
        pending["isbn_rejected"] = isbn  # опечатка на fantlab — видно в UI

    # Автоматически принимается ТОЛЬКО строгое совпадение по ISBN (23.12.2026):
    # совпадение по названию+автору не отличает издания одного произведения —
    # сборник 1997 года с ISBN 5-7880-0686-4 молча сопоставился с изданием
    # 2006 года (ISBN 985-02-0874-0), которое нашлось по названию. Без
    # ISBN-хита — экран выбора: похожие издания + создание новой книги.
    # Автопринятие по названию+году (28.12.2026, edition72645): запрет
    # 23.12.2026 существовал потому, что название+автор не различают издания —
    # а с дочитанным годом различают. Условия все разом: лучший кандидат
    # уверенный (>=60), его год совпал с fantlab точно, и отрыв от второго
    # кандидата заметный — нет второго издания с тем же годом. Любое
    # непокрытое сомнение — по-прежнему экран выбора
    year_hit = None
    if isbn_hit is None and fl_year and candidates:
        from livelib_compare.domain.book_matcher import score_candidate as _sc
        scored = sorted(
            ((c, _sc(title, authors, c, fl_year, fl_publisher)) for c in candidates),
            key=lambda x: x[1], reverse=True)
        best_c, best_s = scored[0]
        second_s = scored[1][1] if len(scored) > 1 else -999
        if (best_s >= 60 and (best_c.get("year") or "") == fl_year
                and best_s - second_s >= 25):
            year_hit = (best_c, best_s)
            log_info("импорт fantlab: автопринятие по названию+году %s — %s (score %s, второй %s)"
                     % (fl_year, best_c["url"], best_s, second_s))

    if isbn_hit is None and year_hit is None:
        if valid_isbns and candidates and not query_errors and all(
                c.get("_by_isbn") for c in candidates):
            # карточки по ISBN есть, но какая из них — решает архивариус
            reason = "isbn_ambiguous"
        elif any(e["valid"] for e in isbn_entries):
            reason = "isbn_not_found"
        elif isbn_rejected:
            reason = "isbn_invalid"
        else:
            reason = "no_isbn"
        # лучший по матчеру — первым в списке похожих: подсказка, не решение;
        # список сортируется по убыванию оценки целиком (28.12.2026): правильное
        # издание с точным названием+годом вверху, посторонние книги того же
        # автора (одна фамилия — единственное совпадение) тонут внизу
        from livelib_compare.domain.book_matcher import score_candidate
        candidates.sort(
            key=lambda c: score_candidate(title, authors, c, fl_year, fl_publisher),
            reverse=True)
        # экран выбора — только дочитанный пул (см. выше): недочитанные
        # карточки не показываем вовсе, пока пула хватает — строки без
        # атрибутов архивариусу не сверить. Недочитанные докладываются,
        # только если пул меньше пяти (мало кандидатов/сбои сети)
        enriched = [c for c in candidates if c.get("_details")]
        rest = [c for c in candidates if not c.get("_details")]
        display = (enriched + rest)[:5] if len(enriched) < 5 else enriched[:5]
        candidates = display
        # ноль найденного при упавших запросах — это не «книги нет», а
        # «поиск заблокирован»: показать честное предупреждение вместо
        # уверенного предложения создать дубликат существующей книги
        search_blocked = bool(query_errors) and not candidates
        log_info("импорт fantlab: ISBN-совпадения нет (%s) — экран выбора, похожих %d%s"
                 % (reason, len(candidates),
                    ", ПОИСК ЗАБЛОКИРОВАН" if search_blocked else ""))
        pending["status"] = "book_not_found"
        pending["not_found_reason"] = reason
        pending["candidates"] = candidates[:5]
        if search_blocked:
            pending["search_blocked"] = True
        save_pending(pending)
        return

    if isbn_hit is not None:
        hit, score = isbn_hit, 1000
        pending["match_method"] = "isbn"
    else:
        hit, score = year_hit
        pending["match_method"] = "title_year"

    # НЕ запускаем поиск автоматически (24.12.2026 — решение архивариуса):
    # сначала предпросмотр — сверка ссылки на книгу и ручная разметка
    # служебных строк в «текст». Иначе на академических собраниях контур
    # молча искал 200+ писем/комментариев, которые заведомо текстовые,
    # сжигая минуты троттлинга и лимиты LiveLib. Поиск стартует кнопкой
    # «Найти совпадения» из предпросмотра — список и ссылка уже на месте.
    log_info("импорт fantlab: книга найдена %s (score %s) — предпросмотр "
             "перед поиском" % (hit["url"], score))
    pending.update({
        "status": "book_resolved",
        "book_url": hit["url"],
        # название карточки LiveLib — компактная подпись ссылки в плашке
        # предпросмотра вместо длинного URL
        "book_hit_title": ((hit.get("author") or "") + " — " if hit.get("author") else "")
                          + (hit.get("title") or ""),
        # написание автора на LiveLib — уведомление при расхождении с fantlab
        # (28.12.2026: «Рей Бредбери» против «Рэй Брэдбери»)
        "book_hit_author": hit.get("author") or "",
        # год/издательство/ISBN карточки — сверка издания прямо в плашке,
        # не открывая сайт (29.12.2026): известны только у хитов по году,
        # у ISBN-хитов дочитка не делалась
        "book_hit_year": hit.get("year") or "",
        "book_hit_publisher": hit.get("publisher") or "",
        "book_hit_isbn": hit.get("isbn") or "",
        "book_match_score": score,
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
    # прогресс выставляется ДО старта потока: первый же опрос интерфейса
    # после активации окна должен увидеть, что импорт идёт
    _set_progress("Получено содержание: %d пунктов" % len(items),
                  book_title=(body.get("book_title") or "").strip())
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
    return jsonify({"pending": data, "progress": get_progress()})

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

