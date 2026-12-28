/*
 * Модуль task stream/state (LLC-067).
 *
 * Инкапсулирует инфраструктуру SSE задач, чтобы features не дублировали
 * stream handling:
 * - EventSource lifecycle (open/close/cancel);
 * - compatibility parser строковой формы SSE (`__DONE__`, `[n/m]`, log lines);
 * - terminal rendering (lines, cursor-line, scroll) и progress state;
 * - reconnect — нативный EventSource: backend event-sourced (LLC-026),
 *   браузер автоматически шлёт Last-Event-ID, дублей/потерь нет.
 *
 * Mode-specific result loading НЕ находится здесь: controller вызывает
 * explicit `onDone` handler, который предоставляет feature caller.
 *
 * Загружается после api-client.js и до app.js.
 */
window.LLC = window.LLC || {};

(function () {
    'use strict';

    var DONE_SENTINEL = '__DONE__';

    /**
     * Compatibility parser строковой формы SSE.
     * Возвращает {kind: 'done'|'progress'|'log', parsed, total, text}.
     */
    function parseMessage(msg) {
        if (msg === DONE_SENTINEL) {
            return { kind: 'done', text: msg };
        }
        var phaseMatch = msg.match(/^\[phase:([a-z_]+)\]\s*(.*)$/);
        if (phaseMatch) {
            return { kind: 'phase', phase: phaseMatch[1], phaseText: phaseMatch[2], text: msg };
        }
        var match = msg.match(/^\[(\d+)\/(\d+)\]/);
        if (match) {
            return {
                kind: 'progress',
                parsed: parseInt(match[1], 10),
                total: parseInt(match[2], 10),
                text: msg,
            };
        }
        return { kind: 'log', text: msg };
    }

    /** CSS-класс log line по legacy маркерам сообщения. */
    function classifyLogLine(msg) {
        if (msg.indexOf('[!]') !== -1) return ' log-error';
        if (msg.indexOf('[+]') !== -1 || msg.indexOf('Готово') !== -1) return ' log-info';
        if (msg.indexOf('  ') === 0) return ' log-dim';
        return '';
    }

    /** Русские имена фаз для structured progress (LLC-095). */
    var PHASE_LABELS = {
        delete: 'Удаление',
        add: 'Добавление',
        reorder: 'Перестановка',
        search: 'Поиск',
        read: 'Чтение содержания',
        cards: 'Карточки произведений',
    };

    /** Mode-specific progress label — прежняя строковая форма сохранена. */
    function progressLabel(mode, parsed, total) {
        if (mode === 'content') return 'Добавляю ' + parsed + ' из ' + total + '...';
        if (mode === 'content_search') return 'Поиск ' + parsed + ' из ' + total + '...';
        if (mode === 'edit_load') return 'Загрузка ' + parsed + ' из ' + total + '...';
        if (mode === 'viz') return 'Страница ' + parsed + ' из ' + total;
        return 'Обрабатываю ' + parsed + ' из ' + total + '...';
    }

    /**
     * Создаёт controller stream задачи.
     *
     * options:
     * - taskId: string;
     * - terminal: DOM element для log lines;
     * - mode: текущий режим (для progress labels);
     * - onDone(taskId, controller): explicit mode-specific result loading;
     *   вызывается ПОСЛЕ закрытия stream. Отмена определяется handler'ом
     *   по содержимому terminal (legacy contract);
     * - onProgress(parsed, total): optional hook после стандартного update.
     *
     * DOM contract: обновляет #progress-bar/#progress-text/#hp-text,
     * если они существуют (defensive — для будущих terminal variants).
     *
     * Возвращает {close(), cancel(), isClosed(), taskId}.
     */
    function createController(options) {
        var taskId = options.taskId;
        var terminal = options.terminal;
        var mode = options.mode || '';
        var onDone = options.onDone || function () {};
        var onProgress = options.onProgress || null;
        var closed = false;
        var currentPhase = '';

        var evtSource = LLC.api.createTaskStream(taskId);

        function setText(id, text) {
            var el = document.getElementById(id);
            if (el) el.textContent = text;
        }

        function setWidth(id, width) {
            var el = document.getElementById(id);
            if (el) el.style.width = width;
        }

        /* текст строки лога: адреса livelib сокращаются до «/book/1198-nekrasov…»,
           полный адрес — в подсказке и по клику; полный текст строки хранится
           в data-msg для поиска по логу */
        function fillLogLine(line, msg) {
            line.textContent = msg;
            if (!line.dataset || typeof document.createTextNode !== 'function') return;
            line.dataset.msg = msg;
            // маркер книги-получателя из финала задачи: «[booklink] url | название» —
            // кликабельная строка с названием вместо адреса (23.12.2026)
            if (msg.indexOf('[booklink] ') === 0) {
                var parts = msg.slice('[booklink] '.length).split(' | ');
                var burl = (parts[0] || '').trim();
                var btitle = (parts.slice(1).join(' | ') || burl).trim();
                line.textContent = '';
                line.appendChild(document.createTextNode('Книга на LiveLib: '));
                var ba = document.createElement('a');
                ba.className = 'log-url';
                ba.href = burl;
                ba.target = '_blank';
                ba.title = burl;
                ba.textContent = btitle;
                ba.style.fontWeight = '600';
                line.appendChild(ba);
                line.classList.add('log-info');
                return;
            }
            var re = /https?:\/\/(?:www\.)?livelib\.ru(\/[^\s,;)]*)?/g;
            if (!re.test(msg)) return;
            re.lastIndex = 0;
            line.textContent = '';
            var last = 0, m;
            while ((m = re.exec(msg))) {
                if (m.index > last) line.appendChild(document.createTextNode(msg.slice(last, m.index)));
                var path = m[1] || '/';
                var a = document.createElement('a');
                a.className = 'log-url';
                a.href = m[0];
                a.target = '_blank';
                a.title = m[0];
                a.textContent = path.length > 34 ? path.slice(0, 33) + '…' : path;
                line.appendChild(a);
                last = m.index + m[0].length;
            }
            if (last < msg.length) line.appendChild(document.createTextNode(msg.slice(last)));
        }

        function appendLine(msg) {
            if (!terminal) return;
            var line = document.createElement('div');
            line.className = 'line' + classifyLogLine(msg);
            fillLogLine(line, msg);
            // новые строки сразу подчиняются активному фильтру поиска
            var fq = window.__llcTermFilter || '';
            if (fq && msg.toLowerCase().indexOf(fq) === -1) line.style.display = 'none';
            terminal.appendChild(line);
            var cursors = terminal.querySelectorAll('.cursor-line');
            for (var i = 0; i < cursors.length; i++) {
                cursors[i].classList.remove('cursor-line');
            }
            line.classList.add('cursor-line');
            // пауза автопрокрутки: пользователь читает середину лога,
            // пока процесс продолжает добавлять строки
            if (!window.__llcTermPaused) terminal.scrollTop = terminal.scrollHeight;
        }

        function close() {
            if (closed) return;
            closed = true;
            evtSource.close();
        }

        evtSource.onmessage = function (event) {
            var parsed = parseMessage(event.data);
            if (parsed.kind === 'done') {
                close();
                onDone(taskId, controller);
                return;
            }
            if (parsed.kind === 'phase') {
                currentPhase = parsed.phase;
                // фазовый маркер — визуальный разделитель в терминале
                appendLine('── ' + (parsed.phaseText || parsed.phase) + ' ──');
                return;
            }
            if (parsed.kind === 'progress') {
                var pct = ((parsed.parsed / parsed.total) * 100).toFixed(0);
                setWidth('progress-bar', pct + '%');
                var phaseName = PHASE_LABELS[currentPhase] || '';
                var label = phaseName
                    ? phaseName + ' — ' + parsed.parsed + ' из ' + parsed.total + '...'
                    : progressLabel(mode, parsed.parsed, parsed.total);
                setText('progress-text', label);
                setText('hp-text', parsed.parsed + '/' + parsed.total);
                if (onProgress) onProgress(parsed.parsed, parsed.total);
            }
            appendLine(parsed.text);
        };

        var controller = {
            taskId: taskId,
            close: close,
            isClosed: function () { return closed; },
            /** Отмена задачи: POST cancel + close stream. */
            cancel: function () {
                close();
                return LLC.api.cancelTask(taskId).catch(function () {
                    // cancel best-effort: worker остановится на границе даже
                    // при transient network failure запроса
                });
            },
        };
        return controller;
    }

    LLC.taskStream = {
        parseMessage: parseMessage,
        classifyLogLine: classifyLogLine,
        progressLabel: progressLabel,
        createController: createController,
        DONE_SENTINEL: DONE_SENTINEL,
    };
})();

/* ===== Контролы терминала: пауза автопрокрутки и поиск по логу ===== */
function termTogglePause(){
    window.__llcTermPaused=!window.__llcTermPaused;
    const btn=document.getElementById('term-pause');
    if(btn){
        btn.classList.toggle('active',!!window.__llcTermPaused);
        btn.setAttribute('aria-pressed',window.__llcTermPaused?'true':'false');
        btn.title=window.__llcTermPaused?'Возобновить автопрокрутку':'Приостановить автопрокрутку';
    }
    if(!window.__llcTermPaused){
        const t=document.getElementById('terminal');
        if(t)t.scrollTop=t.scrollHeight;
    }
}
function termApplyFilter(q){
    const fq=(q||'').trim().toLowerCase();
    window.__llcTermFilter=fq;
    const t=document.getElementById('terminal');
    if(t){
        t.querySelectorAll('.line').forEach(line=>{
            const text=(line.dataset&&line.dataset.msg)||line.textContent;
            line.style.display=(!fq||text.toLowerCase().indexOf(fq)!==-1)?'':'none';
        });
    }
    const clr=document.getElementById('term-clear-search');
    if(clr)clr.style.display=fq?'':'none';
}
function termClearFilter(){
    const inp=document.getElementById('term-search');
    if(inp)inp.value='';
    termApplyFilter('');
}
