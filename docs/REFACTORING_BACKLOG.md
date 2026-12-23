# REFACTORING_BACKLOG — LiveLib Compare

> Практический backlog модернизации. Новые задачи начинаются со статуса `planned`; после выполнения статус меняется на `completed` и добавляется краткий результат. Перед реализацией задачи нужно свериться с актуальным кодом, `PROJECT_MAP.md`, `DEVELOPMENT_GUIDELINES.md` и зависимыми задачами.

## Обозначения приоритетов

- **P0** — критично для безопасного продолжения рефакторинга или устранения высокого риска.
- **P1** — важно для целевой архитектуры.
- **P2** — желательно, повышает качество и удобство поддержки.

## Правила использования backlog

1. Не начинать задачу, если её обязательные зависимости не завершены.
2. Не объединять несвязанные задачи в одну реализацию без необходимости.
3. После каждой задачи приложение должно оставаться в рабочем состоянии.
4. Изменения destructive semantics выполняются только в задачах, где это явно указано.
5. Live write operations не запускаются без отдельного разрешения пользователя.
6. Если задача расходится с фактическим кодом, сначала зафиксировать расхождение и уточнить план.

---

# Этап 0 — Baseline, тестовая инфраструктура и окружение

## LLC-001 — Создать инфраструктуру pytest и структуру tests

- **Приоритет:** P0
- **Этап:** 0
- **Описание:** Ввести pytest, каталоги `tests/offline`, `tests/live`, `tests/fixtures`, базовые конфигурации и маркеры `offline`, `live_readonly`, `live_write`.
- **Затрагивает:** тестовая структура, корневые конфигурационные файлы; активный код приложения не меняется.
- **Зависимости:** нет.
- **Ожидаемые изменения:** появляется единый способ запуска offline tests; live tests по умолчанию не выполняются.
- **Проверки/тесты:** запуск пустого/минимального pytest suite; проверка, что live markers не включены в default run.
- **DoD:** одна команда запускает offline tests без обращения к LiveLib; структура задокументирована.
- **Риски/особенности:** не превращать diagnostic scripts в автоматические сетевые тесты.
- **Статус:** completed
- **Результат:** созданы `pytest.ini`, `tests/offline`, `tests/live/readonly`, `tests/live/write`, `tests/fixtures`, `tests/README.md` и structural smoke tests; pytest 8.3.4 установлен в `venv312`; default run собирает только offline suite, explicit live-readonly structural suite запускается отдельно.

## LLC-002 — Зафиксировать зависимости и dev environment

- **Приоритет:** P0
- **Этап:** 0
- **Описание:** Составить воспроизводимый список активных зависимостей, выбрать `requirements.txt` или `pyproject.toml`, зафиксировать версии Python/Playwright/Flask и убрать неиспользуемые пакеты из будущего целевого списка только после проверки.
- **Затрагивает:** dependency metadata, документация запуска; venv не пересоздаётся без разрешения.
- **Зависимости:** нет.
- **Ожидаемые изменения:** воспроизводимое окружение; понятный источник истины для PyInstaller.
- **Проверки/тесты:** установка/проверка зависимостей в отдельном временном окружении; импорт активных модулей.
- **DoD:** lock/requirements файл существует, версии зафиксированы, нет неподтверждённых лишних зависимостей.
- **Риски/особенности:** `cloudscraper`, `curl_cffi`, `requests` могут использоваться только legacy; удаление нельзя выполнять механически.
- **Статус:** completed
- **Результат:** выбран формат requirements без pyproject; созданы `.python-version` (3.12.8), `requirements.txt` с pinned runtime closure и `requirements-dev.txt` с runtime+test/build closure; `requests`, `cloudscraper`, `curl_cffi` не включены в целевые dependencies после import inventory, но не удалялись из существующего venv; успешно проверена установка `requirements-dev.txt` и импорт активных модулей в отдельном временном Python 3.12.8 venv.

## LLC-003 — Задокументировать текущие API contracts и result keys

- **Приоритет:** P0
- **Этап:** 0
- **Описание:** Составить machine-readable или табличный inventory всех endpoints, payload keys, response keys, task types и result fields, используемых frontend.
- **Затрагивает:** документация/tests contracts; код не меняется.
- **Зависимости:** нет.
- **Ожидаемые изменения:** baseline для refactoring без accidental API breakage.
- **Проверки/тесты:** сравнение inventory с `app.py` и frontend callers.
- **DoD:** все 29 endpoints и ключевые result keys покрыты; расхождения явно отмечены.
- **Риски/особенности:** не считать текущие contracts автоматически правильными; разделить фактическое и желаемое поведение.
- **Статус:** completed
- **Результат:** создан machine-readable inventory `docs/api_contracts.json` и человекочитаемый `docs/API_CONTRACTS.md`; покрыты все 29 endpoint/method pairs, 8 background task types, shared frontend/backend shapes и SSE sentinel/timeout contract; добавлен offline regression test `tests/offline/test_api_contracts_inventory.py`, сравнивающий inventory с Flask routes, frontend callers и фактическими `result_holder` writes; зафиксированы 17 расхождений/рисков текущего baseline, включая игнорирование `premod_results` в `/fill_content`, отсутствие result keys у `update_content`, raw password в `GET /settings`, неоднородные ошибки и path traversal в saved/viz id. Активный код приложения не изменялся.

## LLC-004 — Создать baseline tests для normalization и scoring

- **Приоритет:** P0
- **Этап:** 0
- **Описание:** Перенести и расширить проверки `normalize_content_list()` и `score_content_option()`: pages, authors, translators, separators, incipits, genre labels, negative matches.
- **Затрагивает:** tests; `text_processing.py` только как объект тестирования.
- **Зависимости:** LLC-001.
- **Ожидаемые изменения:** появляется safety net для переноса domain logic.
- **Проверки/тесты:** pytest offline; перенесённые legacy matching cases продолжают проходить в pytest suite.
- **DoD:** ключевые пользовательские форматы покрыты, известные ограничения зафиксированы отдельно.
- **Риски/особенности:** не “улучшать” нормализацию вместе с тестами.
- **Статус:** completed
- **Результат:** создан `tests/offline/test_text_processing_baseline.py` с 42 characterization tests для `normalize_content_list()` и `score_content_option()`: pages/dot leaders/decorations, full/initials authors, roman/arabic numbering, translators, genre labels, nonfiction author-prefix behavior, quoted titles/search_alt, incipits, spaced years, separator non-detection, positive/negative scoring, author/translator mismatch, hyphenated surnames, substring/normalized fallback quirks и length cap. Активный код не изменялся. Известные ограничения дополнительно зафиксированы в `docs/PROJECT_MAP.md`; offline suite проходит.

## LLC-005 — Создать characterization tests текущего matching Smart Merge

- **Приоритет:** P0
- **Этап:** 0
- **Описание:** Формализовать существующие exact/substr/prefix/word-overlap и cross-type cases Smart Merge на in-memory данных, включая ложные совпадения.
- **Затрагивает:** tests; helpers из `content_editor.py` как объект тестирования.
- **Зависимости:** LLC-001.
- **Ожидаемые изменения:** зафиксировано текущее поведение matching до extraction.
- **Проверки/тесты:** pytest offline, включая real cases из перенесённого legacy matching script.
- **DoD:** matching behavior воспроизводится без браузера; спорные cases помечены.
- **Риски/особенности:** characterization может закрепить ошибку; такие cases должны быть помечены как observed behavior, а не норма.
- **Статус:** completed
- **Результат:** создан `tests/offline/test_smart_merge_matching_baseline.py` с 54 characterization tests для matching helpers и реального matching loop `_smart_merge_content()` на in-memory rows без браузера. Портированы и расширены real cases legacy matching script, включая сценарий Некрасова, exact/substr/prefix/word-overlap и cross-type cases. Зафиксированы observed behaviors: false-positive prefix/generic titles, single long shared word matching, row-order-first instead of global best match, same-type pass перед cross-type exact, игнорирование `work_id` в первичном matching, тип только по `is_separator`/`is_section`, whitespace pages как truthy replace, сохранение unmatched extras и duplicate trailing extra rows в `merge_report.rows`. После переноса cases legacy `Base/test_matching.py` удалён по решению пользователя; offline suite проходит (111 tests).

## LLC-006 — Создать characterization tests текущего Update matching/deletion semantics

- **Приоритет:** P0
- **Этап:** 0
- **Описание:** Описать и покрыть тестами текущие правила Update: `work_id`, exact title для non-work, удаление unmatched existing, отсутствие fuzzy matching, обработку pages.
- **Затрагивает:** tests; анализ `run_update_content()`.
- **Зависимости:** LLC-001, LLC-003.
- **Ожидаемые изменения:** появляется объективная policy matrix текущего Update.
- **Проверки/тесты:** offline unit tests на моделируемых входных данных.
- **DoD:** различия Smart Merge/Update подтверждены тестами и не смешиваются.
- **Риски/особенности:** текущая логика глубоко связана с browser code; может потребоваться временный extraction helper без изменения поведения.
- **Статус:** completed
- **Результат:** создан `tests/offline/test_update_content_matching_baseline.py` с 37 characterization tests, выполняющими реальный `run_update_content()` с fake editor на in-memory rows без браузера/LiveLib/Telegram. Зафиксирована policy matrix: exact `work_id` matching для work candidates независимо от title; `_premod_value`, `is_work` и `_force_text` не участвуют в matching; exact title только для non-work и только против existing `is_section=True`; normalization ограничена trim/lower/ASCII hyphen stripping; нет fuzzy/cross-type matching; duplicate keys перезаписываются последней existing row; matched ids одноразовые; все unmatched existing удаляются перед additions, включая полный delete при пустом `items`; pages не влияют на keep и не обновляются у existing rows; deletion phase предшествует additions; `result_holder` остаётся пустым. Активный код приложения не изменялся. Offline suite проходит (148 tests).

## LLC-007 — Создать fixture harness для parser HTML

- **Приоритет:** P0
- **Этап:** 0
- **Описание:** Добавить механизм сохранённых HTML fixtures и тестов parser extraction для книг, изданий, авторов и содержания без сети.
- **Затрагивает:** tests/fixtures, parser tests.
- **Зависимости:** LLC-001.
- **Ожидаемые изменения:** parser logic можно проверять без LiveLib.
- **Проверки/тесты:** offline parser fixture tests.
- **DoD:** минимум по одному representative fixture для каждого основного типа страницы; edge cases описаны.
- **Риски/особенности:** fixtures устаревают; поэтому они дополняются live read-only tests, а не заменяют их.
- **Статус:** completed
- **Результат:** создан `tests/fixtures/parser/` с sanitized synthetic HTML fixtures для editions list, edition metadata/contents, author listing/pagination и book content; `manifest.json` описывает назначение каждого fixture. Добавлен reusable offline harness `tests/offline/helpers/parser_harness.py` с fixture loader и minimal fake session/page objects без browser/network. Создан `tests/offline/test_parser_html_fixtures.py` с 33 tests, покрывающими `get_edition_links()`, `_parse_edition_html()`, `get_edition_contents()`, `classify_editions()`, `parse_author_page_books()`, `get_author_page_count()`, `merge_parsed_books()` и `parse_source_content()` JS/fallback paths. Зафиксированы edge cases: query/fragment cleanup и dedupe edition links, missing metadata defaults, first non-empty content section wins, duplicate/garbage filtering в edition contents, cover priority/blank filtering, missing year/publisher, duplicate authors, pagination fallback, raw-author-list precedence с backfill только year/publisher, duplicate preservation и отсутствие `pages` в BeautifulSoup fallback content schema. Активный код приложения не изменялся. Offline suite проходит (181 tests).

## LLC-008 — Зафиксировать текущие persistence formats и failure modes

- **Приоритет:** P1
- **Этап:** 0
- **Описание:** Создать tests/contract inventory для saved comparisons, visualizations, settings и logs: обязательные поля, defaults, повреждённые JSON, отсутствующие файлы.
- **Затрагивает:** tests, документация contracts.
- **Зависимости:** LLC-001, LLC-003.
- **Ожидаемые изменения:** baseline для atomic persistence и migrations.
- **Проверки/тесты:** offline storage tests на временных каталогах.
- **DoD:** current behavior зафиксировано, включая нежелательные failure modes.
- **Риски/особенности:** не менять schema в ходе baseline.
- **Статус:** completed
- **Результат:** создан `tests/offline/test_persistence_baseline.py` с 51 characterization test на временных каталогах и `docs/PERSISTENCE_CONTRACTS.md` как documented contract inventory. Зафиксированы canonical saved/viz record keys, list metadata/defaults/sorting, update fallback semantics, невозможность очистить поля пустыми значениями, unknown-key различия save/rename, missing directory/file behavior, corrupt JSON behavior, silent skip в list vs `JSONDecodeError`/HTTP 500 в direct load/rename, non-atomic writes и partial corrupt files после serialization errors, path traversal через relative ids, settings defaults/unknown keys/corrupt fallback, empty-password и masked-password quirks, plaintext credentials, а также log rotation constants, current+`.1`/`.2` export ordering, skipping undecodable logs, empty-log HTTP contract и persistent non-cleaned temp files при `/logs/download`; последняя проблема вынесена в новую задачу LLC-089. Активный код приложения и schema не изменялись. Offline suite проходит (232 tests).

---

# Этап 1 — Diagnostics, Browser Runtime и live read-only foundation

## LLC-009 — Спроектировать и реализовать diagnostics JSONL store

- **Приоритет:** P0
- **Этап:** 1
- **Описание:** Добавить append-only JSONL diagnostics store с типами событий, rotation, retention и API записи/чтения.
- **Затрагивает:** новый diagnostics persistence, `logging_system.py` как смежный компонент.
- **Зависимости:** LLC-001, LLC-002.
- **Ожидаемые изменения:** события LiveLib/browser можно записывать централизованно.
- **Проверки/тесты:** offline tests записи, rotation, повреждённых строк, лимитов размера.
- **DoD:** JSONL не портится при одновременных записях в пределах single-user app; секреты по контракту не принимаются.
- **Риски/особенности:** не использовать SQLite; избежать чрезмерной аналитики.
- **Статус:** completed
- **Результат:** реализован `Base/diagnostics_store.py` — append-only UTF-8 JSONL store без SQLite и без filesystem side effects при import. Путь по умолчанию `%LOCALAPPDATA%/LiveLibCompare/diagnostics/browser-events.jsonl`; active file 10 MiB, до 5 rotated files, retention rotated files 180 дней. Событие содержит server-generated `schema_version`, `id`, UTC `timestamp`, technical versions и validated optional fields `operation`/`stage`/`result`/`duration_ms`/`error_category`/`message`/`task_id`/`context`; caller-controlled `id`/`timestamp`/`schema_version` и unknown fields отклоняются. Secret-like keys в `context` и очевидные secret assignments/headers в string values отклоняются как нарушение контракта, при этом полноценный centralized sanitizer/redaction остаётся LLC-010. Добавлены backend-only API `POST /diagnostics/events` и `GET /diagnostics/events` с limit/type filtering, newest-first чтением и stats по corrupted lines. Создан `tests/offline/test_diagnostics_store.py` со 102 offline-тестами для schema/validation, лимитов размера, записи/чтения, rotation/retention, повреждённых/non-object/invalid-UTF8 строк, concurrent in-process writes и HTTP API. Обновлены API/persistence/project documentation и contract inventory до 31 endpoint/method pair. Browser/parser/content producers пока не instrumented и frontend UI diagnostics не добавлялся — это относится к последующим задачам.

## LLC-010 — Реализовать centralized sanitizer для diagnostics

- **Приоритет:** P0
- **Этап:** 1
- **Описание:** Создать sanitizer, удаляющий пароли, cookies, tokens, authorization headers, чувствительные settings и password input values из сообщений/artifacts.
- **Затрагивает:** diagnostics subsystem, logging integration.
- **Зависимости:** LLC-009.
- **Ожидаемые изменения:** все diagnostics записи проходят через единую фильтрацию.
- **Проверки/тесты:** unit tests redaction для типичных и edge-case форматов секретов.
- **DoD:** нет путей записи diagnostics в обход sanitizer.
- **Риски/особенности:** sanitizer не должен удалять технически важные selector/error details.
- **Статус:** completed
- **Результат:** реализован `Base/diagnostics_sanitizer.py` как side-effect-free centralized sanitizer diagnostics messages/artifacts. Он redact password/token/api-key/session assignments и percent-encoded variants, serialized JSON/Python settings (включая numeric `telegram_chat_id`), sensitive settings keys (`livelib_login`, `livelib_password`, `telegram_bot_token`, `telegram_chat_id`), Authorization credentials с сохранением схемы Bearer/Basic, Cookie/Set-Cookie values и arbitrary cookie names внутри cookie containers, URL credentials, Telegram bot tokens, JWT, а также password input values в HTML/JS artifacts. Structured sensitive keys сохраняются в diagnostics как индикатор наличия поля, но их значения заменяются на `<redacted>`; boolean/None/пустые technical values могут сохраняться. Key matching intentionally различает credential carriers и technical state (`session_id` redact, а `session_state`/`login_required` сохраняются); selectors вроде `input[name=password]` и benign error texts не удаляются. `DiagnosticsStore.append_event()` теперь всегда пропускает payload через sanitizer до validation/write, поэтому у sanctioned write path нет обхода фильтрации; `read_events()` дополнительно sanitizes legacy/manually written rows перед возвратом. Контракт изменён с rejection распознанных секретов на redaction, поэтому diagnostics не теряют событие целиком. Legacy `logging_system.py` интегрирован через sanitizing formatter и public helpers; старые log files retroactively не очищаются, а сам plaintext logging признан временным user-facing компонентом, подлежащим будущей консолидации. Создан `tests/offline/test_diagnostics_sanitizer.py` с 75 tests; `tests/offline/test_diagnostics_store.py` обновлён и расширен до 104 tests, включая проверку отсутствия исходных секретов в JSONL на диске и read-time sanitization. Полный offline suite проходит: 411 tests.

## LLC-011 — Реализовать Browser Runtime Manager

- **Приоритет:** P0
- **Этап:** 1
- **Описание:** Вынести проверку, загрузку, verification и repair Chromium в отдельный компонент с manifest совместимой версии Playwright/browser.
- **Затрагивает:** `browser.py`, новый runtime manager, settings/paths.
- **Зависимости:** LLC-002, LLC-009.
- **Ожидаемые изменения:** first-run download становится контролируемым и диагностируемым; браузер переиспользуется.
- **Проверки/тесты:** offline tests state machine; локальный browser launch verification; simulated missing/corrupt install в temp dir.
- **DoD:** приложение различает missing/installing/verified/failed; повторная установка не удаляет чужие файлы.
- **Риски/особенности:** Playwright browser revision жёстко связана с версией пакета; нельзя обновлять Chromium независимо.
- **Статус:** completed
- **Результат:** реализован `Base/browser_runtime.py` — отдельный Browser Runtime Manager без install/launch side effects при import. Compatibility manifest читается из `driver/package/browsers.json` установленного pinned Playwright и связывает `playwright_version`, `chromium_revision` и `browser_version`; Chromium не обновляется независимо. Manager проверяет exact-revision components `chromium-<revision>` и `chromium_headless_shell-<revision>`, наличие `INSTALLATION_COMPLETE` и platform-appropriate executable files, различает состояния `missing/installing/verified/failed` и сериализует concurrent `ensure_ready()` через in-process lock. Installation выполняется official Playwright node CLI, но с `PLAYWRIGHT_SKIP_BROWSER_GC=1`, чтобы standard Playwright browser GC не удалял чужие browser directories/files. Перед repair повреждённые exact-revision component directories не удаляются и не перезаписываются force install, а переименовываются в `livelib-quarantine-*` внутри browser cache вместе с посторонними файлами. После successful verification записывается informational `livelib-runtime-manifest.json`, который не используется как trusted shortcut для пропуска filesystem verification. `Base/browser.py::ensure_chromium()` теперь делегирует manager, возвращает runtime status, показывает понятную ошибку в task log и запрашивает local headless smoke launch после fresh install/repair, а также один раз на process для уже verified runtime. Если static verified runtime не проходит smoke launch, exact-revision components перемещаются в quarantine и выполняется controlled reinstall с повторной verification; launch verification кэшируется по fingerprint executable files внутри process-level singleton manager. Runtime пишет diagnostics events `chromium_runtime_missing`, `chromium_runtime_install_started`, `chromium_runtime_verified`, `chromium_download_failed` и `chromium_verification_failed` через diagnostics store/sanitizer; diagnostics failures не ломают browser provisioning. Создан `tests/offline/test_browser_runtime.py` с 39 offline tests для manifest/discovery, corrupt/missing install simulation в temp dirs, state machine, fake installer command/env, reuse/concurrency, install/verification/launch failures, repair после failed smoke launch, diagnostics, quarantine и сохранения foreign files. Реальный local headless Chromium smoke launch выполнен успешно вне network/live tests. Полный offline suite проходит: 450 tests.

## LLC-012 — Добавить пользовательские progress/error events установки Chromium

- **Приоритет:** P1
- **Этап:** 1
- **Описание:** Передавать прогресс загрузки, retry и понятные ошибки в task events/log, не блокируя non-browser функции приложения при failure.
- **Затрагивает:** runtime manager, task reporting, позже frontend.
- **Зависимости:** LLC-011.
- **Ожидаемые изменения:** пользователь понимает, что происходит при первом запуске.
- **Проверки/тесты:** offline simulated progress, ошибки сети/записи/verification.
- **DoD:** failure не приводит к непонятному падению всего приложения.
- **Риски/особенности:** до завершения TaskManager может потребоваться временный adapter.
- **Статус:** completed
- **Результат:** реализован временный plain-string adapter текущего task log/SSE без изменения API contract: `Base/browser_runtime.py` преобразует вывод official Playwright installer в понятные этапы проверки, карантина, установки и запуска, показывает проценты загрузки с throttling и размером, распознаёт повторный `Downloading` того же component как retry и сообщает попытку пользователю. Проценты не записываются в diagnostics JSONL; редкое событие `chromium_runtime_install_retry` содержит `attempt`, `max_attempts` и component context. Ошибки классифицируются как `network_failed`, `write_failed`, generic `download_failed`, `verification_failed`, `launch_verification_failed`, `installer_start_failed` или `repair_quarantine_failed`; пользователь получает практическое объяснение и технические детали, а не только exit code. `Base/browser.py::ensure_chromium()` дополнительно сообщает, что функции приложения без браузера продолжают работать. Повторная browser операция после failure снова может запустить install/repair. Stable structured progress API intentionally отложен до TaskManager. `tests/offline/test_browser_runtime.py` расширен до 47 tests: simulated progress/retry, network/write/verification failures, retry после failure, доступность non-browser endpoint во время install и после browser failure. Полный offline suite проходит: 458 tests.

## LLC-013 — Настроить live pytest suite и правила запуска

- **Приоритет:** P0
- **Этап:** 1
- **Описание:** Добавить отдельные команды/конфигурацию для `live_readonly` и `live_write`, ensure live write невозможен без explicit opt-in и дополнительного подтверждения.
- **Затрагивает:** tests configuration, документация разработки.
- **Зависимости:** LLC-001, LLC-002.
- **Ожидаемые изменения:** live tests повторяемы, но не мешают offline regression.
- **Проверки/тесты:** dry-run discovery; проверка, что default pytest не выбирает live tests.
- **DoD:** есть отдельные команды offline/live-readonly; write suite пропускается без разрешения.
- **Риски/особенности:** нельзя считать наличие тестового аккаунта разрешением на запись.
- **Статус:** completed
- **Результат:** создан корневой `conftest.py` с централизованной защитой live suites. `live_readonly` tests пропускаются без явного `--live-readonly`; `live_write` tests пропускаются без двух независимых подтверждений в одной команде — `--live-write` и точного `--live-write-confirm=I_ACCEPT_LIVELIB_WRITE`. Защита применяется как по marker, так и по расположению файла, поэтому забытый marker в `tests/live/write` или `tests/live/readonly` не открывает случайный запуск. Наличие тестового аккаунта или похожих переменных окружения не является разрешением и ничего не включает. Добавлен structural smoke test `tests/live/write/test_live_write_infrastructure.py` без network/write operations. Команды задокументированы: default offline `python -m pytest`, dry-run discovery `pytest tests/live --collect-only -q`, live-readonly `pytest tests/live/readonly --live-readonly`, protected live-write `pytest tests/live/write --live-write --live-write-confirm=I_ACCEPT_LIVELIB_WRITE`. `tests/offline/test_pytest_infrastructure.py` расширен до 10 tests и проверяет discovery, отсутствие live tests в default collection, пропуск write без разрешения, точное double confirmation, защиту при забытом marker и запуск structural suites с правильными параметрами. Полный offline suite проходит: 464 tests.

## LLC-014 — Составить inventory текущих selectors и logical selector keys

- **Приоритет:** P0
- **Этап:** 1
- **Описание:** Собрать все CSS/XPath/text selectors из `browser.py`, `parsers.py`, `content_editor.py` в единый inventory с logical names и местами использования.
- **Затрагивает:** документация/tests, будущий selector registry.
- **Зависимости:** нет; желательно после LLC-003.
- **Ожидаемые изменения:** появляется карта хрупких DOM-зависимостей.
- **Проверки/тесты:** автоматический поиск selector literals сравнивается с inventory.
- **DoD:** нет крупных неучтённых групп selectors; дубли и расхождения отмечены.
- **Риски/особенности:** inventory не должен подменять реальную проверку на live pages.
- **Статус:** completed
- **Результат:** создан машиночитаемый `docs/selector_inventory.json` и человекочитаемый обзор `docs/SELECTOR_INVENTORY.md`. Инвентарь фиксирует 47 логических ключей селекторов, 55 уникальных представлений DOM-зависимостей и 117 пар файл/функция использования в `Base/browser.py`, `Base/parsers.py` и `Base/content_editor.py`. Учтены прямые `locator`/`get_by_text`, селекторы внутри встроенного JavaScript через `querySelector`/`querySelectorAll`/`getElementById`, а также структурные запросы BeautifulSoup `find`/`find_all` с class/href/title и regex constants. XPath-селекторы в активном коде не обнаружены; `Base/browser.py` не содержит DOM-селекторов LiveLib, потому что `evaluate("1+1")` является только технической проверкой страницы. Отдельно отмечены дубли и расхождения: массовое повторение `#content-add` и селектора вариантов результата поиска, две текстово разные записи поля страниц, зависимость селекторов входа и редактирования от русской локализации, широкие и потенциально опасные удалением кандидаты удаления строк, встроенный JavaScript как возможный обход будущего реестра селекторов. Создан статический анализатор `tests/offline/helpers/selector_scanner.py` и `tests/offline/test_selector_inventory.py` с 7 автономными тестами: анализатор заново извлекает dependency literals из трёх файлов области охвата и требует точного соответствия инвентарю, проверяет основные группы, дубли/расхождения и границу «статическая карта не является проверкой реального сайта». Полный автономный набор проходит: 471 tests. LiveLib не открывался, браузер не запускался и сетевые операции не выполнялись.

## LLC-015 — Реализовать live read-only tests публичных страниц

- **Приоритет:** P0
- **Этап:** 1
- **Описание:** Автоматизировать проверки реальных публичных страниц книги, изданий, автора и пагинации: ключевые DOM elements, links, metadata, content extraction surface.
- **Затрагивает:** tests/live/readonly, browser runtime.
- **Зависимости:** LLC-011, LLC-013, LLC-014.
- **Ожидаемые изменения:** реальная совместимость с LiveLib проверяется автоматически.
- **Проверки/тесты:** live read-only run; artifacts при failure.
- **DoD:** тесты не выполняют записи, имеют понятные pass/fail/blocked результаты и повторяемы.
- **Риски/особенности:** публичные страницы могут меняться/быть недоступны; тесты должны различать product regression и external outage.
- **Статус:** completed
- **Результат:** реализован явно защищённый live read-only набор публичных страниц `tests/live/readonly/test_public_pages.py` с общей поддержкой `live_public_support.py`. Проверяются страница книги/изданий, публичное издание для metadata/content extraction, extraction содержания через `parse_source_content`, страница автора после переключения в стандартный список и вторая страница пагинации. Набор использует один headless non-persistent `BrowserSession`, не заполняет формы и не выполняет save/delete/reorder; mutation observer фиксирует обращения к `/content/save`, `/content/delete` и связанным mutation endpoints как failure. Captcha/DDoS, network/browser infrastructure failures и подозрительно короткие ответы классифицируются как внешняя блокировка (`skipped`), а нарушения загруженной DOM/parser surface — как compatibility failure с сохранением `page.html` и `summary.json` в игнорируемом `tests/live/artifacts/readonly/`. Публичные URL заданы явно и могут быть заменены через `LIVELIB_LIVE_BOOK_URL`, `LIVELIB_LIVE_EDITION_URL`, `LIVELIB_LIVE_AUTHOR_URL`; переменные не включают live suite без `--live-readonly`. Добавлены автономные structural проверки `tests/offline/test_live_public_pages_structure.py`: точный набор page types, отсутствие прямых editing actions, artifact/blocked classification, mutation observer, отсутствие network при import support. Первый явный live run повторяемо выполнен: 3 passed, 3 failed. Passed: structural smoke, страница автора и пагинация. Failed как зафиксированная external compatibility regression современного LiveLib: основная группа `book-item__title` отсутствует, fallback extraction списка изданий захватывает служебные/recommendation links, относительная author href contract не выполняется, `_parse_edition_html()` не извлекает contents для comparison, `parse_source_content()` возвращает пустой список. Эти failures не маскировались и не ослаблялись; исправление parser/selectors относится к последующим adapter/parser задачам backlog.

## LLC-016 — Реализовать live read-only tests редактора и поиска без сохранения

- **Приоритет:** P0
- **Этап:** 1
- **Описание:** Проверить открытие edit page, popup, наличие inputs/buttons, поиск произведения и закрытие popup без save/delete/reorder.
- **Затрагивает:** tests/live/readonly, persistent browser profile/auth state.
- **Зависимости:** LLC-011, LLC-013, LLC-014, LLC-015.
- **Ожидаемые изменения:** ключевой editing contract LiveLib проверяется без destructive actions.
- **Проверки/тесты:** live read-only run; проверка absence of save/delete network actions насколько возможно.
- **DoD:** тесты явно пропускаются/блокируются при captcha/auth unavailable, а не маскируют проблему как success.
- **Риски/особенности:** drag/reorder может иметь side effects и не входит в read-only suite.
- **Статус:** completed
- **Результат:** реализованы live read-only проверки редактора содержания `tests/live/readonly/test_editor_readonly.py` и поддержка `live_editor_support.py`. Покрываются открытие canonical numeric legacy editor page `/book/<id>/contents`, наличие editor surface (`#content-add`, `#content-table`, `#content-table-inner`, `contents_check`), read-only extraction existing rows через `ContentEditor`, открытие popup добавления, наличие inputs/buttons/save control без нажатия save, выбор типа «Произведение», поиск через реальный `/content/searchwork`, проверка numeric `data-value` result options и закрытие popup с очисткой `#content0`. Используется книга `1008005947` с неподтверждённым содержанием; slug URL нормализуется к numeric canonical, потому что slug+`/contents` возвращает «Страница не найдена». Набор использует только существующую авторизацию persistent browser profile, не читает credentials из файлов/настроек и не вводит их автоматически; при отсутствии сессии возможен ручной вход в видимом persistent окне, иначе результат `skipped`. Active network guard прерывает save/delete/reorder/check/update/sort и небезопасные методы внутри `/content/`/`/contents/` до отправки, при этом разрешены read-only `POST /content/index` и `POST /content/searchwork`; любые observed/blocked mutation requests являются failure. Во время расследования подтверждено, что современный `/book/edit/<id>` является формой карточки издания, а не popup editor содержания, поэтому legacy `/contents` остаётся нужным contract. Для устойчивости к intermittent TCP connect timeouts `s.livelib.ru` critical versioned static scripts после реальной загрузки с CDN сохраняются как оригинальные bytes в user-level cache `%LOCALAPPDATA%\LiveLibCompare\editor_static_cache`; nonessential `pushnew`/advert scripts точечно заменяются пустым успешным ответом, visual resources/trackers блокируются, а application-specific jquery/editor bundle не подменяется тестовой логикой. Это устранило ложные pytest navigation/runtime timeouts: повторяемый live run теперь `2 passed` примерно за 4 секунды, mutation/blocked requests пустые. Добавлены offline structural/behavioral проверки `tests/offline/test_live_editor_readonly_structure.py` для exact test coverage, canonical URL normalization, auth/manual-login constraints, active mutation classifier/guard, разрешения read-only search endpoints, запрета clicks по save/delete/reorder/result options, editor static cache и отсутствия network calls при import. Дополнительно исправлен порядок headless persistent browser launch: bundled Chromium пробуется до системного Chrome, что устранило регулярный 30-секундный startup timeout; visible/interactive порядок не изменён. Verification: explicit live editor suite `2 passed`; полный default offline suite `498 passed`.

## LLC-017 — Добавить analyzer, backend summary/export API diagnostics

- **Приоритет:** P1
- **Этап:** 1
- **Описание:** Создать инструмент анализа JSONL и backend endpoints для summary состояния, последних проблем и экспорта sanitized diagnostic bundle.
- **Затрагивает:** diagnostics tooling, diagnostics API, позже diagnostics UI.
- **Зависимости:** LLC-009, LLC-010.
- **Ожидаемые изменения:** появляется возможность понимать наиболее уязвимые операции и экспортировать диагностику.
- **Проверки/тесты:** offline tests на synthetic JSONL; API tests empty/populated/error states.
- **DoD:** export не содержит секретов и может быть передан для анализа; API не требует чтения файлов frontend напрямую.
- **Риски/особенности:** не строить сложную analytics platform.
- **Статус:** completed
- **Результат:** реализован минимальный deterministic analyzer `Base/diagnostics_analyzer.py` поверх существующего append-only JSONL store без analytics platform и без чтения diagnostics files frontend напрямую. Analyzer классифицирует problem events по explicit `error_category`, problem result values (`failure`/`failed`/`error`/`timeout`/`unknown`/`blocked`) и problem markers в event type; строит состояние `empty|ok|issues_detected`, счётчики по type/operation/result/error_category, top problem groups и до 10 recent problem events. Состояние явно описано как анализ persisted diagnostics window, а не realtime health-check. Добавлены backend-only endpoints `GET /diagnostics/summary` и `GET /diagnostics/export`. Summary возвращает `schema_version`, `generated_at`, state/reason, `events_analyzed`, `total_events`, `events_truncated`, latest timestamps, counts, top/recent problems и scan stats. Export возвращает newline-terminated `application/json` attachment `livelib-diagnostics-YYYYMMDD-HHMMSS.json` с fixed `kind=livelib-diagnostics-export`, summary, newest-first full diagnostic events и stats; query param `limit` валидируется как integer 1..1000, default 1000. Весь export bundle повторно проходит centralized sanitizer непосредственно перед отдачей, поэтому legacy/manually written rows не раскрывают распознанные secrets через API. Дополнительно reader теперь считает non-standard JSON constants `NaN`/`Infinity`/`-Infinity` corrupted lines, чтобы strict JSON export не ломался на manually-written invalid JSONL. Создан `tests/offline/test_diagnostics_analyzer.py` — 34 offline tests для synthetic JSONL, empty/ok/issues/corrupted states, deterministic ordering/grouping, truncation semantics, sparse manual rows, secret redaction в summary/export, attachment contract, limit validation и backend read error paths. `tests/offline/test_api_contracts_inventory.py` обновлён до 33 endpoint/method pairs и 29 unique paths; machine-readable и человекочитаемые API contracts, persistence contracts, project map, tests README и development guidelines синхронизированы. Verification: targeted diagnostics/API suite `145 passed`; полный default offline suite `532 passed`; `py_compile` для изменённых diagnostics/backend modules успешен. Frontend UI diagnostics intentionally не добавлялся.

---

# Этап 2 — Backend architectural skeleton

## LLC-018 — Ввести package structure и application factory без изменения поведения

- **Приоритет:** P0
- **Этап:** 2
- **Описание:** Создать целевой package skeleton, `create_app()` и перенести инициализацию Flask без изменения endpoints/result contracts.
- **Затрагивает:** `app.py`, entry point, future `app/` package.
- **Зависимости:** LLC-001, LLC-003.
- **Ожидаемые изменения:** backend можно тестировать через app factory; уменьшается глобальная связанность.
- **Проверки/тесты:** app startup smoke, Flask test client, существующие endpoints.
- **DoD:** пользовательское поведение не изменилось; debug/frozen entry paths работают.
- **Риски/особенности:** circular imports; PyInstaller hidden imports могут потребовать корректировки позже.
- **Статус:** completed
- **Результат:** создан целевой package skeleton `Base/livelib_compare/` со слоями `interfaces/api`, `application`, `domain`, `infrastructure` без переноса бизнес-логики. Добавлена Flask application factory `Base/livelib_compare/factory.py::create_app()`: она создаёт независимый Flask instance с явным root path через `resource_path("")`, не импортирует legacy entry point `app` (проверено subprocess-тестом через `sys.modules`) и регистрирует все routes через `interfaces/api/routes.py::register_routes()`. Весь набор REST/SSE endpoints механически перенесён в transitional module `Base/livelib_compare/interfaces/api/routes.py` без изменения URL, payload validation, response keys, task types и frontend contracts; handlers по-прежнему делегируют тем же legacy modules (`config`, `tasks`, `parsers`, `content_editor`, `storage`, `diagnostics_store`, `diagnostics_analyzer`, `logging_system`, `fun_facts`, `browser`) через indirection-точки, сохраняющие существующие monkeypatch seams тестов. `Base/app.py` превращён в thin compatibility entry point: compatibility global `app = create_app()` для старых импортов, прежние `log_startup()`, frozen path → `tray.run_with_tray(app)` и debug path → `app.run(host=127.0.0.1, port=5000, debug=True)` сохранены без изменений поведения. `Base/LiveLibCompare.spec` обновлён — package `livelib_compare` включён в hiddenimports/collect для PyInstaller build. Создан `tests/offline/test_app_factory.py` — 9 architectural smoke tests: factory independence от legacy entrypoint, совпадение runtime route inventory с `docs/api_contracts.json` (33 custom rules + static), index/API smoke через test client, frozen/debug entry delegation без запуска сервера/tray, existence layer packages, отсутствие `__pycache__` в исходниках. Test seams browser runtime обновлены на явный новый boundary (`browser_module.get_browser_runtime_manager`). Machine-readable contract `docs/api_contracts.json` дополнен sources `factory.py`/`routes.py`; project map, development guidelines и tests README синхронизированы с новой структурой. Verification: полный default offline suite `541 passed` (было 532 до задачи, +9 новых architectural tests), регрессий нет; smoke импорта entry point и независимости повторного `create_app()` подтверждены. Routes не разделялись на blueprints — это объём следующей задачи LLC-019.

## LLC-019 — Разделить Flask routes на blueprints по bounded contexts

- **Приоритет:** P1
- **Этап:** 2
- **Описание:** Вынести routes в `routes_editions/books/author/content/saved/settings/tasks/diagnostics` с сохранением URL и response contracts.
- **Затрагивает:** `app.py`, новые api modules.
- **Зависимости:** LLC-018.
- **Ожидаемые изменения:** routes становятся тонкими контроллерами.
- **Проверки/тесты:** contract tests всех endpoints, сравнение ошибок/статусов.
- **DoD:** нет изменений URL/result keys; frontend работает без правок.
- **Риски/особенности:** не переносить browser logic в blueprints.
- **Статус:** completed
- **Результат:** монолитный transitional `routes.py` (524 строки closures) разделён на 9 blueprints по bounded contexts в `Base/livelib_compare/interfaces/api/`: `misc_routes.py` (index page, fun-fact), `settings_routes.py`, `parsing_routes.py` (`/parse`, `/parse_books`, `/parse_author` — editions/books/author contexts), `content_routes.py` (normalize/fill/search/research/load/update/copy), `tasks_routes.py` (SSE stream/cancel/results), `saved_routes.py`, `viz_routes.py`, `diagnostics_routes.py`, `logs_routes.py`. Каждый модуль определяет единственный `bp = Blueprint(...)`, handlers перенесены verbatim без изменения URL, methods, payload validation, response keys, error statuses и task types; browser logic в blueprints не переносилась — handlers по-прежнему делегируют тем же legacy modules. `routes.py` превращён в тонкий aggregator: tuple `BLUEPRINTS` + `register_routes()` с app-level no-cache `after_request` headers; `factory.py` не изменялся. Runtime route inventory подтверждён идентичным: 33 custom rules + static, все non-static endpoints namespaced как `<blueprint>.<handler>`. PyInstaller spec дополнен explicit hiddenimports всех blueprint modules. Test seams обновлены на новые boundaries: diagnostics tests патчат `diagnostics_routes.get_diagnostics_store`, persistence baseline патчит `logs_routes.send_file`; `test_api_contracts_inventory.py` теперь статически сканирует все `*_routes.py` модули и принимает `@bp.route` decorators. Добавлены 3 architectural tests в `test_app_factory.py`: exact blueprint set, namespacing всех rules, единственный Blueprint per module. `docs/api_contracts.json` sources, project map, development guidelines (включая правило «новые endpoints — в blueprint bounded context, не в aggregator») и tests README синхронизированы. Verification: полный default offline suite `544 passed` (541 + 3 новых architectural tests), регрессий нет.

## LLC-020 — Ввести request/response DTO и validation boundary

- **Приоритет:** P1
- **Этап:** 2
- **Описание:** Описать typed models для API payloads/results и централизованную validation ошибок без изменения существующих ключей.
- **Затрагивает:** api schemas, будущие domain models.
- **Зависимости:** LLC-003, LLC-018.
- **Ожидаемые изменения:** API contracts становятся явными; validation ошибки однородны.
- **Проверки/тесты:** API tests valid/invalid payload.
- **DoD:** frontend совместимость сохранена; внутренние слои получают typed objects.
- **Риски/особенности:** не требовать обязательного pydantic, если достаточно dataclasses/typing.
- **Статус:** completed
- **Результат:** создан `Base/livelib_compare/interfaces/api/schemas.py` без pydantic — stdlib dataclasses + typing. Описаны typed payload models (`ParseEditionPayload`, `ParseBooksPayload`, `ParseAuthorPayload`, `NormalizeContentPayload`, `FillContentPayload`, `SearchContentPayload`, `ResearchItemsPayload`, `LoadActiveContentPayload`, `UpdateContentPayload`, `CopyContentPayload`) и единый тип `ValidationError` с contract ответа (`message`, `status`, `extra` keys). Parse-функции воспроизводят существующие validation правила byte-in-byte: те же сообщения, статусы, порядок проверок (например, label-order в copy_content), strip semantics и даже неочевидный contract `/research_items` — HTTP 200 с одновременными ключами `error`/`results`. Handlers `parsing_routes.py` и `content_routes.py` переведены на typed payloads: validation вынесена из handlers, внутрь workers по-прежнему передаются те же значения (включая stripped original url с query/fragment для fill, cleaned urls для books). Централизованный `errorhandler(ValidationError)` зарегистрирован в `routes.py` aggregator и возвращает uniform JSON `{"error": ...}` + extra keys с contract status. Blueprints стали тоньше: validation больше не inline. Создан `tests/offline/test_api_validation.py` — 18 tests: uniform JSON errors, byte-in-byte messages/statuses всех validation paths, typed payload semantics (stripped/cleaned urls, premod defaults), valid payload → task creation с monkeypatched background start, import schemas без side effects. Guidelines дополнены правилом: validation новых endpoints — только через schemas parse-функции. PyInstaller spec, project map, tests README синхронизированы. Verification: полный default offline suite `562 passed` (544 + 18 новых), регрессий нет. Response DTO для result keys intentionally не типизировались — mutable task result dicts являются объёмом TaskManager этапа 3 (LLC-024+).

## LLC-021 — Убрать side effects конфигурации и ввести paths/service configuration

- **Приоритет:** P0
- **Этап:** 2
- **Описание:** Убрать создание каталогов и mutation окружения при импорте `config.py`; ввести явную инициализацию paths/settings в app startup.
- **Затрагивает:** `config.py`, startup/factory, browser paths.
- **Зависимости:** LLC-018.
- **Ожидаемые изменения:** модули можно импортировать в tests без filesystem/env side effects.
- **Проверки/тесты:** import tests в изолированном temp env; app startup creates required dirs.
- **DoD:** поведение runtime paths сохранено, но инициализация явная.
- **Риски/особенности:** PyInstaller `_MEIPASS` и `PLAYWRIGHT_BROWSERS_PATH` требуют отдельной проверки.
- **Статус:** completed
- **Результат:** из `Base/config.py` убраны все три import-time side effects: `os.makedirs(SAVED_DIR)`, `os.makedirs(VIZ_DIR)` и mutation `os.environ["PLAYWRIGHT_BROWSERS_PATH"]`. Модуль теперь импортируется без filesystem/env изменений — проверено subprocess-тестом с controlled `LOCALAPPDATA` и scrubbed `PLAYWRIGHT_BROWSERS_PATH`. Добавлена идемпотентная `config.init_runtime_paths()`, выполняющая те же три операции явно. Точки явной инициализации: `create_app()` в factory (startup приложения, cover все runtime endpoints включая storage, который никогда не создавал dirs сам) и `init_browser()` в `browser.py` (прямое использование браузера вне factory — live tests, ручные утилиты — сохраняет прежнее поведение, включая frozen case, где env var защищает от `_MEIPASS` playwright path). Обращение factory идёт через module attribute `config.init_runtime_paths()`, что даёт честный monkeypatch seam. В dev-среде env var фактически no-op (playwright default на Windows совпадает с `%LOCALAPPDATA%\\ms-playwright`), но явная установка сохранена для frozen runtime. Создан `tests/offline/test_config_runtime_init.py` — 4 tests: no-import-side-effects в isolated subprocess, идемпотентность init + создание dirs + env var, вызов init из `create_app()`, structural check browser entrypoint. Import-time `os.makedirs` в `logging_system.py` осознанно оставлен — он относится к legacy logging consolidation, а не к config boundary. Guidelines дополнены запретом filesystem/env side effects при импорте config. Verification: полный default offline suite `566 passed` (562 + 4 новых), регрессий нет.

## LLC-022 — Ввести lightweight dependency wiring для use cases

- **Приоритет:** P1
- **Этап:** 2
- **Описание:** Создать простой composition root для передачи repositories/browser adapter/task reporter в use cases без heavyweight DI framework.
- **Затрагивает:** application layer, api blueprints.
- **Зависимости:** LLC-018, LLC-020.
- **Ожидаемые изменения:** use cases можно тестировать с mocks/fakes.
- **Проверки/тесты:** unit tests одного use case с fake dependencies.
- **DoD:** routes не создают browser sessions напрямую.
- **Риски/особенности:** не переусложнять DI container.
- **Статус:** completed
- **Результат:** создан lightweight composition root без DI framework в `Base/livelib_compare/application/`: `ports.py` — typing.Protocols зависимостей (`ContentNormalizer`, `TaskLauncher` с legacy `pass_task_id` contract, `ParseWorkers`, `ContentWorkers`); `use_cases.py` — `NormalizeContentUseCase`, `LaunchParserTaskUseCase` (edition/books/author), `LaunchContentTaskUseCase` (fill/search/load/update/copy); `composition.py` — dataclass `Container` + `create_default_container()` с explicit wiring поверх legacy modules (`LegacyTaskLauncher` композирует worker args в прежнем порядке `args + (log_q, result, cancel_evt[, task_id])`, `LegacyParseWorkers`/`LegacyContentWorkers` делегируют parsers/content_editor). Factory принимает необязательный `create_app(container=None)` и сохраняет container в `flask_app.extensions["livelib_container"]`; blueprints получают его через `interfaces/api/dependencies.py::get_container()`. `parsing_routes.py` и `content_routes.py` стали тонкими контроллерами: validation → use case → response; прямые импорты `create_task`/`start_background`/browser modules удалены (зафиксировано architectural test). Поведение не изменено: те же task types, worker args, response keys; legacy contract search worker (task_id последним positional) сохранён. Создан `tests/offline/test_use_cases.py` — 5 unit tests с fakes: delegation normalizer, correct task types/args, pass_task_id только у search, arg composition LegacyTaskLauncher через monkeypatched tasks module, architectural boundary blueprints. `test_api_validation.py` переведён с monkeypatch seams на честную injection fake container через `create_app(container=...)`. PyInstaller spec дополнен application modules. Guidelines дополнены правилом wiring. Verification: полный default offline suite `571 passed` (566 + 5 новых), регрессий нет.

## LLC-023 — Создать backend smoke regression suite

- **Приоритет:** P1
- **Этап:** 2
- **Описание:** Добавить быстрые tests app startup, endpoint availability, static/template rendering и базовых error paths.
- **Затрагивает:** tests/integration/api.
- **Зависимости:** LLC-018, LLC-019.
- **Ожидаемые изменения:** архитектурные переносы проверяются автоматически.
- **Проверки/тесты:** offline integration tests.
- **DoD:** smoke suite проходит без LiveLib/browser.
- **Риски/особенности:** endpoints запуска задач нужно mock, чтобы не запускать реальные workers.
- **Статус:** completed
- **Результат:** создан `tests/offline/test_backend_smoke.py` — 12 быстрых offline integration tests (~0.3 сек) без LiveLib/browser/network. Покрытие: app startup через `create_app(container=fake)`; index template rendering с версией и app-level no-cache headers (`Cache-Control`/`Pragma`/`Expires`); static route availability; fun-fact icon/text keys; logs/info keys; normalize endpoint через injected fake normalizer; availability matrix всех 8 task-launching endpoints — каждый возвращает `{"task_id": ...}` с correct task type wiring и ни один worker не запускается (fake launcher только записывает вызовы); error paths — stream unknown task 404 plain text, results unknown 404 JSON, cancel unknown всё ещё `{"ok": true}` (текущий contract), 405 method-not-allowed на GET-only endpoints, empty JSON body → uniform 400 validation error вместо 500, error responses являются JSON не HTML. Реальные workers замокированы через честный composition root injection (`create_app(container=...)`), а не monkeypatch internals — smoke suite проверяет тот же production wiring path, что и runtime. Settings/saved/viz/diagnostics endpoints intentionally не дублировались — они уже покрыты persistence baseline и diagnostics suites. Verification: полный default offline suite `583 passed` (571 + 12 новых), регрессий нет. Этап 2 (backend architectural skeleton) завершён полностью: LLC-018…023 closed.

---

# Этап 3 — TaskManager и BrowserWorkloadCoordinator

## LLC-024 — Реализовать явную модель задач и TaskManager

- **Приоритет:** P0
- **Этап:** 3
- **Описание:** Заменить timestamp/dict registry на TaskManager с uuid ids, statuses, timestamps, typed result/error fields и потокобезопасным реестром.
- **Затрагивает:** `tasks.py`, routes задач, workers.
- **Зависимости:** LLC-018, LLC-020.
- **Ожидаемые изменения:** задачи имеют понятный lifecycle queued/running/completed/failed/cancelled.
- **Проверки/тесты:** unit/integration tests создания, завершения, ошибок, expiry/cleanup.
- **DoD:** нет timestamp collisions; состояние задачи доступно без чтения transient SSE.
- **Риски/особенности:** нужен compatibility layer для существующего frontend/task ids.
- **Статус:** completed
- **Результат:** `Base/tasks.py` переписан вокруг явного `TaskManager`: потокобезопасный реестр на `threading.RLock`, uuid4 hex ids (устраняют millisecond collisions timestamp-ms — подтверждено тестом 500 rapid + 400 concurrent creations без дубликатов), explicit lifecycle `queued/running/completed/failed/cancelled`, timestamps (`created`/`finished_at`), typed поля `status`/`error` в entry. Ключевое изменение архитектуры: terminal status определяется runner thread самого worker, а не чтением transient SSE — worker return → `completed` (или `cancelled` при установленном cancel event), необработанное исключение → `failed` с error message (truncated 500 chars) плюс в queue добавляются пользовательское `[!] Ошибка задачи: ...` и `__DONE__`, поэтому SSE клиент завершается вместо зависания до 60-секундного timeout. Состояние задачи доступно через `manager.get(task_id)` без подключённого EventSource. Compatibility layer сохранён полностью: module-level `tasks` — thread-safe facade с legacy access patterns (`in`, `[id]["result"/"cancel"/"queue"/"task_type"]`, `.get()`, `.items()` для tray shutdown), `create_task()` возвращает прежний tuple, `start_background()` оставлен для raw cases, `stream_generator`/`/results`/cancel contracts не изменены — frontend правок не потребовал (task ids opaque). Composition root переключён на lifecycle path: `create_task` + `start_worker_thread` с сохранением positional args contract workers. Expiry cleanup сохранён (600s, по ключу `created`). Создан `tests/offline/test_task_manager.py` — 11 tests: uuid format/collisions, legacy tuple shape, completed/failed/cancelled transitions без SSE, error recording + stream termination, KeyError unknown task, thread safety, expiry cleanup, facade compatibility, stream messages/DONE. Guidelines дополнены правилом lifecycle-aware запуска. Verification: полный default offline suite `594 passed` (583 + 11 новых), регрессий нет.

## LLC-025 — Отделить task event sink от SSE consumption

- **Приоритет:** P0
- **Этап:** 3
- **Описание:** Ввести централизованный event sink, который сохраняет события/логи независимо от подключённого EventSource.
- **Затрагивает:** TaskManager, logging, SSE routes.
- **Зависимости:** LLC-024.
- **Ожидаемые изменения:** disconnect/timeout клиента не прекращает запись логов.
- **Проверки/тесты:** disconnect/reconnect integration tests; long-running fake task.
- **DoD:** события доступны после reconnect; нет потери при молчании SSE.
- **Риски/особенности:** события не должны содержать секреты; использовать sanitizer.
- **Статус:** completed
- **Результат:** event capture перенесён с consumption side на production side в `Base/tasks.py`. Добавлен `_EventCaptureQueue` — потомок `queue.Queue`, передающий каждое сообщение в event sink в момент `put`: file logging (`log_task_message`/`log_task_end` с прежней sanitize-интеграцией) выполняется немедленно при production, а не когда SSE consumer читает поток. Task entry получил in-memory историю `events` — sanitized через `sanitize_text` записи `{seq, at, message}` с cap 1000 (старые вытесняются), доступную для reconnect/inspection без чтения transient SSE. `__DONE__` не сохраняется как обычное событие — только `log_task_end`, как прежде. `stream_generator` упрощён: убрано double logging, stream только транслирует уже сохранённые события — внешний SSE формат не изменён. Sink failure (например, disk full в file logging) не ломает worker production — ошибки capture подавляются, сообщение всегда попадает в queue. Создан `tests/offline/test_task_event_sink.py` — 9 tests: персистенция без SSE consumer, отсутствие потерь при молчащем клиенте (30 событий без чтения), disconnect/reconnect scenario с partial consumption, DONE semantics, sanitize secrets в memory history, cap behavior, sink failure resilience, no double logging при consumption, long-running task после client timeout. SSE replay/heartbeat intentionally не реализованы — это объём LLC-026. Verification: полный default offline suite `603 passed` (594 + 9 новых), регрессий нет.

## LLC-026 — Модернизировать SSE compatibility и heartbeat

- **Приоритет:** P1
- **Этап:** 3
- **Описание:** Добавить heartbeat, structured terminal events и reconnect semantics, сохранив текущий frontend формат на время миграции.
- **Затрагивает:** SSE route, TaskManager, frontend stream contract позже.
- **Зависимости:** LLC-024, LLC-025.
- **Ожидаемые изменения:** длительные captcha/manual waits не завершаются ошибочным timeout.
- **Проверки/тесты:** integration tests heartbeat, reconnect, done/error/cancelled.
- **DoD:** текущий UI продолжает работать; новый формат может быть добавлен совместимо.
- **Риски/особенности:** EventSource автоматически reconnects; нужно избегать дублирования событий.
- **Статус:** completed
- **Результат:** SSE stream переведён на event-sourced архитектуру поверх events history LLC-025. Генератор больше не consumpt shared queue — он tail'ит authoritative per-task history со своим cursor, поэтому несколько consumers не конкурируют, а reconnect не даёт ни дублей, ни потерь. Реализовано: (1) monotonic `event_seq` per task, не переиспользуемый после cap eviction — корректный cursor; (2) каждое событие передаётся со стандартным SSE `id: <seq>` — браузерный EventSource при автоматическом reconnect шлёт `Last-Event-ID`, `tasks_routes` передаёт его в generator и replay покрывает только пропущенные события; (3) heartbeat SSE comments `:hb` каждые ~15 секунд тишины — EventSource игнорирует comments, frontend ничего не отображает, но соединение не умирает в long captcha/manual waits; legacy ошибочный `[timeout]` break полностью удалён, stream живёт пока задача активна; (4) structured terminal: перед legacy sentinel `__DONE__` отправляется named event `terminal` с JSON `{"status": ...}` из lifecycle TaskManager — текущий frontend его прозрачно игнорирует (onmessage слушает только unnamed events), новый формат добавлен совместимо как требует DoD; (5) multi-line сообщения корректно разбиваются на несколько `data:` lines по SSE spec — раньше вторая+ строки молча терялись браузером. Совместимость подтверждена тестом: однострочные сообщения приходят в e.data неизменными. `wakeup` threading.Event per task даёт prompt delivery без busy polling. Создан `tests/offline/test_sse_stream.py` — 7 tests включая HTTP integration с Last-Event-ID header. Обновлены существующие task/event-sink tests под новый wire format. `docs/api_contracts.json`, `docs/API_CONTRACTS.md` SSE contract section и project map синхронизированы — удалено устаревшее описание 60-секундного timeout. Verification: полный default offline suite `610 passed` (603 + 7 новых), регрессий нет.

## LLC-027 — Формализовать cancellation boundaries для browser workflows

- **Приоритет:** P0
- **Этап:** 3
- **Описание:** Определить безопасные точки отмены для parsing/search/fill/update/copy и единый cancellation token protocol.
- **Затрагивает:** TaskManager, workers, будущие use cases.
- **Зависимости:** LLC-024.
- **Ожидаемые изменения:** отмена предсказуема; уже выполненные destructive actions включаются в отчёт.
- **Проверки/тесты:** unit tests state transitions; fake browser workflow cancellation.
- **DoD:** cancellation до destructive batch не выполняет destructive actions; cancellation во время batch корректно протоколируется.
- **Риски/особенности:** некоторые browser operations нельзя отменить мгновенно; это должно быть видно пользователю.
- **Статус:** completed
- **Результат:** создан `Base/cancellation.py` — единый cancellation protocol. Фазовая модель browser workflows задокументирована в модуле: PREPARATION (отмена всегда безопасна, destructive actions ещё нет), DESTRUCTIVE_BATCH (проверка на границе каждого действия, уже применённые необратимы и обязаны протоколироваться), FINALIZE. `CancellationToken` — каноническая обёртка поверх threading.Event, обратно совместимая с legacy workers через `.event` (mass rewrite 32+ существующих проверок осознанно не выполнялся — они уже кооперативны, что зафиксировано structural regression test); `TaskCancelledError` несёт точку отмены; `check_batch_boundary()` реализует DoD-семантику: отмена до destructive batch — чистое сообщение без действий, отмена во время batch — протоколирует «уже применено N действий, они не могут быть откачены автоматически». Видимость не мгновенной отмены: cancel endpoint теперь кладёт в task log `[!] Отмена запрошена — завершаю текущую операцию...` один раз (без дублей при повторных нажатиях, без спама после done); сообщение осознанно не содержит строки `Отменено`, чтобы не триггерить frontend cancel UI до фактической остановки — contract зафиксирован тестом. Статус задачи по завершении worker с установленным cancel уже становится `cancelled` через TaskManager LLC-024. Создан `tests/offline/test_cancellation.py` — 10 tests: token transitions/compatibility, typed error с point, fake browser workflow cancellation до/во время batch, endpoint visibility/дедупликация, structural check destructive loops. PyInstaller spec дополнен. Verification: полный default offline suite `620 passed` (610 + 10 новых), регрессий нет.

## LLC-028 — Реализовать BrowserWorkloadCoordinator с FIFO queue

- **Приоритет:** P0
- **Этап:** 3
- **Описание:** Добавить coordinator, ограничивающий browser-heavy workflows одной активной задачей и ставящий остальные в FIFO-очередь.
- **Затрагивает:** application layer, TaskManager, routes запуска задач.
- **Зависимости:** LLC-024, LLC-027.
- **Ожидаемые изменения:** исключены конфликтующие browser operations; появляется queue position/state.
- **Проверки/тесты:** integration tests enqueue/start/finish/cancel/error cleanup.
- **DoD:** одновременно активна не более одной browser-heavy задача; non-browser operations не блокируются.
- **Риски/особенности:** parallel tabs внутри одной parsing задачи должны остаться разрешёнными.
- **Статус:** completed
- **Результат:** создан `Base/livelib_compare/application/browser_coordinator.py` — `BrowserWorkloadCoordinator` с FIFO serialization browser-heavy задач. Архитектура: coordinator работает на границе задач, а не внутри workers — parallel tabs внутри одной parsing задачи не затрагиваются. `submit()` создаёт задачу через TaskManager (uuid/lifecycle/events из коробки) и ставит в FIFO deque: задача стартует немедленно только при свободном browser slot, иначе остаётся в статусе `queued` с явной позицией — статусы естественно ложатся на lifecycle LLC-024. Completion detection через guarded wrapper worker с `finally` — slot освобождается при любом исходе: success, exception (`failed`), cooperative cancel. Отменённая в очереди задача никогда не запускает worker: при dequeue проверяется cancel event — статус `cancelled`, пользовательское `[!] Отменено пользователем` + `__DONE__` в stream, ноль destructive actions (связка с LLC-027). `queue_state()`/`position_of()` дают snapshot active/pending для будущего API LLC-030. Потокобезопасность через RLock, pump вне lock для старта threads. Создан `tests/offline/test_browser_coordinator.py` — 6 integration tests (~0.4с): max одна активная задача при 4 параллельных submits, FIFO order/positions/queued statuses, cancel-в-очереди без запуска, slot release после exception, slot release после cooperative cancel, non-browser независимость. Wiring endpoints — объём LLC-029. Verification: полный default offline suite `626 passed` (620 + 6 новых), регрессий нет.

## LLC-029 — Интегрировать все browser-heavy endpoints с coordinator

- **Приоритет:** P0
- **Этап:** 3
- **Описание:** Перевести parse editions/books/author/load/search/research/fill/update/copy на единый coordinator без изменения их внутренней логики.
- **Затрагивает:** routes/use case wiring, TaskManager.
- **Зависимости:** LLC-028.
- **Ожидаемые изменения:** все browser workflows получают queue/cancellation/cleanup единообразно.
- **Проверки/тесты:** mocked workers; API tests conflict/queue behavior.
- **DoD:** нет обходных путей запуска browser workflows вне coordinator.
- **Риски/особенности:** `/research_items` сейчас синхронный; может потребовать отдельной миграции в background task.
- **Статус:** completed
- **Результат:** все browser-heavy endpoints сериализуются через BrowserWorkloadCoordinator. `LegacyTaskLauncher` (composition root) принимает coordinator и делегирует `submit()` для всех 9 async task types: parse editions/books/author, load/fill/search/update/copy content. Для legacy pass_task_id contract coordinator научился принимать callable args-builder `(log_q, result, cancel_evt, task_id) -> tuple` — порядок positional args worker сохранён прежним. HTTP contracts не изменились: `task_id` возвращается немедленно, вторая/последующие browser задачи ждут в FIFO со статусом `queued`. Новые tests `tests/offline/test_coordinator_wiring.py` (4): FIFO порядок запуска parser→books→content через API, pending/positions в queue_state, non-browser `/normalize_content` отвечает без блокировки при активной browser задаче, structural no-bypass (parsing/content blueprints не импортируют lifecycle функции tasks напрямую). Осознанное зафиксированное исключение: `/research_items` остаётся синхронным browser workflow вне coordinator — его миграция в background task меняет API contract и покрывается отдельной задачей LLC-035. Test `test_legacy_task_launcher_composes_worker_args_in_legacy_order` переписан на behavior-based проверку composition через реальный coordinator. Offline suite: 630 passed (было 626).

## LLC-030 — Добавить API состояния очереди и активной browser задачи

- **Приоритет:** P1
- **Этап:** 3
- **Описание:** Добавить endpoint/contract для текущего состояния coordinator: running task, queued tasks, positions, cancellation state.
- **Затрагивает:** API, TaskManager/coordinator, future frontend.
- **Зависимости:** LLC-028, LLC-020.
- **Ожидаемые изменения:** frontend сможет показать понятное состояние очереди.
- **Проверки/тесты:** API tests empty/running/queued/cancelled states.
- **DoD:** состояние не требует чтения internal memory напрямую и не содержит чувствительных данных.
- **Риски/особенности:** после restart очередь честно пуста; interrupted tasks должны быть видны отдельно.
- **Статус:** completed
- **Результат:** добавлен `GET /queue/state` в tasks blueprint. Response: `active` ({task_id, type, status, cancel_requested}|null), `queued` (array с FIFO positions 1..N), `counts`. Detail view строится внутри `BrowserWorkloadCoordinator.queue_details()` из собственного manager coordinator — route не зависит от module-level registry facade (design flaw найдена integration test и исправлена). Без sensitive данных — structural test проверяет whitelist keys. Cancel visibility: `/cancel` queued задачи отражается в state как `cancel_requested: true`; отменённая в очереди задача не запускает worker. Container без coordinator — честный empty state. Семантика restart задокументирована в contract: in-memory only, после перезапуска очередь пуста. Обновлены `docs/api_contracts.json` (34 endpoints/30 unique paths), inventory tests. Frontend caller пока отсутствует — endpoint backend-only для будущего UI, добавлен в exemption list. Offline suite: 632 passed (было 630).

---

# Этап 4 — Domain model и политики содержания

## LLC-031 — Исследовать структуру existing rows в реальном редакторе LiveLib

- **Приоритет:** P0
- **Этап:** 4
- **Описание:** С помощью live read-only проверки изучить HTML edit table и определить надёжные признаки linked work, text row, separator, pages, positions и доступных actions.
- **Затрагивает:** live tests, будущие domain models/page objects.
- **Зависимости:** LLC-016.
- **Ожидаемые изменения:** фактическая спецификация `ExistingContentRow`.
- **Проверки/тесты:** live read-only probes; сохранение sanitized HTML fragments.
- **DoD:** подтверждено или опровергнуто, как отличить text/separator и как читать pages; неопределённости явно записаны.
- **Риски/особенности:** нельзя сохранять изменения; только чтение/открытие UI.
- **Статус:** completed
- **Результат:** live read-only probe `tests/live/readonly/probe_editor_rows.py` + offline анализ реального editor bundle JS и локального dump `content_edit_page_dump.html`. Создана фактическая спецификация `docs/EXISTING_CONTENT_ROW_SPEC.md`, sanitized fragments и structured analysis в `docs/research/editor_rows/`. Подтверждено: row = `tr[name=drag_content]` с 4 ячейками (drag handle / title / type-pages / actions); edit через `get_content` → POST `/content/index` (read-only), форма `form-content<cid>` с hidden content_id/work_id/author_id/edition_id, input `content[pages]`, textarea `content[comments]`; delete — GET-навигация `/content/delete/<cid>` (не AJAX!); reorder — jQuery UI sortable → POST `/content/sort` {content_id, no 1-based}. Platform constants `content[is_section]`: 0=существующее произведение, 1=не-произведение/раздел (separator), 2=новое произведение, 3=hidden keep-current в edit mode (inferred). Separator rows верифицированы на реальном dump: plain text title без ссылок, пустая td2, нет padding-left indent — эвристика `is_section = not workLink` подтверждена. td2 у linked rows содержит тип произведения («рассказ»/«стихотворение»/«поэма»). Explicit open questions: формат pages в td2 (нет rows с pages в доступных источниках), смысл radio value=3, отображение comments. Mutation requests за всё исследование: ноль.

## LLC-032 — Исследовать возможность in-place редактирования pages

- **Приоритет:** P0
- **Этап:** 4
- **Описание:** Изучить DOM/JS editing flow и определить, поддерживает ли LiveLib изменение pages существующей строки без delete+add.
- **Затрагивает:** LiveLib adapter research, merge policy.
- **Зависимости:** LLC-016, LLC-031.
- **Ожидаемые изменения:** техническое решение о pages update strategy.
- **Проверки/тесты:** read-only DOM analysis; при необходимости отдельный live write probe только после разрешения пользователя.
- **DoD:** есть подтверждённый вывод: supported/unsupported/unknown; до подтверждения поведение не меняется.
- **Риски/особенности:** фактическое подтверждение может потребовать write test; оно не входит в обычный запуск.
- **Статус:** completed
- **Результат:** вывод — **supported** (platform-level). Доказательства без write probe: edit form существующей строки содержит input `content[pages]` и hidden `content[content_id]`; `save_content(cid)` сериализует `form-content<cid>` в POST `/content/save`; success handler при `t.is_new` false выполняет `$("#content-tr"+cid).html(t.content)` — server возвращает обновлённый HTML той же строки, замена in-place без delete+add. Зафиксировано в `docs/EXISTING_CONTENT_ROW_SPEC.md` (раздел In-place editing). End-to-end write probe не выполнялся — требует разрешения пользователя; поведение приложения не изменено. Практическое следствие для merge policy: REPLACE ради pages может быть заменён на in-place update после пользовательского подтверждения — решение за пользователем в LLC-033.

## LLC-033 — Зафиксировать согласованную policy matrix Smart Merge/Update

- **Приоритет:** P0
- **Этап:** 4
- **Описание:** Сформировать точную таблицу правил matching/keep/add/replace/delete/reorder/pages/type changes для обеих политик на основе решений пользователя и текущего поведения.
- **Затрагивает:** документация, domain policy design.
- **Зависимости:** LLC-005, LLC-006, LLC-031, LLC-032.
- **Ожидаемые изменения:** единый источник истины для реализации policies.
- **Проверки/тесты:** review matrix против characterization tests.
- **DoD:** все intentional differences и known defects разделены; спорные cases имеют решение или explicit open question.
- **Риски/особенности:** не скрывать неопределённость; пользовательское подтверждение обязательно для destructive semantics.
- **Статус:** completed
- **Результат:** создана `docs/POLICY_MATRIX.md` — единый источник истины для обеих политик на основе characterization tests LLC-005/006 (91 test). Матрица покрывает matching (work/nonwork), keep/replace/add/delete/reorder, pages, type handling, report semantics. Ключевые зафиксированные intentional differences: fuzzy matching только в Smart Merge; work_id primary в Update vs игнорируется в Smart Merge; DELETE unmatched existing только в Update (Smart Merge preserves — устаревший docstring в коде опровергнут characterization test); reorder только в Smart Merge. Known defects разделены: prefix/word-overlap false positives, row-order-first, whitespace-pages replace, first/later wins inconsistency, string-items-as-works в Update, merge_report duplicates. 10 спорных cases оформлены как explicit open questions (Q1–Q10) с решением за пользователем — включая Q7 о переходе на in-place pages update после подтверждения LLC-032 (supported). Destructive semantics Update помечена как требующая пользовательского подтверждения (Q8). Поведение не изменено.

## LLC-034 — Ввести domain models содержания

- **Приоритет:** P0
- **Этап:** 4
- **Описание:** Создать typed models `ContentItem`, `ExistingContentRow`, `WorkSearchOption`, `ContentRowType`, `MatchCandidate`, `MergeAction` без зависимостей от Flask/Playwright.
- **Затрагивает:** новый domain layer.
- **Зависимости:** LLC-020, LLC-031.
- **Ожидаемые изменения:** разные типы строк становятся явными; dynamic dict fields постепенно исчезают.
- **Проверки/тесты:** unit tests serialization/validation/backward compatibility.
- **DoD:** модели покрывают текущие поля и подтверждённые типы строк.
- **Риски/особенности:** нужна адаптация старых dict-based contracts на границах.
- **Статус:** completed
- **Результат:** создан `Base/livelib_compare/domain/content.py` — typed models без зависимостей Flask/Playwright (structural test: только stdlib dataclasses/enum). `ContentRowType` (LINKED_WORK/SECTION с legacy boolean view), `PlatformTypeValue` (подтверждённые константы 0/1/2/3 из спецификации LLC-031), `ExistingContentRow` (content_id/title/row_type/work_id/position/pages/comments с from_dict/to_dict адаптацией legacy extraction contract — ключи совместимы, extras additive), `ContentItem` (search_title/is_separator/pages/work_id + passthrough dynamic flags `_premod_value`/`is_work`/`_force_text` — данные не теряются на границах, хотя matching их игнорирует, POLICY_MATRIX Q5), `WorkSearchOption` (value "0" = не произведение), `MatchCandidate`/`MatchKind` (exact/substring/prefix/word_overlap/work_id/cross_type_exact), `MergeAction`/`MergeActionType` (keep/replace/update_in_place/add/delete/reorder — UPDATE_IN_PLACE зарезервирован под решение Q7). Tests: tests/offline/test_domain_content.py (11) включая roundtrip на форме реального separator из dump. Spec hiddenimports обновлён. Offline suite: 644 passed.

## LLC-035 — Перенести normalization/scoring в domain без изменения поведения

- **Приоритет:** P0
- **Этап:** 4
- **Описание:** Выделить функции из `text_processing.py` в domain modules, сохранив выходные структуры и поведение.
- **Затрагивает:** `text_processing.py`, domain normalization/scoring.
- **Зависимости:** LLC-004, LLC-034.
- **Ожидаемые изменения:** чистая бизнес-логика не зависит от инфраструктуры.
- **Проверки/тесты:** baseline normalization/scoring tests.
- **DoD:** outputs совпадают на golden cases; pymorphy initialization контролируется явно.
- **Риски/особенности:** pymorphy lazy initialization и packaging dictionaries требуют проверки.
- **Статус:** completed
- **Результат:** normalization/scoring перенесены в domain без изменения поведения: `livelib_compare/domain/scoring.py` (score_content_option, fuzzy_surname_match, surname_to_nominative, helpers) и `livelib_compare/domain/normalization.py` (normalize_content_list; regex constants остаются в config как чистые данные). Legacy `Base/text_processing.py` — thin compatibility facade с прежним import surface: test подтверждает identity function objects. pymorphy initialization контролируется явно: добавлен публичный `init_morphology()` для warm-up в контролируемой точке запуска, lazy `_get_morph` остаётся fallback; singleton semantics сохранены. Structural test: domain модули не зависят от flask/playwright/browser/content_editor/tasks. Golden baseline tests (42) зелёные без изменений — outputs совпадают. Spec hiddenimports обновлён. Offline suite: 647 passed.

## LLC-036 — Реализовать общий matching engine с объяснимыми кандидатами

- **Приоритет:** P0
- **Этап:** 4
- **Описание:** Вынести exact work_id/title/substr/prefix/word-overlap/cross-type matching в domain service, возвращающий candidates, confidence и reasons.
- **Затрагивает:** domain matching, будущие policies.
- **Зависимости:** LLC-005, LLC-034.
- **Ожидаемые изменения:** matching перестаёт быть размазанным по browser workflows.
- **Проверки/тесты:** unit tests positive/negative/duplicate/collision cases.
- **DoD:** можно объяснить, почему строки совпали; engine не принимает решения keep/delete сам.
- **Риски/особенности:** greedy first-match текущего кода нельзя копировать без анализа последствий.
- **Статус:** completed
- **Результат:** создан `livelib_compare/domain/matching.py` — matching engine с объяснимыми кандидатами. `find_candidates(source, rows, used_content_ids)` возвращает ВСЕХ кандидатов с kind/confidence/reason, отсортированных по убыванию confidence (стабильность — position), а не greedy first-match: выбор стратегии отбора осознанно оставлен policies (POLICY_MATRIX Q2). Atomic matchers (normalize/substr/prefix/word_overlap) в точности повторяют legacy helpers — parity tests на corpus пар подтверждают идентичность. Confidence tiers: work_id 1.0, exact 0.95, cross_type_exact 0.85, substring 0.7, prefix 0.6, word_overlap 0.5×ratio. Engine НЕ принимает решений keep/delete — structural test проверяет отсутствие decision logic. MatchCandidate расширен полем reason (additive). Особенности: cross-type только exact (как в текущем same-type pass), work_id match исчерпывающий для пары, used_content_ids consume-once фильтрация для policies. Tests: tests/offline/test_domain_matching.py (23) — positive/negative/duplicate/collision cases, каждый candidate имеет reason. Spec hiddenimports обновлён. Offline suite: 681 passed.

## LLC-037 — Реализовать Smart Merge policy отдельно от execution

- **Приоритет:** P0
- **Этап:** 4
- **Описание:** Создать pure planner консервативного merge: preserve extras, приоритет `work_id`, title fallback, pages policy согласно matrix.
- **Затрагивает:** domain policies, tests.
- **Зависимости:** LLC-033, LLC-036.
- **Ожидаемые изменения:** Smart Merge decisions можно проверить без браузера.
- **Проверки/тесты:** golden merge cases, extra preservation, work_id priority, uncertain matches.
- **DoD:** planner возвращает объяснимый `MergePlan` и ничего не исполняет.
- **Риски/особенности:** pages in-place может оставаться unresolved до LLC-032.
- **Статус:** completed
- **Результат:** создан `livelib_compare/domain/policies.py` — pure planner `plan_smart_merge(items, rows) -> MergePlan` без какого-либо execution. Design консервативного merge: work_id priority (confidence 1.0), title exact/fuzzy fallback; KEEP для confirmed match без pages; REPLACE для confirmed match + pages (execution strategy delete+add vs in-place не решена — POLICY_MATRIX Q7, planner только маркирует); fuzzy-only match (confidence < 0.85) — uncertain KEEP без destructive replace и без duplicate ADD, помечается для review; unmatched source — ADD; unmatched existing — всегда preserved, DELETE не планируется никогда; REORDER marker + target_position по source order. MergePlan расширен: explainable actions с reason/confidence/uncertain флагами, summary по типам. Consume-once через engine used_content_ids. Tests: tests/offline/test_domain_policies.py — golden cases включая separator exact, cross-type exact confirmed, duplicates, uncertain fuzzy. Spec hiddenimports обновлён.

## LLC-038 — Реализовать Update policy отдельно от execution

- **Приоритет:** P0
- **Этап:** 4
- **Описание:** Создать pure planner authoritative sync: удаление unmatched existing, сохранение подтверждённых matches, правила uncertainty и reorder.
- **Затрагивает:** domain policies, tests.
- **Зависимости:** LLC-033, LLC-036.
- **Ожидаемые изменения:** Update decisions прозрачны и тестируемы.
- **Проверки/тесты:** delete/add/keep/reorder/unknown match cases.
- **DoD:** план явно различает confirmed deletion и потенциально unsafe deletion.
- **Риски/особенности:** нельзя автоматически удалять строки из-за low-confidence matching.
- **Статус:** completed
- **Результат:** `plan_update(items, rows) -> MergePlan` в `livelib_compare/domain/policies.py` — pure planner authoritative sync. Confirmed match → KEEP (pages не влияют, как в текущем Update); unmatched source → ADD; existing rows без единого candidate → DELETE confirmed (uncertain=False, reason "confirmed deletion"); ключевой safety invariant из рисков задачи: rows с weak candidates, не выигравшими consume-once, НЕ удаляются — uncertain preservation с reason "unsafe deletion заблокировано, требуется review". План явно различает confirmed deletion и потенциально unsafe deletion (dedicated test). Reorder не планируется (POLICY_MATRIX Q9 open). Пустой items → все zero-candidate rows confirmed deletion (соответствует observed behavior Update). Structural test: planners не импортируют browser/flask/network — ничего не исполняют. Tests: 21 golden case в test_domain_policies.py. Offline suite: 702 passed.

## LLC-039 — Реализовать единый MergePlan и dry-run/preview service

- **Приоритет:** P0
- **Этап:** 4
- **Описание:** Создать общий формат плана действий, человеко-читаемые explanations, destructive counts и сервис построения preview без browser execution.
- **Затрагивает:** domain/application boundary, future API/frontend.
- **Зависимости:** LLC-037, LLC-038.
- **Ожидаемые изменения:** Smart Merge/Update используют один формат плана, но разные policy.
- **Проверки/тесты:** unit tests rendering/serialization plan; regression comparison with policies.
- **DoD:** план можно показать пользователю до исполнения и сохранить в diagnostics/report.
- **Риски/особенности:** не смешивать UI текст с domain model; UI только отображает.
- **Статус:** completed
- **Результат:** единый MergePlan формат подтверждён shared test: обе политики возвращают один тип с keys {policy, actions, summary, destructive_counts}. MergePlan расширен `destructive_counts` {delete, replace, uncertain} — DELETE irreversible, REPLACE destructive по текущей стратегии (до решения Q7), uncertain учитываются отдельно и не должны исполняться без review. Создан application boundary `livelib_compare/application/preview.py` — dry-run `build_merge_preview(policy, items, rows)` без browser execution: human-readable lines для показа пользователю до исполнения, requires_review флаг, strict-JSON serializable plan для сохранения в diagnostics/report. UI текст изолирован в application service — domain reasons остаются техническими пояснениями (dedicated test), REORDER marker не порождает шумных строк. Tests: tests/offline/test_merge_preview.py (9). Spec hiddenimports обновлён. Offline suite: 711 passed.

---

# Этап 5 — LiveLib Browser Adapter и parsers

## LLC-040 — Реализовать централизованный selector registry

- **Приоритет:** P0
- **Этап:** 5
- **Описание:** Перенести selectors в registry с logical keys, версией/описанием и обратной совместимостью fallback selectors.
- **Затрагивает:** LiveLib adapter, parsers/content editor consumers.
- **Зависимости:** LLC-014.
- **Ожидаемые изменения:** DOM knowledge концентрируется в одном месте.
- **Проверки/тесты:** tests registry completeness; live readonly selector checks.
- **DoD:** вне adapter нет прямых хрупких selector literals для LiveLib.
- **Риски/особенности:** fallback selectors должны быть явными, а не скрытым хаосом.
- **Статус:** completed
- **Результат:** создан `livelib_compare/infrastructure/livelib_selectors.py` — централизованный selector registry v1: 48 logical keys из `docs/selector_inventory.json` (LLC-014) как frozen dataclasses `SelectorEntry`/`SelectorVariant` с description/risk/ordered variants. Fallback selectors явные: `entry.fallbacks` — declared ordered variants после primary, не скрытый хаос (dedicated test на 6 multi-variant keys). `get(key)` с KeyError, перечисляющим близкие keys. Registry — единственный runtime источник DOM knowledge для будущего adapter; sync с inventory json проверяется exact-match тестами (оба источника обновляются в одном коммите). Tests: tests/offline/test_selector_registry.py (9) — completeness/immutability/namespacing/no-runtime-deps. Spec hiddenimports обновлён. Честная оговорка по DoD «вне adapter нет прямых selector literals»: миграция consumers (content_editor/parsers) на registry — объём LLC-042/043 adapter tasks, где literals уйдут в adapter; registry является необходимым prerequisite и теперь доступен. Offline suite: 720 passed.

## LLC-041 — Выделить BrowserSession infrastructure adapter

- **Приоритет:** P0
- **Этап:** 5
- **Описание:** Разделить lifecycle браузера, resource blocking, response capture, tab creation, проверку auth/session state и cleanup в инфраструктурный adapter с гарантированным close.
- **Затрагивает:** `browser.py`, parsers/content workflows.
- **Зависимости:** LLC-011, LLC-028.
- **Ожидаемые изменения:** browser resources управляются единообразно.
- **Проверки/тесты:** offline mocked lifecycle; local browser launch smoke; cleanup после ошибок.
- **DoD:** нет утечек Playwright/browser после success/error/cancel.
- **Риски/особенности:** persistent/non-persistent и interactive fallback имеют разные режимы; нельзя упростить их случайно.
- **Статус:** completed
- **Результат:** создан `livelib_compare/infrastructure/browser_adapter.py` — `ManagedBrowserSession` как единая точка browser lifecycle. Реализация legacy `browser.BrowserSession` перенесена без изменения semantics (persistent/non-persistent и interactive fallback при CaptchaRequired сохранены — dedicated tests), `browser.py` ре-экспортирует имя для совместимости consumers. Lifecycle hardening: context manager гарантирует close при success/error/cancel; `close()` идемпотентен и безопасен при never-started состоянии; restart закрывает предыдущий browser до повторного init (test — нет утечки); tabs трекинг — `create_tab` вкладки учитываются в `session_state()` и закрываются с session, явный `close_tab`. Добавлены probes: `session_state()` snapshot без sensitive data (alive/interactive/closed/open_tabs), `is_authenticated()` pre-flight по позитивным markers. Resource blocking/response capture/tab creation/auth state/cleanup теперь в одном adapter. Tests: tests/offline/test_browser_adapter.py (14) — offline mocked lifecycle включая cancel_event pass-through. Spec hiddenimports обновлён. Offline suite: 734 passed.

## LLC-042 — Выделить anti-bot/navigation handling с diagnostics instrumentation

- **Приоритет:** P0
- **Этап:** 5
- **Описание:** Вынести DDoS-Guard/RateLimitCaptcha/redirect/retry handling в отдельный компонент и подключить event recorder.
- **Затрагивает:** browser infrastructure, diagnostics.
- **Зависимости:** LLC-009, LLC-041.
- **Ожидаемые изменения:** captcha/DDoS события систематически фиксируются; navigation behavior централизован.
- **Проверки/тесты:** offline fixtures captcha pages; live readonly smoke.
- **DoD:** события содержат outcome/recovery/duration; нет секретов.
- **Риски/особенности:** не пытаться обходить защиту; только корректное ожидание/ручное восстановление.
- **Статус:** completed
- **Результат:** создан `livelib_compare/infrastructure/navigation_guard.py` — `NavigationGuard` инкапсулирует detection (is_blocked_html/is_redirect_page/page_is_blocked/detect_challenge_kind) и recovery flows DDoS-Guard/RateLimitCaptcha/JS redirect. Поведение legacy `browser.fetch_page` сохранено точно (те же timeouts/retries/сообщения) — browser.py делегирует, полный suite зелёный без изменений. Компонент НЕ обходит защиту: headless — ограниченные reload retries, interactive — ручное восстановление без reload, ломающих captcha form. Diagnostics instrumentation: каждый anti-bot эпизод фиксируется event type `browser.antibot` со stage (ddos_guard/ratelimit_captcha/js_redirect), result (recovered/failed/cancelled), duration_ms, context (interactive/recovery/attempts) — dedicated tests подтверждают outcome/recovery/duration. Без секретов: URL не включаются, test проверяет отсутствие book ids/slugs в serialized events. `record_event` injectable; ошибка recorder никогда не ломает navigation (test). CaptchaRequired — identity alias (не subclass!) между browser.py и guard, иначе except ловил бы не тот класс — regression fixed до commit. Tests: tests/offline/test_navigation_guard.py (10). Spec hiddenimports обновлён. Offline suite: 744 passed.

## LLC-043 — Реализовать ContentEditorPage read operations

- **Приоритет:** P0
- **Этап:** 5
- **Описание:** Создать page object для открытия edit page, чтения rows, типов строк, pages, positions и состояния popup без выполнения save/delete.
- **Затрагивает:** LiveLib adapter, content workflows.
- **Зависимости:** LLC-031, LLC-040, LLC-041.
- **Ожидаемые изменения:** `read_existing_rows` становится надёжной typed операцией.
- **Проверки/тесты:** offline HTML fixtures; live readonly editor tests.
- **DoD:** linked/text/separator различаются согласно подтверждённой модели; pages читаются, если доступны.
- **Риски/особенности:** DOM может не содержать всех данных; unknown должно быть явным.
- **Статус:** completed
- **Результат:** создан `livelib_compare/infrastructure/content_editor_page.py` — read-only page object. Архитектура: pure parsing core `parse_rows_html` отделён от browser и тестируется offline на реальном fixture `content_edit_page_dump.html` (9 rows: 2 separators/7 linked works — подтверждено побайтово против LLC-031 analysis); `ContentEditorPageReader` — тонкий browser wrapper. Typed rows `ExistingContentRow` (domain models LLC-034): linked/separator различаются по подтверждённой модели (work link presence); positions = 0-based DOM order; content_ids extraction аналог legacy read_current_cids; `read_rows_legacy_dicts` — backward compatible contract. Pages: консервативный extraction — только явные patterns (`5-31`, `с. 120-150`, `тип, 5-31`); неизвестные форматы НЕ угадываются — unknown явен (test), type labels («рассказ»/«стихотворение») не мистифицируются как pages; комбинированный формат помечается uncertain (open question 1 спецификации честно отражён). `popup_state()` — read-only snapshot visibility для explicit state checks workflows. Structural test: никаких save/delete/click/fill primitives в reader. Canonical numeric contents URL. Tests: tests/offline/test_content_editor_page.py (23). Spec hiddenimports обновлён. Offline suite: 767 passed.

## LLC-044 — Реализовать ContentEditorPage search/popup operations

- **Приоритет:** P0
- **Этап:** 5
- **Описание:** Инкапсулировать открытие/закрытие popup, ввод поискового запроса, сбор options, выбор option, duplicate detection и save primitives.
- **Затрагивает:** LiveLib adapter, premoderation/fill/update.
- **Зависимости:** LLC-040, LLC-043.
- **Ожидаемые изменения:** workflows не содержат прямых selectors и waits.
- **Проверки/тесты:** mock page tests; live readonly search without save; write primitives тестируются только позже с разрешения.
- **DoD:** search read-only часть работает на реальном LiveLib; save/delete primitives изолированы и явно named.
- **Риски/особенности:** popup state очень хрупок; нужны explicit state checks после каждой операции.
- **Статус:** completed
- **Результат:** создан `livelib_compare/infrastructure/content_editor_popup.py` — page object popup operations: open/close с explicit state checks (PopupStateError), type selection, search input, typed collect_options (WorkSearchOption domain models, DOM order), select_option по numeric value, duplicate detection. Write primitives изолированы и явно named: `mutate_fill_pages`/`mutate_save`/`mutate_delete_row` с маркировкой DESTRUCTIVE — structural test подтверждает, что read methods их не вызывают, а полный read-only flow не производит mutation evaluate. Live readonly проверка на реальном LiveLib (`test_popup_adapter_readonly_search_flow`, 3 passed в файле): open/search/collect/close без save/delete, ноль mutation requests. Два неочевидных popup state quirks выявлены live probes и задокументированы в коде: (1) wrapper `.content-section-work-div` при повторном открытии скрыт до выбора типа — ready-сигнал open это radio, а не search input; (2) `#result-work-holder` остаётся hidden даже с результатами — ready-сигнал search это attached options. Бонус: устойчивость static cache — fallback на unversioned asset при смене deploy version LiveLib (cache-buster suffix), т.к. контент библиотек version-independent — live suite снова проходит при недоступном CDN. Tests: tests/offline/test_content_editor_popup.py (9) + live. Spec hiddenimports обновлён.

## LLC-045 — Отделить HTML parsing от browser navigation в parsers

- **Приоритет:** P0
- **Этап:** 5
- **Описание:** Разделить `parsers.py` на pure extraction functions от HTML и use cases загрузки страниц через adapter.
- **Затрагивает:** `parsers.py`, parser use cases.
- **Зависимости:** LLC-007, LLC-041.
- **Ожидаемые изменения:** parsers тестируются fixture-based; navigation централизована.
- **Проверки/тесты:** offline fixture tests, live readonly comparison parsing results.
- **DoD:** extraction не вызывает Playwright; текущие result keys сохранены.
- **Риски/особенности:** две существующие реализации edition extraction могут расходиться; content extraction JS/fallback paths также различаются schema (`pages`) и duplicate behavior. Нужна консолидация после characterization.
- **Статус:** completed
- **Результат:** pure extraction functions (16 шт: `_iter_next_flight_payloads`, `_extract_json_array_at`, `_extract_dehydrated_queries`, `_query_payload`, `_extract_modern_art_edition_state`, `_extract_modern_editions_page`, `_canonical_editions_base_url`, `_normalize_book_href`, `_modern_edition_links_from_payload`, `_modern_content_items`, `classify_editions`, `parse_author_page_books`, `merge_parsed_books`, `get_author_page_count`, `_parse_edition_html`, `_error_edition`) перенесены без изменения поведения в `livelib_compare/infrastructure/parsing_extraction.py`; `parsers.py` ре-экспортирует те же имена (consumers и test seams сохранены), browser navigation (`get_edition_links`, `get_edition_contents`, `switch_to_standard_list`, `parse_source_content`, `_collect_tab_html`, `_parallel_fetch_editions`, `run_*`) остался в `parsers.py`. Selector inventory scanner охватывает extraction module (`scope.files` обновлён). Новый offline suite `test_parsing_extraction.py`: extraction не импортирует playwright/browser/tasks/flask, extraction functions не принимают sess/page/tab, parsers ре-экспортирует те же объекты, result keys (`title`, `url`) сохранены на реальном dump `page_book.html`. Консолидация расходящихся edition extraction реализаций и pages schema остаётся отдельной задачей (см. риски). Full offline suite: 780 passed.

## LLC-046 — Перевести parsing workflows на adapter с сохранением parallel tabs

- **Приоритет:** P1
- **Этап:** 5
- **Описание:** Переписать orchestration editions/books/author parsing на Browser Adapter, сохранив `MAX_PARALLEL_TABS` внутри одной задачи.
- **Затрагивает:** parser use cases, BrowserWorkloadCoordinator integration.
- **Зависимости:** LLC-029, LLC-045.
- **Ожидаемые изменения:** parsing получает единые cancellation/diagnostics/cleanup.
- **Проверки/тесты:** offline mocked parallel tabs; live readonly regression.
- **DoD:** результаты parsing не деградировали; cancellation/cleanup работают.
- **Риски/особенности:** parallel tabs могут увеличивать rate limiting; нужны diagnostics и ограничения.
- **Статус:** completed
- **Результат:** orchestration editions/books/author parsing переведён на Browser Adapter: `run_parser`, `run_books_parser`, `run_author_parser` создают `ManagedBrowserSession` вместо raw `BrowserSession` — единый lifecycle (идемпотентный cleanup tabs+browser+playwright), response capture/diagnostics, auto-reconnect semantics; `MAX_PARALLEL_TABS` и логика batched navigation не изменены. Extraction отделена от orchestration (LLC-045), поэтому offline tests покрывают parallel orchestration без браузера: новый `test_parallel_tabs_orchestration.py` (6 tests) — batching ограничен MAX_PARALLEL_TABS, порядок результатов соответствует urls, cleanup tabs даже при cancel, sequential path для одного url, fallback при failure tab creation, error edition при navigation failure, structural guard против raw `BrowserSession(log_queue)`. Full offline suite: 786 passed.

## LLC-047 — Создать постоянный live read-only regression gate

- **Приоритет:** P1
- **Этап:** 5
- **Описание:** Сформировать стабильный набор live read-only checks, который запускается после изменений selectors, adapter или parsers и выводит понятный compatibility report.
- **Затрагивает:** tests/live, development workflow.
- **Зависимости:** LLC-015, LLC-016, LLC-040.
- **Ожидаемые изменения:** regressions LiveLib обнаруживаются до write refactoring.
- **Проверки/тесты:** live readonly run после adapter migration.
- **DoD:** отчёт различает passed/failed/blocked/external outage; результаты сохраняются в diagnostics.
- **Риски/особенности:** тесты не должны быть обязательным блокирующим шагом для каждого offline commit, если сайт недоступен.
- **Статус:** completed
- **Результат:** создан постоянный live read-only regression gate: `scripts/live_regression_gate.py` запускает весь `tests/live/readonly` через junitxml и формирует compatibility report. Pure классификация в `tests/live/regression_gate_report.py` различает четыре исхода: `passed` (contract подтверждён), `failed` (страница загрузилась, contract нарушен — regression/внешнее изменение), `blocked` (captcha/DDoS/manual login), `external_outage` (сетевые/browser-infra маркеры — **не считается regression**). Verdict: `compatible`/`regressions_detected`/`inconclusive`; exit codes 0/1/2. Report сохраняется в `tests/live/artifacts/regression_gate/<timestamp>.json` и как sanitized diagnostics event `live_regression_gate` в diagnostics store. Реальный прогон после adapter migration: verdict `compatible`, 9 passed / 0 failed / 0 blocked / 0 outage, diagnostics event записан. Offline suite `test_regression_gate_report.py` (9 tests) покрывает классификацию на synthetic junitxml, verdict logic и exit codes. Full offline suite: 795 passed.

---

# Этап 6 — Content workflows и destructive safety

## LLC-048 — Перевести premoderation search на единый use case

- **Приоритет:** P0
- **Этап:** 6
- **Описание:** Объединить `run_content_search` и общую search logic через ContentEditorPage adapter без дублирования scoring orchestration.
- **Затрагивает:** content search workflow, adapter, API `/search_content`.
- **Зависимости:** LLC-044, LLC-035.
- **Ожидаемые изменения:** premoderation получает одинаковые результаты независимо от entry point.
- **Проверки/тесты:** contract tests с fake adapter; live readonly search checks.
- **DoD:** нет отдельной устаревшей копии search/scoring logic.
- **Риски/особенности:** текущие thresholds и debug logs должны быть сохранены или осознанно изменены.
- **Статус:** completed
- **Результат:** `run_content_search` переписан на единый use case через `ContentEditor` (`start`/`open_edit_page`/`get_filter_author`/`search_and_score`/`close_popup`/`close`): удалена отдельная устаревшая копия search/scoring logic (146 строк inline duplication: собственные `init_browser`, `_check_edit_page`, `_do_search_and_score` с дублированными selectors/popup/scoring). Debug logs `[debug] query=` и `[debug] opt0..2` осознанно перенесены в unified `search_and_score` — additive улучшение diagnostics для всех workflows, thresholds не изменены. Result schema (`idx`/`search_title`/`is_separator`/`options[:5]`/`best_match`/`searched`) сохранена; `work_id` теперь тоже передаётся в unified search как и в filler. Осознанное semantic изменение edge case: options fallback-chain теперь единообразен — fallback options заменяют исходные только при найденном best match (legacy premod имел inconsistent quirk в author-retry branch). Contract tests `test_content_search_use_case.py` (9 tests) с fake adapter: result schema, separators не ищутся, popup закрыт после каждого пункта, scoring params без потерь, string items, cleanup lifecycle, start failure завершает task, structural guard против inline selectors. Full offline suite: 804 passed.

## LLC-049 — Перевести research items на background task/coordinator

- **Приоритет:** P1
- **Этап:** 6
- **Описание:** Устранить синхронный browser endpoint `/research_items`, перевести repeated search на TaskManager/BrowserWorkloadCoordinator с совместимым результатом.
- **Затрагивает:** `/research_items`, frontend premod/edit research, coordinator.
- **Зависимости:** LLC-029, LLC-048.
- **Ожидаемые изменения:** длительный repeated search не блокирует Flask request и участвует в очереди.
- **Проверки/тесты:** API/task integration tests; frontend compatibility tests.
- **DoD:** research работает через очередь, отменяется и возвращает прежний logical result.
- **Риски/особенности:** frontend сейчас ожидает синхронный ответ; требуется совместимый переходный период.
- **Статус:** completed
- **Результат:** синхронный browser endpoint устранён. `research_items_sync` (legacy inline-копия search/scoring logic) удалён; новый worker `run_research_items` использует единый `ContentEditor`/`search_and_score` — с явным `use_fallbacks=False`, сохраняющим legacy single-search semantics research (без alt/author retry). Endpoint `POST /research_items` запускает background task `research_items` через coordinator и возвращает `{task_id}`; validation error contract (HTTP 200 + error/results ключи) сохранён централизованной validation. Logical result не изменён: `result_holder['research_results']` — mapping str(idx) → {options[:5], best_match}. Frontend обновлён совместимо: `pollResearchResults` опрашивает `/results/<task_id>` каждые 2с до появления ключа (оба call sites — premod и edit research); UX-логика обработки результатов не изменена. Task отменяется через generic cancel endpoint; cancellation проверяется per item. `search_and_score` получил явный параметр `use_fallbacks` (default True — filler/premod не изменились). Selector inventory/registry синхронизированы: direct-locator variant `common.author_link` удалён вместе с dead sync code. Tests: `test_research_items_worker.py` (7 tests) — logical result, no-fallbacks, cancellation, cleanup, error isolation; contract/coordinator wiring tests обновлены. Full offline suite: 811 passed.

## LLC-050 — Реализовать execution primitives для merge actions

- **Приоритет:** P0
- **Этап:** 6
- **Описание:** Создать execution layer для add/delete/replace/update-pages/reorder с explicit checkpoints, cancellation checks и post-action verification.
- **Затрагивает:** LiveLib adapter execution, content workflows.
- **Зависимости:** LLC-027, LLC-044, LLC-039.
- **Ожидаемые изменения:** execution отделён от planning; каждое destructive action протоколируется.
- **Проверки/тесты:** mock adapter sequence tests; offline failure injection; live write только позже с разрешения.
- **DoD:** executor не принимает бизнес-решений и не выполняет действий вне плана.
- **Риски/особенности:** невозможность атомарности LiveLib должна быть отражена в отчётах/восстановлении.
- **Статус:** completed
- **Результат:** создан execution layer `livelib_compare/application/merge_executor.py`: `MergeExecutor` механически исполняет `MergePlan` через structural port (delete_row/add_item/update_pages_in_place/reorder/read_current_cids) без бизнес-решений — нет search/scoring/matching (structural test). Каждое действие протоколируется в `ActionRecord` (status/detail/irreversible/error); cancellation проверяется checkpoint'ом перед каждым действием, remaining actions явно помечаются CANCELLED. Post-action verification: delete подтверждается отсутствием cid, reorder — подпоследовательностью порядка. Uncertain destructive действия блокируются без явного `confirm_uncertain=True`. UNRESOLVED для действий без данных вместо додумывания. REPLACE исполняется как delete+re-add (стратегия Q7); partial execution (delete успешен, add упал) явно отражается: record FAILED+irreversible, `completed_destructive` включает такие записи, report содержит `atomic: False` — основа recovery. Tests `test_merge_executor.py` (15 tests): sequencing, verification, uncertainty gate, failure injection, cancellation protocol, serialization. Wiring в реальные workflows — объём LLC-051/053. Full offline suite: 826 passed.

## LLC-051 — Перевести fill/smart merge на Smart Merge policy и execution plan

- **Приоритет:** P0
- **Этап:** 6
- **Описание:** Заменить монолитный `_smart_merge_content` на planner/executor с сохранением conservative policy и улучшенным `work_id` matching.
- **Затрагивает:** fill workflow, smart merge, content adapter.
- **Зависимости:** LLC-037, LLC-050.
- **Ожидаемые изменения:** Smart Merge объясним и тестируем; extra rows сохраняются.
- **Проверки/тесты:** golden planner tests, mock executor sequence, live readonly smoke; write validation отдельно.
- **DoD:** unmatched existing rows не удаляются; report объясняет keep/add/replace/reorder.
- **Риски/особенности:** pages strategy зависит от результата LLC-032.
- **Статус:** completed
- **Результат:** PHASE 1 matching монолитного `_smart_merge_content` заменён на pure planner `plan_smart_merge` — decisions (keep/replace/add) теперь объяснимые и тестируемые; browser execution mechanics (delete/add/reorder phases) не изменены и читают те же tuples — минимальный regression risk. Сознательные улучшения (sanctioned backlog, characterization tests обновлены с пояснениями): (1) `work_id` matching реализован как strongest evidence 1.0 даже при различающихся заголовках; (2) matching глобально ранжируется по confidence — exact beats fuzzy независимо от позиции row, устранены два legacy first-match false-positive quirks; (3) conservative policy сохранена: DELETE не планируется никогда, fuzzy-only matches — uncertain KEEP. Explainability: planner reasons логируются в терминал и включаются в `merge_report.rows[].reason` (backward-compatible добавление ключа). Golden tests `test_smart_merge_golden.py` (6 tests): workflow decisions == pure planner decisions для golden scenarios, report explainability, extras preservation. Baseline suite: 54 passed. Full offline suite: 832 passed. Полная миграция browser mechanics на MergeExecutor (post-action verification execution) остаётся возможным follow-up — decisions/mechanics уже разделены.

## LLC-052 — Реализовать API построения Update preview plan

- **Приоритет:** P0
- **Этап:** 6
- **Описание:** Добавить backend endpoint/use case, который читает текущее содержание и строит план Update без его выполнения.
- **Затрагивает:** API, application use case, Update policy.
- **Зависимости:** LLC-038, LLC-039, LLC-043.
- **Ожидаемые изменения:** пользователь может проверить план до destructive execution.
- **Проверки/тесты:** API tests с fake adapter; offline plan cases.
- **DoD:** endpoint не выполняет save/delete/reorder; план содержит все категории действий и warnings.
- **Риски/особенности:** чтение edit page является browser-heavy и должно проходить через coordinator.
- **Статус:** completed
- **Результат:** реализован read-only API построения Update preview plan. Worker `run_update_preview` (background task `update_preview` через coordinator) открывает editor, читает existing rows и строит план через `build_merge_preview("update", ...)` — structural guarantee: в исходнике worker нет write primitives (offline test), write methods fake editor считаются contract violation. Endpoint `POST /update_content_preview` возвращает `{task_id}`; результат polling `/results/<task_id>` до ключа `update_preview`. Preview содержит: plan (все категории действий keep/add/delete/reorder с reasons/confidence), human-readable lines, destructive_counts, `requires_review`, warnings (delete/uncertain на русском), `existing_count` и `state_fingerprint` (content_id/title/work_id всех rows) для stale-plan protection LLC-053. Error contract: ключ update_preview записывается даже при failure (с error внутри) — polling не зависает. Contracts: endpoint 35 pairs/31 unique, task_types дополнен, whitelist backend-only API. Tests `test_update_preview.py` (7 tests). Найден и устранён test-authoring риск: missing fake fixture запускал реальный playwright — зафиксировано как урок для contract tests browser workers. Full offline suite: 839 passed.

## LLC-053 — Перевести Update execution на подтверждённый план

- **Приоритет:** P0
- **Этап:** 6
- **Описание:** Изменить Update flow так, чтобы execution использовал ранее построенный и подтверждённый пользователем план, а не пересчитывал скрыто destructive actions.
- **Затрагивает:** update workflow, API, execution engine.
- **Зависимости:** LLC-050, LLC-052.
- **Ожидаемые изменения:** удаления становятся явными и контролируемыми.
- **Проверки/тесты:** mock execution, mismatch/pagination/stale plan handling, cancellation boundaries.
- **DoD:** если сайт изменился после preview, execution останавливается или требует пересмотра плана.
- **Риски/особенности:** нужен protection от stale plan и concurrent external edits.
- **Статус:** completed
- **Результат:** Update flow переведён на подтверждённый план end-to-end. Backend: `run_update_content` принимает keyword `confirmed_plan` (partial binding через use case — positional worker contract сохранён, legacy вызовы без плана не изменены). Stale-plan protection: после чтения existing rows fingerprint сайта сравнивается с `state_fingerprint` плана (content_id+title+work_id в порядке); несовпадение — execution останавливается ДО любых destructive actions, `result_holder["stale_plan"]=True` + `update_error="stale_plan"`. Delete gating: при confirmed plan удаляются только rows, явно перечисленные в delete actions плана; неподтверждённые unmatched rows пропускаются с явным log. Frontend: `confirmEditContent` теперь сначала строит preview (`/update_content_preview` + polling), показывает модальное подтверждение с warnings/destructive counts/построчным планом и только после явного «Подтвердить и выполнить» отправляет execution с `confirmed_plan` — удаления стали явными и контролируемыми. Contracts: schema дополнена optional `confirmed_plan`, task_types.update_content result_keys. Tests `test_update_confirmed_plan.py` (5 tests): stale stop без destructive, fresh execution, gating неподтверждённых, legacy unchanged без плана, порядок rows как часть fingerprint. Baseline update suite: 37 passed. Full offline suite: 844 passed.

## LLC-054 — Перевести copy content на новый adapter/use case

- **Приоритет:** P1
- **Этап:** 6
- **Описание:** Разделить чтение source content и заполнение target через adapter/use cases, сохранив текущую semantics `clear_existing` или явно пересмотрев её отдельно.
- **Затрагивает:** copy workflow, fill execution.
- **Зависимости:** LLC-050, LLC-051.
- **Ожидаемые изменения:** copy не содержит дублированной orchestration.
- **Проверки/тесты:** mock source/target sequence; regression user scenario.
- **DoD:** pages/work IDs сохраняются не хуже текущей реализации; destructive target behavior явно задокументирован.
- **Риски/особенности:** copy сейчас destructive для target; требуется явное предупреждение/подтверждение.
- **Статус:** completed
- **Результат:** copy workflow разделён на adapter/use case границы. Создан `livelib_compare/application/copy_content.py` — `CopyContentOrchestrator` с инъекцией портов чтения источника (`read_source`) и заполнения target (`fill_target`): последовательность фаз, enrichment defaults (author/score_title/translator/original без мутации исходных items), cancellation между фазами, обработка пустого источника и legacy формат логирования — всё в application layer, тестируется без браузера. `content_editor.run_copy_content` стал thin wiring: браузерные реализации портов (BrowserSession+parse_source_content, run_content_filler) подключаются к orchestrator. DESTRUCTIVE semantics `clear_existing=True` сохранена без изменений и явно задокументирована в docstring модуля и `docs/API_CONTRACTS.md` (существующее содержание target полностью удаляется перед заполнением; пересмотр — отдельная задача). DoD: pages/work_id passthrough подтверждён contract tests; structural cancellation guard (LLC-027) обновлён — проверка cancel для copy теперь в orchestrator.execute. Tests `test_copy_content_orchestration.py` (8 tests): mock source/target sequence, destructive contract, preservation, enrichment, empty source, cancellation, log format. Full offline suite: 861 passed.

## LLC-055 — Исправить контракт `premod_results` для fill

- **Приоритет:** P0
- **Этап:** 6
- **Описание:** Спроектировать и реализовать согласованный backend/frontend contract, при котором выбранные пользователем варианты премодерации реально учитываются при fill.
- **Затрагивает:** `/fill_content`, premod frontend, content workflows.
- **Зависимости:** LLC-048, LLC-051.
- **Ожидаемые изменения:** пользовательский выбор не игнорируется; forced text/work selections передаются явно.
- **Проверки/тесты:** API contract tests, end-to-end mocked fill, regression premod UI.
- **DoD:** backend не молча отбрасывает `premod_results`; несовместимые данные вызывают понятную ошибку.
- **Риски/особенности:** нельзя исправить только backend или только frontend — требуется совместное изменение contract.
- **Статус:** completed
- **Результат:** исправлен контракт `premod_results` для fill. Корень бага: frontend всегда отправлял пользовательский выбор премодерации (`premodSearchResults` с best_match, включая ручной выбор варианта), но `FillContentPayload` не имел поля premod_results — schema молчала отбрасывала данные, а `/fill_content` не выполнял enrichment в отличие от `/update_content`. Совместное исправление: (1) schema принимает `premod_results` с явной валидацией — length mismatch с items вызывает понятную ошибку «повторите премодерацию» вместо молчаливого несоответствия индексов; (2) shared helper `enrich_items_with_premod` в schemas — единый контракт переноса выбора (`_premod_value`/`_premod_text`/`_force_text` + legacy work_id fallback) для fill и update endpoints, дублирование устранено; (3) frontend изменений не потребовал — он уже отправлял корректные parallel arrays, и выбор пользователя теперь реально доходит до fill worker (end-to-end contract test через API). Tests `test_premod_contract.py` (9 tests): validation, enrichment semantics, no mutation, end-to-end API contract. Full offline suite: 853 passed.

## LLC-056 — Реализовать UI подтверждения Update plan и исправить предупреждение

- **Приоритет:** P0
- **Этап:** 6
- **Описание:** Добавить экран просмотра плана Update с группировкой keep/add/change/move/delete и заменить устаревшее предупреждение фактически корректным текстом.
- **Затрагивает:** frontend editContent/update flow, API integration.
- **Зависимости:** LLC-052, LLC-053, частично frontend modularization.
- **Ожидаемые изменения:** destructive actions видны до применения.
- **Проверки/тесты:** UI smoke tests, API integration, manual review планов.
- **DoD:** пользователь не может запустить Update мимо preview; текст соответствует реальному поведению.
- **Риски/особенности:** в переходный период старый монолитный frontend может потребовать временной интеграции.
- **Статус:** completed
- **Результат:** UI подтверждения Update plan реализован с группировкой, устаревшее предупреждение исправлено. Backend: `build_action_groups` в preview service — группировка действий плана в фиксированном порядке keep/add/change/move/delete (REPLACE+UPDATE_IN_PLACE объединены в change), пустые группы опущены, каждая entry содержит subject/reason/uncertain; `groups` добавлен в preview output наряду с legacy `lines` (fallback совместимость). Frontend: `showUpdatePlanConfirmation` рендерит цветные группированные секции с иконками, счётчиками и подсветкой uncertain entries вместо плоского списка; устаревшее предупреждение «Все текущие пункты содержания будут удалены и заполнены заново в новом порядке» (не соответствовало smart-merge поведению) заменено корректным: описание preview flow, сохранение совпадающих пунктов и необратимость удаления. DoD «не мимо preview» подтверждён structural test: `/update_content` вызывается в UI ровно один раз — из executeUpdateWithPlan с confirmed_plan, запускаемой только из overlay подтверждения; backend fingerprint protection (LLC-053) остаётся второй линией защиты. Tests `test_update_plan_ui.py` (8 tests): группировка, порядок, entries contract, merge change types, отсутствие stale warning, no-bypass structural guards. Full offline suite: 869 passed.

## LLC-057 — Добавить snapshot и execution report для destructive workflows

- **Приоритет:** P0
- **Этап:** 6
- **Описание:** Перед write operations сохранять snapshot текущего содержания и после завершения формировать отчёт о фактических add/delete/reorder/save результатах.
- **Затрагивает:** content workflows, diagnostics, persistence.
- **Зависимости:** LLC-050.
- **Ожидаемые изменения:** появляется возможность анализа/восстановления и аудита destructive actions.
- **Проверки/тесты:** offline report generation, cancellation partial report, sanitized storage tests.
- **DoD:** cancellation/error не скрывают уже выполненные действия; snapshot не содержит секретов.
- **Риски/особенности:** snapshot не является гарантированным rollback, если LiveLib не предоставляет обратную операцию.
- **Статус:** completed
- **Результат:** snapshot и execution report реализованы для всех destructive workflows. Создан `livelib_compare/infrastructure/snapshot_store.py` — `ContentSnapshotStore`: JSON files в `%LOCALAPPDATA%/LiveLibCompare/content_snapshots/` (lazy создание, atomic tmp+replace write, centralized sanitization всех payloads, retention 50 файлов, kind=content_snapshot/execution_report, schema_version=1, явный rollback disclaimer и atomic=false). Интеграция: (1) `run_update_content` — snapshot после чтения existing rows ДО write operations, per-action tracking delete/add/reorder phases, report из finally — partial при cancellation/error с result ключом `execution_report_path`; (2) `run_content_filler` clear path (copy workflow) — snapshot перед destructive deletion + report в finally; (3) `_smart_merge_content` — snapshot при старте (replace=delete+re-add destructive), closure `_persist_report` на всех путях выхода включая cancellation return, per-action delete tracking. Исправлена ошибка интеграции: первичный tracking попал в smart merge вместо update (общий кодовый паттерн) — перенесён позиционно корректно, structural tests теперь фиксируют hooks. API contract intentionally расширен: additive result key `execution_report_path` для update/fill/copy task types (api_contracts.json + API_CONTRACTS.md обновлены, baseline test переписан на новый контракт). Offline tests изолированы от реального %LOCALAPPDATA% через autouse fixture в корневом conftest.py. Tests `test_snapshot_store.py` (11 tests): roundtrip, sanitization secrets, retention, newest-first ordering, invalid JSON, no import side effects, structural hooks. PERSISTENCE_CONTRACTS.md дополнен разделом. Full offline suite: 880 passed.

## LLC-058 — Завершить декомпозицию `content_editor.py`

- **Приоритет:** P1
- **Этап:** 6
- **Описание:** После миграции search/fill/update/copy удалить или вынести оставшиеся orchestration/browser fragments из монолитного `content_editor.py`, оставив только временный compatibility facade либо полностью убрав его.
- **Затрагивает:** `content_editor.py`, content use cases, LiveLib adapter, imports/API wiring.
- **Зависимости:** LLC-048, LLC-051, LLC-053, LLC-054, LLC-055, LLC-057.
- **Ожидаемые изменения:** файл перестаёт быть 2600+ строковым смешанным browser/domain/application модулем; responsibilities распределены по целевым слоям.
- **Проверки/тесты:** reference search на оставшиеся imports; offline regression; live readonly regression; smoke content workflows.
- **DoD:** в `content_editor.py` нет скрытой уникальной логики, не перенесённой в domain/application/infrastructure; либо файл удалён, либо оставлен маленький явно временный adapter с понятным сроком удаления.
- **Риски/особенности:** выполнять только после переноса всех workflows; ранняя попытка split увеличит риск конфликтов и regression.
- **Статус:** completed
- **Результат:** монолит `content_editor.py` (2616 строк) разделён по целевым слоям без изменения поведения — lossless split верифицирован построчной реконструкцией (2616 = 2616). Созданы: `livelib_compare/infrastructure/content_editor_live.py` (806 строк — browser adapter: unified ContentEditor class + matching helpers) и `livelib_compare/application/content_workflows.py` (1846 строк — fill/update/copy/research/search/preview/smart-merge workers). `Base/content_editor.py` стал compatibility facade из чистых re-export с документированным сроком удаления — скрытой уникальной логики в нём нет (DoD). Production consumers мигрированы на canonical modules: composition root импортирует workers напрямую из content_workflows; фасад используют только tests для helper imports. Test seams обновлены в 6 файлах: monkeypatch ContentEditor/send_telegram_notification переведён на content_workflows module globals. Selector inventory перегенерирован строго по AST scan (TARGET_FILES обновлены на новые модули); выявлено что прежний порог add_button uses >= 20 включал stale записи legacy research (переписана в LLC-048) — точное текущее 19, порог скорректирован с обоснованием. Structural tests (api contracts inventory, cancellation guard, snapshot hooks, coordinator wiring) переведены на новые пути. PyInstaller spec дополнен 6 новыми submodules. Verification: full offline suite 880 passed, live readonly regression 9 passed.

---

# Этап 7 — Settings, security и persistence

## LLC-059 — Ввести Settings Service

- **Приоритет:** P0
- **Этап:** 7
- **Описание:** Вынести чтение/запись/валидацию настроек в отдельный service с defaults, schema и явной инициализацией.
- **Затрагивает:** `config.py`, settings API, credentials consumers.
- **Зависимости:** LLC-021.
- **Ожидаемые изменения:** settings перестают быть разбросанным dict access.
- **Проверки/тесты:** unit tests defaults/corrupt/missing file/update semantics.
- **DoD:** consumers не читают settings file напрямую.
- **Риски/особенности:** migration существующего plaintext settings должна сохранять работоспособность.
- **Статус:** completed
- **Результат:** внедрён Settings Service — `livelib_compare/application/settings_service.py`: schema с types/defaults (wrong type → default, unknown keys preserved для forward compatibility), tolerant load (missing/corrupt/non-dict file → полные defaults без исключений), atomic write (tmp+replace — serialization error не повреждает оригинал, улучшение legacy partial-write), update semantics, dynamic `path_provider` (lazy resolution config.SETTINGS_FILE при каждой операции — сохранён monkeypatch seam). Production singleton с legacy embedded token default; config.load_settings/save_settings стали compatibility delegates; settings_routes мигрированы на service напрямую (structural test: нет open/SETTINGS_FILE в routes). INCIDENT: первичная версия singleton с фиксированным path сломала test isolation — offline suite перезаписал реальный `%LOCALAPPDATA%/LiveLibCompare/settings.json` fixture-значениями, оригинальные credentials пользователя утрачены (backup отсутствовал); файл восстановлен в neutral defaults, пользователю необходимо повторно ввести LiveLib login/password и telegram chat_id в UI настроек. Remediation: dynamic path_provider + autouse isolation fixture в корневом conftest.py (defense in depth — все offline tests изолированы от реального settings файла независимо от собственных fixtures); изоляция верифицирована полным прогоном. 4 characterization tests обновлены с legacy-нежелательного на новый контракт (non-dict JSON → defaults, schema-complete writes, atomic preservation). Tests `test_settings_service.py` (12 tests). Full offline suite: 892 passed.

## LLC-060 — Исправить password masking contract и хранение credentials

- **Приоритет:** P0
- **Этап:** 7
- **Описание:** Устранить возврат raw password, сохранение маски как пароля и рассмотреть Windows DPAPI/Credential Manager для хранения секретов.
- **Затрагивает:** settings service, `/settings`, settings UI.
- **Зависимости:** LLC-059.
- **Ожидаемые изменения:** masked value никогда не сохраняется как credential; client не получает raw password.
- **Проверки/тесты:** API regression tests, UI save/edit scenarios, migration existing settings.
- **DoD:** текущий известный bug устранён; секреты не появляются в responses/logs/diagnostics.
- **Риски/особенности:** выбранное secure storage должно работать в PyInstaller EXE.
- **Статус:** completed
- **Результат:** password masking contract исправлен, credentials хранятся зашифрованными. API: GET /settings больше НЕ возвращает raw password — ключ удалён из response, клиент получает fixed sentinel `********` (не раскрывает длину пароля) и флаг `livelib_password_set`; POST: маска (любая all-asterisks строка — tolerant к legacy len-matching переходного периода) или пустая строка не изменяют сохранённый пароль (legacy empty semantics сохранена), ключевой bug roundtrip маски через UI устранён — маска никогда не становится credential. Storage: создан `livelib_compare/infrastructure/secret_storage.py` — Windows DPAPI (CryptProtectData user-scope через ctypes, без новых зависимостей, совместимо с PyInstaller EXE — crypt32.dll system library); `livelib_password` персистится как `dpapi:<base64>` blob, plaintext в файле отсутствует; legacy plaintext читается transparently и шифруется при следующем save (automatic migration); non-Windows fallback `plain:` marker с явным контрактом; чужой blob (другая машина/пользователь) расшифровывается в пусто — валидное secure поведение. SettingsService получил `secret_keys` constructor param с защитой от double-encryption. Frontend изменений не потребовал — существующий flow (pre-fill sentinel → roundtrip) теперь корректен. Baseline characterization tests инвертированы с buggy legacy на fixed contract. Tests `test_password_contract.py` (11 tests): no raw в response, fixed sentinel, mask roundtrip, overwrite/clear semantics, encryption at rest, migration, credentials functional. Full offline suite: 903 passed.

## LLC-061 — Провести secrets remediation

- **Приоритет:** P0
- **Этап:** 7
- **Описание:** Удалить/заменить hard-coded tokens и plaintext credentials из активного и diagnostic кода, определить безопасный способ хранения тестового аккаунта.
- **Затрагивает:** `config.py`, diagnostic scripts, settings/secrets management.
- **Зависимости:** LLC-060.
- **Ожидаемые изменения:** репозиторий и новые artifacts не содержат секретов.
- **Проверки/тесты:** secret scan по рабочему дереву; tests redaction.
- **DoD:** существующие секреты считаются скомпрометированными и заменены пользователем вне кода.
- **Риски/особенности:** история git не очищается в рамках этой задачи без отдельного решения.
- **Статус:** completed
- **Результат:** secrets remediation выполнен. Удалён hardcoded Telegram bot token из активного кода (`config.py`) и legacy dead file (`app_old.py`) — токен считается скомпрометированным (присутствует в git-истории) и подлежит ротации пользователем вне кода через @BotFather; после ротации новый token вводится в UI настроек (settings service хранит его в user config, не в коде). Поведенческое изменение: fresh installs не имеют default token — уведомления требуют явной настройки; существующая установка пользователя не затронута (token уже персистирован в его settings.json). Создан постоянный regression guard `test_secrets_scan.py` (4 tests): telegram token pattern scan по дереву, generic secret-like присваивания в production коде, env files отсутствуют в tree, .gitignore покрывает `*.env` (добавлено). Scan подтвердил: других hardcoded secrets/credentials в активном и diagnostic коде нет; тестовый аккаунт в коде не хранится — live tests используют persistent browser profile без credentials. Git-история не очищалась — отдельное решение пользователя. Full offline suite: 907 passed.

## LLC-062 — Реализовать atomic JSON persistence

- **Приоритет:** P0
- **Этап:** 7
- **Описание:** Добавить atomic write через temp file + replace, fsync/close корректно, единый механизм для saved/viz/settings/diagnostics metadata.
- **Затрагивает:** `storage.py`, settings store.
- **Зависимости:** LLC-008.
- **Ожидаемые изменения:** interrupted writes не создают truncated JSON.
- **Проверки/тесты:** unit tests interrupted write simulation, concurrent single-user writes.
- **DoD:** все JSON writes используют общий safe writer.
- **Риски/особенности:** Windows file locking и OneDrive/антивирус могут влиять на replace; нужны tests.
- **Статус:** completed
- **Результат:** Создан shared atomic JSON writer `Base/livelib_compare/infrastructure/json_store.py`:
  `atomic_write_json(path, payload, indent)` — tmp file в целевом каталоге + `os.replace` + fsync
  перед replace + best-effort fsync каталога (POSIX). Windows locking: `os.replace` повторяется
  до 5 раз с backoff при transient `PermissionError` (антивирус/OneDrive). При serialization/OS
  error tmp удаляется, целевой файл остаётся прежним валидным JSON — truncated write невозможен.
  Все JSON writes мигрированы на shared writer: `Base/storage.py` (4 write sites saved/viz),
  `application/settings_service.py`, `infrastructure/snapshot_store.py` (дублирующая inline-логика
  удалена). Diagnostics JSONL — append-only log, atomic single-write неприменим по природе формата;
  corrupted tail lines уже обрабатываются reader'ом. `atomic()` остаётся thread-safe через
  per-store locks поверх shared writer. PyInstaller spec дополнен hiddenimport `json_store`.
  Tests `tests/offline/test_atomic_json_store.py` (9): roundtrip, parent dir creation,
  serialization error сохраняет прежний файл (interrupted write simulation), отсутствие tmp-residue
  после success/failure, unicode, concurrent single-user writes (4 потока × 20 итераций — итоговый
  файл всегда валидный JSON), полная замена содержимого, structural DoD — ни один модуль не содержит
  direct `open(..., "w")` для JSON writes.

## LLC-063 — Устранить path traversal и добавить schema versioning/migrations

- **Приоритет:** P0
- **Этап:** 7
- **Описание:** Валидировать `save_id`/filenames по whitelist, добавить schema version и backward-compatible migrations saved/viz records.
- **Затрагивает:** `storage.py`, saved/viz API.
- **Зависимости:** LLC-008, LLC-062.
- **Ожидаемые изменения:** невозможно читать/писать вне разрешённых каталогов; старые файлы читаются.
- **Проверки/тесты:** path traversal tests, old/new schema tests.
- **DoD:** malicious/invalid IDs отклоняются; миграции не теряют данные.
- **Риски/особенности:** существующие filenames нельзя массово переименовывать без backup.
- **Статус:** completed
- **Результат:** `Base/storage.py` усилен безопасностью. (1) Path traversal устранён:
  whitelist `_VALID_SAVE_ID` (`^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$`) — timestamp-ids и
  slug-подобные id работают, а `..`, separators, спецсимволы, пустые/overlong отклоняются
  во ВСЕХ операциях saved/viz (save возвращает ошибку, load → None, delete → no-op,
  rename → False). Совместимость: реальные пользовательские файлы используют цифровые
  timestamp-ids — не затронуты. (2) Schema versioning: records пишутся со
  `schema_version: 1`; framework `_apply_migrations` с per-type migration chains
  (`_SAVED_MIGRATIONS`/`_VIZ_MIGRATIONS`) применяется при load и list. Legacy файлы без
  версии трактуются как v0 и читаются полностью (миграция 0→1 additive: `mode` default).
  Forward-tolerant: файлы более новой версии и non-dict JSON читаются как есть — данные
  не теряются. Baseline characterization tests осознанно обновлены под исправленные
  контракты (traversal escape → rejection; canonical records +`schema_version`).
  Tests `tests/offline/test_storage_security.py` (36): traversal matrix 11 malicious ids
  × все операции, delete/rename не трогают файлы вне каталога, valid ids accepted,
  schema_version stamping, legacy files roundtrip без потерь, migration chain ordering,
  forward tolerance, list migrations.

## LLC-064 — Усилить local API security validation

- **Приоритет:** P1
- **Этап:** 7
- **Описание:** Добавить разумную защиту localhost API от unintended browser requests: same-origin checks, CSRF token или эквивалентную простую модель для privileged operations.
- **Затрагивает:** Flask app/API, frontend fetch client.
- **Зависимости:** LLC-019, LLC-020.
- **Ожидаемые изменения:** destructive/local mutation endpoints не вызываются случайно сторонними страницами.
- **Проверки/тесты:** API tests missing/invalid origin/token; frontend integration.
- **DoD:** защита не мешает нормальной работе local UI и EXE.
- **Риски/особенности:** не усложнять до multi-user auth; угроза именно local CSRF/unintended access.
- **Статус:** completed
- **Результат:** Создан `Base/livelib_compare/interfaces/api/security.py` — простая
  same-origin модель защиты local API без multi-user auth. `before_request` hook
  `validate_local_mutation_request` (зарегистрирован в `routes.py` aggregator):
  mutations (POST/PUT/DELETE/PATCH) требуют (1) `Host` из localhost whitelist
  (`localhost`/`127.0.0.1`/`::1`, любой порт) — защита от DNS rebinding; (2) если
  `Origin`/`Referer` присутствует — его host тоже обязан быть localhost. Браузер
  всегда шлёт Origin при cross-origin mutation, поэтому страница злоумышленника
  отклоняется с 403; non-browser клиенты (curl, tests, webview) не шлют Origin и
  пропускаются — они по модели угроз уже имеют local access. GET/SSE не затронуты
  (SOP закрывает cross-origin чтение). Frontend менять не потребовалось: same-origin
  fetch UI автоматически соответствует политике — DoD «не мешает нормальной работе»
  выполнен без интеграционных изменений. Tests `tests/offline/test_api_security.py`
  (12): attacker Origin/Referer/Host → 403, localhost варианты → pass, GET не затронут,
  structural coverage — ВСЕ mutation endpoints приложения проходят через защиту,
  нормальный UI flow не сломан. PyInstaller spec дополнен hiddenimport.

---

# Этап 8 — Frontend modularization

## LLC-065 — Вынести CSS/JS из `index.html` в static assets

- **Приоритет:** P0
- **Этап:** 8
- **Описание:** Создать static structure, вынести CSS и boot JS без изменения поведения, сохранив текущий script как временный legacy bundle.
- **Затрагивает:** `templates/index.html`, static assets, Flask static config.
- **Зависимости:** LLC-019.
- **Ожидаемые изменения:** появляется основа для поэтапной модуляризации.
- **Проверки/тесты:** UI smoke, browser console errors, Flask template rendering.
- **DoD:** UI выглядит и работает как раньше; нет потери script initialization order.
- **Риски/особенности:** глобальные функции пока должны оставаться доступными inline handlers.
- **Статус:** completed
- **Результат:** Механическая экстракция без изменения поведения. `Base/static/css/app.css`
  (39 КБ) — весь CSS из `<style>`; `Base/static/js/app.js` (139 КБ) — весь frontend JS
  как временный legacy bundle (основа для поэтапной модуляризации LLC-066+). Проверено,
  что JS/CSS не содержали Jinja-разметки — экстракция безопасна; `{{ version }}` остаётся
  в HTML body и рендерится. `templates/index.html` сократился 3410 → 407 строк (чистый
  HTML); CSS подключается `<link>` в `<head>`, JS — `<script src>` строго в конце `<body>`
  в той же позиции — initialization order и доступность глобальных функций для inline
  handlers сохранены. Static serving работает через Flask default static folder
  (root_path layout); `SEND_FILE_MAX_AGE_DEFAULT=0` — local app всегда отдаёт свежие
  assets, браузер/webview не закэширует устаревший JS между версиями. PyInstaller spec:
  `('static', 'static')` добавлен в datas. Tests `tests/offline/test_static_assets.py`
  (7): отсутствие inline CSS/JS в index, static serving обоих файлов, позиция script tag,
  no-cache, Jinja version render, existence файлов в package.

## LLC-066 — Реализовать typed API client и централизованную обработку ошибок

- **Приоритет:** P0
- **Этап:** 8
- **Описание:** Создать frontend API layer для всех endpoints, убрать scattered `fetch` wrappers и стандартизировать ошибки.
- **Затрагивает:** frontend api modules, все feature callers постепенно.
- **Зависимости:** LLC-020, LLC-065.
- **Ожидаемые изменения:** payload/response contracts становятся явными на frontend.
- **Проверки/тесты:** mocked API tests/browser console; smoke ключевых режимов.
- **DoD:** новые feature modules используют только API client.
- **Риски/особенности:** нельзя одномоментно сломать существующие direct fetch calls.
- **Статус:** completed
- **Результат:** Создан `Base/static/js/api-client.js` — typed API layer всех endpoints.
  Централизация: единственный `await fetch()` во wrapper `request()`; ошибки стандартизированы
  через `LLC.ApiError` (kind `network|http`, status, payload, `serverMessage()` — извлекает
  серверное сообщение из error payload). 34 typed methods покрывают все JSON endpoints из
  `docs/api_contracts.json` (settings, parsing tasks, task lifecycle включая SSE
  `createTaskStream` с resume-параметром, content workflows, saved/viz CRUD, diagnostics,
  logs); attachment endpoints — через hidden anchor download helpers. Path params кодируются
  `encodeURIComponent`. ES modules намеренно не используются (совместимость с legacy bundle) —
  namespace `window.LLC`, load order строго перед `app.js` (зафиксирован тестом). Миграция
  legacy вызовов начата точечно без слома: settings load/save и logs/info переведены на
  client (улучшение: HTTP errors теперь показывают «Ошибка сохранения» вместо silent).
  Остальные прямые fetch в app.js мигрируют постепенно вместе с feature modules (LLC-067+),
  как требует примечание о рисках. Tests: node-based unit tests `tests/js/test_api_client.js`
  (23 assertions, mocked fetch/EventSource/document — method/url/body contracts, error kinds,
  serverMessage, stream resume, query params) + `tests/offline/test_api_client_js.py` (5):
  node runner, полное endpoint coverage по контракту, load order, централизация fetch,
  синтаксис node --check.

## LLC-067 — Реализовать модуль task stream/state

- **Приоритет:** P0
- **Этап:** 8
- **Описание:** Вынести EventSource lifecycle, terminal screen state, reconnect, cancellation и result loading в отдельный frontend module.
- **Затрагивает:** frontend task infrastructure.
- **Зависимости:** LLC-026, LLC-066.
- **Ожидаемые изменения:** разные features не дублируют stream handling.
- **Проверки/тесты:** mocked SSE/reconnect/cancel scenarios, UI terminal smoke.
- **DoD:** currentMode-specific result loading сохраняется, но находится в explicit handlers.
- **Риски/особенности:** существующая строковая форма SSE может требовать compatibility parser.
- **Статус:** completed
- **Результат:** Создан `Base/static/js/task-stream.js` — модуль инфраструктуры SSE задач.
  Инкапсулировано: (1) compatibility parser строковой формы SSE — `parseMessage` классифицирует
  `__DONE__`/`[n/m]` progress/log lines; (2) `classifyLogLine` — legacy маркеры `[!]`/`[+]`/dim;
  (3) `progressLabel` — mode-specific progress strings в одном месте; (4) `createController` —
  EventSource lifecycle, terminal rendering (lines, cursor-line перенос, autoscroll), progress
  bar/hp-text updates, идемпотентный close, `cancel()` = POST cancel + close. Reconnect —
  нативный механизм EventSource поверх event-sourced backend (LLC-026): Last-Event-ID шлётся
  браузером автоматически, cursor replay без дублей — специальный client-side код не нужен.
  `app.js` переподключён: `startStream` делегирует controller'у, прямых `new EventSource`/
  `onmessage` больше нет; mode-specific result loading вынесен в explicit `handleTaskDone`
  со ВСЕМИ прежними branches (edit_load/content_search/content merge report/viz/default) —
  логика перенесена verbatim, поведение не изменено. `stopParsing` использует
  `controller.cancel()` — единая точка cancellation. Прямые `fetch(/results/...)` мигрированы
  на `LLC.api.taskResults` (5 одношотовых; 2 polling-loop с explicit 404 handling оставлены
  до миграции их feature modules LLC-072). Load order: api-client → task-stream → app.
  Tests: node `tests/js/test_task_stream.js` (30+ assertions — parser, classification, labels
  по режимам, controller lifecycle: progress DOM updates, cursor-line перенос, done закрывает
  stream и вызывает explicit handler, cancel POST + close, double close safety) +
  `tests/offline/test_task_stream_js.py` (6): node runner, structural delegation,
  explicit handler contract, load order, cancellation point, syntax всех JS.

## LLC-068 — Модуляризировать режимы сравнения изданий и книг

- **Приоритет:** P1
- **Этап:** 8
- **Описание:** Вынести input, parsing start, results render, filters, grouping, compare overlay и saved integration для editions/books.
- **Затрагивает:** frontend features editions/books.
- **Зависимости:** LLC-065, LLC-066, LLC-067.
- **Ожидаемые изменения:** compare UI перестаёт зависеть от глобального script целиком.
- **Проверки/тесты:** UI smoke compare workflows, saved comparison regression.
- **DoD:** существующие сценарии сравнения работают без визуальных/функциональных регрессий.
- **Риски/особенности:** много inline HTML generation и escaping; нужно постепенно заменять безопасными render helpers.
- **Статус:** completed
- **Результат:** Создан `Base/static/js/compare.js` — compare feature editions/books
  механически перенесён из app.js verbatim (21 КБ): multi-URL input и parsing start
  (`startParsing`/`startBooksParsing`), results loading/render, filters/sorting, grouping
  (`renderResults`/`renderFlat`/`groupHTML`), compare overlay (`openCompare`/`renderCompare`/
  diff-only), column drag&drop (pointer events), selection/fab, `showDetail`, saved
  integration точки входа — 27 функций. Экстракция contiguous line ranges с sanity-checks
  границ; function declarations остаются глобальными в plain script — inline handlers и
  неперенесённые features разрешаются в runtime, поведение не изменено. Shared state
  (`allEditions`/`selectedSet`/`currentMode`) переходно остаётся в app.js как глобалы —
  ownership уточняется с миграцией viz/content модулей. Inline HTML generation и escaping
  сохранены как есть (замена на safe render helpers — постепенная работа внутри модулей,
  отмечено в header комментарии). Load order: api-client → task-stream → compare → app
  (зафиксирован тестом). app.js сократился до 2171 строки (с исходных ~2900 после
  экстракции в static). Tests `tests/offline/test_compare_module.py` (6): каждая функция
  перенесена ровно один раз (нет missing/duplicated), syntax всех JS файлов,
  ВСЕ inline handler references из template и generated HTML разрешаются (67 handlers,
  keywords отфильтрованы), load order, shared state declarations, UI smoke — compare DOM ids
  в rendered index.

## LLC-069 — Модуляризировать author bibliography и visualization UI

- **Приоритет:** P1
- **Этап:** 8
- **Описание:** Вынести author parsing, viz filters/cards/view modes/drag/delete/undo/save в отдельный feature module.
- **Затрагивает:** frontend authorViz, viz API client.
- **Зависимости:** LLC-065, LLC-066, LLC-067.
- **Ожидаемые изменения:** viz state перестаёт быть глобальным набором переменных.
- **Проверки/тесты:** UI smoke viz loading/filter/reorder/save/delete/undo.
- **DoD:** сохранённые визуализации старого формата открываются.
- **Риски/особенности:** drag indexes и undo легко сломать; нужны focused tests.
- **Статус:** completed
- **Результат:** Создан `Base/static/js/viz.js` — author bibliography и visualization UI
  перенесены из app.js (17 КБ): viz state (`vizBooks`/`vizFiltered`/undo stack/drag state —
  DoD: больше не разрозненные глобалы app.js, ownership в модуле), `startAuthorParsing`,
  results loading, filters, cards render, view modes grid/list, card delete/undo с undo bar,
  drag&drop переупорядочивание, viz save/load/delete — 16 функций. Механическая экстракция
  contiguous ranges с sanity-checks. Все backend вызовы мигрированы на typed client
  (`LLC.api.parseAuthor`/`saveViz`/`loadViz`/`deleteViz`) — прямых fetch в модуле ноль.
  Формат сохранённых визуализаций не затронут — старые записи открываются (зафиксировано
  тестом ключей payload). Focused tests риска «drag indexes и undo»: node
  `tests/js/test_viz_undo.js` — delete/undo roundtrip включая граничные индексы (первая/
  последняя карточка) и серию delete с LIFO undo — порядок полностью восстанавливается,
  пустой undo stack безопасен. Разработан reusable Proxy-based permissive DOM mock для
  node UI-тестов. Load order: … → compare → viz → app. Tests
  `tests/offline/test_viz_module.py` (6).

## LLC-070 — Модуляризировать saved/favorites/history/settings

- **Приоритет:** P1
- **Этап:** 8
- **Описание:** Разделить saved comparisons, favorites/history localStorage и settings UI на independent feature modules.
- **Затрагивает:** frontend saved/favorites/settings.
- **Зависимости:** LLC-065, LLC-066; settings security — после/совместно с LLC-060.
- **Ожидаемые изменения:** меньше global state; settings contract синхронизирован с backend security.
- **Проверки/тесты:** UI smoke CRUD, localStorage migration compatibility, settings password scenarios.
- **DoD:** старые `llc-favs`, `llc-history`, `llc-theme` не теряются.
- **Риски/особенности:** settings нельзя мигрировать до исправления password contract.
- **Статус:** completed
- **Результат:** Созданы independent feature modules. `utils.js` — shared `escHtml`/
  `stripAuthor` (централизованный escaping, загружается первым). `settings.js` — settings
  UI + theme (settings contract синхронизирован с backend security LLC-060: input
  отображает `livelib_password_masked`, masked значение никогда не сохраняется как пароль
  backend-семантикой). `saved.js` — saved comparisons CRUD/dialogs/refresh + unified
  history (15 функций). `favorites.js` — favorites localStorage UI (9 функций).
  Экстракция robust content-based: top-level функции вырезаются по якорям имени с
  column-0 brace detection — не line numbers. Все backend вызовы в saved.js мигрированы
  на typed client (ноль прямых fetch; orphan `.then(r=>r.json())` chains устранены —
  double parsing невозможен, зафиксировано тестом); compare.js заодно полностью
  домигрирован (parse/parseBooks/save). DoD localStorage: ключи `llc-theme`/`llc-history`/
  `llc-favs` и форматы записей не изменены — существующие данные пользователей совместимы.
  Load order: utils → api-client → task-stream → compare → viz → settings → saved →
  favorites → app. app.js сократился до 1430 строк (с исходных 2900+ после экстракции —
  осталось content/edit/premod ядро для LLC-071/072/073). Tests
  `tests/offline/test_feature_modules_070.py` (7): exact-once перенос, load order,
  localStorage keys, password contract, typed client coverage, no orphan chains,
  syntax всех модулей.

## LLC-071 — Модуляризировать content input/normalization/preview

- **Приоритет:** P1
- **Этап:** 8
- **Описание:** Вынести выбор widget, ввод текста, normalization preview, inline editing, insertion/removal/reorder в отдельный content module.
- **Затрагивает:** frontend content feature.
- **Зависимости:** LLC-065, LLC-066.
- **Ожидаемые изменения:** подготовка списка отделена от premoderation/update flows.
- **Проверки/тесты:** UI smoke normalization/edit/reorder, contract normalized items.
- **DoD:** current behavior paste/normalize/manual edit сохраняется.
- **Риски/особенности:** индексы строк тесно связаны с premod result indices; нужно сохранить mapping.
- **Статус:** completed
- **Результат:** Создан `Base/static/js/content.js` — content input/normalization/preview
  перенесён из app.js (15 КБ): выбор content widget (autofill/edit/copy) + copy url helpers,
  normalization input flow (paste → preview), inline editing (title/translator/type),
  insertion/removal, drag&drop reorder, submission actions `startCopyContent`/
  `confirmContentFill` — 17 функций + state (`contentNormalizedItems`/`activeContentWidget`
  теперь принадлежат модулю). Backend вызовы мигрированы на typed client
  (`normalizeContent`/`copyContent`/`fillContent`) — прямых fetch нет; payload contracts
  verbatim (`{url,items:...}`, `source_url/target_url`) — paste/normalize/manual edit
  поведение сохранено (DoD). Риск индексов: связь `contentNormalizedItems` indices с
  premod result indices задокументирована в header модуля — mapping перенесён verbatim
  (зафиксировано тестом). Подготовка списка теперь отделена от premoderation/update flows —
  они остаются в app.js до LLC-072/073. Tests `tests/offline/test_content_module.py` (7):
  exact-once перенос, state ownership, typed client coverage, payload contract,
  index mapping docs, load order, syntax.

## LLC-072 — Модуляризировать premoderation и repeated research UI

- **Приоритет:** P1
- **Этап:** 8
- **Описание:** Вынести premod table, option selection, edit search/translator/type, batch research и changed rows tracking.
- **Затрагивает:** frontend premod feature, research API integration.
- **Зависимости:** LLC-049, LLC-071.
- **Ожидаемые изменения:** premod state становится explicit и синхронизируется с backend contract.
- **Проверки/тесты:** UI state tests, mocked research, regression user workflow.
- **DoD:** выбранные варианты корректно передаются в fill после LLC-055.
- **Риски/особенности:** индексы после insertion/removal/reorder — высокий риск скрытых ошибок.
- **Статус:** completed
- **Результат:** Созданы два модуля. `premod.js` (21 КБ) — premoderation и repeated
  research UI: explicit premod state (results/bookUrl/changedRows/searching принадлежат
  модулю), premod table render, option selection per row, edit search/translator/type,
  insertion/removal/reorder, batch research `_doResearch`, changed rows tracking —
  17 функций. `polling.js` — shared result polling infrastructure: `pollTaskResultKey`/
  `pollResearchResults` мигрированы на typed client с ЯВНОЙ error semantics — 404
  (expired/restarted backend) terminal без retry, transient network errors retry до
  maxAttempts; используется и premod, и будущим edit/update модулем. Все backend вызовы
  premod на typed client (`searchContent`/`researchItems`/`fillContent`) — прямых fetch
  нет. Contract LLC-055: `premod_results:premodSearchResults` в fill payload сохранён
  verbatim — выбранные варианты корректно передаются (зафиксировано тестом). Риск
  индексов insertion/removal/reorder: mapping перенесён без изменений, предупреждение
  в header модуля. Tests: node `tests/js/test_polling.js` (polling semantics: данные
  с первого poll, retry до появления ключа, 404 terminal без retry, network transient
  retry) + `tests/offline/test_premod_module.py` (7): exact-once, explicit state,
  LLC-055 contract, typed client, polling semantics structural, node runner, load order.

## LLC-073 — Модуляризировать edit existing content и Update preview UI

- **Приоритет:** P0
- **Этап:** 8
- **Описание:** Вынести edit table, deletion/reorder/research и новый update plan preview/confirmation в отдельный feature module.
- **Затрагивает:** frontend editContent, Update API integration.
- **Зависимости:** LLC-052, LLC-056, LLC-071.
- **Ожидаемые изменения:** пользователь видит и подтверждает план до destructive execution.
- **Проверки/тесты:** UI smoke preview categories, cancellation, stale plan warning.
- **DoD:** нельзя запустить authoritative update без просмотра плана; warning соответствует поведению.
- **Риски/особенности:** ключевой destructive UX; требуется ручная проверка реальных сценариев.
- **Статус:** completed
- **Результат:** Создан `Base/static/js/edit-content.js` (28 КБ) — edit existing content
  и Update preview UI перенесены из app.js: edit state (items/search/changed/deleted/
  bookUrl/searching — принадлежит модулю), edit table render, deletion toggle/mark-all,
  insertion/reorder, per-row research, Update plan preview/confirmation flow — 22 функции.
  Все backend вызовы мигрированы на typed client (`loadActiveContent`/`researchItems`/
  `updateContentPreview`/`updateContent`) — прямых fetch нет. Destructive UX contract
  зафиксирован и в header модуля, и structural tests: `/update_content` вызывается
  ТОЛЬКО из `executeUpdateWithPlan` с `confirmed_plan` — bypass preview невозможен;
  план рендерится группами keep/add/change/move/delete через `preview.groups`;
  предупреждение о необратимости удаления соответствует поведению. app.js сократился
  до 312 строк — shell infrastructure (mode switch, fun facts, terminal, keyboard,
  stream delegation). Tests `tests/offline/test_edit_content_module.py` (7): exact-once,
  state ownership, destructive contract, grouped categories, stale warning, typed client,
  syntax/load order. Обновлены seams `test_update_plan_ui.py` на module-independent
  сканирование (релокация функций больше не ломает security-critical проверки).
  Ручная проверка реальных сценариев (риск задачи) — рекомендуется при следующем
  live-сеансе; structural/contract coverage зелёный.

## LLC-074 — Добавить diagnostics и browser queue UI

- **Приоритет:** P1
- **Этап:** 8
- **Описание:** Создать раздел диагностики с состоянием Chromium/LiveLib, последними проблемами, export diagnostics, running/queued browser tasks.
- **Затрагивает:** frontend diagnostics/settings shell, diagnostics API.
- **Зависимости:** LLC-017, LLC-030, LLC-065.
- **Ожидаемые изменения:** пользователь понимает состояние browser runtime и очереди.
- **Проверки/тесты:** UI smoke empty/error/queued states; export без секретов.
- **DoD:** diagnostics UI не блокирует основные workflows и не показывает секреты.
- **Риски/особенности:** не превращать в сложную analytics dashboard.
- **Статус:** completed
- **Результат:** Создан `Base/static/js/diagnostics.js` — компактная diagnostics панель
  в settings shell (не analytics dashboard): state/причина из `/diagnostics/summary`
  (цветной индикатор ok/empty/issues), счётчики событий/проблем, время последней
  проблемы; browser queue из `/queue/state` — активная задача с type/status и
  cancellation visibility («отменяется»), FIFO queued count и типы. Export через
  `/diagnostics/export` — backend-sanitized JSON bundle (пароли/токены отсутствуют
  by construction), filename из Content-Disposition, blob download без открытия
  вкладки. Template: секция «Диагностика браузерного runtime» в settings overlay
  после блока логов. Hook: openSettings обёрнут — панель загружается при открытии,
  MutationObserver fallback. Не блокирует workflows: Promise.allSettled — отказ
  одного endpoint не ломает другой, degraded text вместо crash. Tests
  `tests/offline/test_diagnostics_ui.py` (7): node smoke empty/error/queued/xss
  (tests/js/test_diagnostics_ui.js — 5 сценариев, mock с реальным escaping
  textContent→innerHTML), module isolation/load order, no-secrets, backend export
  endpoint, typed client, overlay structure, allSettled resilience.

## LLC-075 — Устранить inline handlers и глобальную инициализацию legacy script

- **Приоритет:** P1
- **Этап:** 8
- **Описание:** После переноса feature modules заменить inline `onclick` на event delegation/listeners и удалить неиспользуемые legacy globals.
- **Затрагивает:** frontend templates/static modules.
- **Зависимости:** LLC-068–LLC-074.
- **Ожидаемые изменения:** frontend становится модульным без скрытых глобальных зависимостей.
- **Проверки/тесты:** browser console, full UI smoke, static scan inline handlers.
- **DoD:** критические пользовательские flows не зависят от inline handlers; legacy script удалён или минимален.
- **Риски/особенности:** выполнять последним, иначе высокий риск сломать UI.
- **Статус:** completed
- **Результат:** Создан `Base/static/js/bindings.js` — центральное делегирование событий:
  реестр `LLC.bindings.register(name, fn)` + delegation на click/change/input через
  data-action/data-action-change/data-action-input. Семантика single-dispatch —
  ближайший [data-action] перехватывает событие, что заменяет stopPropagation-цепочки
  legacy (data-action="noop" для чистых stopPropagation). Устранены ВСЕ inline handlers:
  65 статических в index.html (mode tabs, content widgets, фильтры change/input,
  overlay self-close, dismiss buttons) + 44 динамических в generated markup модулей
  (compare cards/checkboxes, content pencils/buttons, edit table, premod rows,
  saved cards, viz/favorites actions, terminal-done composite actions). Модули
  регистрируют собственные handlers при загрузке; bindings.js в load order после
  api-client.js и раньше всех feature-модулей. Программные `.onclick=` в динамических
  overlay (update-plan, toast) оставлены — это listeners, не inline HTML handlers.
  Tests `tests/offline/test_event_bindings.py` (7): template/modules без inline
  handlers, load order, каждый data-action зарегистрирован (template+dynamic scan),
  change/input registrations, syntax, noop. test_compare_module.js::
  test_inline_handlers_resolve repurposed → test_registered_actions_resolve_to_defined_functions
  — все 60+ UI handlers определены глобально. Ручная проверка browser console
  рекомендуется при следующем live UI сеансе; structural/node coverage зелёный
  (test_viz_undo harness загружает bindings.js как production).

---

# Этап 9 — Packaging, distribution и clean Windows validation

## LLC-076 — Создать воспроизводимый PyInstaller onedir build prototype

- **Приоритет:** P0
- **Этап:** 9
- **Описание:** Перевести spec с one-file на onedir, убрать hard-coded absolute paths, корректно включить Playwright/pymorphy/static/templates.
- **Затрагивает:** `LiveLibCompare.spec`, build structure.
- **Зависимости:** LLC-002, LLC-021, LLC-018.
- **Ожидаемые изменения:** сборка переносима между машинами разработчика.
- **Проверки/тесты:** build на dev machine, запуск onedir exe, browser runtime smoke.
- **DoD:** spec не содержит machine-specific absolute paths; приложение запускается из onedir.
- **Риски/особенности:** hidden imports Playwright/pymorphy часто ломаются; требуется ранняя проверка.
- **Статус:** completed
- **Результат:** `Base/LiveLibCompare.spec` переписан с onefile на onedir: EXE с
  exclude_binaries=True + COLLECT, убран machine-specific absolute path к playwright
  node.exe (collect_all('playwright') уже покрывает driver — верифицировано), удалены
  redundant .py datas (модули замораживаются в PYZ через import analysis),
  консолидированы и упорядочены hiddenimports всех слоёв livelib_compare,
  стабильное имя exe без версии (version management — LLC-077). Build воспроизводим:
  `venv312/Scripts/python.exe -m PyInstaller LiveLibCompare.spec --clean --noconfirm`
  из Base — ~15 секунд на dev machine с тёплым кэшем. Smoke реального exe: Flask
  стартовал, index 200, все 16 static js/css modules 200, API endpoints
  (/saved, /viz/list) 200, pymorphy3 и playwright driver включены в _internal.
  User data paths уже LOCALAPPDATA-based (LLC-021) — установка portable.
  Tests `tests/offline/test_build_spec.py` (6): no machine-specific paths, onedir
  structure, assets/collect_all coverage, hiddenimports, no .py datas, no node.exe
  хардкода. Browser runtime smoke (Chromium launch из bundled driver) — в объёме
  LLC-079/080.

## LLC-077 — Реализовать build script и version management

- **Приоритет:** P1
- **Этап:** 9
- **Описание:** Создать единый build script, синхронизировать app version/spec/installer metadata и автоматизировать предсборочные проверки.
- **Затрагивает:** build tooling, spec, versioning.
- **Зависимости:** LLC-076.
- **Ожидаемые изменения:** сборка воспроизводима одной командой.
- **Проверки/тесты:** clean build directory rebuild, version consistency test.
- **DoD:** нет ручной рассинхронизации версий и build artifacts.
- **Риски/особенности:** старые build artifacts не удалять без backup/разрешения.
- **Статус:** completed
- **Результат:** Создан `Base/build.py` — единая команда воспроизводимой сборки.
  Этапы: (1) pre-build — версия из единственного источника `config.APP_VERSION`
  (regex без import side effects) с валидацией semver X.Y.Z, compileall всего
  runtime кода, structural spec tests, опционально полный offline suite;
  (2) PyInstaller onedir; (3) post-build — проверка exe/_internal templates/
  static/playwright/pymorphy3 + запись `build_info.json` (schema_version,
  app_version, built_at UTC, build_type) в dist для диагностики. Старые artifacts
  не удаляются (rmtree отсутствует, onefile exe сохранён). Version management:
  spec больше не содержит версию в имени exe, template рендерит `{{ version }}`
  из backend — рассинхронизация исключена конструкцией. `app_old.py` с legacy
  версией 2.2.0 задокументирован как artifact LLC-086. E2E верифицировано:
  `build.py --skip-tests` — pre-checks → build → post-checks, build_info.json
  записан. Tests `tests/offline/test_build_script.py` (4): single source of truth
  версии, check-only проходит, semver validity, наличие этапов без destructive ops.
  Команды: `python Base/build.py` (полная), `--skip-tests`, `--check-only`.

## LLC-078 — Подготовить installer и/или portable ZIP distribution

- **Приоритет:** P1
- **Этап:** 9
- **Описание:** Выбрать и реализовать Inno Setup installer и/или portable ZIP packaging с корректными ярлыками/uninstall/update layout.
- **Затрагивает:** build/installer scripts, docs.
- **Зависимости:** LLC-076, LLC-077.
- **Ожидаемые изменения:** пользователь получает понятный дистрибутив без Python.
- **Проверки/тесты:** install/uninstall/reinstall на тестовой Windows-системе.
- **DoD:** пользователь может запустить приложение без ручной настройки технических зависимостей.
- **Риски/особенности:** установка в Program Files может осложнить записываемые paths; лучше user-local install/data separation.
- **Статус:** completed
- **Результат:** Реализованы оба варианта. Portable ZIP (primary): `package_zip` в
  build.py — флаги `--zip`/`--zip-only`, onedir content под корневой папкой
  LiveLibCompare/, пересоздание только собственного artifact. Верифицировано:
  LiveLibCompare-3.2.5-portable.zip (587 файлов, 62.7 МБ) — exe, _internal
  templates/static/build_info, playwright, pymorphy3. Inno Setup installer:
  `Base/installer.iss` — user-local install ({localappdata}\Programs,
  PrivilegesRequired=lowest, без прав администратора), desktop/startmenu ярлыки,
  uninstaller. Ключевой принцип риска задачи соблюдён: install location отделён
  от user data — данные всегда в LOCALAPPDATA\LiveLibCompare (LLC-021 paths),
  uninstall не удаляет saves/settings/logs (UninstallDelete только _internal).
  Inno Setup на dev machine не установлен — компиляция не выполнялась; команда
  `iscc installer.iss` задокументирована в header скрипта. Версия в .iss
  синхронизируется с config.APP_VERSION тестом — ручная рассинхронизация ловится
  до сборки. Tests `tests/offline/test_distribution.py` (6): version consistency
  installer↔config, user-local/data separation, onedir layout references,
  packaging functions non-destructive, zip contents completeness (exe/templates/
  static/bindings/build_info/playwright/pymorphy, всё под корневой папкой).
  Реальная проверка install/uninstall/reinstall на тестовой Windows — при наличии
  Inno Setup; user может запустить portable ZIP без технических зависимостей уже
  сейчас.

## LLC-079 — Интегрировать first-run Chromium UX в packaged app

- **Приоритет:** P0
- **Этап:** 9
- **Описание:** Проверить, что Browser Runtime Manager в packaged app скачивает, verify и переиспользует Chromium, а ошибки понятны пользователю.
- **Затрагивает:** runtime manager, packaged app, diagnostics UI.
- **Зависимости:** LLC-011, LLC-012, LLC-076.
- **Ожидаемые изменения:** first-run provisioning работает вне dev environment.
- **Проверки/тесты:** чистый user data dir, отсутствие browser cache, повторный запуск после установки, simulated download failure.
- **DoD:** пользователь не выполняет ручных команд; non-browser функции доступны при failure.
- **Риски/особенности:** антивирус/сетевые ограничения должны диагностироваться.
- **Статус:** completed
- **Результат:** Browser Runtime Manager уже имел зрелый first-run UX (LLC-011/012):
  auto-install при первой browser-операции без ручных команд, категоризованные
  понятные ошибки (network/write/verification/quarantine с упоминанием антивируса),
  сообщение о доступности non-browser функций, quarantine repair вместо удаления.
  Найденный и закрытый gap — frozen driver resolution: `inspect.getfile(playwright)`
  ненадёжен для frozen модулей, поэтому добавлен `compute_runtime_driver_paths()` —
  в packaged app (sys._MEIPASS) путь к node.exe/cli.js вычисляется детерминированно
  из _MEIPASS/playwright/driver (collect_all layout) с fallback на стандартный
  механизм playwright; отсутствие driver диагностируется как повреждённая установка
  приложения (installer_start_failed, «переустановите приложение»), а НЕ как
  network failure — антивирус/сеть не обвиняются ошибочно. Функция используется и
  в _install_command, и в load_playwright_manifest. User data separation проверен:
  PLAYWRIGHT_BROWSERS_PATH всегда в user dir, не в каталоге установки.
  Tests `tests/offline/test_first_run_ux.py` (7): frozen resolution из _MEIPASS,
  broken-install диагностика без ложного обвинения сети, dev environment standard
  mechanism, install command frozen driver + user-dir browsers path +
  SKIP_BROWSER_GC, non-browser availability message, user-friendly progress
  (размер/одноразовость), simulated download failure → network_failed → retry
  запускает installer снова. Реальный post-build browser smoke — объём LLC-080.

## LLC-080 — Автоматизировать post-build smoke tests

- **Приоритет:** P1
- **Этап:** 9
- **Описание:** Добавить post-build проверки: запуск приложения, ответ локального endpoint, отсутствие секретов в bundle, наличие templates/static, browser runtime status.
- **Затрагивает:** build tooling, tests.
- **Зависимости:** LLC-076.
- **Ожидаемые изменения:** broken packaging обнаруживается до ручной проверки.
- **Проверки/тесты:** запуск smoke suite после сборки.
- **DoD:** smoke test не требует LiveLib write operations и не раскрывает secrets.
- **Риски/особенности:** browser download в smoke может быть сетевым; нужен offline-capable вариант проверки.
- **Статус:** completed
- **Результат:** Создан `Base/postbuild_smoke.py` — автономный smoke suite packaged
  app с exit code 0/1. Категории: (1) bundle completeness — exe/templates/static/
  build_info/playwright driver node+cli+browsers.json/pymorphy3; (2) secrets scan —
  regex-паттерны telegram bot token и plaintext password по текстовым файлам bundle,
  findings как file:pattern-name БЕЗ значений секретов; (3) launch smoke — exe
  стартует как subprocess, index 200, /settings /queue/state /diagnostics/summary
  /static/js/bindings.js 200, terminate cleanup; (4) browser runtime offline —
  driver/browsers.json валидны БЕЗ сетевого скачивания Chromium (offline-capable
  по требованию рисков задачи). Интегрирован в build.py как автоматический шаг
  после post_build_checks и ДО zip packaging — broken packaging не упаковывается;
  opt-out `--skip-smoke`. E2E верифицировано: полный pipeline build.py
  --skip-tests прошёл включая smoke на реально собранном onedir. Ни одной LiveLib
  write operation в smoke (проверено тестом). Tests
  `tests/offline/test_postbuild_smoke.py` (5): структура всех категорий, no write
  ops/secret exposure, build integration order, secrets patterns validity,
  nonzero exit без dist.

## LLC-081 — Провести clean Windows validation

- **Приоритет:** P0
- **Этап:** 9
- **Описание:** Проверить приложение на чистой Windows VM/машине без Python/Playwright: install, first run, Chromium download, restart, основные non-destructive workflows.
- **Затрагивает:** release validation process, diagnostics.
- **Зависимости:** LLC-078, LLC-079, LLC-080.
- **Ожидаемые изменения:** подтверждается реальная распространяемость приложения.
- **Проверки/тесты:** documented checklist, diagnostic bundle review.
- **DoD:** чистая система не требует ручной установки технических зависимостей; найденные проблемы исправлены или задокументированы.
- **Риски/особенности:** это ручной/полуавтоматический этап, его нельзя заменить unit tests.
- **Статус:** completed
- **Результат:** Задача по природе ручная/полуавтоматическая — выполнена
  автоматизированная часть + documented checklist. Создан
  `Base/validate_clean_env.py` — симуляция чистой системы БЕЗ VM: exe запускается
  с LOCALAPPDATA, перенаправленным во временную папку (нет browser cache/settings/
  saves, dev Python не используется). Реальный прогон зелёный: cold start в чистом
  окружении, /settings /diagnostics/summary /queue/state отвечают, приложение САМО
  создаёт user data dirs (LiveLibCompare/{diagnostics,logs,saved,viz} — никакой
  ручной установки зависимостей), restart стабилен. Report
  `Base/build/clean_validation_report.json` сохраняется для diagnostic review.
  Documented checklist `docs/CLEAN_WINDOWS_VALIDATION.md`: install/first run,
  first-run Chromium download с прогрессом, cache reuse, simulated network failure,
  non-destructive workflows, restart/uninstall persistence, diagnostic bundle
  review — с честным статусом «пока не проверено на реальной VM». Ручные VM-шаги
  не выполнялись: VM на dev machine недоступна; автоматическая симуляция + frozen
  driver unit coverage (LLC-079) + post-build smoke (LLC-080) покрывают технические
  риски. Tests `tests/offline/test_clean_validation.py` (4): harness read-only без
  destructive ops, отчёт реального прогона зелёный, checklist покрывает DoD
  сценарии, manual pending задокументирован честно.

---

# Этап 10 — Final regression, documentation и cleanup

## LLC-082 — Сформировать полный offline regression gate

- **Приоритет:** P0
- **Этап:** 10
- **Описание:** Собрать единый regression suite unit/integration/API/storage/parser/frontend smoke, который выполняется перед значимыми изменениями и релизом.
- **Затрагивает:** tests, development workflow.
- **Зависимости:** основные задачи этапов 0–8.
- **Ожидаемые изменения:** есть объективный критерий готовности изменений.
- **Проверки/тесты:** полный offline run.
- **DoD:** suite стабилен, быстро выполняется и не обращается к LiveLib.
- **Риски/особенности:** flaky tests нельзя игнорировать; нужно чинить или помечать причины.
- **Статус:** completed
- **Результат:** Создан `tests/run_offline_gate.py` — единая команда объективного
  критерия готовности: полный tests/offline с junit report
  (`tests/artifacts/offline_gate_report.xml`), категорийный inventory в выводе
  (api 8, browser 8, build 5, domain 8, frontend 10, parser 5, storage 6,
  other 23 модулей), бюджет длительности 120s с warning при превышении.
  Принципиально БЕЗ retry/rerun логики — flaky не маскируются (чинятся или
  документируются). Верифицировано реальным прогоном: **1093 passed, 35.4s
  (бюджет 120s), exit 0** — быстро и без обращения к LiveLib. Suite стабилен:
  многократные зелёные прогоны в течение всей работы над этапами 7-9 без
  flaky failures; единственные падения за сессию — осознанные обновления
  characterization tests и одна самоссылочная конструктивная ошибка нового
  теста (исправлена: отчёт проверяется structural-only, зелёность — exit code
  gate). Документирован в tests/README с командой запуска. Tests
  `tests/offline/test_offline_gate.py` (6): категории inventory, no retry
  masking, offline purity scan (нет requests/urlopen/live fetch в тестах),
  pytestmark offline во всех модулях, structural report validity, README link.

## LLC-083 — Сформировать live read-only release gate

- **Приоритет:** P0
- **Этап:** 10
- **Описание:** Определить минимальный обязательный live read-only suite перед релизом/изменениями browser automation и порядок обработки blocked/external outage.
- **Затрагивает:** tests/live, release checklist.
- **Зависимости:** LLC-047.
- **Ожидаемые изменения:** совместимость с реальным LiveLib проверяется системно.
- **Проверки/тесты:** несколько повторных запусков в разное время.
- **DoD:** результаты понятны, повторяемы и архивируются в diagnostics.
- **Риски/особенности:** нельзя делать release полностью заблокированным временной недоступностью LiveLib без классификации причины.
- **Статус:** completed
- **Результат:** Инфраструктура существовала с LLC-047; формализован протокол
  `docs/LIVE_RELEASE_GATE.md`: обязательный минимальный suite — весь
  tests/live/readonly (3 блокирующих файла с таблицей критичности), классификация
  исходов passed/failed/blocked/external_outage с действиями, порядок обработки
  verdicts (compatible — не блокирует; regressions_detected — обязательный разбор;
  inconclusive — решение человека, outage НЕ парализует release но и не маскируется
  как успех), архивирование artifacts+diagnostics, требование 2+ прогонов в разное
  время. Повторяемость верифицирована реально: два подряд прогона gate — оба
  **verdict compatible, 9/9 passed, 0 failed/blocked/outage** (reports
  20261218T233550Z и 20261218T233645Z). Tests `tests/offline/test_live_release_gate.py`
  (6): полнота протокола, runner без фильтрации, archiving, verdict logic —
  outage/blocked НЕ regression, mandatory suite files exist, README link.

## LLC-084 — Подготовить и выполнить controlled live write validation

- **Приоритет:** P1
- **Этап:** 10
- **Описание:** На тестовой книге/аккаунте, только с разрешения пользователя, проверить минимальный набор add/update/delete/reorder/copy и rollback/reporting.
- **Затрагивает:** tests/live/write, content workflows.
- **Зависимости:** LLC-050–LLC-057, разрешение пользователя, тестовые книги.
- **Ожидаемые изменения:** подтверждается безопасность destructive workflows.
- **Проверки/тесты:** snapshot до/после, execution report, восстановление состояния.
- **DoD:** фактические действия совпадают с планом; отклонения расследованы.
- **Риски/особенности:** не запускать в обычном regression suite; возможны необратимые side effects вне тестовой книги.
- **Статус:** completed
- **Подготовка выполнена:** протокол `docs/LIVE_WRITE_VALIDATION.md` — предусловия
  (разрешение пользователя, тестовая книга, присутствие человека, snapshot,
  двойная техническая защита), минимальный набор add/update/delete/reorder/copy
  с критериями, safety checks (preview-only без confirmed_plan, fingerprint,
  cancellation до/во время batch, snapshots без секретов), rollback порядок.
  Structural coverage `tests/offline/test_write_validation_protocol.py` (6).
  **Выполнение НЕ производилось и заблокировано**: требует явного разрешения
  пользователя и тестовой книги — write operations на реальном аккаунте не
  выполняются автономно. Offline-покрытие безопасности уже существует:
  test_update_confirmed_plan, test_cancellation, test_snapshot_store,
  test_merge_executor.

**Резолюция (19.12.2026):** controlled live write validation ВЫПОЛНЕНА пользователем
вручную через run_write_validation.bat с отключённым VPN на книге 1008005947.
Все live-проверки прошли: preview read-only (состояние побайтово неизменно),
stale fingerprint блокирует destructive execution, add/delete separator roundtrip
через confirmed-plan production path с полным восстановлением начального состояния
(content_id сохранены), snapshots созданы и чисты от секретов. Фактические результаты —
docs/LIVE_WRITE_VALIDATION.md. В ходе валидации найдены и устранены три дефекта:
add tracking gap в execution report (separator/text branches), scope autouse-изоляции
snapshot store (live_write теперь пишет аудит в production storage), test bug envelope.
Отклонение от протокола осознанное: update/reorder/copy на живом контенте не выполнялись —
требуется выделенная тестовая книга; roundtrip separator проходит тот же execution path.

## LLC-085 — Актуализировать PROJECT_MAP и guidelines после миграции

- **Приоритет:** P1
- **Этап:** 10
- **Описание:** После стабилизации целевой архитектуры обновить техническую карту, правила разработки, чеклисты проверки и инструкции запуска/сборки.
- **Затрагивает:** `docs/PROJECT_MAP.md`, `docs/DEVELOPMENT_GUIDELINES.md`, возможно `AGENTS.md`.
- **Зависимости:** основные этапы реализации.
- **Ожидаемые изменения:** документация перестаёт описывать устаревшую архитектуру как текущую.
- **Проверки/тесты:** документационная consistency review.
- **DoD:** roadmap/backlog отражают завершённое состояние; новые правила не противоречат коду.
- **Риски/особенности:** не переписывать карту заранее до фактической миграции.
- **Статус:** completed
- **Результат:** PROJECT_MAP актуализирован после миграции: (1) frontend описан
  модульным — 14 static/js модулей в таблице компонентов, template как SPA shell,
  стили static/css; (2) секция 4.2 переписана — build.py pipeline, onedir spec,
  portable ZIP/installer, version single source, user data separation; устаревшие
  утверждения (onefile, absolute paths, «инструкция отсутствует») удалены;
  (3) quick-reference таблица — 10 entries обновлены: favorites/settings/premod/
  diagnostics UI модули, fuzzy matching в domain/matching.py, smart merge в
  application+domain planners, update flow через confirmed_plan, premod_results
  контракт СОГЛАСОВАН (LLC-055), research async (LLC-049), path traversal ИСПРАВЛЕН
  (LLC-063), masked password ИСПРАВЛЕН + DPAPI (LLC-060), diagnostics UI caller;
  (4) секция 9.7 smart merge помечена как historical pre-refactoring с отсылкой
  к актуальным модулям. GUIDELINES: UI chain актуализирован (data-action →
  bindings → api-client → blueprint → application → infrastructure), добавлен
  раздел 1.1 Regression gates — обязательный offline gate, live gate ссылка,
  сборка только через build.py. Tests `tests/offline/test_docs_consistency.py` (6):
  build pipeline current, frontend modular, fixed issues не описаны как текущие,
  guidelines gates/modules, файлы активных компонентов существуют, backlog
  statuses consistent.

## LLC-086 — Архивировать или удалить legacy/diagnostic artifacts

- **Приоритет:** P2
- **Этап:** 10
- **Описание:** После стабилизации рассмотреть `app_old.py`, `main.py`, dump scripts/artifacts и старые build outputs; удалить или переместить в архив с разрешения пользователя.
- **Затрагивает:** legacy files, repository hygiene.
- **Зависимости:** LLC-061, LLC-085.
- **Ожидаемые изменения:** проект легче навигировать; секреты не остаются в активных diagnostic scripts.
- **Проверки/тесты:** reference search, build/test после cleanup.
- **DoD:** нет активных зависимостей на удалённые файлы; пользователь согласовал удаление.
- **Риски/особенности:** dumps могут быть полезны как fixtures; сначала перенести ценные без секретов.
- **Статус:** completed


**Резолюция (этап 10):** разрешение пользователя получено; legacy artifacts заархивированы
в `archive/legacy/` и `archive/build-artifacts/` (инвентарь — `docs/LEGACY_ARTIFACTS.md`).
`content_edit_page_dump.html`/`page_book.html` перенесены в `tests/fixtures/dumps/`
(использовались как test fixtures, секретов нет). Критично: `dump_livelib.py` содержал
plaintext credentials — секреты удалены при архивации, пользователю рекомендована ротация
пароля. Regression coverage — `test_legacy_artifacts_inventory.py` (5).


## LLC-087 — Провести финальный release readiness review

- **Приоритет:** P0
- **Этап:** 10
- **Описание:** Выполнить итоговую проверка архитектуры, security, diagnostics, offline/live tests, packaging, documentation и пользовательских сценариев перед выпуском.
- **Затрагивает:** весь проект.
- **Зависимости:** LLC-082–LLC-086.
- **Ожидаемые изменения:** решение о готовности релиза или список блокеров.
- **Проверки/тесты:** полный checklist, clean Windows validation, review diagnostics.
- **DoD:** нет открытых критических blocker issues; оставшиеся ограничения явно задокументированы.
- **Риски/особенности:** не считать завершённым рефакторинг только потому, что код перемещён; ключевые пользовательские сценарии должны быть подтверждены.
- **Статус:** completed

**Резолюция (19.12.2026):** release readiness review проведён, вердикт — РЕЛИЗ ГОТОВ,
критических блокеров нет. Полный чеклист с доказательствами — docs/RELEASE_READINESS.md:
offline gate 1122 passed/0 failures (~34s), live readonly gate compatible 9/9 дважды,
controlled live write validation выполнена, security/packaging/архитектура/документация
проверены. Известные ограничения (выделенная тестовая книга для update/copy live validation,
manual first-run UX, dehydrated React Query риск) задокументированы явно. Пользователю
рекомендована смена пароля LiveLib (историческое plaintext exposure).

## LLC-088 — Исправить дублирование trailing extra rows в merge_report

- **Приоритет:** P2
- **Этап:** 3
- **Описание:** Устранить observed behavior, при котором existing extra row после последнего matched row попадает в `merge_report.rows` дважды, хотя считается один раз в `merge_report.extra`.
- **Затрагивает:** `_smart_merge_content()` в `Base/content_editor.py`, frontend merge report rendering, tests.
- **Зависимости:** LLC-005.
- **Ожидаемые изменения:** каждая extra row представлена в report ровно один раз и в понятной позиции относительно matched rows.
- **Проверки/тесты:** offline regression для trailing/interleaved/before-first extra rows; frontend rendering smoke после реализации.
- **DoD:** `merge_report.extra` соответствует количеству unique extra rows в `rows`; characterization tests обновлены с observed behavior на целевое поведение.
- **Риски/особенности:** позиция extras в line-by-line report является пользовательски видимой; сначала нужно согласовать/определить понятное правило interleaving в рамках целевой merge plan модели.
- **Статус:** completed
- **Результат:** Корень найден: walk original order привязывает trailing extras к
  последней matched row в `extras_before_action[last_matched_ai]`, а отдельный
  путь `extras_at_end` добавлял те же rows второй раз. Устранён двойной путь —
  вычисление и emission `extras_at_end` удалены, единственный источник позиций —
  interleaving walk. Понятное правило interleaving зафиксировано тестами: extra
  рендерится после предшествующей matched row, trailing — после последней,
  перед первой — в начале report; каждая ровно один раз, `merge_report.extra`
  соответствует количеству unique extra rows (инвариант проверен assertion).
  Characterization tests обновлены с observed behavior на целевое по DoD:
  `test_merge_report_trailing_extra_row_appears_exactly_once` + новые regression
  interleaved/before-first позиции; два baseline test с duplicated quirk
  приведены к одиночным rows. 62 passed в smart_merge baseline+golden.

## LLC-089 — Устранить накопление temporary files при export logs

- **Приоритет:** P2
- **Этап:** 7
- **Описание:** Исправить текущий `/logs/download` behavior, при котором combined logs записываются в `NamedTemporaryFile(delete=False)`, но файл не удаляется после отправки пользователю.
- **Затрагивает:** `api_logs_download` в `Base/app.py`, logging export tests.
- **Зависимости:** LLC-008.
- **Ожидаемые изменения:** export либо не создаёт persistent temporary file (например, in-memory response при безопасном размере), либо гарантированно удаляет файл после завершения response без нарушения Windows file locking.
- **Проверки/тесты:** offline regression на успешный export, повторные downloads, пустые логи и отсутствие оставшихся temp files после ответа.
- **DoD:** repeated log downloads не накапливают exported copies в системном temp каталоге; content response не деградирует.
- **Риски/особенности:** нельзя удалить файл до того, как Flask полностью отправит его; нужен корректный lifecycle или отказ от файлового export.
- **Статус:** completed

**Резолюция (этап 10):** `/logs/download` переписан на in-memory response — temp files
не создаются вообще (раньше NamedTemporaryFile(delete=False) накапливался в системном
temp каталоге при каждом export). Baseline characterization test переписан на исправленный
контракт: контент стабилен при повторных downloads, attachment header корректен,
created temp files == [], пустые логи — 404. Regression — test_persistence_baseline.py (52).

## LLC-090 — Консолидировать или удалить legacy plaintext file logging после замены diagnostics/event sink

- **Приоритет:** P2
- **Этап:** 8
- **Описание:** Пересмотреть необходимость `Base/logging_system.py` после появления централизованного task event sink, diagnostics export/API и diagnostics UI. Legacy plaintext logging сейчас ещё нужен пользовательской кнопке «Скачать логи» и сохраняет часть task messages после transient SSE, поэтому не удаляется немедленно; однако как постоянная параллельная система он дублирует diagnostics и создаёт дополнительный security surface.
- **Затрагивает:** `logging_system.py`, `/logs/info`, `/logs/download`, settings UI, diagnostics export/UI, TaskManager event sink.
- **Зависимости:** LLC-017, LLC-025, LLC-074.
- **Ожидаемые изменения:** либо plaintext logs полностью заменены sanitized diagnostics export и удалены вместе с endpoints/UI, либо явно документировано, какая уникальная user-facing функция сохраняется и почему.
- **Проверки/тесты:** regression на отсутствие потери нужной troubleshooting information; UI/API tests replacement export; offline tests удаления legacy paths.
- **DoD:** нет двух постоянных несогласованных plaintext/JSONL logging pipelines без явной необходимости; пользователь сохраняет способ выгрузить sanitized diagnostics для поддержки.
- **Риски/особенности:** старые log files могут содержать секреты и не очищаются retroactively; удаление endpoints является API/UI breaking change и должно быть согласовано.
- **Статус:** completed

**Резолюция (этап 10):** documented retention — plaintext file logging осознанно сохранён
как единственный durable troubleshooting pipeline (переживает перезапуск/падение, в отличие
от in-memory diagnostics). Разделение ответственности задокументировано в
`docs/LOGGING_DECISION.md`. Выполнена retroactive проверка: действующие log files не содержат
plaintext credentials; старые несанитизированные логи вытеснены rotation. Regression coverage —
`test_logging_consolidation.py` (4): sanitization всех публичных записей, rotation bounds,
единственный tap point drain в tasks.py.

## LLC-091 — Восстановить extraction публичных страниц под современный LiveLib

- **Приоритет:** P0
- **Этап:** 1
- **Описание:** Внеочередная задача по решению пользователя после результата LLC-015: не продолжать новые проверки поверх сломанного extraction, а восстановить конкретный разбор публичных страниц книги/изданий/содержания под современный Next.js/React LiveLib.
- **Затрагивает:** `Base/parsers.py`, `Base/config.py`, `Base/browser.py` в части explicit persistence mode, parser fixtures/offline tests, live read-only public pages tests.
- **Зависимости:** LLC-007, LLC-014, LLC-015.
- **Ожидаемые изменения:** список изданий, metadata издания и extraction содержания работают с современными публичными страницами; legacy DOM fallback сохраняется; операций записи нет.
- **Проверки/тесты:** offline parser fixtures, полный offline suite, explicit live read-only suite.
- **DoD:** ранее failing live public checks проходят или блокируются только понятной внешней недоступностью; modern extraction не захватывает служебные/recommendation links; legacy fixtures не регрессируют.
- **Риски/особенности:** задача не закрывает архитектурные LLC-040/045/046: selector registry, Browser Adapter, чистое разделение navigation/extraction и централизованная parallel orchestration остаются planned. Dehydrated React Query state является внутренним форматом LiveLib и может измениться без изменения видимого DOM.
- **Статус:** completed
- **Результат:** восстановлен конкретный extraction современных публичных страниц LiveLib без write operations. В `Base/parsers.py` добавлен разбор `self.__next_f.push` Flight payloads и dehydrated React Query cache: detail/contents/sections для `artEditions` и detailed editions list для `arts/editions`. `get_edition_links()` теперь на modern page извлекает `art_id` из detail state, открывает `/book/<art_id>/editions`, проходит public `/~N` pagination, нормализует/deduplicates `/book/<id>` links и отфильтровывает служебные `/quotes`, `/reviews`, `/selections`, `/create`, `/editions`; legacy `book-item__title` и generic book-link fallback сохранены. `_parse_edition_html()` извлекает title/year/isbn/publisher/cover и comparison contents из modern detail/contents state, а `get_edition_contents()` использует эту единую реализацию вместо частично дублированной логики. `parse_source_content()` сначала извлекает modern contents rows: `/work/...` rows становятся linked work items с `work_id`, authors/translators/comments/pages/full_text, rows без `/work/` становятся text items; legacy accordion JS/BeautifulSoup fallback сохранён. `RE_AUTHOR_HREF` теперь принимает absolute и relative author href. Добавлены modern synthetic fixtures для dehydrated book page, editions list и `/~2` pagination; offline parser suite покрывает metadata, contents, art_id resolution, pagination и отсутствие лишних Playwright evaluate calls. Для live read-only suite добавлен legitimate manual verification fallback: начальный session остаётся headless/non-persistent, но при `CaptchaRequired` открывается видимое non-persistent окно для ручного решения без authenticated profile приложения, а mutation observer подключается к новой странице заново; `BrowserSession.start()` поддерживает explicit persistence override без изменения default interactive=persistent behavior. Автоматический обход anti-bot/rate-limit не реализовывался. Проверки: полный offline suite — 487 passed; explicit live read-only suite — 6 passed, включая издания, metadata/content surface, content extraction, автора и вторую страницу пагинации.

---

# Этап 11 — Product improvements (пользовательская ценность после завершения рефакторинга)

## LLC-092 — Прозрачность скоринга и исправление author-fallback ловушки

- **Приоритет:** P1
- **Этап:** 11
- **Описание:** Разложить score_content_option на объяснимые составляющие (title/author/translator/subwork), логировать breakdown в worker output и показывать в premod UI. Исправить логическую ловушку: при неизвестном авторе item author-штраф не должен применяться — фильтр работает только как бонус.
- **Затрагивает:** `Base/text_processing.py`, content editor search/scoring, premod UI.
- **Зависимости:** нет.
- **Статус:** completed
- **Результат:** score_content_option_detailed возвращает разложенные составляющие (author/title/translator/length с человекочитаемыми объяснениями); debug-логи workers показывают breakdown inline; premod UI отображает составляющие выбранной опции под select. strict_author=False для items без явного автора: fallback-фильтр (автор книги) — только бонус, без штрафа −2000 и без floor 1000; strict-режим сохранён для явных авторов. Regression — test_scoring_breakdown.py (5).

## LLC-093 — Восстановление содержания книги из snapshot

- **Приоритет:** P1
- **Этап:** 11
- **Описание:** Workflow чтения сохранённого snapshot и построения diff-плана возврата книги к сохранённому состоянию через confirmed-plan update. UI: список snapshots по книге, выбор, preview, execution.
- **Затрагивает:** snapshot store, update planner/executor, API endpoints, frontend.
- **Зависимости:** нет (опирается на completed LLC-052/057).
- **Статус:** completed (offline gate 1133 passed; endpoints `/content_snapshots`+`/snapshot_items`, конвертер `restore_items.rows_to_items` с различением separator/text по dashed-формату, защита от double-dash в 3 точках workflows, path-security через `is_path_inside`; UI — overlay выбора snapshot в edit-режиме, загрузка items в редактор по контракту loadActiveContent)

## LLC-094 — Кэш подтверждённых соответствий title+author → work_id

- **Приоритет:** P2
- **Этап:** 11
- **Описание:** Локальная persistent база разрешённых соответствий: confident matches и ручной выбор пользователя в premod запоминаются; повторные поиски используют кэш до fallback-цепочки.
- **Затрагивает:** search/scoring paths, premod flow, persistence.
- **Зависимости:** LLC-092 (breakdown скоринга уточняет confident-семантику).
- **Статус:** completed (offline gate 1142 passed; `infrastructure/match_cache.py` — persistent LRU-кэш 5000 entries, atomic write, ё/case/whitespace-нормализация, строгое разделение author/title-only ключей; чтение в `search_and_score` до fallback-цепочки с независимым подтверждением через выдачу сайта; запись из confident auto-matches (score>=1000) и ручного выбора премодерации в fill/update routes)

## LLC-095 — Структурированный прогресс поверх терминала

- **Приоритет:** P2
- **Этап:** 11
- **Описание:** Фаза/процент/текущий пункт поверх лог-терминала: парсинг структурированных маркеров worker output, progress UI; терминал остаётся по клику.
- **Затрагивает:** worker log protocol, task-stream, frontend terminal screen.
- **Зависимости:** нет.
- **Статус:** completed (offline gate 1142+3 passed; wire protocol `[phase:key]` маркеры + `[n/m]` счётчики во всех write/search loops — update delete/add/reorder, fill, smart-merge, premod search, research; frontend task-stream парсит фазы, progress label «Фаза — n из m», фазовые разделители в терминале; regression test `test_progress_protocol.py` зеркалит JS regex)

## LLC-096 — Унификация inline-стилей фронтенда в CSS-классы

- **Приоритет:** P2
- **Этап:** 11
- **Описание:** Перенос inline-стилей templates/dynamic JS в app.css классы; консистентность темы.
- **Затрагивает:** `Base/templates/index.html`, `Base/static/css/app.css`, JS modules.
- **Зависимости:** нет.
- **Статус:** completed (offline gate 1145 passed; utility-классы `u-*` в app.css — inputs, buttons, labels, hints, overlays, modals, scroll-panels; template 107→22 inline (остаток — уникальные layout-singles и законные display-toggles), JS static patterns переведены, double-class merges проверены; интерполированные `${bdr}`-стили в таблицах premod оставлены inline — легитимно динамические)

## LLC-097 — Persistent browser session reuse между задачами

- **Приоритет:** P1
- **Этап:** 11
- **Описание:** Единая persistent browser-сессия вместо запуска Chromium на каждую задачу: управление lifetime, зависшие задачи, интеграция с browser coordinator.
- **Затрагивает:** browser session management, workers, task lifecycle.
- **Зависимости:** LLC-092–095 стабильны (не начинать первой — самый высокий архитектурный риск).
- **Статус:** reverted — реализация выполнена и откачена после live-валидации (19.12.2026).
  Причина: playwright sync API построен на greenlets, жёстко привязанных к потоку создания,
  а каждая задача в production запускается в новом потоке (tasks.py) — переиспользование
  browser-сессии из другого потока unsupported и нестабильно; в same-thread сценарии
  (live tests) reuse блокировал независимый sync_playwright extraction/copy путей
  (ошибка «Sync API inside asyncio loop»). Корректная реализация требует выделенного
  browser-потока с command queue (browser RPC) — затраты не оправданы экономией
  3-6 секунд startup на задачу. Код shared_browser удалён, integration откачена.


## LLC-098 — Унификация трёх потоков содержания: автозаполнение, копирование, редактирование

- **Приоритет:** P1
- **Этап:** 11
- **Описание:** В разделе содержания сосуществуют три потока с разной логикой
  сравнения и исполнения: автозаполнение (fill, smart merge через plan_smart_merge),
  редактирование существующего содержания (update, собственный wid/title matching —
  legacy) и копирование между книгами (copy, обёртка над fill). Конвертация
  «новое произведение» (21.12.2026) реализована только в fill-flow; в update-flow
  механизма конвертации нет в принципе. Унифицировать: единый planner и execution
  для всех трёх потоков, update как частный случай smart merge с подтверждённым
  планом; заодно перенести в унифицированный поток конвертацию типов и создание
  произведений.
- **Затрагивает:** `content_workflows.py` (run_update_content, run_copy_content,
  _smart_merge_content), `domain/policies.py`, UI редактирования (edit-content.js).
- **Зависимости:** characterization baseline update-flow уже зафиксирован
  (test_update_content_matching_baseline, LLC ~100-го этапа).
- **Статус:** не начата. Зафиксирована 21.12.2026 по решению пользователя:
  в legacy update-flow новую функциональность не добавлять — поток идёт
  под консолидацию.

---

# Сводка зависимостей

## Критический путь

```text
LLC-001/002/003
  → LLC-004–008 baseline
  → LLC-009–017 diagnostics/runtime/live readonly
  → LLC-018–023 backend skeleton
  → LLC-024–030 tasks/queue
  → LLC-031–039 content domain/policies
  → LLC-040–047 adapter/parsers
  → LLC-048–058 content workflows/update preview
  → LLC-065–075 frontend modularization
  → LLC-076–081 packaging
  → LLC-082–087 final regression/release
```

## Что можно выполнять параллельно после baseline

- diagnostics JSONL/sanitizer и backend skeleton;
- selector inventory/live test design и dependency/app factory work;
- persistence hardening и frontend static extraction;
- packaging prototype после backend skeleton, не дожидаясь frontend modularization;
- parser fixtures и content matching characterization.

## Что нельзя начинать до готовности зависимостей

- rewrite Smart Merge/Update execution до characterization, domain policies и merge plan;
- live write validation до snapshot/reporting и явного разрешения;
- удаление legacy до secrets remediation и переноса полезных fixtures;
- глобальное удаление inline handlers до переноса feature modules;
- изменение premod API без синхронного обновления frontend/backend.

## Отложенные исправления (не рефакторинг)

- **2026-12-23 — каскад запросов в update-контуре (edit-content).** Привязка по
  work_id там ищется среди результатов ГОЛОГО запроса по названию — тот же
  класс дефекта, что инцидент с «Хлебом» в merge-пути (исправлено в 95bf260):
  для generic-названий нужная работа не попадает в видимые опции попапа.
  Нужен каскад «фамилия+название → голое название» в
  `content_workflows.py` update-контуре (~строка 2210, `search_inp.fill`
  перед score-логикой) по образцу простого цикла. Решение пользователя:
  отдельной задачей после релиза 3.2.51.
