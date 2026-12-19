// Focused tests viz delete/undo roundtrip (LLC-069 риск: drag indexes и undo).
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

let failures = 0;
function check(name, condition, detail) {
    if (condition) console.log('ok - ' + name);
    else { failures++; console.log('FAIL - ' + name + (detail ? ': ' + detail : '')); }
}

// минимальный DOM mock
const elements = {};
function el() {
    // Proxy-based permissive mock: любой метод — no-op, любое свойство читается.
    const target = {
        style: {}, textContent: '', innerHTML: '', className: '',
        value: '', checked: false,
        children: [],
        appendChild(c) { this.children.push(c); return c; },
        querySelectorAll() { return []; },
        classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
        addEventListener() {},
    };
    return new Proxy(target, {
        get(obj, prop) {
            if (prop in obj) return obj[prop];
            return function () {};
        },
        set(obj, prop, value) { obj[prop] = value; return true; },
    });
}
const sandbox = {
    console, document: {
        getElementById: (id) => elements[id] || (elements[id] = el()),
        addEventListener() {},
        createElement: () => el(),
        querySelectorAll: () => [],
    },
    localStorage: { getItem: () => null, setItem() {} },
    setTimeout, clearTimeout,
    encodeURIComponent,
};
sandbox.window = sandbox;
sandbox.fetch = async () => ({ ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => ({}) });
sandbox.EventSource = function () { this.close = () => {}; };
vm.createContext(sandbox);

function load(file) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '..', '..', 'Base', 'static', 'js', file), 'utf-8'), sandbox);
}
load('api-client.js');
load('bindings.js');  // делегирование событий (LLC-075)
// production-like окружение: app.js загружается как dependency provider —
// его load-time код безопасен (theme IIFE + listeners, DOMContentLoaded не firing).
sandbox.addEventListener = function () {};
load('compare.js');
load('favorites.js');
load('utils.js');
load('ui.js');  // общие UI-примитивы (таблицы, заглушки обложек, перетаскивание)
load('app.js');
// зависимости viz.js из других модулей — заглушки до загрузки viz
load('viz.js');

// state доступен в global lexical scope скрипта — читаем через eval в контексте
function vizState() {
    return vm.runInContext('({books: vizBooks, undo: vizUndoStack.length})', sandbox);
}

// подготовка: 5 книг
vm.runInContext(`
    vizBooks.length = 0;
    for (let i = 0; i < 5; i++) vizBooks.push({ title: 'Книга ' + i, url: 'u' + i });
    vizUndoStack.length = 0;
`, sandbox);

check('начальное состояние: 5 книг', vizState().books.length === 5);

// delete в середине
vm.runInContext('vizDeleteCard(2)', sandbox);
let state = vizState();
check('после delete 4 книги', state.books.length === 4);
check('удалена именно Книга 2', !state.books.some((b) => b.title === 'Книга 2'));
check('undo stack пополнен', state.undo === 1);

// undo возвращает на исходный index
vm.runInContext('vizUndo()', sandbox);
state = vizState();
check('после undo 5 книг', state.books.length === 5);
check('книга на исходной позиции', state.books[2].title === 'Книга 2', state.books.map((b) => b.title).join(','));
check('undo stack пуст', state.undo === 0);

// delete первой и последней — граничные индексы
vm.runInContext('vizDeleteCard(0)', sandbox);
check('delete первой: осталось 4', vizState().books.length === 4);
vm.runInContext('vizUndo()', sandbox);
check('undo первой: порядок восстановлен', vizState().books[0].title === 'Книга 0');

vm.runInContext('vizDeleteCard(4)', sandbox);
check('delete последней: осталось 4', vizState().books.length === 4);
vm.runInContext('vizUndo()', sandbox);
check('undo последней: порядок восстановлен', vizState().books[4].title === 'Книга 4');

// серия delete без undo — stack накапливает, undo в обратном порядке
vm.runInContext('vizDeleteCard(1)', sandbox); // удаляет Книга 1
vm.runInContext('vizDeleteCard(2)', sandbox); // удаляет Книга 3 (после сдвига)
check('после серии: 3 книги', vizState().books.length === 3);
vm.runInContext('vizUndo()', sandbox); // возвращает Книга 3 на index 2
vm.runInContext('vizUndo()', sandbox); // возвращает Книга 1 на index 1
state = vizState();
check('после серии undo: 5 книг', state.books.length === 5);
const titles = state.books.map((b) => b.title);
check('порядок полностью восстановлен',
    titles.join() === ['Книга 0', 'Книга 1', 'Книга 2', 'Книга 3', 'Книга 4'].join(),
    titles.join());

// undo при пустом stack — no-op, не падает
vm.runInContext('vizUndo()', sandbox);
check('undo пустого stack безопасен', vizState().books.length === 5);

console.log(failures === 0 ? 'ALL PASS' : failures + ' FAILURES');
process.exit(failures === 0 ? 0 : 1);
