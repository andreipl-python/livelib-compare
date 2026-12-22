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

    var POLL_MS = 5000;

    function interfaceBusy() {
        // parsingActive/currentEvtSource — shared state app.js; занятый
        // интерфейс не перебиваем, импорт подождёт следующего опроса
        return (typeof parsingActive !== 'undefined' && parsingActive)
            || (typeof currentEvtSource !== 'undefined' && currentEvtSource);
    }

    function acceptImport(pending) {
        var items = pending.items || [];
        if (!items.length) return;

        contentNormalizedItems = items;
        var urlInput = document.getElementById('content-url-input');
        if (urlInput && pending.book_url) urlInput.value = pending.book_url;

        showScreen('screen-input');
        switchMode('content');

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
        var err = document.getElementById('error-msg');
        if (err) {
            err.textContent = 'Импорт с fantlab: книга «' + (pending.book_title || '')
                + '» не нашлась на LiveLib — издание нужно создать, затем вставьте ссылку выше.';
        }
        // похожие издания из выдачи — вдруг Архивариус узнает нужное вручную
        var cands = pending.candidates || [];
        if (cands.length) {
            var box = document.createElement('div');
            box.style.cssText = 'margin:8px 0 12px;padding:10px 14px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;font-size:13px';
            var html = '<div style="margin-bottom:6px;color:var(--text-dim)">Похожие издания — если узнаёте нужное, клик подставит ссылку:</div>';
            cands.forEach(function (c) {
                html += '<div style="margin:3px 0"><a href="#" class="llc-cand" data-url="' + c.url + '" style="color:var(--accent,#7aa2f7)">'
                    + (c.author ? c.author + ' — ' : '') + c.title + '</a></div>';
            });
            box.innerHTML = html;
            box.addEventListener('click', function (e) {
                var a = e.target.closest('.llc-cand');
                if (!a) return;
                e.preventDefault();
                var inp = document.getElementById('content-url-input');
                if (inp) { inp.value = a.dataset.url; showToast('Ссылка подставлена — проверьте, что это то издание'); }
                box.remove();
            });
            var anchor = document.getElementById('content-step-preview');
            if (anchor) anchor.parentNode.insertBefore(box, anchor);
        }
        showToast('Импорт с fantlab: книга не найдена на LiveLib');
    }

    function poll() {
        if (interfaceBusy()) return;
        LLC.api.importContentPending().then(function (data) {
            var pending = data && data.pending;
            if (!pending) return;
            // забираем с очисткой — событие одноразовое
            LLC.api.importContentTake().then(function (taken) {
                var p = taken && taken.pending;
                if (p) acceptImport(p);
            });
        }).catch(function () { /* сеть/сервер — следующий опрос */ });
    }

    document.addEventListener('DOMContentLoaded', function () {
        setInterval(poll, POLL_MS);
        setTimeout(poll, 1500); // первый опрос быстро после загрузки
    });
})();
