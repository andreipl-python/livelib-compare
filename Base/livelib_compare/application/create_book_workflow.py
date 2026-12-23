# -*- coding: utf-8 -*-
"""Создание книги на LiveLib по данным fantlab (FANTLAB_INTEGRATION.md §2).

Два шага флоу LiveLib:
1. POST /addons/addbook — тип/название/автор-строка/ISBN/no_isbn
   → редирект на /book/edit/<id>;
2. POST /book/edit/<id> — год/издательство/серия/доп.инфо/обложка-url/возраст
   → «Сохранить» → страница созданной книги.

Осознанное решение Архивариуса происходит ДО запуска задачи — в UI программы
(предпросмотр всех полей, возраст по умолчанию 12). Здесь — исполнение.

dry_run=True: заполняет обе формы, но НЕ сабмитит — для проверки автоматики
без реальной записи в базу LiveLib (результат содержит скриншоты-состояния).
"""
import re

ADDBOOK_URL = "https://www.livelib.ru/addons/addbook"


def run_create_book(payload, log_queue, result_holder, cancel_event, dry_run=False):
    """Browser worker создания книги. payload — проверенные Архивариусом поля.

    Обязательные ключи payload: title. Опциональные: author_string, isbn,
    no_isbn, year, publisher, series, details, cover_url, age.
    result: {book_url, created_id, steps:[...]} или {error}.
    """
    import queue as _queue

    from browser import init_browser

    title = (payload.get("title") or "").strip()
    if not title:
        result_holder["error"] = "нет названия книги"
        log_queue.put("__DONE__")
        return

    steps = []
    pw = browser = context = None
    try:
        log_queue.put("[*] Запускаю браузер для создания книги...")
        pw, browser, context, page = init_browser(log_q_queue(log_queue), headless=True, persistent=True)

        # ── шаг 1: форма создания ──
        log_queue.put("[*] Открываю форму добавления книги...")
        page.goto(ADDBOOK_URL, timeout=45000, wait_until="domcontentloaded")
        page.wait_for_timeout(2000)
        if cancel_event.is_set():
            result_holder["cancelled"] = True
            return

        page.check('input[name="book[type]"][value="edition"]')
        page.fill('input[name="book[name]"]', title)
        author_string = (payload.get("author_string") or "").strip()
        if author_string:
            page.fill('input[name="book[author]"]', author_string)
        isbn = (payload.get("isbn") or "").strip()
        if isbn:
            page.fill('input[name="book[isbn]"]', isbn)
        else:
            page.check('input[name="no_isbn"]')
        steps.append("форма создания заполнена")
        log_queue.put(f"[*] Создание: «{title}»" + (f", ISBN {isbn}" if isbn else ", без ISBN"))

        if dry_run:
            result_holder["steps"] = steps + ["dry_run: submit создания НЕ выполнен"]
            return

        page.click('input[type="submit"]')
        page.wait_for_load_state("domcontentloaded", timeout=45000)
        page.wait_for_timeout(2000)

        m = re.search(r"/book/edit/(\d+)", page.url)
        if not m:
            # создание могло отказать (дубль? ошибка валидации) — читаем страницу
            error_text = page.evaluate(
                "()=>document.body.innerText.slice(0,600)"
            )
            result_holder["error"] = "нет редиректа на редактирование: " + error_text[:300]
            result_holder["steps"] = steps
            return
        book_id = m.group(1)
        steps.append(f"книга создана, id={book_id}")
        log_queue.put(f"[+] Книга создана (id {book_id}), заполняю детали...")

        # ── шаг 2: детали издания ──
        if cancel_event.is_set():
            result_holder["cancelled"] = True
            result_holder["created_id"] = book_id
            return

        year = str(payload.get("year") or "").strip()
        if year:
            page.fill('input[name="book[year]"]', year)
        publisher = (payload.get("publisher") or "").strip()
        if publisher:
            page.fill('input[name="book[publishing]"]', publisher)
        series = (payload.get("series") or "").strip()
        if series:
            page.fill('input[name="book[series]"]', series)
        details = (payload.get("details") or "").strip()
        if details:
            page.fill('textarea[name="book[details]"]', details)
        age = str(payload.get("age") or "12").strip()
        page.fill('input[name="book[age]"]', age)
        cover_url = (payload.get("cover_url") or "").strip()
        if cover_url:
            page.check('input[name="book[picture_action]"][value="url"]')
            page.fill('input[name="book[url]"]', cover_url)
        steps.append("форма деталей заполнена")
        log_queue.put("[*] Детали заполнены: " + ", ".join(
            x for x in [f"год {year}" if year else "", f"изд. {publisher}" if publisher else "",
                        "обложка" if cover_url else "", f"возраст {age}+"] if x))

        if dry_run:
            result_holder["steps"] = steps + ["dry_run: сохранение НЕ выполнено"]
            result_holder["created_id"] = book_id
            return

        page.click('input[type="submit"]')
        page.wait_for_load_state("domcontentloaded", timeout=45000)
        page.wait_for_timeout(2000)

        final_url = page.url
        if "/book/" in final_url and "/edit" not in final_url:
            steps.append("сохранено, переход на страницу книги")
            log_queue.put(f"[+] Книга сохранена: {final_url}")
            result_holder["book_url"] = final_url
            result_holder["created_id"] = book_id
            result_holder["steps"] = steps
        else:
            error_text = page.evaluate("()=>document.body.innerText.slice(0,600)")
            result_holder["error"] = "нет редиректа на страницу книги: " + error_text[:300]
            result_holder["created_id"] = book_id
            result_holder["steps"] = steps
    except Exception as exc:
        result_holder["error"] = str(exc)[:300]
        result_holder["steps"] = steps
    finally:
        try:
            if browser:
                browser.close()
            elif context:
                context.close()
            if pw:
                pw.stop()
        except Exception:
            pass
        log_queue.put("__DONE__")


def log_q_queue(log_queue):
    """init_browser пишет прогресс в тот же queue — возвращаем как есть."""
    return log_queue
