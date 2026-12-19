// Node-based unit tests task stream module (mocked EventSource/DOM).
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

let failures = 0;
function check(name, condition, detail) {
    if (condition) console.log('ok - ' + name);
    else { failures++; console.log('FAIL - ' + name + (detail ? ': ' + detail : '')); }
}

function makeElement() {
    const el = {
        children: [],
        style: {},
        textContent: '',
        className: '',
        scrollTop: 0,
        scrollHeight: 100,
        appendChild(child) { this.children.push(child); },
        querySelectorAll(sel) {
            return this.children.filter((c) => c.className.indexOf(sel.slice(1)) !== -1);
        },
        get lastElementChild() { return this.children[this.children.length - 1] || null; },
    };
    el.classList = {
        add(cls) { if (el.className.indexOf(cls) === -1) el.className = (el.className + ' ' + cls).trim(); },
        remove(cls) { el.className = el.className.split(' ').filter((c) => c && c !== cls).join(' '); },
    };
    return el;
}

// ── окружение ──
const streams = [];
const cancelCalls = [];
function FakeEventSource(url) {
    this.url = url;
    this.closed = false;
    this.onmessage = null;
    streams.push(this);
}
FakeEventSource.prototype.close = function () { this.closed = true; };

const elements = {};
const sandbox = {
    console,
    encodeURIComponent,
    document: {
        getElementById: (id) => elements[id] || null,
        createElement: () => makeElement(),
    },
};
sandbox.window = sandbox;
vm.createContext(sandbox);

function loadModule(file) {
    const src = fs.readFileSync(path.join(__dirname, '..', '..', 'Base', 'static', 'js', file), 'utf-8');
    vm.runInContext(src, sandbox);
}
loadModule('api-client.js');
// fetch mock для cancel
sandbox.fetch = async (url, init) => {
    cancelCalls.push({ url, method: init && init.method });
    return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => ({}) };
};
sandbox.EventSource = FakeEventSource;
loadModule('task-stream.js');

const ts = sandbox.LLC.taskStream;

// ── compatibility parser ──
check('done sentinel', ts.parseMessage('__DONE__').kind === 'done');
check('progress parse', ts.parseMessage('[3/10] книга').kind === 'progress');
const prog = ts.parseMessage('[3/10] книга');
check('progress numbers', prog.parsed === 3 && prog.total === 10);
check('progress text сохранён', prog.text === '[3/10] книга');
check('log kind', ts.parseMessage('обычная строка').kind === 'log');
check('bracket не в начале — log', ts.parseMessage('x [1/2]').kind === 'log');

// ── line classification ──
check('error class', ts.classifyLogLine('[!] ошибка') === ' log-error');
check('info class', ts.classifyLogLine('[+] успех') === ' log-info');
check('info по Готово', ts.classifyLogLine('Готово!') === ' log-info');
check('dim class', ts.classifyLogLine('  вложенная') === ' log-dim');
check('plain class', ts.classifyLogLine('просто текст') === '');

// ── progress labels по режимам ──
check('label content', ts.progressLabel('content', 2, 5) === 'Добавляю 2 из 5...');
check('label search', ts.progressLabel('content_search', 2, 5) === 'Поиск 2 из 5...');
check('label edit_load', ts.progressLabel('edit_load', 2, 5) === 'Загрузка 2 из 5...');
check('label viz', ts.progressLabel('viz', 2, 5) === 'Страница 2 из 5');
check('label default', ts.progressLabel('editions', 2, 5) === 'Обрабатываю 2 из 5...');

// ── controller lifecycle ──
elements['progress-bar'] = makeElement();
elements['progress-text'] = makeElement();
elements['hp-text'] = makeElement();
const terminal = makeElement();

let doneTaskId = null;
const controller = ts.createController({
    taskId: 'task-42',
    terminal,
    mode: 'content',
    onDone: (id) => { doneTaskId = id; },
});

check('stream создан с правильным url', streams[0].url === '/stream/task-42', streams[0].url);

// progress message → DOM updates + terminal line
streams[0].onmessage({ data: '[2/4] Работаю' });
check('progress bar width', elements['progress-bar'].style.width === '50%', elements['progress-bar'].style.width);
check('progress text mode label', elements['progress-text'].textContent === 'Добавляю 2 из 4...', elements['progress-text'].textContent);
check('hp-text', elements['hp-text'].textContent === '2/4');
check('terminal line добавлена', terminal.children.length === 1);
check('cursor-line на последней', terminal.children[0].className.indexOf('cursor-line') !== -1);

// вторая line — cursor переносится
streams[0].onmessage({ data: '[!] Ошибка строки' });
check('две lines', terminal.children.length === 2);
check('error class applied', terminal.children[1].className.indexOf('log-error') !== -1);
check('cursor снят с первой', terminal.children[0].className.indexOf('cursor-line') === -1);
check('cursor на второй', terminal.children[1].className.indexOf('cursor-line') !== -1);

// done → close + explicit handler
streams[0].onmessage({ data: '__DONE__' });
check('stream closed on done', streams[0].closed === true);
check('onDone вызван с taskId', doneTaskId === 'task-42');
check('controller isClosed', controller.isClosed() === true);

// close идемпотентен
controller.close();
controller.close();
check('double close безопасен', true);

// cancel → POST cancel + close
const streams2start = streams.length;
const c2 = ts.createController({ taskId: 'task-99', terminal, mode: 'editions' });
c2.cancel();
setTimeout(() => {
    check('cancel POST отправлен', cancelCalls.some((c) => c.url === '/cancel/task-99' && c.method === 'POST'),
        JSON.stringify(cancelCalls));
    check('cancel закрыл stream', c2.isClosed() === true);

    console.log(failures === 0 ? 'ALL PASS' : failures + ' FAILURES');
    process.exit(failures === 0 ? 0 : 1);
}, 20);
