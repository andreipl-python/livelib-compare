// Focused tests polling semantics (LLC-072): 404 terminal, transient retry.
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

let failures = 0;
function check(name, condition, detail) {
    if (condition) console.log('ok - ' + name);
    else { failures++; console.log('FAIL - ' + name + (detail ? ': ' + detail : '')); }
}

// управляемый timer: setTimeout не выполняется реально — управляем вручную
const scheduled = [];
const sandbox = {
    console,
    setTimeout: (fn) => { scheduled.push(fn); },
    encodeURIComponent,
};
sandbox.window = sandbox;
vm.createContext(sandbox);

function load(file) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '..', '..', 'Base', 'static', 'js', file), 'utf-8'), sandbox);
}
load('api-client.js');
load('polling.js');

// управляемый fetch: очередь поведений
let fetchQueue = [];
sandbox.fetch = async () => {
    const behavior = fetchQueue.shift();
    if (!behavior) throw new Error('unexpected fetch');
    return behavior;
};
// подключаем fetch к sandbox LLC.request через замыкание модуля — он уже загружен,
// но request использует глобальный fetch контекста при каждом вызове
vm.runInContext('this.fetch = fetch', sandbox);

function jsonResponse(status, body) {
    return {
        ok: status < 400,
        status,
        headers: { get: () => 'application/json' },
        json: async () => body,
    };
}

async function flush() {
    // дождаться resolution микрозадач
    await new Promise((r) => setImmediate(r));
}

async function main() {
    // ── ключ найден сразу — onDone без retry ──
    fetchQueue = [jsonResponse(200, { research_results: { 0: { options: [] } } })];
    vm.runInContext('pollResearchResults("t1", function(r){ window.__done = r }, function(e){ window.__err = e })', sandbox);
    await flush();
    check('данные получены с первого poll', sandbox.__done && sandbox.__done[0], JSON.stringify(sandbox.__done));
    check('без ошибок', !sandbox.__err);

    // ── ключ отсутствует → retry; появляется на 2-й попытке ──
    sandbox.__done = null; sandbox.__err = null;
    scheduled.length = 0;
    fetchQueue = [
        jsonResponse(200, {}),  // ключ ещё не появился
        jsonResponse(200, { research_results: { 1: {} } }),
    ];
    vm.runInContext('pollResearchResults("t2", function(r){ window.__done = r }, function(e){ window.__err = e })', sandbox);
    await flush();
    check('первый poll без ключа — нет done', !sandbox.__done);
    check('retry запланирован', scheduled.length === 1, String(scheduled.length));
    // выполняем retry
    scheduled.shift()();
    await flush();
    check('данные на второй попытке', !!sandbox.__done);

    // ── 404 — terminal error, retry НЕ запланирован ──
    sandbox.__done = null; sandbox.__err = null;
    scheduled.length = 0;
    fetchQueue = [jsonResponse(404, { error: 'Task not found' })];
    vm.runInContext('pollResearchResults("t3", function(r){ window.__done = r }, function(e){ window.__err = e })', sandbox);
    await flush();
    check('404 → onError Задача не найдена', sandbox.__err === 'Задача не найдена', sandbox.__err);
    check('404 → retry НЕ запланирован', scheduled.length === 0);

    // ── transient network error → retry ──
    sandbox.__done = null; sandbox.__err = null;
    scheduled.length = 0;
    // fetch reject: имитируем через async throw
    sandbox.fetch = async () => { throw new Error('connection reset'); };
    vm.runInContext('pollResearchResults("t4", function(r){ window.__done = r }, function(e){ window.__err = e })', sandbox);
    await flush();
    check('network error → retry запланирован', scheduled.length === 1, String(scheduled.length));
    check('network error → ещё нет terminal error', !sandbox.__err);

    console.log(failures === 0 ? 'ALL PASS' : failures + ' FAILURES');
    process.exit(failures === 0 ? 0 : 1);
}

main().catch((err) => {
    console.log('FAIL unexpected: ' + err.message);
    process.exit(1);
});
