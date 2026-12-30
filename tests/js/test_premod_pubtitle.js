// В2 (1.1.2027): журнальный заголовок → предложение дополнения названия
// «(в журнале выходило как …)» в премодерации + контроль дублей.
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

let failures = 0;
function check(name, condition, detail) {
    if (condition) console.log('ok - ' + name);
    else { failures++; console.log('FAIL - ' + name + (detail ? ': ' + detail : '')); }
}

const sandbox = {
    console,
    document: { getElementById: () => null, querySelector: () => null, querySelectorAll: () => [] },
    escHtml: (s) => String(s),
    fmtOptText: (s) => s,
};
sandbox.window = sandbox;
sandbox.LLC = {
    poemCardKinds: {},
    poemCardsHtml: () => '',
    ui: { dt: { confidence: () => '', icons: {} } },
    bindings: { register: () => {} },
};
vm.createContext(sandbox);

vm.runInContext(
    fs.readFileSync(path.join(__dirname, '..', '..', 'Base', 'static', 'js', 'premod.js'), 'utf-8'),
    sandbox
);

function setup(items, results) {
    vm.runInContext(
        'contentNormalizedItems=' + JSON.stringify(items) + ';' +
        'premodSearchResults.length=0;premodSearchResults.push(...' + JSON.stringify(results) + ')',
        Object.assign(sandbox, { contentNormalizedItems: [] })
    );
}
// contentNormalizedItems живёт в content.js — в песочнице объявляем сами
vm.runInContext('var contentNormalizedItems=[];', sandbox);

const RYBAKOV_CARD = { text: 'Рыбаков. «Письмо живым людям», рассказ', value: '100', score: 1200 };
const FULL_CARD = { text: 'Рыбаков. «Письмо живым людям (в журнале выходило как На излете перестроечных надежд)», рассказ', value: '101', score: 80 };

// 1. есть pub_title — предлагается дополнение
setup(
    [{ title: 'На излете перестроечных надежд', pub_title: 'На излете перестроечных надежд' }],
    [{ best_match: RYBAKOV_CARD, options: [RYBAKOV_CARD], search_title: 'На излете перестроечных надежд' }]
);
let w = vm.runInContext('premodWorkRename(0)', sandbox);
check('предложение создано', !!w);
check('дополнение верное', w && w.to === 'Письмо живым людям (в журнале выходило как На излете перестроечных надежд)', w && w.to);
check('откуда — каноническое название', w && w.from === 'Письмо живым людям');
check('галочка стоит (не сомнительное)', w && w.on === true);

// 2. нет pub_title — предложения нет
setup(
    [{ title: 'Письмо живым людям' }],
    [{ best_match: RYBAKOV_CARD, options: [RYBAKOV_CARD] }]
);
w = vm.runInContext('premodWorkRename(0)', sandbox);
check('без pub_title предложения нет', w === null);

// 3. карточка уже дополнена — повторно не предлагаем
setup(
    [{ title: 'X', pub_title: 'На излете перестроечных надежд' }],
    [{ best_match: FULL_CARD, options: [FULL_CARD] }]
);
w = vm.runInContext('premodWorkRename(0)', sandbox);
check('уже дополненная карточка не предлагается', w === null);

// 4. полная карточка есть среди вариантов — не предлагаем, но виден дубль
setup(
    [{ title: 'X', pub_title: 'На излете перестроечных надежд' }],
    [{ best_match: RYBAKOV_CARD, options: [RYBAKOV_CARD, FULL_CARD] }]
);
w = vm.runInContext('premodWorkRename(0)', sandbox);
check('при дубле предложения нет', w === null);
const dupe = vm.runInContext('premodPubDupe(0)', sandbox);
check('дубль показан на вид', dupe && dupe.value === '101');

// 5. кавычки важнее журнального дополнения (приоритет исправления брака)
setup(
    [{ title: 'X', pub_title: 'Заголовок' }],
    [{ best_match: { text: 'Автор. «"Прямые" кавычки», рассказ', value: '102', score: 1200 }, options: [] }]
);
w = vm.runInContext('premodWorkRename(0)', sandbox);
check('кавычки в приоритете', w && w.label === 'Заменить кавычки на ёлочки', w && w.label);

if (failures) { console.log('FAILURES: ' + failures); process.exit(1); }
console.log('all ok');
