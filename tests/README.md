# Test Suite Layout

Проект использует pytest из `venv312`. Конфигурация находится в корневом `pytest.ini`.

## Offline regression gate (LLC-082)

Единый объективный критерий готовности изменений — выполняется перед значимыми
изменениями и релизом:

```powershell
.\venv312\Scripts\python.exe tests\run_offline_gate.py
```

Gate запускает полный `tests/offline` suite с junit report
(`tests/artifacts/offline_gate_report.xml`), выводит категорийный inventory
(api/storage/parser/frontend/domain/browser/build), контролирует бюджет
длительности (120 секунд) и возвращает ненулевой exit code при любом failure.
Retry/rerun логика отсутствует намеренно: flaky tests чинятся или документируются,
а не маскируются. Suite не обращается к LiveLib и сети — live gates отдельны.

## Визуальная проверка UI

После изменений интерфейса (CSS, раскладка, таблицы, перетаскивание):

```powershell
.\venv312\Scripts\python.exe tests\ui_snapshots.py [--only premod results ...]
```

Инструмент сам поднимает приложение на свободном порту, заполняет экраны
синтетическими данными и снимает их при 1920×1080 и 1366×768 в масштабах
100/120/140% (`tests/artifacts/ui`). Exit code 1, если экран выходит за край
окна, сдвинута шапка, не видны кнопки терминала или последний элемент списка
недостижим прокруткой. Нужен Chromium Playwright; в offline gate не входит.

## Окружение

Целевая версия Python зафиксирована в `.python-version`: **3.12.8**.

Runtime dependencies находятся в `requirements.txt`. Test/build/dev environment дополнительно включает `requirements-dev.txt`:

```powershell
.\venv312\Scripts\python.exe -m pip install -r requirements-dev.txt
```

`requirements-dev.txt` включает `-r requirements.txt`, поэтому отдельная установка runtime файла перед ним не обязательна.

## Структура

- `tests/offline/` — unit/integration/API/storage/parser tests без обращения к LiveLib и сети. Это единственный каталог, собираемый pytest по умолчанию. В частности, `test_api_contracts_inventory.py` проверяет соответствие `docs/api_contracts.json` реальным Flask routes, frontend callers и backend result keys, `test_text_processing_baseline.py` фиксирует текущее поведение normalization/scoring, `test_smart_merge_matching_baseline.py` воспроизводит текущий matching `_smart_merge_content()`, `test_update_content_matching_baseline.py` фиксирует текущую Update matching/deletion policy `run_update_content()` на in-memory данных без браузера, `test_parser_html_fixtures.py` проверяет parser extraction на сохранённых synthetic HTML fixtures, `test_persistence_baseline.py` фиксирует local persistence formats/failure modes на временных каталогах, `test_diagnostics_store.py` проверяет diagnostics JSONL schema/validation, write/read sanitization, rotation/retention, corrupted lines, concurrent writes и API `/diagnostics/events`, `test_diagnostics_analyzer.py` проверяет deterministic summary/problem grouping, strict-invalid JSONL behavior и backend-only API `/diagnostics/summary`/`/diagnostics/export` в empty/populated/error states, а `test_diagnostics_sanitizer.py` проверяет centralized redaction типичных/edge-case форматов секретов и сохранение technical selector/error details. `test_selector_inventory.py` статически сравнивает DOM-зависимости активного кода с инвентарём `docs/selector_inventory.json`. `test_browser_runtime.py` проверяет Browser Runtime Manager на fake temporary installations: exact-revision discovery, state machine, controlled install/repair, пользовательские progress/retry/error events, классификацию network/write/verification failures, diagnostics, quarantine, сохранение foreign files и независимость non-browser endpoint без скачивания или запуска браузера. `test_browser_session.py` проверяет wiring режимов `BrowserSession.start()`, включая visible non-persistent режим для manual verification. `test_live_public_pages_structure.py` дополнительно проверяет offline-модель captcha fallback без открытия браузера. `test_app_factory.py` проверяет architectural contract package structure: `livelib_compare.create_app()` создаёт независимый Flask instance без импорта legacy entry point, регистрирует ровно ожидаемые blueprints bounded contexts (`misc/settings/parsing/content/tasks/saved/viz/diagnostics/logs`), все non-static rules namespaced своим blueprint, runtime route inventory совпадает с `docs/api_contracts.json`, а debug/frozen startup paths `Base/app.py` делегируют прежним tray/server вызовам. `test_api_validation.py` проверяет централизованную validation boundary: uniform JSON errors, byte-in-byte сохранение существующих messages/statuses (включая HTTP 200 contract `/research_items`), typed payload dataclasses и отсутствие side effects при импорте schemas. `test_config_runtime_init.py` проверяет отсутствие filesystem/env side effects при импорте `config.py` в изолированном subprocess с controlled `LOCALAPPDATA`, идемпотентную явную `init_runtime_paths()` и её вызов из `create_app()`/browser startup. `test_use_cases.py` проверяет application use cases с fake dependencies: correct task types/args wiring, legacy worker contract (`pass_task_id` только для search), composition order аргументов LegacyTaskLauncher и architectural boundary «blueprints не создают tasks/browser sessions напрямую». `test_backend_smoke.py` — backend smoke regression suite: startup/template rendering с no-cache headers, static route availability, fun-fact/logs keys, matrix всех task-launching endpoints с fake container (workers не запускаются), error paths stream/results/cancel, 405s и uniform JSON errors без LiveLib/browser. `test_task_manager.py` проверяет TaskManager: uuid hex ids без collisions при rapid/concurrent creation, lifecycle transitions completed/failed/cancelled без чтения SSE, error recording с завершением stream через `__DONE__`, thread safety, expiry cleanup и compatibility facade legacy access patterns. `test_task_event_sink.py` проверяет production-side event sink: персистенция без SSE consumer, отсутствие потерь при молчащем/отключённом клиенте, disconnect/reconnect availability, sanitize in-memory history, cap 1000 events, устойчивость к sink failure и отсутствие double logging. `test_sse_stream.py` проверяет SSE modernization: heartbeat comments вместо ошибочного timeout при молчании, multi-line data splitting, structured terminal event с lifecycle status, Last-Event-ID cursor replay без дублей (unit + HTTP integration), invalid cursor fallback и совместимость формата для однострочных сообщений. `test_cancellation.py` проверяет cancellation protocol: token state transitions, fake browser workflow — отмена до destructive batch без destructive actions, отмена во время batch с протоколированием необратимых действий, user-visible уведомление cancel endpoint без дублей и structural regression проверку cooperative checks в destructive loops. `test_browser_coordinator.py` проверяет BrowserWorkloadCoordinator: не более одной активной browser задачи, FIFO order/positions, cancel в очереди без запуска worker/destructive actions, release slot после error/cancel активной задачи и независимость non-browser операций.
- `test_coordinator_wiring.py` — API-level интеграция endpoints с coordinator (LLC-029): FIFO serialization через API, no-bypass structural tests, `/queue/state` states (LLC-030).
- `tests/offline/helpers/parser_harness.py` — reusable offline parser harness: fixture loader/manifest access и minimal fake session/page objects без Playwright/browser/network.
- `tests/offline/helpers/selector_scanner.py` — статический анализатор DOM-зависимостей для проверки полноты `docs/selector_inventory.json`; он не импортирует runtime приложения и не обращается к сети.
- `tests/live/readonly/` — read-only проверки реального LiveLib через Playwright. Они не входят в default offline run и пропускаются без явного параметра `--live-readonly`; защита действует даже для файлов без маркера. Здесь находятся structural smoke test, проверки публичных страниц книги/издания, списка изданий, автора и пагинации, а также проверки legacy редактора содержания и поиска произведения без сохранения.
- `tests/live/write/` — write checks реального LiveLib. Они не входят в default offline run и пропускаются без двух независимых подтверждений в одной команде: `--live-write` и `--live-write-confirm=I_ACCEPT_LIVELIB_WRITE`; защита действует даже для файлов без маркера. Сейчас здесь находится только structural smoke test без сети и записи.
- `tests/fixtures/` — HTML/data fixtures для offline tests. `tests/fixtures/parser/` содержит sanitized synthetic parser HTML и `manifest.json` с назначением каждого fixture.

## Parser HTML fixtures

`tests/fixtures/parser/manifest.json` является инвентарём parser fixtures. Каждый fixture должен быть минимальным synthetic HTML, а не копией authenticated session dump. Нельзя добавлять cookies, tokens, credentials или персональные session artifacts.

Текущие fixture types:

- editions list — primary и fallback markup для `get_edition_links()`;
- edition book metadata/contents — representative и edge fixtures для `_parse_edition_html()`/`get_edition_contents()`;
- author listing — metadata, covers, volume/collection/anthology flags и pagination для `parse_author_page_books()`/`get_author_page_count()`;
- book content — fallback extraction и edge cases для `parse_source_content()` без реального Playwright page;
- modern public pages — synthetic Next.js/React Query dehydrated state для извлечения metadata/contents, разрешения `art_id` в `/book/<art_id>/editions` и public `/~N` пагинации списка изданий.

При добавлении нового HTML fixture нужно добавить запись в `manifest.json` и тест в `tests/offline/test_parser_html_fixtures.py` или в новый focused parser test module.

## Запуск offline regression suite

Из корня проекта:

```powershell
.\venv312\Scripts\python.exe -m pytest
```

Команда собирает только `tests/offline` благодаря `testpaths` в `pytest.ini`.

## Dry-run discovery live suites

Команда только показывает, какие live tests будут собраны, и не запускает их:

```powershell
.\venv312\Scripts\python.exe -m pytest tests/live --collect-only -q
```

## Явный запуск live-readonly suite

```powershell
.\venv312\Scripts\python.exe -m pytest tests/live/readonly --live-readonly
```

Без `--live-readonly` тесты будут обнаружены, но пропущены.

Набор публичных страниц использует один изначально headless browser session без persistent authenticated profile и выполняет только navigation/read operations. Если LiveLib требует captcha/DDoS/RateLimit проверку, session перезапускается в видимом non-persistent окне, чтобы пользователь мог вручную пройти её; authenticated profile приложения при этом не используется. Набор не заполняет формы, не нажимает save/delete/reorder и наблюдает network requests к известным mutation endpoints (`/content/save`, `/content/delete` и связанным путям); observer подключается заново после такого перезапуска. Обнаружение mutation request считается failure проверки.

Набор редактора содержания использует persistent browser profile и только уже существующую авторизацию LiveLib; credentials из файлов, настроек приложения или переменных окружения не читаются и не вводятся автоматически. Если активной сессии нет, проверка может открыть видимое persistent окно для ручного входа, а при незавершённом входе результат остаётся `skipped`. По умолчанию используется книга `https://www.livelib.ru/book/1008005947`, нормализуемая к canonical numeric editor URL `/book/1008005947/contents`. Тесты открывают editor surface, popup добавления, выбирают тип «Произведение», выполняют поиск и закрывают popup; save/delete/reorder/check/update/sort запросы прерываются network guard до отправки, а read-only `POST /content/index` и `POST /content/searchwork` разрешены. Попытка mutation request считается failure.

Legacy editor зависит от static scripts `s.livelib.ru`, у которых на текущей машине наблюдались intermittent TCP connect timeouts. Для повторяемости тестов versioned critical static scripts после реальной загрузки с CDN сохраняются как оригинальные bytes в user-level cache `%LOCALAPPDATA%\LiveLibCompare\editor_static_cache` и оттуда отдаются браузеру при последующих запусках. Nonessential `pushnew`/advert scripts, не участвующие в editor contract, заменяются пустым успешным ответом; application-specific `jquery` chain и editor bundle не подменяются тестовым кодом. Visual resources/trackers в editor suite заблокированы, поэтому close action выполняется DOM click event, а финальным contract является фактическая очистка popup `#content0`, а не пиксельная geometry без CSS.

Интерпретация результата:

- `passed` — публичная страница загрузилась, а ожидаемые DOM/parser extraction surfaces совместимы;
- `failed` — страница загрузилась, но compatibility contract нарушен; это сигнал внешнего изменения LiveLib или регрессии parser/selectors, а не повод автоматически ослабить проверку;
- `skipped` — внешняя блокировка или недоступность: captcha/DDoS challenge не была вручную завершена или не была принята, сетевая ошибка, подозрительно короткий ответ либо недоступная локальная browser infrastructure.

При failure сохраняются диагностические материалы в `tests/live/artifacts/readonly/<timestamp>_<test>/`:

- `page.html` — HTML публичной страницы из non-persistent browser session;
- `summary.json` — configured/current URL, тип и текст ошибки, размер HTML и время создания.

Каталог `tests/live/artifacts/` исключён из git. Не добавлять туда authenticated HTML, cookies, tokens или другие секреты.

Публичные URL по умолчанию:

- книга/издания: `https://www.livelib.ru/book/1008368740`;
- публичное издание для metadata/content extraction: `https://www.livelib.ru/book/1002671854`;
- автор: `https://www.livelib.ru/author/22269/latest/paper`.

При необходимости их можно заменить только на другие публичные страницы LiveLib через переменные окружения:

- `LIVELIB_LIVE_BOOK_URL`;
- `LIVELIB_LIVE_EDITION_URL`;
- `LIVELIB_LIVE_AUTHOR_URL`.

Для editor suite дополнительно доступны `LIVELIB_LIVE_EDITOR_BOOK_URL` (только публичный URL книги LiveLib) и `LIVELIB_LIVE_EDITOR_SEARCH_QUERY` (fallback search query). Editor URL всё равно нормализуется к numeric `/book/<id>/contents`.

Переменные окружения задают только выбор страниц/запроса и не включают live tests: флаг `--live-readonly` обязателен.

## Live read-only regression gate

После изменений selectors, Browser Adapter или parsers рекомендуется запускать постоянный regression gate:

```powershell
.\venv312\Scripts\python.exe scripts/live_regression_gate.py
```

Gate запускает весь `tests/live/readonly` и формирует compatibility report, который различает четыре исхода каждой проверки:

- `passed` — compatibility contract подтверждён;
- `failed` — страница загрузилась, но contract нарушен: сигнал внешнего изменения LiveLib или regression selectors/parsers;
- `blocked` — внешнее условие, требующее человека (captcha/DDoS challenge, ручной вход);
- `external_outage` — сетевая или browser-infrastructure недоступность; **не считается regression**.

Агрегированный verdict: `compatible` / `regressions_detected` / `inconclusive` (все проверки blocked/outage). Exit codes: `0` — без regressions, `1` — regressions_detected, `2` — inconclusive. Report сохраняется в `tests/live/artifacts/regression_gate/<timestamp>.json` и как diagnostics event `live_regression_gate` в diagnostics store. Gate не является обязательным блокирующим шагом offline commits: при недоступности сайта verdict будет `inconclusive`, а не ложный regression.

## Защищённый запуск live-write suite

```powershell
.\venv312\Scripts\python.exe -m pytest tests/live/write --live-write --live-write-confirm=I_ACCEPT_LIVELIB_WRITE
```

Для запуска обязательны оба параметра в одной команде. Первый является явным согласием на уровень write tests, второй — дополнительным набранным подтверждением. Без любого из них, с неправильным confirmation text или только при наличии тестового аккаунта/переменных окружения write tests пропускаются.

Эта техническая защита не заменяет человеческое разрешение и подготовку безопасного сценария. Перед появлением реальных write tests по-прежнему требуются отдельное разрешение пользователя, тестовая книга/аккаунт, snapshot текущего состояния, описание планируемых изменений и отчёт о фактических действиях. Сейчас каталог содержит только structural smoke test без network access и реальной записи.

## Маркеры

- `offline` — безопасные offline tests;
- `live_readonly` — read-only проверки реального LiveLib; запускаются только с `--live-readonly`;
- `live_write` — проверки, изменяющие данные LiveLib; запускаются только с `--live-write` и точным `--live-write-confirm=I_ACCEPT_LIVELIB_WRITE`.

Корневой `conftest.py` дополнительно защищает весь каталог `tests/live/write` и `tests/live/readonly`: даже файл без marker будет пропущен без нужных параметров. Не превращать diagnostic scripts или network dump scripts в автоматические tests без изоляции от внешних побочных эффектов.
