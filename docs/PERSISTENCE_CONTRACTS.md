# Persistence Contracts and Failure Modes
## Безопасность и versioning (LLC-062/063)

- Все JSON writes идут через shared atomic writer
  (`livelib_compare/infrastructure/json_store.py`): tmp file + `os.replace` + fsync;
  interrupted write никогда не создаёт truncated JSON; Windows locking — retry
  transient `PermissionError` (антивирус/OneDrive).
- `save_id` валидируется whitelist `^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$` во всех
  saved/viz операциях — path traversal невозможен.
- Records содержат `schema_version` (текущая: 1). При чтении применяются
  backward-compatible migrations; legacy файлы без версии читаются полностью;
  файлы более новой версии читаются forward-tolerant как есть.


Документ фиксирует **фактическое текущее поведение** local persistence LiveLib Compare. Это baseline для будущих atomic writes, validation и migrations; он не означает, что описанные failure modes являются желаемыми или безопасными.

Executable baseline: `tests/offline/test_persistence_baseline.py`. API-level shapes также описаны в `docs/API_CONTRACTS.md` и `docs/api_contracts.json`.

## 1. Общая модель persistence

В проекте нет БД, schema versioning или migrations. Основное локальное состояние хранится в `%LOCALAPPDATA%/LiveLibCompare`; bundled browser cache дополнительно находится в `%LOCALAPPDATA%/ms-playwright`:

| Данные | Расположение | Формат |
|---|---|---|
| saved comparisons | `saved/<save_id>.json` | JSON object |
| visualizations | `viz/<save_id>.json` | JSON object |
| settings | `settings.json` | JSON object |
| logs | `logs/livelib_compare.log[.1/.2]` | plain text UTF-8 |
| browser runtime manifest | `%LOCALAPPDATA%/ms-playwright/livelib-runtime-manifest.json` | informational JSON artifact |

Общие свойства:

- timestamps — naive local strings `YYYY-MM-DD HH:MM:SS`, без timezone;
- JSON writes выполняются прямым `open(..., "w")` + `json.dump`, без temp file/rename atomic protocol;
- crash или serialization error во время записи может оставить truncated/partial JSON;
- schema не валидируется; типы и обязательные поля не enforce;
- `save_id` попадает в path без sanitization; относительный id может выйти за пределы целевого каталога;
- delete missing files считается успешной/no-op операцией;
- frontend-only `localStorage` (`llc-favs`, `llc-history`, `llc-theme`) не является backend persistence и здесь не описывается.

## 2. Saved comparisons

### Canonical record

`Base/storage.py::save_result()` создаёт JSON object со следующими полями:

| Key | Текущее поведение |
|---|---|
| `id` | `body["id"]` или millisecond timestamp string; тип не валидируется |
| `name` | stripped `body["name"]`; при пустом значении наследуется старое имя |
| `url` | `body["url"]`; при пустом значении наследуется старое значение |
| `mode` | `body["mode"]`; при пустом значении наследуется старое или `editions` |
| `editions` | `body["editions"]`; при пустом/falsy значении наследуется старое значение |
| `created_at` | сохраняется из старого valid record; иначе текущее время |
| `updated_at` | всегда текущее local time |

Канонической schema validation нет. Например, truthy non-list `editions` будет записан как есть.

### List metadata

`list_saved()` читает все `*.json` в `saved/` и возвращает metadata:

- `id` — обязательное поле; при отсутствии запись пропускается;
- `name`, `url` — default `""`;
- `mode` — default `"editions"`;
- `edition_count` — `len(editions)` без проверки, что `editions` является list; строка даст количество символов;
- `created_at`, `updated_at` — default `""`.

Сортировка — descending lexicographic string sort по `updated_at`, без parsing timestamps.

### Update semantics

- При повторном save existing valid JSON используется как fallback.
- Нельзя очистить `name`, `url`, `mode` или `editions` через пустые значения: они наследуют старые значения.
- `save_result()` reconstructs canonical record и поэтому удаляет unknown keys старого файла.
- `rename_saved()` загружает и перезаписывает весь object, поэтому unknown keys сохраняются.
- Rename меняет только `name` и `updated_at`.

### Failure modes

- Если каталог `saved/` отсутствует, `list_saved()` и save path выбрасывают `FileNotFoundError`; каталог не создаётся в `save_result()`.
- Повреждённые/non-object/missing-id JSON files в `list_saved()` silently пропускаются.
- `load_saved()` при отсутствии файла возвращает `None`, но повреждённый JSON выбрасывает `JSONDecodeError`; через API это становится generic HTTP 500 HTML, а не JSON error.
- `rename_saved()` при отсутствии файла возвращает `False`, но повреждённый JSON выбрасывает `JSONDecodeError`.
- Если existing JSON повреждён, `save_result()` не использует его как fallback. При пустых данных возвращается ошибка `Нет данных для сохранения`; при непустых данных файл перезаписывается новым canonical record с новым `created_at`.
- Ошибка JSON serialization во время записи оставляет partially written corrupt file.
- Запись не атомарна.
- `delete_saved()` молча успешна для missing file.
- Relative `save_id` вида `../name` может записать файл вне `saved/`.

## 3. Visualizations

### Canonical record

`save_viz()` создаёт JSON object:

| Key | Текущее поведение |
|---|---|
| `id` | `body["id"]` или millisecond timestamp string; тип не валидируется |
| `name` | stripped `body["name"]`; при пустом значении наследуется старое имя |
| `author_name` | `body["author_name"]`; при пустом значении наследуется старое значение |
| `source_url` | `body["source_url"]`; при пустом значении наследуется старое значение |
| `books` | `body["books"]`; при пустом/falsy значении наследуется старое значение |
| `created_at` | сохраняется из старого valid record; иначе текущее время |
| `updated_at` | всегда текущее local time |

### List metadata

`list_viz()` возвращает:

- `id` — обязательное поле; при отсутствии запись пропускается;
- `name`, `author_name`, `source_url` — default `""`;
- `book_count` — `len(books)` без validation; строка даст количество символов;
- `created_at`, `updated_at` — default `""`.

Сортировка также descending lexicographic по `updated_at`.

### Failure modes

Семантика аналогична saved comparisons:

- missing `viz/` вызывает `FileNotFoundError`;
- invalid files silently пропускаются в list;
- corrupt `load_viz()`/`rename_viz()` выбрасывают `JSONDecodeError`; API возвращает generic HTTP 500 HTML;
- missing load возвращает `None` и через API HTTP 404;
- corrupt existing JSON не используется как fallback, но может быть перезаписан непустым save;
- serialization error оставляет partial corrupt file;
- writes не атомарны;
- unknown keys удаляются save, но сохраняются rename;
- missing delete — silent no-op с HTTP 200 `{ok: true}`;
- relative `save_id` может выйти за пределы `viz/`.

## 4. Settings

> **LLC-059/060 обновление:** settings читаются/пишутся только через `livelib_compare.application.settings_service.SettingsService` (schema validation, atomic tmp+replace write, tolerant corrupt→defaults). `livelib_password` хранится **зашифрованным через Windows DPAPI** (user-scope, crypt32 via ctypes — работает в PyInstaller EXE): файл содержит `dpapi:<base64>` blob, plaintext не персистится; legacy plaintext читается transparently и шифруется при следующем save. На non-Windows — `plain:` marker fallback (явный контракт). API `/settings` никогда не возвращает raw password — только fixed sentinel `********` и флаг `livelib_password_set`; маска или пустая строка при POST не изменяют сохранённый пароль (legacy empty semantics), маска никогда не становится credential.

### Defaults и merge semantics

`Base/config.py::load_settings()` всегда начинает с defaults:

| Key | Default |
|---|---|
| `livelib_login` | `""` |
| `livelib_password` | `""` |
| `telegram_chat_id` | `""` |
| `telegram_bot_token` | hard-coded fallback token из `config.py`; значение здесь намеренно не приводится |

Если файл существует и читается как JSON, `defaults.update(data)` применяет его поверх defaults:

- partial object дополняется defaults;
- unknown keys сохраняются;
- whitespace в значениях не trim;
- типы не валидируются;
- повреждённый JSON silently приводит к defaults;
- из-за использования `dict.update` даже valid JSON list of pairs может быть принят как mapping; invalid list вызывает исключение внутри широкого `except` и тоже приводит к defaults.

`save_settings(data)` создаёт parent directory и записывает переданный dict целиком с `indent=2`, UTF-8/ensure_ascii=False. Validation нет: можно записать пустой dict или unknown keys. При последующем load defaults добавляются поверх/под сохранёнными значениями.

### HTTP settings behavior

`GET /settings`:

- возвращает raw `livelib_password`;
- добавляет transient `livelib_password_masked` длиной с текущий password;
- masked key не является canonical persisted field.

`POST /settings`:

- обрабатывает только `livelib_login`, `livelib_password`, `telegram_chat_id`;
- `telegram_bot_token` из request игнорируется;
- login/chat id trim;
- password не trim;
- повреждённый settings file трактуется как defaults и может быть перезаписан;
- empty password **не очищает** existing password, потому что сравнение идёт с обычно отсутствующим transient masked field и пустая строка считается равной default `""`;
- masked password может быть сохранён как настоящий password — это подтверждённый undesirable current behavior.

### Settings failure modes

- Corrupt JSON silently заменяется defaults при чтении.
- Serialization error во время `save_settings()` оставляет partial corrupt file.
- Write не атомарен.
- Credentials хранятся plaintext.

## 5. Logs

### File layout и rotation contract

`Base/logging_system.py` использует `RotatingFileHandler`:

- current file: `logs/livelib_compare.log`;
- backups: `livelib_compare.log.1`, `livelib_compare.log.2`;
- max size: 5 MiB per file;
- backup count: 2;
- encoding: UTF-8;
- line format: `YYYY-MM-DD HH:MM:SS | message`.

При import module создаёт log directory и настраивает handlers; `RotatingFileHandler` используется без `delay=True`, поэтому current log file может быть создан/открыт уже при import, а записи появляются при вызове logging functions. После LLC-010 formatter и public logging helpers пропускают новые сообщения/params через `Base/diagnostics_sanitizer.py`, поэтому очевидные passwords/tokens/cookies/authorization headers/password input values redact перед записью. Это не очищает retroactively старые log files и не заменяет будущий diagnostics/event sink. Обычные логируемые message shapes:

- `[TASK <task_id>] START <task_type> | <params>`;
- `[TASK <task_id>] <message>`;
- `[TASK <task_id>] END <task_type>`;
- `[ERROR] <context>: <error>`.

### Read/export behavior

`get_all_log_files()`:

- возвращает current file first, затем `.1`, затем `.2`;
- включает только существующие файлы;
- `.3` и старше игнорируются.

`get_log_size_info()`:

- суммирует размеры current + `.1` + `.2`;
- missing/unreadable файлы пропускаются через широкий `OSError` catch.

`export_logs_combined()`:

- читает files в том же порядке и соединяет их одной newline;
- не добавляет separators/headers между файлами;
- unreadable или undecodable file silently пропускается;
- при отсутствии/нечитаемости всех files возвращает пустую строку.

### HTTP logs behavior

`GET /logs/info` возвращает:

- `path` — local filesystem path;
- `size_bytes` — сумма размеров current и backups.

`GET /logs/download`:

- если combined logs пусты, возвращает HTTP 404 JSON `{error: "Логи пусты"}`;
- иначе создаёт temporary text file и отдаёт его как `text/plain` attachment;
- temporary file создаётся с `delete=False` и не удаляется после ответа, то есть повторные downloads накапливают exported log copies в системном temp каталоге;
- endpoint не имеет auth; это уже зафиксированный security-sensitive факт.

## 6. Diagnostics JSONL store

### File layout, rotation и retention

`Base/diagnostics_store.py` реализует append-only JSONL store для технических diagnostics events:

- active file: `%LOCALAPPDATA%/LiveLibCompare/diagnostics/browser-events.jsonl`;
- rotated files: `browser-events.jsonl.1` … `browser-events.jsonl.5`;
- `.1` — самый новый rotated file, `.5` — самый старый;
- active file limit: 10 MiB;
- rotated files count: 5;
- максимальный объём хранимых diagnostics files: около 60 MiB;
- retention rotated files: 180 дней;
- active file не удаляется по age retention;
- rotated files с индексом больше configured count удаляются при создании store или перед append.

Формат строки: compact UTF-8 JSON object + LF (`\n`), без pretty-print и без CSV/plaintext дублирования. SQLite не используется.

### Event schema и validation

Canonical event keys:

- обязательные/server-generated: `schema_version`, `id`, `timestamp`, `type`, `context`, `app_version`, `python_version`, `platform`, `playwright_version`;
- optional caller fields: `operation`, `stage`, `result`, `duration_ms`, `error_category`, `message`, `task_id`.

Важные правила:

- `schema_version` сейчас `1`;
- `id` генерируется backend как lowercase hex UUID4 без дефисов;
- `timestamp` генерируется backend в UTC ISO 8601 с milliseconds и suffix `Z`;
- caller не может передать `id`, `timestamp`, `schema_version` или unknown top-level fields;
- `type` обязателен и должен быть lowercase snake/dot/dash alphanumeric;
- optional strings trim; пустые optional strings не сохраняются;
- `duration_ms` должен быть non-negative number;
- `context` должен быть JSON object, максимум 4096 serialized bytes;
- serialized event целиком ограничен 8192 bytes;
- перед validation/write payload проходит через centralized sanitizer `Base/diagnostics_sanitizer.py`;
- ключи `context`, похожие на secrets (`password`, `token`, `secret`, `cookie`, `authorization`, `credential`, `session_id`, `api_key`, `csrf` и составные variants), сохраняются как индикатор наличия поля, но их значения заменяются на `<redacted>`;
- boolean/None/пустые strings под sensitive keys могут сохраняться, потому что они не содержат credential и иногда являются technical state;
- string values sanitizes рекурсивно: redact покрывает password/token/api-key/session assignments, serialized settings, Authorization headers со схемой Bearer/Basic, Cookie/Set-Cookie values, cookie containers, URL credentials, Telegram bot tokens, JWT и password input values в HTML/JS artifacts;
- sanitizer intentionally сохраняет technical selectors, имена полей/cookies, authorization scheme, error classes и state strings вроде `session_state=authenticated`, если в них нет explicit secret value.

Контракт больше не отклоняет событие только из-за присутствия распознанного секрета: секретное значение удаляется/redact централизованно, а структура diagnostics сохраняется. Validation по-прежнему отклоняет unknown fields, не-JSON values, circular references и нарушения size/type limits.

### Write/read failure behavior

- Store не выполняет filesystem writes при import; default store создаётся лениво.
- Внутри одного процесса append защищён `threading.RLock`; concurrent writes через один store не interleave внутри JSONL lines.
- Перед записью rotation выполняется только если текущий active file непустой и `current_size + new_line_size > max_file_bytes`.
- Rotation использует `os.replace`; oldest rotated file beyond configured count перезаписывается/теряется по design.
- Validation failure происходит до открытия active file и не создаёт partial line.
- Crash/power loss в середине OS write всё ещё может оставить повреждённую последнюю строку; reader пропускает такие строки и считает их corrupted.
- Cross-process file locking не реализовано: store рассчитан на current single-user single-process desktop app.
- `fsync` после каждого append не выполняется; это diagnostics, а не transactional business data.

`read_events()`:

- читает active file first, затем rotated `.1` … `.5`;
- возвращает события newest first внутри каждого file и across generation order;
- default limit 100, maximum 1000;
- optional exact `event_type` filter;
- повреждённые, non-object JSON и пустые строки пропускаются и считаются в `stats.corrupted_lines`;
- non-standard JSON constants `NaN`, `Infinity` и `-Infinity` тоже считаются corrupted lines, потому что strict JSON serialization/API export не может их представить;
- invalid UTF-8 bytes заменяются при чтении, поэтому один повреждённый byte не ломает чтение всего file;
- события повторно проходят sanitizer при чтении, поэтому legacy/manually written rows не раскрывают распознанные секреты через API/read model;
- missing files возвращают пустой результат без exception.

HTTP API поверх store описан в `docs/API_CONTRACTS.md`: `POST /diagnostics/events`, `GET /diagnostics/events`, `GET /diagnostics/summary` и `GET /diagnostics/export`. Summary/export строятся backend-only поверх тех же retained JSONL files через `Base/diagnostics_analyzer.py`; frontend не читает diagnostics files напрямую.

## 7. Chromium browser runtime cache

После выполнения `LLC-011` bundled Chromium управляется `Base/browser_runtime.py`, а не ad-hoc проверкой наличия каталога в `Base/browser.py`.

Расположение и artifacts:

- browser cache root: `%LOCALAPPDATA%/ms-playwright`;
- full Chromium component: `chromium-<revision>`;
- headless shell component: `chromium_headless_shell-<revision>`;
- оба component directories должны содержать `INSTALLATION_COMPLETE` и platform-appropriate executable;
- informational manifest после successful verification: `livelib-runtime-manifest.json`;
- повреждённые exact-revision component directories при repair переименовываются в `livelib-quarantine-<component>-<timestamp>-<id>`.

`livelib-runtime-manifest.json` содержит `schema_version`, UTC `verified_at`, `state`, `playwright_version`, `chromium_revision`, `browser_version`, component directories и executable paths. Это diagnostic/informational artifact: runtime не доверяет ему как основанию пропускать filesystem verification. Trusted compatibility manifest читается заново из `driver/package/browsers.json` установленного пакета Playwright, потому что revision Chromium жёстко связана с версией pinned Playwright package.

Failure/repair semantics:

- missing executable, empty executable, missing component directory или missing `INSTALLATION_COMPLETE` делают runtime `missing`;
- installer запускается через official Playwright node CLI;
- для installer выставляется `PLAYWRIGHT_SKIP_BROWSER_GC=1`, поэтому standard Playwright browser cache GC не удаляет чужие browser directories/files;
- runtime не удаляет corrupt component directories и не запускает force reinstall поверх них; они перемещаются в quarantine вместе со всеми посторонними файлами;
- unrelated files/directories в browser cache и installations других revisions не удаляются;
- после successful install выполняется static verification; в активном browser startup дополнительно запрашивается local headless smoke launch после fresh install/repair и один раз на process для уже verified runtime, с повторной проверкой при замене executable files; failed smoke launch static verified runtime приводит к quarantine обоих exact-revision components и controlled reinstall;
- successful verified runtime переиспользуется без повторного скачивания;
- runtime states: `missing`, `installing`, `verified`, `failed`;
- install/verification/failure events записываются в diagnostics JSONL и проходят centralized sanitizer;
- при обнаружении повторной попытки official installer записывается редкое diagnostics event `chromium_runtime_install_retry` с `attempt`, `max_attempts` и component context; проценты загрузки в JSONL не сохраняются, чтобы не создавать высокочастотный шум;
- download/install failures классифицируются в diagnostics `error_category` как `network_failed`, `write_failed` или generic `download_failed`; verification/launch/start/quarantine failures используют собственные категории `verification_failed`, `launch_verification_failed`, `installer_start_failed` и `repair_quarantine_failed`;
- пользовательский progress/error adapter является plain-string SSE/task log, а не persistent structured schema: этапы, throttled percentages, retry и понятные failure explanations попадают в текущий task log/file logging, но stable structured progress API откладывается до TaskManager;
- browser install failure не делает недоступными non-browser functions: установка выполняется в background worker browser задачи, а routes без browser dependency не обращаются к runtime manager.

Этот контракт не является atomic migration framework для browser cache. Crash во время download/extract может оставить partial installation, но следующий `ensure_ready()` обнаружит отсутствие marker/executable и выполнит quarantine+repair.

## 8. Покрытие executable baseline

`tests/offline/test_persistence_baseline.py` фиксирует:

- canonical create/update/list/load/rename/delete behavior saved comparisons;
- canonical create/update/list/load/rename/delete behavior visualizations;
- defaults/partial/corrupt/unknown-key behavior settings;
- settings HTTP masked-password и empty-password quirks;
- missing/corrupt JSON HTTP failure contract для saved/viz;
- log rotation constants, file ordering, export skipping, HTTP empty-log contract и non-deleted temp export file behavior;
- path traversal through crafted relative storage ids на isolated temp directories;
- partial corrupt files после JSON serialization errors.

`tests/offline/test_diagnostics_store.py` отдельно фиксирует diagnostics JSONL schema/validation, append/read order, rotation, retention, corrupted lines, concurrent in-process writes, write/read sanitization и HTTP API контракт. `tests/offline/test_diagnostics_sanitizer.py` фиксирует redaction типичных и edge-case форматов секретов, сохранение technical details и integration с legacy file logging. `tests/offline/test_browser_runtime.py` фиксирует Browser Runtime state machine, exact-revision discovery, fake install/repair, пользовательские progress/retry/error events, классификацию network/write/verification failures, diagnostics events, quarantine, сохранение foreign files и независимость non-browser endpoint на isolated temp directories.

Эти тесты намеренно не изменяют schema и не исправляют failure modes legacy persistence. Diagnostics store является новым компонентом и поэтому описывает уже реализованный целевой контракт, а не characterization старого поведения.

## Content snapshots и execution reports (LLC-057)

**Каталог:** `%LOCALAPPDATA%/LiveLibCompare/content_snapshots/`

Destructive content workflows (update, fill с `clear_existing` включая copy, smart merge) сохраняют:

1. **Snapshot** (`snapshot-<bookid>-<tasktype>-<timestamp>.json`, kind=`content_snapshot`) — содержание книги ДО write operations: все rows с content_id/work_id/title/position. Это точка анализа/восстановления, но **не гарантированный rollback** — LiveLib не предоставляет обратную операцию для delete (дисклеймер включён в каждый файл).
2. **Execution report** (`report-<bookid>-<tasktype>-<timestamp>.json`, kind=`execution_report`) — фактические результаты по фазам delete/add/reorder: executed/failed списки, counts, флаги cancelled/error. **Partial report пишется из finally/точек выхода даже при cancellation/error — выполненные irreversible действия никогда не скрываются.** `atomic: false` зафиксирован явно.

Гарантии:

- всё содержимое проходит centralized diagnostics sanitizer — секреты не попадают в storage;
- retention: последние 50 файлов, старше — pruning;
- schema_version=1, timestamps UTC ISO;
- путь к report возвращается в task result ключе `execution_report_path` (update/copy/fill-clear workflows);
- offline tests изолированы от реального каталога через autouse fixture в корневом `conftest.py`.
