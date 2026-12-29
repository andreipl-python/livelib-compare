/*
 * Приёмник импорта содержания из Chrome-расширения fantlab (22.12.2026).
 *
 * Расширение POST'ит в /api/import_content в любой момент — интерфейс может
 * быть закрыт или занят. Backend ищет книгу, запускает search_content и
 * складывает событие в pending_import. Этот модуль опрашивает pending и
 * поднимает мастер содержания в нужной точке:
 * - status searching: присоединяемся к уже идущей задаче поиска через
 *   startStream — SSE event-sourced, догоняет журнал даже если поиск
 *   завершился до открытия интерфейса; дальше обычный путь премодерации.
 * - status book_not_found: показываем предпросмотр списка с предупреждением —
 *   издание придётся создать на LiveLib, ссылку можно вставить позже.
 *
 * Забираем pending (POST = clear) только когда интерфейс свободен: иначе
 * событие переживает занятость и доезжает после завершения текущей задачи.
 */
window.LLC = window.LLC || {};

(function () {
    'use strict';

    // опрос частый: после клика по кнопке расширения окно программы выходит
    // вперёд сразу, и затемнение «импорт идёт» должно появиться без паузы
    // (24.12.2026); запрос локальный и дешёвый
    var POLL_MS = 1000;

    // затемнение на время резолва книги: пользователь видит, что импорт
    // начался, и текущий этап (поиск по ISBN, браузер, запуск поиска)
    // клик по затемнению прячет его до следующего импорта: ожидание капчи
    // в окне браузера может длиться минуты, интерфейс не должен быть заперт
    var dismissedImport = null;

    function showImportProgress(progress) {
        if (dismissedImport === progress.book_title) return;
        var ov = document.getElementById('llc-import-progress');
        if (!ov) {
            ov = document.createElement('div');
            ov.id = 'llc-import-progress';
            ov.className = 'u-overlay-flex llc-import-progress';
            ov.innerHTML = '<div class="modal llc-import-progress-card">'
                + '<div class="llc-import-spinner"></div>'
                + '<div><div class="llc-import-title"></div>'
                + '<div class="llc-import-stage"></div>'
                + '<div class="llc-import-hint">щелчок — скрыть, импорт продолжится в фоне</div>'
                + '</div></div>';
            ov.addEventListener('click', function () {
                dismissedImport = ov.dataset.bookTitle;
                hideImportProgress();
            });
            document.body.appendChild(ov);
        }
        ov.dataset.bookTitle = progress.book_title || '';
        ov.querySelector('.llc-import-title').textContent =
            'Импорт с fantlab: «' + (progress.book_title || '') + '»';
        ov.querySelector('.llc-import-stage').textContent = (progress.stage || '') + '…';
    }

    function hideImportProgress() {
        var ov = document.getElementById('llc-import-progress');
        if (ov) ov.remove();
    }

    function interfaceBusy() {
        // parsingActive/currentEvtSource — shared state app.js; занятый
        // интерфейс не перебиваем, импорт подождёт следующего опроса
        return (typeof parsingActive !== 'undefined' && parsingActive)
            || (typeof currentEvtSource !== 'undefined' && currentEvtSource);
    }

    // уведомление о написании автора на LiveLib при выбранной книге
    // (28.12.2026, edition72645): fantlab «Рей Бредбери», LiveLib «Рэй
    // Брэдбери» — это тот же человек, но правки авторов произведений стоит
    // делать в написании LiveLib, иначе сверка будет ездить зря или плодить
    // edition-строки. Любое расхождение строк — повод показать, даже
    // полное: другое написание может означать и не ту книгу
    function authorSpellingNotice(pending, llAuthor) {
        llAuthor = (llAuthor || '').trim();
        if (!llAuthor) return null;
        var norm = function (x) { return (x || '').replace(/\s+/g, ' ').trim(); };
        var fl = norm((pending.book_authors || []).join(', '));
        if (norm(llAuthor) === fl) return null;
        var d = document.createElement('div');
        d.className = 'llc-author-spelling-note';
        d.style.cssText = 'margin:0 0 8px;padding:6px 12px;background:rgba(245,158,11,.12);border:1px solid rgba(245,158,11,.45);border-radius:8px;font-size:12.5px;line-height:1.5';
        d.innerHTML = 'На LiveLib автор записан: <b>' + escHtml(llAuthor) + '</b>'
            + (fl ? ' (на fantlab: ' + escHtml(fl) + ')' : '')
            + ' — в этом написании правьте авторов произведений';
        return d;
    }

    function acceptImport(pending) {
        // запоминаем импорт целиком: на экране премодерации кнопка «не та
        // книга» открывает создание новой книги с этими же данными
        window.__llcLastImport = pending;
        if (pending.status === 'failed') {
            showToast('Импорт с fantlab: «' + (pending.book_title || '')
                + '» не удался — ' + (pending.error || 'подробности в журнале'));
            return;
        }
        var items = pending.items || [];
        if (!items.length) return;

        contentNormalizedItems = items;
        var urlInput = document.getElementById('content-url-input');
        if (urlInput && pending.book_url) urlInput.value = pending.book_url;
        // новый импорт — новый книжный контекст (28.12.2026): при
        // неразрешённой книге поле очищается, иначе ссылка от ПРЕДЫДУЩЕГО
        // импорта/ручного ввода оставалась в поле, кнопка «Найти совпадения»
        // была активна и поиск ушёл бы по чужой книге
        if (urlInput && !pending.book_url) urlInput.value = '';

        showScreen('screen-input');
        switchMode('content');

        // книга разрешена по ISBN (24.12.2026): НЕ запускаем поиск сразу —
        // сначала предпросмотр: сверка ссылки и ручная разметка служебных
        // строк в «текст», чтобы поиск не гонял сотни заведомо текстовых
        // позиций (письма, комментарии академических собраний)
        if (pending.status === 'book_resolved' && pending.book_url) {
            document.getElementById('content-widgets').style.display = 'none';
            document.getElementById('content-step-preview').style.display = '';
            renderContentPreview();
            clearImportArtifacts();
            // одна строка (24.12.2026): пояснения — в подсказке, экран отдан списку
            var rbox = document.createElement('div');
            rbox.className = 'llc-candidates-box';
            rbox.style.cssText = 'display:flex;align-items:center;gap:8px;margin:0 0 8px;padding:5px 12px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;font-size:13px;white-space:nowrap;overflow:hidden';
            rbox.title = 'Сверьте книгу по ссылке и разметьте служебные строки как «текст» — они не пойдут в поиск. Не та книга — «← К списку» и другая ссылка, или создайте новую';
            rbox.innerHTML = '<span style="color:var(--text-dim)">'
                + (pending.match_method === 'title_year' ? 'По названию и году:' : 'По ISBN:') + '</span>'
                + '<a href="' + escHtml(pending.book_url) + '" target="_blank" style="color:var(--accent,#7aa2f7);overflow:hidden;text-overflow:ellipsis">'
                + escHtml(pending.book_hit_title || pending.book_url) + ' ↗</a>'
                + (pending.book_hit_year ? ' <span style="color:var(--text-dim);font-size:12px">' + escHtml(pending.book_hit_year) + '</span>' : '')
                + (pending.book_hit_publisher ? ' <span style="color:var(--text-dim);font-size:12px">' + escHtml(pending.book_hit_publisher) + '</span>' : '')
                + (pending.book_hit_isbn ? ' <span style="color:var(--text-dim);font-size:11px">ISBN ' + escHtml(pending.book_hit_isbn) + '</span>' : '');
            var rcreate = swapBookButton(function () {
                openUnlinkBookDialog(pending, {
                    preview: true,
                    onLink: function (url) { pending.book_url = url; relinkRow(rbox, url, 'Вручную:'); },
                });
            });
            rbox.appendChild(rcreate);
            var ranchor = document.getElementById('content-step-preview');
            if (ranchor) ranchor.parentNode.insertBefore(rbox, ranchor);
            var rnote = authorSpellingNotice(pending, pending.book_hit_author || '');
            if (rnote) rbox.parentNode.insertBefore(rnote, rbox.nextSibling);
            return;
        }

        if (pending.status === 'searching' && pending.task_id) {
            premodBookUrl = pending.book_url || '';
            premodChangedRows.clear();
            currentMode = 'content_search';
            disableInputs(true);
            resetTerminal();
            showToast('Импорт с fantlab: «' + (pending.book_title || '') + '» — поиск уже идёт');
            currentTaskId = pending.task_id;
            showScreen('screen-terminal');
            startStream(pending.task_id);
            return;
        }

        // book_not_found — список показываем, ссылку ждём от Архивариуса
        document.getElementById('content-widgets').style.display = 'none';
        document.getElementById('content-step-preview').style.display = '';
        renderContentPreview();
        clearImportArtifacts(); // до записи причины: иначе стирает и её
        var err = document.getElementById('error-msg');
        if (err) {
            // причина — без строгого совпадения ISBN книга автоматически не
            // выбирается никогда (23.12.2026: по названию находилось другое издание)
            var why = {
                isbn_not_found: 'издания с ISBN ' + (pending.isbn || '') + ' на LiveLib нет',
                isbn_ambiguous: 'по ISBN на LiveLib нашлось несколько карточек (например, комплект и отдельный том)',
                isbn_invalid: 'ISBN с fantlab битый (не сходится контрольная цифра)',
                no_isbn: 'у издания на fantlab нет ISBN',
            }[pending.not_found_reason] || 'книга не нашлась на LiveLib';
            err.textContent = 'Импорт с fantlab: «' + (pending.book_title || '') + '» — ' + why
                + (pending.not_found_reason === 'isbn_ambiguous'
                    ? '. Выберите нужную, вставьте ссылку на книгу или создайте новую.'
                    : ((pending.candidates || []).length ? '. Выберите издание среди похожих, вставьте' : '. Вставьте') + ' ссылку на книгу или создайте новую.');
            if (pending.search_blocked) {
                // поисковые запросы упали (ddos-guard/VPN) — ноль похожих здесь
                // ничего не доказывает: книга может существовать (23.12.2026)
                err.textContent = 'Импорт с fantlab: «' + (pending.book_title || '') + '» — LiveLib '
                    + 'блокирует поисковые запросы с этого компьютера (обычно из-за VPN), поэтому '
                    + 'проверить, есть ли книга, не удалось. Отключите VPN и нажмите кнопку на fantlab '
                    + 'ещё раз — иначе легко создать дубликат существующей книги.';
            }
            err.dataset.importOwned = '1';
        }

        // книга выбрана вручную (24.12.2026): варианты не удаляются, а
        // прячутся — подставленная ссылка видна явно, рядом кнопка смены
        var step = document.getElementById('content-step-preview');
        var choices = [];
        function setBookUrl(url) {
            var inp = document.getElementById('content-url-input');
            if (inp) inp.value = url;
            // импорт знает выбранную книгу: без этого поиск сбрасывал контекст
            // и на проверке совпадений пропадала кнопка смены книги
            pending.book_url = url;
            if (typeof updateSearchBtnState === 'function') updateSearchBtnState();
        }
        function dropAuthorNotes() {
            Array.prototype.forEach.call(document.querySelectorAll('.llc-author-spelling-note'), function (n) { n.remove(); });
        }
        function chooseBook(url, text, label, author) {
            setBookUrl(url);
            var sel = bookRow(url, text, label);
            sel.title = 'Ссылка подставлена — сверьте издание по ↗ и нажмите «Найти совпадения»';
            sel.appendChild(swapBookButton(function () {
                openUnlinkBookDialog(pending, {
                    preview: true,
                    extra: {
                        label: cands.length ? 'К списку похожих' : 'Убрать ссылку',
                        run: function () {
                            setBookUrl('');
                            sel.remove();
                            dropAuthorNotes();
                            choices.forEach(function (el) { el.style.display = ''; });
                            if (err) err.style.display = '';
                        },
                    },
                    onLink: function (newUrl) { setBookUrl(newUrl); dropAuthorNotes(); relinkRow(sel, newUrl, 'Вручную:'); },
                });
            }));
            choices.forEach(function (el) { el.style.display = 'none'; });
            if (err) err.style.display = 'none';
            step.parentNode.insertBefore(sel, step);
            dropAuthorNotes();
            var note = authorSpellingNotice(pending, author);
            if (note) step.parentNode.insertBefore(note, step);
        }

        // похожие издания из выдачи — вдруг Архивариус узнает нужное вручную
        var cands = pending.candidates || [];
        if (cands.length) {
            var box = document.createElement('div');
            box.className = 'llc-candidates-box';
            box.style.cssText = 'margin:8px 0 12px;padding:10px 14px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;font-size:13px';
            var html = '<div style="margin-bottom:6px;color:var(--text-dim)">' + (pending.not_found_reason === 'isbn_ambiguous'
                ? 'Карточки LiveLib с этим ISBN — откройте ↗, сверьте и кликните по нужной:'
                : 'Похожие по названию издания — это может быть другое издание того же произведения. Откройте ↗ и сверьте ISBN/год; если это нужное — клик по названию подставит ссылку:') + '</div>';
            cands.forEach(function (c) {
                // строка карточки: название — первой строкой, атрибуты чипами
                // второй (29.12.2026): год/издательство/ISBN — то, чем издания
                // различаются, должно читаться с первого взгляда
                var chips = '';
                if (c.year) chips += '<span class="llc-cand-chip" title="Год издания на LiveLib">' + escHtml(c.year) + '</span>';
                if (c.publisher) chips += '<span class="llc-cand-chip" title="Издательство карточки LiveLib — сверьте с изданием на fantlab">' + escHtml(c.publisher) + '</span>';
                if (c.isbn) chips += '<span class="llc-cand-chip" title="ISBN карточки LiveLib — сверьте с ISBN издания на fantlab">ISBN ' + escHtml(c.isbn) + '</span>';
                // одна строка: название, сразу за ним ↗, затем чипы атрибутов;
                // не влезает — чипы переносятся следом, а не в колонку (29.12.2026)
                html += '<div class="llc-cand-row">'
                    + '<a href="#" class="llc-cand" data-url="' + escHtml(c.url) + '" data-author="' + escHtml(c.author || '') + '" style="color:var(--accent,#7aa2f7)">'
                    + escHtml((c.author ? c.author + ' — ' : '') + c.title) + '</a>'
                    + '<a href="' + escHtml(c.url) + '" target="_blank" title="Открыть на LiveLib" class="llc-cand-ext">↗</a>'
                    + chips
                    + '</div>';
            });
            box.innerHTML = html;
            box.addEventListener('click', function (e) {
                var a = e.target.closest('.llc-cand');
                if (!a) return;
                e.preventDefault();
                chooseBook(a.dataset.url, a.textContent, 'Выбрано:', a.dataset.author || '');
            });
            step.parentNode.insertBefore(box, step);
            choices.push(box);
        }

        // своя ссылка: книга есть на LiveLib, но поиск её не нашёл
        var linkRow = document.createElement('form');
        linkRow.className = 'llc-book-link-row';
        linkRow.innerHTML = '<label for="llc-book-link">Книга есть на LiveLib? Вставьте ссылку:</label>'
            + '<input type="text" id="llc-book-link" autocomplete="off" placeholder="https://www.livelib.ru/book/...">'
            + '<button type="submit" class="btn">Подставить</button>';
        linkRow.onsubmit = function (e) {
            e.preventDefault();
            var url = normalizeBookUrl(document.getElementById('llc-book-link').value);
            if (!url) { showToast(BOOK_URL_HINT); return; }
            chooseBook(url, url, 'Вручную:', '');
        };
        step.parentNode.insertBefore(linkRow, step);
        choices.push(linkRow);

        // пайплайн создания: кнопка с предпросмотром всех полей (FANTLAB_INTEGRATION §2)
        var createBtn = document.createElement('button');
        createBtn.className = 'btn llc-create-book-btn';
        createBtn.style.cssText = 'margin:4px 0 12px;padding:8px 18px';
        createBtn.textContent = 'Создать книгу на LiveLib…';
        createBtn.onclick = function () { openCreateBookDialog(pending); };
        step.parentNode.insertBefore(createBtn, step);
        choices.push(createBtn);
        showToast('Импорт с fantlab: книга не найдена на LiveLib');
    }

    // ── пайплайн создания книги ──

    function authorStringOf(authors) {
        var list = (authors || []).filter(Boolean);
        if (!list.length || list.length > 10) return 'без автора';
        return list.join(', ');
    }

    // единая иконка «сменить книгу» на всех этапах контура (24.12.2026):
    // плашка ISBN-книги в предпросмотре, выбранное из похожих, шапка
    // премодерации — везде один и тот же диалог вариантов
    var SWAP_ICON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="display:block"><path d="M17 3l4 4-4 4"/><path d="M21 7H8a4 4 0 0 0-4 4"/><path d="M7 21l-4-4 4-4"/><path d="M3 17h13a4 4 0 0 0 4-4"/></svg>';

    function swapBookButton(onclick) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'llc-swap-book';
        b.title = 'Не та книга — вставить ссылку на другую или создать новую';
        b.style.cssText = 'margin-left:auto;flex-shrink:0;padding:3px 6px;background:none;border:1px solid var(--red,#ef4444);border-radius:6px;color:var(--red,#ef4444);cursor:pointer';
        b.innerHTML = SWAP_ICON;
        b.onclick = onclick;
        return b;
    }

    var BOOK_URL_HINT = 'Нужна ссылка на книгу вида https://www.livelib.ru/book/1234567890-...';

    // ссылка из адресной строки: без https, без www, с хвостом ?… и #…
    function normalizeBookUrl(text) {
        var m = /^(?:https?:\/\/)?(?:www\.|m\.)?livelib\.ru\/book\/(\d+[^\s\/?#]*)/i.exec((text || '').trim());
        return m ? 'https://www.livelib.ru/book/' + m[1] : '';
    }

    // однострочная плашка выбранной книги
    function bookRow(url, text, label) {
        var d = document.createElement('div');
        d.className = 'llc-candidates-box';
        d.style.cssText = 'display:flex;align-items:center;gap:8px;margin:0 0 8px;padding:5px 12px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;font-size:13px;white-space:nowrap;overflow:hidden';
        d.innerHTML = '<span style="color:var(--text-dim)">' + escHtml(label) + '</span>'
            + '<a href="' + escHtml(url) + '" target="_blank" style="color:var(--accent,#7aa2f7);overflow:hidden;text-overflow:ellipsis">'
            + escHtml(text) + ' ↗</a>';
        return d;
    }

    // подмена ссылки в однострочной плашке: машинный выбор отменён
    function relinkRow(row, url, label) {
        var a = row.querySelector('a');
        if (a) { a.href = url; a.textContent = url + ' ↗'; }
        var lbl = row.querySelector('span');
        if (lbl) lbl.textContent = label;
        showToast('Ссылка заменена — нажмите «Найти совпадения»');
    }

    // «не та книга» (24.12.2026): сброс машинно выбранной книги — НЕ через
    // native confirm (выглядит чужеродно) и НЕ только в создание новой:
    // архивариус выбирает сам — создать новую книгу или вставить ссылку на
    // уже существующую (том создан вручную день назад и уже в базе, а
    // ISBN-контур пришит к комплекту — edition263279)
    // opts.preview — вызов до поиска (предпросмотр, 24.12.2026): ссылка
    // просто подменяется через opts.onLink(url), поиск не запускается и
    // «результаты будут отброшены» не пишется. opts.extra — доп. вариант
    // {label, run} (например «к списку похожих»)
    function openUnlinkBookDialog(imp, opts) {
        opts = opts || {};
        var overlay = document.getElementById('modal-overlay');
        var box = document.getElementById('modal-content');
        if (!overlay || !box) return;
        var curUrl = opts.preview
            ? ((document.getElementById('content-url-input') || {}).value || '')
            : (premodBookUrl || '');
        box.innerHTML = '<h3 style="margin:0 0 10px">Не та книга</h3>'
            + '<div style="font-size:13px;color:var(--text-dim);line-height:1.55;margin-bottom:4px">'
            + 'Сейчас выбрана: <a href="' + escHtml(curUrl) + '" target="_blank" style="color:var(--accent,#7aa2f7)">' + escHtml(curUrl) + '</a><br>'
            + (opts.preview ? 'Что делаем?' : 'Выбор будет сброшен, результаты поиска по этой книге отброшены. Что делаем дальше?') + '</div>'
            + '<div id="ul-link-block" style="display:none;margin:10px 0">'
            + '<label style="display:block;font-size:12px;color:var(--text-dim);margin-bottom:3px">Ссылка на нужную книгу на LiveLib</label>'
            + '<input type="text" id="ul-url" placeholder="https://www.livelib.ru/book/..." style="width:100%;padding:6px 10px;background:var(--surface);border:1px solid var(--border);border-radius:6px;color:var(--text)">'
            + '</div>'
            + '<div style="display:flex;gap:10px;margin-top:14px;justify-content:flex-end;flex-wrap:wrap">'
            + '<button class="btn-back" data-action="dismiss" data-target="modal-overlay">Отмена</button>'
            + (opts.extra ? '<button class="btn-back" id="ul-extra">' + escHtml(opts.extra.label) + '</button>' : '')
            + '<button class="btn-back" id="ul-show-link">Вставить ссылку на нужную</button>'
            + '<button class="btn" id="ul-create">Создать новую книгу</button>'
            + '<button class="btn" id="ul-launch" style="display:none">' + (opts.preview ? 'Подставить ссылку' : 'Запустить поиск по ней') + '</button>'
            + '</div>';
        overlay.dataset.locked = '1';
        overlay.classList.add('active');
        function close() {
            overlay.classList.remove('active');
            delete overlay.dataset.locked;
        }
        if (opts.extra) {
            document.getElementById('ul-extra').onclick = function () { close(); opts.extra.run(); };
        }
        document.getElementById('ul-create').onclick = function () {
            close();
            // сбрасываем связку с ошибочной книгой: после создания новой
            // контур запустит поиск заново уже по ней
            premodBookUrl = '';
            openCreateBookDialog(imp);
        };
        document.getElementById('ul-show-link').onclick = function () {
            document.getElementById('ul-link-block').style.display = '';
            document.getElementById('ul-launch').style.display = '';
            document.getElementById('ul-show-link').style.display = 'none';
            document.getElementById('ul-create').style.display = 'none';
            var ex = document.getElementById('ul-extra');
            if (ex) ex.style.display = 'none';
            var inp = document.getElementById('ul-url');
            if (inp) inp.focus();
        };
        document.getElementById('ul-launch').onclick = function () {
            var url = normalizeBookUrl(document.getElementById('ul-url').value);
            if (!url) { showToast(BOOK_URL_HINT); return; }
            close();
            premodBookUrl = '';
            var inp = document.getElementById('content-url-input');
            if (inp) inp.value = url;
            if (typeof updateSearchBtnState === 'function') updateSearchBtnState();
            if (opts.onLink) { opts.onLink(url); return; }
            // предмодерация показывает результаты старой книги — уводим
            // архивариуса в терминал нового поиска по вставленной ссылке;
            // нормализованный список содержания тот же, переразбор не нужен
            startContentSearch();
        };
    }

    function openCreateBookDialog(pending) {
        var ed = pending.edition || {};
        var overlay = document.getElementById('modal-overlay');
        var box = document.getElementById('modal-content');
        if (!overlay || !box) return;
        var isbnNote = pending.isbn_rejected
            ? '<div style="color:var(--red,#ef4444);font-size:12px;margin-top:2px">ISBN с fantlab не прошёл проверку контрольной цифры: ' + escHtml(pending.isbn_rejected) + ' — проверьте вручную</div>' : '';
        function row(label, id, val, wide) {
            return '<div style="margin:8px 0"><label style="display:block;font-size:12px;color:var(--text-dim);margin-bottom:3px">' + label + '</label>'
                + '<input type="text" id="' + id + '" value="' + escHtml(val || '') + '" style="width:' + (wide || '100%') + ';padding:6px 10px;background:var(--surface);border:1px solid var(--border);border-radius:6px;color:var(--text)"></div>';
        }
        // ISBN переносятся ВСЕ (24.12.2026): у издания их бывает несколько —
        // комплект и том с пометой «(Т. 6)», обе важны для карточки книги
        var isbnAll = (pending.isbns || []).map(function (e) {
            // опечатка контрольной цифры на fantlab исправлена сервером
            return (e.fixed || e.isbn) + (e.note ? ' (' + e.note + ')' : '');
        }).join(', ') || pending.isbn || '';
        box.innerHTML = '<h3 style="margin:0 0 10px">Создание книги на LiveLib</h3>'
            + '<div style="font-size:12px;color:var(--text-dim);margin-bottom:8px">Проверьте поля — после подтверждения книга будет создана в общей базе LiveLib. Возрастное ограничение — ваше редакционное решение.</div>'
            + row('Название', 'cb-title', pending.book_title)
            + row('Автор(ы) — через запятую, больше 10 → «без автора»', 'cb-author', authorStringOf(pending.book_authors))
            + row('ISBN через запятую (пусто = галочка «у книги нет ISBN»)', 'cb-isbn', isbnAll) + isbnNote
            + row('Год выпуска', 'cb-year', ed.year, '110px')
            + row('Издательство', 'cb-publisher', ed.publisher)
            + row('Серия', 'cb-series', ed.series)
            + row('Обложка — ссылка на картинку', 'cb-cover', ed.cover)
            + row('Язык', 'cb-lang', ed.lang || 'русский', '160px')
            + '<div style="margin:8px 0"><label style="display:block;font-size:12px;color:var(--text-dim);margin-bottom:3px">Доп. информация об издании (тираж, обложка, формат, страниц)</label>'
            + '<textarea id="cb-details" rows="4" style="width:100%;padding:6px 10px;background:var(--surface);border:1px solid var(--border);border-radius:6px;color:var(--text);resize:vertical">' + escHtml(ed.details || '') + '</textarea></div>'
            + row('Возраст «от» (по умолчанию 12)', 'cb-age', '12', '70px')
            + '<div style="display:flex;gap:10px;margin-top:14px;justify-content:flex-end">'
            + '<button class="btn-back" data-action="dismiss" data-target="modal-overlay">Отмена</button>'
            + '<button class="btn" id="cb-launch">Создать книгу</button></div>';
        // замок против случайного скликивания: закрытие только «Отменой»
        // или запуском создания — поля диалога вводятся вручную, потеря обидна
        overlay.dataset.locked = '1';
        overlay.classList.add('active');
        document.getElementById('cb-launch').onclick = function () {
            var val = function (id) { return (document.getElementById(id).value || '').trim(); };
            var payload = {
                title: val('cb-title'), author_string: val('cb-author'),
                isbn: val('cb-isbn'), year: val('cb-year'), publisher: val('cb-publisher'),
                series: val('cb-series'), cover_url: val('cb-cover'), age: val('cb-age') || '12',
                lang: val('cb-lang'), details: (document.getElementById('cb-details').value || '').trim(),
            };
            if (!payload.title) { showToast('Название обязательно'); return; }
            overlay.classList.remove('active');
            delete overlay.dataset.locked;
            launchCreateBook(payload);
        };
    }

    function launchCreateBook(payload) {
        currentMode = 'create_book';
        disableInputs(true);
        resetTerminal();
        LLC.api.createBook(payload).then(function (data) {
            if (data.error) {
                document.getElementById('error-msg').textContent = data.error;
                disableInputs(false);
                return;
            }
            currentTaskId = data.task_id;
            showScreen('screen-terminal');
            startStream(data.task_id);
        }).catch(function () {
            document.getElementById('error-msg').textContent = 'Ошибка подключения';
            disableInputs(false);
        });
    }

    // продолжение контура после создания: поиск содержания на новой книге
    window.__llcAfterCreateBook = function (taskId) {
        LLC.api.taskResults(taskId).then(function (data) {
            if (!data.book_url) {
                document.getElementById('error-msg').textContent = data.error || 'создание не завершилось страницей книги';
                showScreen('screen-input');
                return;
            }
            showToast('Книга создана — проверьте список и нажмите «Найти совпадения»');
            // свежесозданная книга заведомо пуста: предпросмотр слияния может
            // не тратить браузерную сессию на чтение содержания (23.12.2026)
            window.__llcFreshBookUrl = data.book_url;
            // кнопка создания на экране ввода превращается в ссылку на созданную
            // книгу — повторный клик по ней не должен плодить дубли в базе LiveLib
            Array.prototype.forEach.call(document.querySelectorAll('.llc-create-book-btn'), function (btn) {
                var link = document.createElement('a');
                link.className = 'llc-created-book-link';
                link.href = data.book_url;
                link.target = '_blank';
                link.style.cssText = 'display:inline-block;margin:4px 0 12px;color:var(--accent,#7aa2f7)';
                link.textContent = 'Книга создана на LiveLib — открыть ↗';
                btn.parentNode.replaceChild(link, btn);
            });
            Array.prototype.forEach.call(document.querySelectorAll('.llc-book-link-row'), function (el) { el.remove(); });
            var urlInput = document.getElementById('content-url-input');
            if (urlInput) urlInput.value = data.book_url;
            // предпросмотр вместо автопоиска (24.12.2026): та же точка
            // маршрута, что у найденной по ISBN книги — архивариус размечает
            // типы строк ДО запуска поиска кнопкой «Найти совпадения»
            disableInputs(false);
            showScreen('screen-input');
            switchMode('content');
            document.getElementById('content-widgets').style.display = 'none';
            document.getElementById('content-step-preview').style.display = '';
            renderContentPreview();
        });
    };

    // сессионные следы импорта: блок похожих, кнопка/ссылка создания,
    // сообщение об ошибке. Чистятся при новом импорте, ручной смене ссылки
    // и возврате к новому запросу — иначе вводят в заблуждение (23.12.2026)
    function clearImportArtifacts() {
        Array.prototype.forEach.call(
            document.querySelectorAll('.llc-candidates-box,.llc-create-book-btn,.llc-created-book-link,.llc-book-link-row,.llc-author-spelling-note'),
            function (el) { el.remove(); });
        var err = document.getElementById('error-msg');
        if (err) err.style.display = '';
        if (err && err.dataset.importOwned) { err.textContent = ''; delete err.dataset.importOwned; }
    }
    window.__llcClearImportArtifacts = clearImportArtifacts;
    // шаг проверки совпадений: плашки предпросмотра прячутся (ссылка на
    // книгу и иконка смены уже в шапке), при возврате — исходное состояние
    window.__llcShowImportArtifacts = function (on) {
        Array.prototype.forEach.call(
            document.querySelectorAll('.llc-candidates-box,.llc-created-book-link,.llc-create-book-btn,.llc-book-link-row,.llc-author-spelling-note'),
            function (el) {
                if (!on) {
                    if (el.dataset.llcHidden) return;
                    el.dataset.llcHidden = el.style.display || 'shown';
                    el.style.display = 'none';
                } else if (el.dataset.llcHidden) {
                    el.style.display = el.dataset.llcHidden === 'shown' ? '' : el.dataset.llcHidden;
                    delete el.dataset.llcHidden;
                }
            });
    };

    var pollInFlight = false;

    function poll() {
        if (interfaceBusy() || pollInFlight) { hideImportProgress(); return; }
        pollInFlight = true;
        LLC.api.importContentPending().then(function (data) {
            var pending = data && data.pending;
            if (!pending) {
                pollInFlight = false;
                if (data && data.progress) showImportProgress(data.progress);
                else { hideImportProgress(); dismissedImport = null; }
                return;
            }
            // забираем с очисткой — событие одноразовое
            LLC.api.importContentTake().then(function (taken) {
                pollInFlight = false;
                hideImportProgress();
                var p = taken && taken.pending;
                if (p) acceptImport(p);
            }).catch(function () { pollInFlight = false; hideImportProgress(); });
        }).catch(function () { pollInFlight = false; hideImportProgress(); /* сеть/сервер — следующий опрос */ });
    }

    document.addEventListener('DOMContentLoaded', function () {
        var unlinkBtn = document.getElementById('premod-unlink-book');
        if (unlinkBtn) {
            unlinkBtn.onclick = function () {
                var imp = window.__llcLastImport;
                if (!imp) return;
                openUnlinkBookDialog(imp);
            };
        }
        setInterval(poll, POLL_MS);
        setTimeout(poll, 1500); // первый опрос быстро после загрузки
        var urlInput = document.getElementById('content-url-input');
        if (urlInput) {
            urlInput.addEventListener('input', function () {
                if (window.__llcClearImportArtifacts) window.__llcClearImportArtifacts();
                delete window.__llcFreshBookUrl;
            });
        }
    });
})();
