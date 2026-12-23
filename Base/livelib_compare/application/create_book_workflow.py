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

        # кнопка «Добавить книгу» блокируется onclick="return false;" и
        # разблокируется валидацией check_addbook_form(), которая слушает
        # keyup — programmatic fill его не генерирует, вызываем валидацию явно
        # (23.12.2026: иначе клик молча ничего не делал, создание умирало без ошибки)
        page.evaluate("()=>{ if(typeof check_addbook_form==='function') check_addbook_form(); }")
        page.wait_for_timeout(300)
        btn_state = page.evaluate(
            """()=>{ const b=document.querySelector('form[name=book_info] input[type=submit]');
                   return b ? (b.getAttribute('onclick')||'') : 'no-button'; }"""
        )
        if "return false" in btn_state:
            empty = page.evaluate(
                """()=>{ const t=document.getElementById('book_type_edition').checked?'edition':'work';
                       return [...document.querySelectorAll('.'+t+'-input')]
                         .filter(i=>!(i.id==='isbn-field'&&(document.getElementById('no-isbn')||{}).checked)&&!(i.value||'').length)
                         .map(i=>i.name); }"""
            )
            msg = "валидация формы не пропускает сабмит, пустые поля: " + (", ".join(empty) or "?")
            log_queue.put("[!] " + msg)
            result_holder["error"] = msg
            result_holder["steps"] = steps
            return
        page.click('form[name=book_info] input[type="submit"]')
        page.wait_for_load_state("domcontentloaded", timeout=45000)
        page.wait_for_timeout(2000)

        m = re.search(r"/book/edit/(\d+)", page.url)
        if not m:
            # LiveLib показывает экран «Возможно, вы имели в виду книги…» со
            # списком похожих — решение о создании уже принято Архивариусом
            # на экране выбора (там же показывались похожие издания), поэтому
            # подтверждаем кнопкой «Нет, добавить новую книгу»
            force = page.locator('form[name=book_info] input[name=force_add_book]')
            if force.count():
                log_queue.put("[*] LiveLib предупреждает о похожих книгах — подтверждаю создание новой")
                force.first.click()
                page.wait_for_load_state("domcontentloaded", timeout=45000)
                page.wait_for_timeout(2000)
                m = re.search(r"/book/edit/(\d+)", page.url)
            if not m:
                # создание могло отказать (ошибка валидации) — читаем текст
                # самой формы, а не всей страницы (innerText body начинается с меню)
                error_text = page.evaluate(
                    """()=>{ const f=document.querySelector('form[name=book_info]');
                            return (f?f.innerText:document.body.innerText).replace(/\s+/g,' ').slice(0,400); }"""
                )
                log_queue.put("[!] Создание не подтвердилось: " + error_text[:200])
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
        # язык: select-виджет + «добавить» (object_add_data AJAX). Контроль —
        # по записи в #current-langs; промах не блокирует создание.
        lang = (payload.get("lang") or "").strip()
        if lang:
            try:
                added = page.evaluate(
                    """(want)=>{
                        const sel=document.getElementById('book-langs-select');
                        if(!sel)return 'no-select';
                        const norm=(t)=>(t||'').trim().toLowerCase();
                        const opt=[...sel.options].find(o=>norm(o.text)===norm(want)
                            || norm(o.text).startsWith(norm(want)));
                        if(!opt)return 'no-option';
                        sel.value=opt.value;
                        const td=sel.closest('td');
                        const a=[...td.querySelectorAll('a')].find(x=>x.textContent.trim().toLowerCase().includes('добавить'));
                        if(!a)return 'no-link';
                        a.click();
                        return 'clicked';
                    }""", lang
                )
                if added == 'clicked':
                    page.wait_for_timeout(1500)
                    cur = page.evaluate(
                        "()=>(document.getElementById('current-langs')||{}).innerText||''"
                    ).strip()
                    if cur:
                        steps.append("язык выставлен")
                        log_queue.put(f"[+] Язык: {cur.strip()[:40]}")
                    else:
                        log_queue.put(f"[*] Язык «{lang}»: виджет не подтвердил — пропускаю")
                else:
                    log_queue.put(f"[*] Язык «{lang}»: {added} — пропускаю")
            except Exception as lang_err:
                log_queue.put(f"[*] Язык не выставлен: {str(lang_err)[:80]}")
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

        page.click('form#edit-form input[type="submit"], form[name=book_info] input[type="submit"]')
        page.wait_for_load_state("domcontentloaded", timeout=45000)
        page.wait_for_timeout(2000)

        final_url = page.url
        if "/book/" in final_url and "/edit" not in final_url:
            # привязка авторов: /book/<id>/setauthors — поиск каждого и «Добавить».
            # Только для осмысленных author_string (не «без автора»); промахи
            # не блокируют контур, каждый логируется отдельно.
            authors_to_link = (payload.get("link_authors") or "").strip()
            if authors_to_link and authors_to_link != "без автора":
                try:
                    linked = _link_authors(page, book_id, authors_to_link, log_queue, cancel_event)
                    if linked:
                        steps.append("привязаны авторы: " + ", ".join(linked))
                except Exception as link_err:
                    log_queue.put(f"[!] Привязка авторов оборвалась: {str(link_err)[:100]}")
            steps.append("сохранено, переход на страницу книги")
            log_queue.put(f"[+] Книга сохранена: {final_url}")
            result_holder["book_url"] = final_url
            result_holder["created_id"] = book_id
            result_holder["steps"] = steps
        else:
            error_text = page.evaluate(
                """()=>{ const f=document.querySelector('form#edit-form')||document.querySelector('form[name=book_info]');
                        return (f?f.innerText:document.body.innerText).replace(/\s+/g,' ').slice(0,400); }"""
            )
            log_queue.put("[!] Сохранение деталей не подтвердилось: " + error_text[:200])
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


def _link_authors(page, book_id, author_string, log_queue, cancel_event):
    """Привязка авторов на /book/<id>/setauthors через AJAX-поиск LiveLib.

    Для каждого имени из author_string (через запятую): поиск → первый
    результат с совпадающим именем → «Добавить». Возвращает привязанные имена.
    """
    linked = []
    url = f"https://www.livelib.ru/book/{book_id}/setauthors"
    page.goto(url, timeout=45000, wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    for name in [n.strip() for n in author_string.split(",") if n.strip()]:
        if cancel_event.is_set():
            break
        try:
            inp = page.locator("#input-search-book")
            inp.click()
            inp.fill("")
            inp.type(name, delay=40)
            page.locator("#btn-search-new").click()
            page.wait_for_timeout(3000)
            hit = page.evaluate(
                """(want)=>{
                    const norm=(t)=>(t||'').replace(/\s+/g,' ').trim().toLowerCase();
                    const cards=[...document.querySelectorAll('div[id^="found-author-"]')];
                    for(const c of cards){
                        const txt=norm(c.innerText);
                        if(txt.includes(norm(want))){
                            const btn=[...c.querySelectorAll('a,button,input[type=submit]')]
                                .find(b=>(b.textContent||b.value||'').includes('Добавить'));
                            if(btn){btn.click();return 'clicked';}
                            return 'no-button';
                        }
                    }
                    return cards.length?'no-match':'no-results';
                }""", name
            )
            if hit == "clicked":
                page.wait_for_timeout(1500)
                linked.append(name)
                log_queue.put(f"[+] Автор привязан: {name}")
            else:
                log_queue.put(f"[*] Автор «{name}»: {hit} — пропускаю")
        except Exception as exc:
            log_queue.put(f"[!] Автор «{name}»: {str(exc)[:80]}")
    return linked
