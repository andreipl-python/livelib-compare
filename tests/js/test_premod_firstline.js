// Ф5 (2.1.2027): стихотворение без названия — источник пишет первую строку
// в кавычках с многоточием «Вероятно, в жизни предыдущей...» — голая карточка
// на LiveLib дополняется до канонической формы: ёлочки + многоточие.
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
vm.runInContext('var contentNormalizedItems=[];', sandbox);

function setup(items, results) {
    vm.runInContext(
        'contentNormalizedItems=' + JSON.stringify(items) + ';' +
        'premodSearchResults.length=0;premodSearchResults.push(...' + JSON.stringify(results) + ')',
        sandbox
    );
}

const SRC = '«Вероятно, в жизни предыдущей...»';
const BARE = { text: 'Гумилёв. «Вероятно, в жизни предыдущей», стихотворение', value: '1002509820', score: 1200 };
// в выдаче поиска название заворачивается в ёлочки — у канонической карточки они удваиваются
const CANONICAL = { text: 'Гумилёв. ««Вероятно, в жизни предыдущей...»», стихотворение', value: '100', score: 1200 };

// 1. голая карточка — предлагается каноническая форма (случай пользователя)
setup(
    [{ title: SRC }],
    [{ best_match: BARE, options: [BARE] }]
);
let w = vm.runInContext('premodWorkRename(0)', sandbox);
check('предложение создано', !!w);
check('цель — ёлочки с многоточием', w && w.to === '«Вероятно, в жизни предыдущей...»', w && w.to);
check('откуда — голая строка', w && w.from === 'Вероятно, в жизни предыдущей');
check('галочка стоит', w && w.on === true);

// 2. карточка уже в канонической форме — не предлагаем
setup(
    [{ title: SRC }],
    [{ best_match: CANONICAL, options: [CANONICAL] }]
);
w = vm.runInContext('premodWorkRename(0)', sandbox);
check('каноническая карточка не предлагается', w === null);

// 3. источник — обычное название без многоточия — правило молчит
setup(
    [{ title: '«Капитаны»' }],
    [{ best_match: { text: 'Гумилёв. «Капитаны», поэма', value: '9', score: 1200 }, options: [] }]
);
w = vm.runInContext('premodWorkRename(0)', sandbox);
check('просто кавычки без многоточия — не первая строка', w === null);

// 4. источник не в кавычках — правило молчит
setup(
    [{ title: 'Вероятно, в жизни предыдущей...' }],
    [{ best_match: BARE, options: [BARE] }]
);
w = vm.runInContext('premodWorkRename(0)', sandbox);
check('без кавычек в источнике — не срабатывает', w === null);

// 5. карточка другого текста — не трогаем
setup(
    [{ title: SRC }],
    [{ best_match: { text: 'Гумилёв. «Совсем другая строка», стихотворение', value: '5', score: 1200 }, options: [] }]
);
w = vm.runInContext('premodWorkRename(0)', sandbox);
check('чужая строка не переименовывается', w === null);

// 6. прямые кавычки в карточке — обслуживает Ф2, дублирования нет
setup(
    [{ title: SRC }],
    [{ best_match: { text: 'Гумилёв. «"Вероятно, в жизни предыдущей..."», стихотворение', value: '7', score: 1200 }, options: [] }]
);
w = vm.runInContext('premodWorkRename(0)', sandbox);
check('прямые кавычки чинит Ф2', w && w.label === 'Заменить кавычки на ёлочки', w && w.label);
check('результат Ф2 совпадает с канонической формой', w && w.to === '«Вероятно, в жизни предыдущей...»', w && w.to);

// 7. многоточие одним знаком … — тоже первая строка
setup(
    [{ title: '«Вероятно, в жизни предыдущей…»' }],
    [{ best_match: BARE, options: [BARE] }]
);
w = vm.runInContext('premodWorkRename(0)', sandbox);
check('односимвольное многоточие распознаётся', w && w.to === '«Вероятно, в жизни предыдущей...»', w && w.to);

if (failures) { console.log('FAILURES: ' + failures); process.exit(1); }
console.log('all ok');
