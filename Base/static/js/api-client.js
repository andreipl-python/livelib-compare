/*
 * Typed API client для backend endpoints LiveLib Compare (LLC-066).
 *
 * Централизует:
 * - fetch/JSON mechanics и обработку ошибок (network/http/validation);
 * - payload/response contracts всех endpoints в явном виде;
 * - формирование URLs с path params.
 *
 * Новые feature modules обязаны использовать только этот client (DoD).
 * Legacy bundle (app.js) мигрирует постепенно — прямые fetch там допустимы
 * до переноса соответствующих feature modules.
 *
 * Загружается ДО app.js; ES modules не используются для совместимости
 * с legacy bundle — namespace через window.LLC.
 */
window.LLC = window.LLC || {};

(function () {
    'use strict';

    /** Ошибка API: kind = 'network' | 'http'; payload — тело ответа, если JSON. */
    class ApiError extends Error {
        constructor(kind, message, status, payload) {
            super(message);
            this.name = 'ApiError';
            this.kind = kind;
            this.status = status || 0;
            this.payload = payload || null;
        }

        /** Сообщение сервера из стандартного error payload, если есть. */
        serverMessage() {
            if (this.payload && typeof this.payload.error === 'string') {
                return this.payload.error;
            }
            return this.message;
        }
    }

    /**
     * Базовый запрос. Возвращает parsed JSON.
     * Бросает ApiError: network (fetch reject) или http (status >= 400).
     */
    async function request(path, options) {
        const opts = options || {};
        const init = { method: opts.method || 'GET' };
        if (opts.body !== undefined) {
            init.headers = { 'Content-Type': 'application/json' };
            init.body = JSON.stringify(opts.body);
        }
        let response;
        try {
            response = await fetch(path, init);
        } catch (networkError) {
            throw new ApiError('network', 'Сеть недоступна: ' + networkError.message, 0, null);
        }
        let payload = null;
        const contentType = response.headers.get('Content-Type') || '';
        if (contentType.indexOf('application/json') !== -1) {
            try {
                payload = await response.json();
            } catch (parseError) {
                throw new ApiError('http', 'Невалидный JSON в ответе сервера', response.status, null);
            }
        }
        if (!response.ok) {
            const message = (payload && payload.error) || ('HTTP ' + response.status);
            throw new ApiError('http', message, response.status, payload);
        }
        return payload;
    }

    function encode(value) {
        return encodeURIComponent(value);
    }

    /** Скачивание attachment endpoints через скрытый anchor (browser navigation). */
    function download(path) {
        const anchor = document.createElement('a');
        anchor.href = path;
        anchor.style.display = 'none';
        document.body.appendChild(anchor);
        anchor.click();
        document.body.removeChild(anchor);
    }

    LLC.ApiError = ApiError;
    LLC.apiRequest = request;

    /*
     * Typed methods — по одному на endpoint из docs/api_contracts.json.
     * Имена в camelCase; path params передаются аргументами.
     */
    LLC.api = {
        // ── misc ──
        funFact() {
            return request('/api/fun-fact');
        },

        // ── settings ──
        getSettings() {
            return request('/settings');
        },
        saveSettings(body) {
            return request('/settings', { method: 'POST', body: body });
        },

        // ── update ──
        updateStatus() {
            return request('/api/update/status');
        },
        updateCheck() {
            return request('/api/update/check', { method: 'POST' });
        },
        updateDownload() {
            return request('/api/update/download', { method: 'POST' });
        },
        updateApply() {
            return request('/api/update/apply', { method: 'POST' });
        },
        openExternal(url) {
            return request('/api/open-external', { method: 'POST', body: { url: url } });
        },

        // ── parsing tasks ──
        parseEditions(url) {
            return request('/parse', { method: 'POST', body: { url: url } });
        },
        parseBooks(urls) {
            return request('/parse_books', { method: 'POST', body: { urls: urls } });
        },
        parseAuthor(body) {
            return request('/parse_author', { method: 'POST', body: body });
        },
        seriesIndex(body) {
            return request('/series_index', { method: 'POST', body: body });
        },
        seriesIndexes() {
            return request('/series_indexes');
        },
        seriesIndexLoad(seriesId) {
            return request('/series_index/' + encodeURIComponent(seriesId));
        },
        researchItems(body) {
            return request('/research_items', { method: 'POST', body: body });
        },

        // ── task lifecycle ──
        taskResults(taskId) {
            return request('/results/' + encode(taskId));
        },
        cancelTask(taskId) {
            return request('/cancel/' + encode(taskId), { method: 'POST' });
        },
        queueState() {
            return request('/queue/state');
        },
        /**
         * SSE stream задачи. Возвращает EventSource; закрытие — вызовом close().
         * withCredentials/lastEventId управляются caller'ом через handlers.
         */
        createTaskStream(taskId, lastEventId) {
            let url = '/stream/' + encode(taskId);
            if (lastEventId) {
                url += '?lastEventId=' + encode(lastEventId);
            }
            return new EventSource(url);
        },

        // ── content workflows ──
        loadActiveContent(body) {
            return request('/load_active_content', { method: 'POST', body: body });
        },
        searchContent(body) {
            return request('/search_content', { method: 'POST', body: body });
        },
        fillContent(body) {
            return request('/fill_content', { method: 'POST', body: body });
        },
        fillContentPreview(body) {
            return request('/fill_content_preview', { method: 'POST', body: body });
        },
        copyContent(body) {
            return request('/copy_content', { method: 'POST', body: body });
        },
        updateContentPreview(body) {
            return request('/update_content_preview', { method: 'POST', body: body });
        },
        updateContent(body) {
            return request('/update_content', { method: 'POST', body: body });
        },
        normalizeContent(body) {
            return request('/normalize_content', { method: 'POST', body: body });
        },
        // ── импорт содержания из расширения fantlab ──
        importContentPending() {
            return request('/api/import_content/pending', { method: 'GET' });
        },
        importContentTake() {
            return request('/api/import_content/pending', { method: 'POST' });
        },
        createBook(body) {
            return request('/api/create_book', { method: 'POST', body: body });
        },
        contentSnapshots(body) {
            return request('/content_snapshots', { method: 'POST', body: body });
        },
        snapshotItems(body) {
            return request('/snapshot_items', { method: 'POST', body: body });
        },

        // ── saved comparisons ──
        listSaved() {
            return request('/saved');
        },
        saveComparison(body) {
            return request('/save', { method: 'POST', body: body });
        },
        loadSaved(saveId) {
            return request('/saved/' + encode(saveId));
        },
        deleteSaved(saveId) {
            return request('/saved/' + encode(saveId), { method: 'DELETE' });
        },
        renameSaved(saveId, name) {
            return request('/saved/' + encode(saveId) + '/rename', {
                method: 'POST',
                body: { name: name },
            });
        },

        // ── visualizations ──
        listViz() {
            return request('/viz/list');
        },
        saveViz(body) {
            return request('/viz/save', { method: 'POST', body: body });
        },
        loadViz(saveId) {
            return request('/viz/' + encode(saveId));
        },
        deleteViz(saveId) {
            return request('/viz/' + encode(saveId), { method: 'DELETE' });
        },
        renameViz(saveId, name) {
            return request('/viz/' + encode(saveId) + '/rename', {
                method: 'POST',
                body: { name: name },
            });
        },

        // ── diagnostics ──
        diagnosticsSummary() {
            return request('/diagnostics/summary');
        },
        diagnosticsEvents(params) {
            const query = params ? '?' + new URLSearchParams(params).toString() : '';
            return request('/diagnostics/events' + query);
        },
        postDiagnosticsEvent(body) {
            return request('/diagnostics/events', { method: 'POST', body: body });
        },
        downloadDiagnosticsExport() {
            download('/diagnostics/export');
        },

        // ── logs ──
        logsInfo() {
            return request('/logs/info');
        },
        downloadLogs() {
            download('/logs/download');
        },
    };
})();
