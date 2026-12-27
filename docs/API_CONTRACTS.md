# API Contracts Inventory

Документ является фактическим baseline текущего поведения API. Он не означает, что все контракты являются желаемыми или безопасными. Machine-readable версия: `docs/api_contracts.json`; regression test: `tests/offline/test_api_contracts_inventory.py`. Детальный baseline local persistence files/failure modes находится в `docs/PERSISTENCE_CONTRACTS.md` и `tests/offline/test_persistence_baseline.py`.

## Endpoint inventory

| Method | Path | Kind | Request JSON keys | Success keys | Frontend callers | Task type |
|---|---|---|---|---|---|---|
| GET | `/` | html | — | rendered templates/index.html with version | `initial browser navigation` | `—` |
| GET | `/settings` | json | — | `livelib_login`, `livelib_password`, `telegram_chat_id`, `telegram_bot_token`, `livelib_password_masked` | `openSettings` | `—` |
| POST | `/settings` | json | `livelib_login`, `livelib_password`, `telegram_chat_id` | `ok` | `saveSettings` | `—` |
| POST | `/parse` | json | `url` | `task_id` | `startParsing`, `refreshSaved`, `refreshResults` | `parse_edition` |
| POST | `/parse_books` | json | `urls` | `task_id` | `startBooksParsing`, `refreshSaved`, `refreshResults` | `parse_books` |
| POST | `/parse_author` | json | `url` | `task_id` | `startAuthorParsing` | `parse_author` |
| POST | `/normalize_content` | json | `text` | `items` | `normalizeContent` | `—` |
| POST | `/fill_content` | json | `url`, `items`, `premod_results` | `task_id` | `confirmPremodFill`, `confirmContentFill` | `fill_content` |
| POST | `/search_content` | json | `url`, `items` | `task_id` | `startContentSearch` | `search_content` |
| POST | `/research_items` | json | `book_url`, `items` | `task_id` | `_doResearch`, `_doEditResearch` | `research_items` |
| POST | `/load_active_content` | json | `url` | `task_id` | `loadActiveContent` | `load_content` |
| POST | `/update_content` | json | `url`, `items`, `premod_results` | `task_id` | `confirmEditContent` | `update_content` |
| POST | `/copy_content` | json | `source_url`, `target_url` | `task_id` | `startCopyContent` | `copy_content` |
| GET | `/stream/<task_id>` | sse | — | plain strings; terminal sentinel __DONE__ | `startStream` | `—` |
| POST | `/cancel/<task_id>` | json | — | `ok` | `stopParsing` | `—` |
| GET | `/results/<task_id>` | json | — | mutable task result dict; schema depends on task_type | `startStream`, `loadResults`, `loadSearchResults`, `loadEditContentResults`, `loadVizResults` | `—` |
| GET | `/api/fun-fact` | json | — | `icon`, `text` | `fetchFunFact` | `—` |
| GET | `/saved` | json | — | array of saved_result_list_item | `loadSavedList` | `—` |
| POST | `/save` | json | `id`, `name`, `url`, `mode`, `editions` | `id`, `updated_at` | `loadResults`, `confirmSave` | `—` |
| POST | `/saved/<save_id>/rename` | json | `name` | `ok` | `submitRename` | `—` |
| GET | `/saved/<save_id>` | json | — | saved_result_record | `loadSaved` | `—` |
| DELETE | `/saved/<save_id>` | json | — | `ok` | `deleteSaved` | `—` |
| GET | `/viz/list` | json | — | array of viz_list_item | `loadSavedList` | `—` |
| POST | `/viz/save` | json | `id`, `name`, `author_name`, `source_url`, `books` | `id`, `updated_at` | `vizConfirmSave` | `—` |
| GET | `/viz/<save_id>` | json | — | viz_record | `loadVizSaved` | `—` |
| DELETE | `/viz/<save_id>` | json | — | `ok` | `deleteVizSaved` | `—` |
| POST | `/viz/<save_id>/rename` | json | `name` | `ok` | — | `—` |
| POST | `/diagnostics/events` | json | `type`, `operation`, `stage`, `result`, `duration_ms`, `error_category`, `message`, `task_id`, `context` | `ok`, `id`, `timestamp` | — | `—` |
| GET | `/diagnostics/events` | json | — | `events`, `count`, `stats` | — | `—` |
| GET | `/diagnostics/summary` | json | — | `schema_version`, `generated_at`, `state`, `state_reason`, `events_analyzed`, `total_events`, `events_truncated`, `latest_event_at`, `latest_problem_at`, `counts`, `top_problems`, `recent_problems`, `stats` | — | `—` |
| GET | `/diagnostics/export` | file | — | application/json attachment diagnostic_export_bundle | — | `—` |
| GET | `/logs/info` | json | — | `path`, `size_bytes` | `openSettings` | `—` |
| GET | `/logs/download` | file | — | text/plain attachment combined logs | `downloadLogs` | `—` |

## Task result keys

| Task type | Starter endpoint | Worker | Result keys | Notes |
|---|---|---|---|---|
| `parse_edition` | `POST /parse` | `parsers.run_parser` | `editions`, `page_title` | — |
| `parse_books` | `POST /parse_books` | `parsers.run_books_parser` | `editions`, `page_title` | — |
| `parse_author` | `POST /parse_author` | `parsers.run_author_parser` | `books`, `author_name`, `source_url` | — |
| `fill_content` | `POST /fill_content` | `content_editor.run_content_filler` | `added_works`, `added_text`, `skipped`, `failed`, `merge_report`, `execution_report_path`, `fill_report` | fill_report есть при любом исходе. merge_report exists only in Smart Merge path. Direct filling and copy-with-clear paths omit it. |
| `search_content` | `POST /search_content` | `content_editor.run_content_search` | `search_results`, `book_authors`, `book_title` | book_title — h1 страницы книги для ссылки в премодерации (23.12.2026) |
| `load_content` | `POST /load_active_content` | `content_editor.run_load_content` | `items` | — |
| `update_content` | `POST /update_content` | `content_editor.run_update_content` | `execution_report_path`, `fill_report` | LLC-057: execution report (snapshot+фактические результаты delete/add/reorder) персистится в `%LOCALAPPDATA%/LiveLibCompare/content_snapshots/`; partial report пишется и при cancellation/error. |
| `copy_content` | `POST /copy_content` | `livelib_compare.application.copy_content.CopyContentOrchestrator` (legacy wiring в `content_editor.run_copy_content`) | `added_works`, `added_text`, `skipped`, `failed`, `execution_report_path`, `fill_report` | **DESTRUCTIVE:** заполнение target выполняется с `clear_existing=True` — существующее содержание книги-получателя полностью удаляется перед добавлением пунктов источника. Smart Merge bypassed, merge_report не формируется. Оркестрация разделена на порты чтения источника/заполнения target (LLC-054); пересмотр destructive semantics (preview/подтверждение) — отдельная задача. |

## Shared shapes

### `error_response`

Keys: `error` (string)

- HTTP status is endpoint-specific and not uniform.

### `task_start_response`

Keys: `task_id` (string milliseconds timestamp)

- Successful background-task endpoints return only task_id.

### `edition_item`

Keys: `url` (string), `title` (string), `year` (string), `isbn` (string), `publisher` (string), `label` (string), `contents` (array of strings), `cover` (string URL or empty), `status` (same|different|empty), `group_key` (string)

- status/group_key are written by backend classify_editions(), but frontend mostly regroups client-side.

### `author_book_item`

Keys: `url` (string), `title` (string), `year` (string), `publisher` (string), `cover` (string URL or empty), `authors` (array of strings), `is_volume` (boolean), `is_anthology` (boolean), `is_collection` (boolean)


### `normalized_content_item`

Keys: `original` (string), `author` (string), `title` (string), `search_title` (string), `score_title` (string), `search_alt` (string), `translator` (string), `is_separator` (boolean)

- normalize_content_list() currently always sets is_separator=false.

### `content_input_item`

Keys: `original` (string), `author` (string), `title` (string), `search_title` (string), `score_title` (string), `search_alt` (string), `translator` (string), `is_separator` (boolean), `is_text` (boolean), `is_work` (boolean), `work_id` (string), `pages` (string), `full_text` (string), `_premod_value` (string), `_premod_text` (string), `_force_text` (boolean)

- Backend also accepts plain strings in several workflows; dict keys are optional and read with defaults.
- _premod_* and _force_text are internal merged fields created by /update_content route or expected by content execution logic.

### `search_option`

Keys: `text` (string), `value` (string work id), `score` (number)


### `search_result_item`

Keys: `idx` (number zero-based), `search_title` (string), `is_separator` (boolean), `is_text` (boolean, optional), `options` (array of search_option, max 5), `best_match` (search_option|null), `searched` (boolean)

- is_text is present for skipped non-work rows in search_content, but absent in normal searched rows. Frontend may add is_work/work_id locally.

### `loaded_content_item`

Keys: `search_title` (string), `title` (string), `is_separator` (boolean), `is_work` (boolean), `author` (string), `translator` (string), `work_id` (string), `full_text` (string), `pages` (string, optional), `score_title` (string), `original` (string), `is_text` (boolean, conditional)

- parse_source_content() emits pages only for the JS DOM extraction path; BeautifulSoup fallback omits pages. run_load_content() then adds score_title/original/defaults and may add is_text.

### `fill_report`

Итоговый отчёт для интерфейса: фактический результат каждой строки, сверенный с сайтом (`application/fill_report.py`). Поля и значения — в `api_contracts.json`. `merge_report` ниже описывает решения плана и на экране больше не показывается.

### `merge_report`

Keys: `rows` (array of merge_report_row), `kept` (number), `replaced` (number), `added` (number), `extra` (number)

- Present only when Smart Merge path runs because target content already exists.

### `merge_report_row`

Keys: `original` (string), `site_title` (string), `action` (keep|replace|add|extra), `is_separator` (boolean), `is_text` (boolean), `pages` (string)


### `saved_result_record`

Keys: `id` (string), `name` (string), `url` (string), `mode` (editions|books|string), `editions` (array of edition_item), `created_at` (YYYY-MM-DD HH:MM:SS), `updated_at` (YYYY-MM-DD HH:MM:SS)


### `saved_result_list_item`

Keys: `id` (string), `name` (string), `url` (string), `mode` (string), `edition_count` (number), `created_at` (string), `updated_at` (string)


### `viz_record`

Keys: `id` (string), `name` (string), `author_name` (string), `source_url` (string), `books` (array of author_book_item), `created_at` (YYYY-MM-DD HH:MM:SS), `updated_at` (YYYY-MM-DD HH:MM:SS)


### `viz_list_item`

Keys: `id` (string), `name` (string), `author_name` (string), `source_url` (string), `book_count` (number), `created_at` (string), `updated_at` (string)


### `research_result_value`

Keys: `options` (array of search_option, max 5), `best_match` (search_option|null)


### `diagnostic_event`

Keys: `schema_version` (number, currently 1), `id` (string hex), `timestamp` (UTC ISO 8601 `Z`), `type` (string), `operation` (string, optional), `stage` (string, optional), `result` (string, optional), `duration_ms` (non-negative number, optional), `error_category` (string, optional), `message` (string, optional), `task_id` (string, optional), `context` (JSON object), `app_version` (string), `python_version` (string), `platform` (string), `playwright_version` (string)

- `schema_version`, `id`, `timestamp` и technical versions генерируются backend; caller-controlled `id`, `timestamp`, `schema_version` и unknown top-level fields отклоняются.
- `type` обязателен и должен быть lowercase snake/dot/dash alphanumeric, максимум 80 символов.
- `context` ограничен 4096 serialized bytes; serialized event целиком ограничен 8192 bytes.
- Все diagnostics payloads перед validation/write проходят centralized sanitizer `Base/diagnostics_sanitizer.py`. Secret-like structured keys сохраняются как индикатор наличия поля, но их значения заменяются на `<redacted>`; boolean/None technical flags могут сохраняться.
- В string values/raw artifacts redact выполняется для password/token/api-key/session assignments, serialized settings, Authorization headers (с сохранением схемы Bearer/Basic), Cookie/Set-Cookie values, URL credentials, Telegram bot tokens, JWT и password input values. Technical selectors/error details без explicit secret values не должны удаляться.
- `GET /diagnostics/events` повторно sanitizes прочитанные events, чтобы старые или вручную изменённые JSONL rows не раскрывали секреты через API.

### `diagnostic_events_response`

Keys: `events` (array of diagnostic_event, newest first), `count` (number), `stats` (object)

`stats` keys: `scanned_lines` (number), `corrupted_lines` (number), `file_count` (number), `total_bytes` (number)

- `GET /diagnostics/events` поддерживает query params `limit` (integer 1..1000, default 100) и `type` (exact event type filter).
- Corrupted JSONL lines пропускаются и учитываются в `stats.corrupted_lines`.
- Filesystem write failure в `POST /diagnostics/events` возвращает HTTP 500 JSON error; если частичная строка всё же оказалась в файле после OS/write failure или crash, reader считает её corrupted.
- Все diagnostics endpoints сейчас backend-only и не имеют frontend caller.

### `diagnostic_summary`

Keys: `schema_version` (number, currently 1), `generated_at` (UTC ISO 8601 `Z`), `state` (empty|ok|issues_detected), `state_reason` (string), `events_analyzed` (number), `total_events` (number), `events_truncated` (boolean), `latest_event_at` (UTC timestamp|null), `latest_problem_at` (UTC timestamp|null), `counts` (object), `top_problems` (array, max 10), `recent_problems` (array, max 10), `stats` (object)

- `GET /diagnostics/summary` не принимает query params и анализирует до 1000 newest valid events, одновременно используя scan stats по retained JSONL files.
- `state` выводится только из persisted diagnostics events и не является realtime health-check: `empty` — событий нет, `ok` — проблемные события не обнаружены, `issues_detected` — есть problem events или corrupted lines.
- Problem classification heuristic: explicit `error_category`, result `failure|failed|error|timeout|unknown|blocked` или problem marker в event type.
- `counts` содержит `problem_events` и top-count objects `by_type`, `by_operation`, `by_result`, `by_error_category` (max 10 values each, count descending then key ascending).
- `top_problems` groups problems by `type`/`operation`/`stage`/`error_category` and exposes `count`, `last_seen`, `latest_message`; groups sorted by count descending, then last_seen descending, then type ascending.
- `recent_problems` contains compact event objects with diagnostics fields when present; generated technical versions are omitted.

### `diagnostic_export_bundle`

Keys: `schema_version` (number, currently 1), `kind` (fixed `livelib-diagnostics-export`), `generated_at` (UTC ISO 8601 `Z`), `summary` (diagnostic_summary), `events` (array of diagnostic_event, newest first), `stats` (object)

- `GET /diagnostics/export` поддерживает query param `limit` (integer 1..1000, default 1000); invalid values return HTTP 400.
- Success response — `application/json; charset=utf-8` attachment `livelib-diagnostics-YYYYMMDD-HHMMSS.json` с newline-terminated pretty JSON.
- В отличие от `recent_problems` в summary, поле `events` содержит полные diagnostic_event objects, включая generated technical versions, ограниченные query param `limit`.
- Весь bundle повторно проходит centralized sanitizer непосредственно перед export, чтобы legacy/manually written rows не раскрывали секреты.
- Backend read/export failure возвращает HTTP 500 JSON error.

## `GET /queue/state`

Backend-only endpoint состояния browser queue (для будущего frontend):

- `active`: `{task_id, type, status, cancel_requested}` или `null`;
- `queued`: array `{task_id, type, status, cancel_requested, position}` — positions 1..N в FIFO порядке;
- `counts`: `{active: 0|1, queued: int}`.

Одновременно активна не более одной browser-heavy задачи (LLC-028/029). Без sensitive данных — только ids/types/statuses. Очередь in-memory: после restart состояние честно пустое, interrupted истории не существует. Запрос отмены (`POST /cancel/<task_id>`) отражается флагом `cancel_requested` до фактической остановки worker.

## SSE contract

- Endpoint: `GET /stream/<task_id>`
- Format: `text/event-stream`; каждое событие передаётся как `id: <seq>` + `data: <line>` строки (multi-line сообщения разбиваются по SSE spec). `id` обрабатывается браузерным EventSource прозрачно и в `onmessage` не попадает.
- Heartbeat: при молчании дольше ~15 секунд сервер отправляет SSE comment `:hb`, который EventSource игнорирует; long captcha/manual waits больше не завершаются ошибочным timeout. Legacy `[timeout]` pseudo-message удалён.
- Reconnect semantics: при автоматическом reconnect браузер передаёт `Last-Event-ID`; сервер replay'ит только события с `seq` большим курсора — без дублей и потерь. Authoritative source — per-task events history (cap 1000), а не shared queue consumption.
- Terminal: перед legacy sentinel `__DONE__` отправляется forward-compatible named event `terminal` с JSON `{"status": ...}` (текущий frontend его игнорирует, т.к. слушает только unnamed events).
- Frontend treats __DONE__ as completion and then loads /results/<task_id>.
- Log lines are plain strings; there is no structured event type or progress schema. Progress is parsed by frontend from strings matching [N/M].
- Chromium runtime пока использует временный adapter в этот plain-string contract: этапы установки, проценты загрузки с throttling, сообщения о повторных попытках и понятные объяснения ошибок отправляются в тот же SSE/task log. Это не является стабильным structured progress API; такой API появится только вместе с TaskManager и миграцией frontend.

## Зафиксированные расхождения и риски текущего baseline

- **GET /settings:** Raw livelib_password is returned to the client; this is a known security problem, not a desired contract.
- **POST /settings:** Password-mask comparison reads current['livelib_password_masked'], but that field is transient and normally absent from persisted settings, so a mask can be saved as a real password.
- **POST /parse:** Backend validates only that URL contains 'livelib.ru'; unlike frontend, it does not require /editions/.
- **POST /fill_content:** Frontend sends premod_results, but start_fill_content does not read or forward it; premoderation choices are not actually used by this endpoint.
- **POST /research_items:** Validation failures return HTTP 200 with an error field rather than a non-200 status. Since LLC-049 the endpoint is asynchronous: success returns `task_id`, and the logical result (`research_results` mapping string idx to `{options, best_match}`) is polled via `/results/<task_id>`.
- **POST /update_content:** run_update_content writes no result keys, so /results/<task_id> is empty for this task type; frontend currently relies mainly on SSE text.
- **GET /stream/<task_id>:** Missing task returns plain text 404 rather than JSON.
- **POST /cancel/<task_id>:** Returns ok=true even when task_id does not exist.
- **POST /save:** Client-controlled id is directly used in filename construction; path traversal validation is absent.
- **POST /saved/<save_id>/rename:** save_id is directly used in filename construction; path traversal validation is absent.
- **GET /saved/<save_id>:** save_id is directly used in filename construction; path traversal validation is absent.
- **DELETE /saved/<save_id>:** save_id is directly used in filename construction; path traversal validation is absent.
- **POST /viz/save:** Client-controlled id is directly used in filename construction; path traversal validation is absent.
- **GET /viz/<save_id>:** save_id is directly used in filename construction; path traversal validation is absent.
- **DELETE /viz/<save_id>:** save_id is directly used in filename construction; path traversal validation is absent.
- **POST /viz/<save_id>/rename:** Endpoint is implemented in backend but has no current frontend caller.
- **POST /viz/<save_id>/rename:** save_id is directly used in filename construction; path traversal validation is absent.
- **GET /logs/download:** temporary export file is created with delete=False and is not cleaned up after the response.

Эти пункты не исправлялись в рамках LLC-003; temp export behavior дополнительно зафиксирован executable baseline в LLC-008 и вынесен в LLC-089. Остальные пункты являются входными данными для последующих задач refactoring/security/persistence.
