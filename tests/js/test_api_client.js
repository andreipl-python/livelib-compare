// Node-based unit tests typed API client (mocked fetch/EventSource/document).
// Запускается из pytest через subprocess — см. tests/offline/test_api_client_js.py.
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

let failures = 0;
function check(name, condition, detail) {
    if (condition) {
        console.log('ok - ' + name);
    } else {
        failures++;
        console.log('FAIL - ' + name + (detail ? ': ' + detail : ''));
    }
}

// ── browser environment mocks ──
const calls = [];
let fetchBehavior = async () => ({
    ok: true,
    status: 200,
    headers: { get: () => 'application/json' },
    json: async () => ({ result: 'fine' }),
});

const sandbox = {
    window: {},
    document: {
        createElement: () => ({ style: {}, click() {}, removeMe: true }),
        body: { appendChild() {}, removeChild() {} },
    },
    EventSource: function (url) { this.url = url; },
    URLSearchParams: URLSearchParams,
    encodeURIComponent: encodeURIComponent,
    console: console,
};
sandbox.window = sandbox;
sandbox.fetch = async (url, init) => {
    calls.push({ url, init });
    return fetchBehavior(url, init);
};
vm.createContext(sandbox);

const source = fs.readFileSync(
    path.join(__dirname, '..', '..', 'Base', 'static', 'js', 'api-client.js'),
    'utf-8'
);
vm.runInContext(source, sandbox);

const LLC = sandbox.LLC;

async function main() {
    check('namespace создан', !!LLC && !!LLC.api, 'LLC.api отсутствует');
    check('ApiError экспортирован', typeof LLC.ApiError === 'function');

    // typed method вызывает правильный endpoint с правильным method/body
    calls.length = 0;
    const result = await LLC.api.parseEditions('http://x');
    check('parseEditions path', calls[0].url === '/parse', calls[0].url);
    check('parseEditions method', calls[0].init.method === 'POST');
    check('parseEditions body', JSON.parse(calls[0].init.body).url === 'http://x');
    check('parseEditions result', result.result === 'fine');

    // path params encode
    calls.length = 0;
    await LLC.api.loadSaved('../evil id');
    check('path param encoded', calls[0].url === '/saved/' + encodeURIComponent('../evil id'), calls[0].url);

    // DELETE method
    calls.length = 0;
    await LLC.api.deleteViz('42');
    check('deleteViz method', calls[0].init.method === 'DELETE', calls[0].init.method);
    check('deleteViz path', calls[0].url === '/viz/42');

    // rename payload
    calls.length = 0;
    await LLC.api.renameSaved('7', 'Новое имя');
    check('rename path', calls[0].url === '/saved/7/rename');
    check('rename body', JSON.parse(calls[0].init.body).name === 'Новое имя');

    // http error → ApiError с server message
    fetchBehavior = async () => ({
        ok: false,
        status: 400,
        headers: { get: () => 'application/json' },
        json: async () => ({ error: 'Укажите ссылку' }),
    });
    let caught = null;
    try {
        await LLC.api.parseEditions('');
    } catch (err) {
        caught = err;
    }
    check('http error брошен', !!caught, 'нет исключения');
    check('kind http', caught && caught.kind === 'http');
    check('status сохранён', caught && caught.status === 400);
    check('serverMessage из payload', caught && caught.serverMessage() === 'Укажите ссылку',
        caught && caught.serverMessage());

    // network error → kind network
    sandbox.fetch = async () => { throw new Error('connection refused'); };
    vm.runInContext('this.fetch = fetch', sandbox);
    caught = null;
    try {
        await LLC.api.getSettings();
    } catch (err) {
        caught = err;
    }
    check('network error kind', caught && caught.kind === 'network', caught && caught.kind);
    check('network status 0', caught && caught.status === 0);

    // восстановить fetch для остальных
    sandbox.fetch = async (url, init) => {
        calls.push({ url, init });
        return {
            ok: true, status: 200,
            headers: { get: () => 'application/json' },
            json: async () => ({}),
        };
    };

    // EventSource creation
    const stream = LLC.api.createTaskStream('task-1');
    check('stream url', stream.url === '/stream/task-1', stream.url);
    const streamResume = LLC.api.createTaskStream('task-1', '5');
    check('stream resume param', streamResume.url.indexOf('lastEventId=5') !== -1, streamResume.url);

    // diagnostics query params
    calls.length = 0;
    await LLC.api.diagnosticsEvents({ type: 'browser_error', limit: '10' });
    check('diagnostics query', calls[0].url.indexOf('type=browser_error') !== -1, calls[0].url);

    // все typed methods — функции
    const expected = [
        'funFact', 'getSettings', 'saveSettings', 'parseEditions', 'parseBooks',
        'parseAuthor', 'researchItems', 'taskResults', 'cancelTask', 'queueState',
        'createTaskStream', 'loadActiveContent', 'searchContent', 'fillContent',
        'copyContent', 'updateContentPreview', 'updateContent', 'normalizeContent',
        'listSaved', 'saveComparison', 'loadSaved', 'deleteSaved', 'renameSaved',
        'listViz', 'saveViz', 'loadViz', 'deleteViz', 'renameViz',
        'diagnosticsSummary', 'diagnosticsEvents', 'postDiagnosticsEvent',
        'downloadDiagnosticsExport', 'logsInfo', 'downloadLogs',
    ];
    const missing = expected.filter((name) => typeof LLC.api[name] !== 'function');
    check('все typed methods существуют', missing.length === 0, missing.join(','));

    console.log(failures === 0 ? 'ALL PASS' : failures + ' FAILURES');
    process.exit(failures === 0 ? 0 : 1);
}

main().catch((err) => {
    console.log('FAIL - unexpected: ' + err.message);
    process.exit(1);
});
