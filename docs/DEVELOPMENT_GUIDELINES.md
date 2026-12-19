# DEVELOPMENT_GUIDELINES — LiveLib Compare

Правила дальнейшей разработки проекта. Они основаны на фактической архитектуре, описанной в `docs/PROJECT_MAP.md`.

## Обязательное чтение документации перед каждой задачей

Перед началом каждой новой задачи обязательно изучить:

- `docs/PROJECT_MAP.md`;
- `docs/DEVELOPMENT_GUIDELINES.md`.

Если задача относится к рефакторингу, модернизации или изменению архитектуры, дополнительно свериться с:

- `docs/REFACTORING_ROADMAP.md` — целевая архитектура и этапы;
- `docs/REFACTORING_BACKLOG.md` — конкретные задачи, зависимости и статусы.

Перед реализацией backlog-задачи проверить её зависимости и не объединять её с несвязанными изменениями.

Если задача затрагивает `browser.py`, `parsers.py`, `content_editor.py` или DOM LiveLib, дополнительно обязательны `docs/SELECTOR_INVENTORY.md` и машиночитаемый `docs/selector_inventory.json`.

После этого изучить актуальный исходный код всех компонентов, относящихся к задаче.

Документация является навигационной картой, а не заменой проверки исходников. Если документация противоречит фактическому коду, приоритет имеет код. Обнаруженное расхождение необходимо отметить и при необходимости актуализировать документацию.

## 1. Обязательные ограничения процесса

1. Не выполнять `commit`, `push`, `deploy` или публикацию артефактов без прямого разрешения пользователя.
2. Не выполнять destructive операции без отдельного согласования:
   - удаление/перезапись содержания на LiveLib;
   - массовое удаление local saved/viz/settings/log files;
   - изменение production-like данных;
   - операции, влияющие на реальный аккаунт LiveLib или Telegram.
3. Не исправлять обнаруженные проблемы «попутно», если задача была только на анализ или документацию.
4. Не менять зависимости, виртуальное окружение, PyInstaller spec и security configuration без необходимости и явного объяснения.
5. Не использовать системный `python` как рабочий интерпретатор проекта. Основная среда — `venv312` с Python 3.12.
6. Все новые комментарии и docstrings в коде писать на русском языке. Существующие старые комментарии не нужно массово переписывать без отдельной задачи.
7. Сохранять LF line endings. При редактировании на Windows не допускать массового преобразования файлов в CRLF; неожиданно большой `git diff` после маленькой правки нужно проверить в первую очередь на предмет line-ending noise.
8. При разработке нового функционала оценивать смежный legacy код: если старый компонент больше не нужен или дублирует новый, не тащить его безоговорочно вперёд, а предлагать консолидацию/удаление через отдельную backlog-задачу или явное решение пользователя.

## 1.1 Regression gates

Перед значимыми изменениями и перед релизом обязателен единый offline gate:

```powershell
.\venv312\Scripts\python.exe tests\run_offline_gate.py
```

Перед изменениями browser automation (selectors, adapters, parsers, content
workflows) и перед релизом дополнительно запускается live read-only gate —
протокол и классификация результатов в `docs/LIVE_RELEASE_GATE.md`.

Сборка дистрибутива — только через `Base/build.py` (включает post-build smoke
автоматически). Прямой запуск PyInstaller в обход build pipeline не используется.

## 2. Правило полного контекста перед изменением

Перед любой правкой необходимо проследить всю цепочку, а не только файл, где обнаружен симптом:

```text
UI action in static/js/<feature>.js (data-action → bindings.js delegation)
  -> typed call in static/js/api-client.js
  -> endpoint in livelib_compare/interfaces/api/*_routes.py blueprint
  -> use case / workflow in livelib_compare/application/
  -> adapter in livelib_compare/infrastructure/
  -> browser/session behavior in browser.py
  -> external LiveLib DOM behavior
  -> result contract back to frontend
  -> persistence/logging side effects
```

Если изменение затрагивает функцию или data contract:

1. найти все места вызова;
2. найти все места формирования и чтения полей;
3. проверить frontend/backend пары;
4. проверить legacy references, но не считать их активным кодом;
5. проверить, нет ли параллельной реализации той же логики.

Особенно важно не менять одну из дублированных реализаций, не проверив остальные.

## 3. Архитектурные правила

1. Активным backend entry point считается `Base/app.py` как compatibility wrapper; Flask application factory находится в `Base/livelib_compare/factory.py`, а текущие routes разделены на blueprints bounded contexts в `Base/livelib_compare/interfaces/api/*_routes.py` и регистрируются aggregator `routes.py`.
2. Не переносить новую логику в `Base/app_old.py` или `Base/main.py`; они legacy.
3. Flask routes должны оставаться тонкими:
   - валидация входа;
   - создание task;
   - вызов соответствующего worker;
   - преобразование ответа.
4. Browser automation не должна размещаться прямо во Flask routes/package API layer, кроме уже существующего минимального wiring.
5. Новые backend app instances в тестах по возможности создавать через `livelib_compare.create_app()`; compatibility global `app` в `Base/app.py` сохраняется только для entry point и старых импортов.
   - новые endpoints добавляются в blueprint соответствующего bounded context, а не в aggregator `routes.py`;
   - payload validation новых/изменяемых endpoints выполняется через typed parse-функции `livelib_compare/interfaces/api/schemas.py`; inline validation внутри handlers не добавлять;
   - запуск фоновых workers выполняется через use cases/container (`application/use_cases.py` + `composition.py`); blueprints не импортируют `create_task`/`start_background`/browser modules напрямую;
6. Парсинг LiveLib pages принадлежит `Base/parsers.py`.
   - импорт `config.py` не должен создавать каталоги или мутировать `os.environ`; runtime инициализация выполняется явно через `init_runtime_paths()` из factory/browser startup.
7. Нормализация и scoring пользовательского текста принадлежат `Base/text_processing.py`.
8. Изменение содержания на LiveLib принадлежит `Base/content_editor.py`.
9. Browser lifecycle/retry/captcha/resource blocking принадлежат `Base/browser.py`.
10. Persistence JSON принадлежит `Base/storage.py`.
11. SSE/task lifecycle принадлежат `Base/tasks.py`. Новые задачи должны запускаться через `launch_task`/`start_worker_thread` с explicit lifecycle, а не через raw `start_background`, если они должны иметь статусы.
12. Structured diagnostics JSONL принадлежит `Base/diagnostics_store.py`; summary/export aggregation принадлежит `Base/diagnostics_analyzer.py`; Flask routes должны только валидировать HTTP input и вызывать store/analyzer.

Если существующая архитектура не позволяет аккуратно внедрить изменение, сначала описать предлагаемую структуру и согласовать, а не создавать третью параллельную реализацию.

## 4. Правила работы с бизнес-логикой содержания

Это самая опасная часть проекта.

### 4.1 Обязательные инварианты

1. `work_id` — основной надёжный идентификатор связанного произведения.
2. Для unlinked text/separator rows identity нестабильна; нельзя считать title абсолютно уникальным ключом.
3. `is_separator`, `is_text` и linked work — разные типы строк, их нельзя silently смешивать.
4. Порядок строк является частью результата и должен сохраняться/восстанавливаться явно.
5. `pages` должны нормализоваться в единый формат без пробелов вокруг дефиса.
6. Existing extra rows обрабатываются по-разному в smart fill и update flow; нельзя уравнивать это поведение случайно.
7. Согласованное целевое разделение политик: Smart Merge — консервативное дополнение/обновление, при котором extra rows сохраняются; Update — авторитетная синхронизация, при которой лишние строки удаляются после предварительного просмотра плана пользователем.
8. Нельзя выполнять Update без предварительного объяснимого плана keep/add/change/move/delete, если соответствующий целевой flow уже реализован.
9. `work_id` в Smart Merge должен использоваться как приоритетный идентификатор произведения, если он доступен; title matching остаётся fallback/дополнительным механизмом.
10. Изменение `pages` предпочтительно должно выполняться in-place, но только после подтверждения технической возможности LiveLib. До подтверждения не менять текущее поведение.
11. Обычные text rows и separators должны стать разными типами в целевой модели; нельзя продолжать расширять логику, которая определяет тип только по отсутствию `/work/` link.

### 4.2 При изменении merge/update обязательно сравнить

- `_smart_merge_content()` в `Base/content_editor.py`;
- `run_update_content()` в `Base/content_editor.py`;
- callers в `Base/livelib_compare/interfaces/api/content_routes.py`;
- premoderation state/functions в `Base/templates/index.html`.

Нельзя исправлять только одну функцию и утверждать, что обновление содержания работает везде.

### 4.3 При изменении scoring/matching проверить

- `score_content_option()` в `Base/text_processing.py`;
- `_normalize_title_for_match()`;
- `_is_substr_match()`;
- `_is_prefix_match()`;
- `_word_overlap_match()`;
- `ContentEditor.search_and_score()`;
- duplicated logic в `run_content_search()` и `research_items_sync()`;
- `tests/offline/test_smart_merge_matching_baseline.py` как pytest characterization baseline.

Любое ослабление matching может привести к ошибочному связыванию произведений и последующему удалению/перезаписи неправильных строк.

### 4.4 Premoderation contract

Перед изменением `/fill_content`, `/search_content`, `/update_content` или UI premoderation обязательно учитывать текущее подтверждённое расхождение:

- frontend отправляет `premod_results` в `/fill_content`;
- backend `start_fill_content()` его не использует;
- `/update_content` обрабатывает premod данные отдельно.

Если это поведение меняется, нужно явно спроектировать единый контракт и обновить frontend/backend одновременно.

## 5. Правила browser automation

1. Любое изменение в `Base/browser.py` нужно проверять на всех режимах:
   - parser browser session;
   - parallel tabs;
   - interactive visible session;
   - persistent `ContentEditor` session.
2. Не считать `visible=True` безобидным UI-параметром: в `BrowserSession` он также делает session `interactive`/persistent и меняет captcha behavior. При этом resource blocking определяется исходным параметром `interactive`, поэтому нельзя рассуждать о режиме только по видимости окна.
3. При добавлении нового wait/navigation учитывать cooperative cancellation.
4. Не добавлять прямые HTTP запросы к LiveLib без необходимости: текущая editing logic основана на browser DOM/session.
5. При изменении selectors или зависимостей от modern Next.js/React Query dehydrated state в той же правке обновлять `docs/selector_inventory.json`; автономная проверка `tests/offline/test_selector_inventory.py` должна оставаться зелёной. Для подтверждения актуальности проверять дампы в `Base/_dump/` и выполнять соответствующие проверки реального сайта только для чтения.
6. После любых изменений captcha/DDoS logic обязательно проверить:
   - обычную загрузку;
   - redirect page;
   - DDoS-Guard challenge;
   - RateLimitCaptcha page;
   - restart browser path;
   - manual verification fallback.
7. Не хранить дополнительные cookies/session artifacts вне существующего persistent profile без необходимости.

## 6. Правила frontend

1. Весь UI находится в `Base/templates/index.html`; нет component files или build pipeline.
2. Перед правкой искать функцию по имени, а не предполагать структуру компонентов.
3. Проверять реальные глобальные состояния:
   - `currentMode`, `currentTaskId`, `currentEvtSource`, `parsingActive`, `pendingTaskId`;
   - `allEditions`, `selectedSet`, `compareData`, `currentParseUrl`, `currentSaveId`, `parseSaveId`, `savedItemsCache`;
   - `contentNormalizedItems`;
   - `premodSearchResults`;
   - `editItems`, `editSearchResults`, `editChangedRows`, `editDeletedRows`, `editBookUrl`;
   - `vizBooks`, `vizFiltered`, `vizAuthorName`, `vizSourceUrl`, `vizSaveId`, `vizViewMode`, `vizUndoStack`;
   - `favBooks`, `favFiltered` и browser `localStorage` keys `llc-favs`, `llc-history`, `llc-theme`.
4. Любые изменения result keys в backend должны синхронно отражаться в frontend renderers.
5. Новый пользовательский или сайтовый текст в HTML вставлять только через escaping или безопасный DOM API. Текущее escaping в проекте непоследовательно.
6. Не полагаться только на подтверждение в UI для destructive operations: backend также должен иметь понятный и безопасный контракт.

## 7. API compatibility rules

Перед изменением API обязательно сверяться с фактическим baseline в `docs/api_contracts.json` и `docs/API_CONTRACTS.md`. После любого intentional contract change оба файла и `tests/offline/test_api_contracts_inventory.py` должны быть обновлены синхронно.

1. Не удалять и не переименовывать endpoints без необходимости.
2. Не менять names/types result keys, используемые frontend'ом.
3. Если добавляется новый task type:
   - регистрировать его при создании task;
   - корректно логировать;
   - обеспечивать sentinel `__DONE__`;
   - обеспечивать обработку в `startStream()`/result loading frontend.
4. Ошибки должны иметь предсказуемый формат. Не добавлять новые неоднородные варианты без необходимости.
5. Для long-running operations предпочтителен background task + SSE, а не синхронный request. Существующий `/research_items` является исключением и известным риском, а не образцом.

## 8. Persistence rules

1. Нет БД и миграций. Не добавлять ORM/database без отдельного архитектурного решения.
2. Любые изменения saved/viz schema должны учитывать старые JSON files:
   - чтение отсутствующих полей через defaults;
   - backward compatibility;
   - при необходимости explicit migration/upgrade function.
3. Перед изменением `save_id`/filename logic обязательно закрыть path traversal риск.
4. Любые новые JSON writes должны стремиться быть атомарными или хотя бы не ухудшать текущую надёжность.
5. Не хранить secrets в saved/viz/log файлах.
6. Diagnostics events записывать через `Base/diagnostics_store.py`, а не создавать параллельные JSONL/plaintext stores. Все записи обязаны проходить centralized sanitizer `Base/diagnostics_sanitizer.py`; sensitive structured keys сохраняются только со значением `<redacted>`, а секреты не должны попадать в diagnostics/log artifacts.

## 9. Security rules

1. Не выводить значения secrets в логи, документацию, комментарии или тестовые fixtures.
2. Не добавлять новые hard-coded credentials/tokens.
3. Существующие secrets в `Base/config.py` и `Base/dump_livelib.py` считаются компрометированными и требуют отдельного remediation плана.
4. При изменении settings API нельзя возвращать raw password клиенту без необходимости.
5. Нельзя сохранять masked password как реальный password.
6. Любые endpoints, изменяющие LiveLib данные, должны рассматриваться как privileged operations.
7. Не ослаблять локальную безопасность под предлогом того, что сервер слушает `127.0.0.1`.

## 10. Известные критические проблемы безопасности

При аудите были подтверждены следующие проблемы:

- `GET /settings` возвращает raw password.
- Текущий контракт маскирования пароля между settings UI и `POST /settings` может приводить к сохранению маски вместо настоящего пароля.
- В репозитории обнаружены hard-coded Telegram token и plaintext credentials в диагностическом скрипте.
- Локальные API endpoints не имеют собственной аутентификации/CSRF-защиты.
- В storage logic обнаружен потенциальный path traversal через `save_id`.

Правила работы с этими проблемами:

1. Не ухудшать существующее состояние безопасности.
2. Не копировать секреты и credentials в документацию, логи, тесты и новые файлы.
3. Существующие секреты считать потенциально скомпрометированными до отдельного remediation.
4. Не исправлять эти проблемы попутно без соответствующей задачи.
5. При работе с затрагиваемыми участками явно учитывать перечисленные риски.

Значения секретов в документации не приводятся и не должны добавляться.

## 11. Error handling, logging, cancellation

1. Worker должен всегда отправлять sentinel `__DONE__`, включая error/cancel paths.
2. В cancellation paths нужно закрывать browser sessions в `finally`.
3. Не использовать широкий `except Exception` без сохранения полезного контекста.
4. Логи не должны содержать пароли, tokens, cookies или полные session data.
5. Если сообщение важно для диагностики, оно должно попадать не только в transient SSE queue, но и в устойчивый лог.
6. Timeout SSE 60 секунд — известное ограничение; изменение stream logic требует проверки reconnect behavior EventSource.

## 12. Обязательные проверки после изменений

**Разделение проверок по уровню риска:**

- **Безопасные автоматические проверки:** syntax checks, unit tests, локальные проверки логики, анализ контрактов. Выполнять самостоятельно.
- **Локальные проверки без изменения внешних данных:** запуск приложения, проверка UI, browser automation на безопасных сценариях. Выполнять, если это необходимо для задачи и не создаёт нежелательных побочных эффектов.
- **Операции с реальными внешними данными:** изменение, удаление, копирование и обновление содержания на LiveLib, отправка сообщений в Telegram и другие действия с реальными аккаунтами. Только после явного разрешения пользователя.

Нельзя считать запуск теста безопасным только потому, что он называется тестом. Перед запуском проверять его реальные побочные эффекты.

Минимум:

```powershell
# Offline pytest suite
.\venv312\Scripts\python.exe -m pytest
```

Рекомендуемый минимум по типам изменений:

| Тип изменения | Обязательные проверки |
|---|---|
| Matching/scoring | `tests/offline/test_smart_merge_matching_baseline.py`; для Update также `tests/offline/test_update_content_matching_baseline.py` и новые policy cases |
| Text normalization | ручные/автоматические cases для pages, dot leaders, authors, translators, separators, incipits |
| Flask endpoint | contract payload/response, error paths, task creation, frontend caller |
| SSE/tasks | start, success, error, cancel, timeout/reconnect, missing `__DONE__` |
| Parser logic | fixture-like HTML parsing; live check только если пользователь разрешил |
| Content editor logic | сначала unit-level matching/merge tests, затем ручной live test только с разрешения |
| Browser/captcha logic | обычная страница + blocked/redirect/captcha paths |
| Storage | `tests/offline/test_persistence_baseline.py`; старые и новые JSON records, invalid/partial JSON, missing dirs/files, rename/delete/load/list, settings/logs edge cases |
| Diagnostics store/analyzer | `tests/offline/test_diagnostics_store.py`, `tests/offline/test_diagnostics_analyzer.py`; schema/validation, rotation/retention, corrupted/strict-invalid lines, concurrent writes, summary/export empty/populated/error states, HTTP API error paths |
| UI | режимы compare/content/author/viz/saved/settings, empty/error states |
| Version/build | совпадение `APP_VERSION` и spec, smoke check app start |

Для destructive live operations на LiveLib обязательно:

1. использовать тестовую/безопасную книгу, если пользователь её укажет;
2. получить явное разрешение;
3. описать, какие строки будут добавлены/удалены/перемещены;
4. иметь способ отката или хотя бы snapshot текущего содержания.

## 13. Тестирование — структура и принципы

После `LLC-001` в проекте есть начальная pytest infrastructure:

- `pytest.ini` задаёт default offline suite;
- `tests/offline/` собирается по умолчанию;
- `tests/live/readonly/` запускается только с явным `--live-readonly` и не входит в быстрый offline regression;
- `tests/live/write/` запускается только с двумя независимыми подтверждениями в одной команде: `--live-write` и `--live-write-confirm=I_ACCEPT_LIVELIB_WRITE`;
- корневой `conftest.py` пропускает live tests без нужных параметров как по marker, так и по расположению файла, поэтому забытый marker не открывает write suite;
- `tests/fixtures/` предназначено для sanitized synthetic HTML/data fixtures; parser fixtures инвентаризируются в `tests/fixtures/parser/manifest.json`;
- `tests/offline/helpers/parser_harness.py` предоставляет minimal fake session/page objects для parser tests без browser/network;
- практические команды описаны в `tests/README.md`.

При добавлении тестов соблюдать принципы:

1. Не делать реальные network calls в unit/offline tests.
2. Для parsing использовать минимальные synthetic HTML fixtures; при добавлении fixture обновлять его manifest entry и не копировать authenticated session dumps.
3. Для merge/update логики использовать in-memory existing rows/input items, а не браузер.
4. Для browser automation выделять чистые decision functions, которые можно тестировать без Playwright.
5. Не превращать diagnostic scripts (`test_connection.py`, dumps) в автоматические tests без изоляции от сети.
6. Помечать тесты соответствующим marker: `offline`, `live_readonly` или `live_write`. Marker обязателен для понимания уровня теста, хотя расположение в `tests/live/...` дополнительно защищено в `conftest.py`.
7. Не добавлять обходы live guard через переменные окружения, наличие тестового аккаунта, локальные настройки или изменение confirmation constant. Техническое подтверждение `I_ACCEPT_LIVELIB_WRITE` не заменяет отдельное разрешение пользователя на реальные write operations.

## 13.1. Live browser tests, очередь browser-задач и диагностика

Эти правила становятся постоянными требованиями разработки по мере реализации соответствующих задач из backlog.

### Уровни тестирования LiveLib

1. **Offline tests** — unit/integration/API/storage/parser fixtures без обращения к LiveLib. Они являются быстрым regression suite по умолчанию и запускаются командой `python -m pytest` без дополнительных параметров.
2. **Live read-only tests** — Playwright-проверки реального LiveLib без изменения данных. Они обязательны после изменений Browser Adapter, parsers, selectors и взаимодействия с LiveLib, но не входят в быстрый offline suite. Запуск: `python -m pytest tests/live/readonly --live-readonly`.
3. **Live write tests** — только после отдельного явного разрешения пользователя, на тестовой книге/аккаунте, с предварительным snapshot, отображением планируемых изменений и отчётом о фактических действиях. Технический запуск дополнительно требует оба параметра `--live-write` и `--live-write-confirm=I_ACCEPT_LIVELIB_WRITE`; наличие тестового аккаунта или переменных окружения само по себе разрешением не является.

Нельзя считать тест read-only только по названию. Перед запуском нужно проверить реальные browser actions. Dry-run discovery выполняется командой `python -m pytest tests/live --collect-only -q`; default pytest run не выбирает live tests, а ручной запуск более широкого пути без нужных параметров безопасно пропускает их.

Для live read-only публичных страниц `passed` означает совместимость DOM/parser extraction surfaces, `failed` — реальную external compatibility regression или regression parser/selectors, а `skipped` — внешнюю блокировку/недоступность. При captcha/DDoS/RateLimit проверке набор открывает видимое non-persistent окно для ручного решения человеком; authenticated profile приложения не используется, а mutation observer подключается к новой странице заново. Если ручная проверка не завершена или не принята, результат остаётся `skipped`, а не `passed`. Нельзя автоматически ослаблять проверку только ради зелёного результата: сначала нужно понять, изменился ли LiveLib или сам код. Failure artifacts лежат локально в `tests/live/artifacts/readonly/` и не должны содержать authenticated session data или секретов.

Для live read-only редактора содержания используется persistent browser profile с уже существующей авторизацией; credentials не читаются и не вводятся автоматически. Набор должен прерывать mutation endpoints до отправки, а не только наблюдать их после факта. Read-only popup/search POST endpoints разрешены, но save/delete/reorder/check/update/sort и небезопасные методы внутри `/content/`/`/contents/` обязаны блокироваться. При нестабильности static CDN допустимо кешировать оригинальные versioned static assets в user-level cache и точечно отключать nonessential push/advert scripts, но нельзя подменять application-specific editor bundle или ослаблять assertions ради pass. Если cached/static runtime недоступен даже после retry, результат должен быть честным external skip; если runtime загружен, а popup/DOM contract отсутствует, это compatibility failure.

### Очередь browser-heavy задач

Целевая модель, которую нельзя нарушать при рефакторинге:

1. одновременно выполняется не более одной browser-heavy задачи;
2. остальные browser-heavy задачи помещаются в FIFO-очередь;
3. пользователь видит состояние и позицию задачи;
4. отмена queued task удаляет её из очереди;
5. отмена running task выполняется cooperative cancellation на безопасной границе;
6. browser resources гарантированно освобождаются после завершения, отмены или ошибки;
7. parallel tabs внутри одной parsing-задачи разрешены;
8. операции без браузера не должны блокироваться browser queue.

### Диагностика LiveLib

При реализации и сопровождении browser automation фиксировать:

- CAPTCHA и DDoS-Guard;
- ошибки авторизации;
- rate limiting/блокировки;
- navigation errors/timeouts;
- изменения DOM и отсутствующие selectors;
- browser launch/crash;
- ошибки загрузки/verification Chromium;
- failed/unknown save operations.

Предпочтительный формат — append-only JSONL с rotation/retention. Такой store реализован в `Base/diagnostics_store.py` и доступен через `/diagnostics/events`; backend-only summary/export строятся через `Base/diagnostics_analyzer.py` и `/diagnostics/summary`/`/diagnostics/export` без чтения файлов frontend напрямую. Browser/parser/content producers будут подключаться в последующих задачах. Все diagnostics записи обязаны идти через store/centralized sanitizer `Base/diagnostics_sanitizer.py`; прямые writes в diagnostics JSONL в обход store запрещены. Нельзя намеренно сохранять пароли, cookies, session tokens, секретные токены или значения password inputs: sanitizer redact типичные форматы таких данных, а sensitive structured keys сохраняются только со значением `<redacted>`. Screenshots, sanitized HTML fragments, console errors и технические данные Playwright сохранять разрешено, если они проходят тот же sanitizer. При добавлении новых secret formats нужно расширять sanitizer и offline redaction tests, а не обходить его локальными фильтрами.

### Chromium runtime

1. Пользователь не должен вручную устанавливать Python, Playwright или Chromium.
2. Версии Playwright и Chromium должны быть зафиксированы и совместимы. Revision Chromium нельзя обновлять независимо от pinned Playwright package; compatibility manifest читается из `driver/package/browsers.json` установленного Playwright.
3. Проверка/install/repair bundled Chromium выполняется только через `Base/browser_runtime.py`; ad-hoc проверки наличия каталога и прямые вызовы Playwright installer в application code не добавлять.
4. После успешной установки Chromium переиспользуется. Повторная установка не должна удалять чужие файлы или unrelated browser revisions; installer запускается с `PLAYWRIGHT_SKIP_BROWSER_GC=1`, а corrupted exact-revision directories перемещаются в `livelib-quarantine-*`, а не удаляются.
5. Runtime states должны различать `missing`, `installing`, `verified` и `failed`; verification включает filesystem checks и controlled local smoke launch без открытия LiveLib; failed smoke launch должен переводиться в diagnosable repair path, а не в безмолвное переиспользование broken cache.
6. Ошибка загрузки Chromium не должна делать непригодными функции приложения, которым браузер не нужен. Install/repair выполняется только в background worker browser задач; non-browser routes не должны обращаться к runtime manager.
7. При browser runtime failure нужно выдавать понятное сообщение и diagnostics event через diagnostics store/sanitizer. Network/write/verification/launch/start/quarantine failures должны иметь различимые категории, а пользовательское сообщение должно объяснять практическое действие, а не показывать только exit code.
8. Пользовательский progress установки передаётся через временный plain-string task log/SSE adapter: этапы, throttled percentages и retry messages допустимы, но нельзя записывать каждый процент в diagnostics JSONL или представлять этот adapter как stable structured progress API до появления TaskManager.

## 14. Правила изменения зависимостей и сборки

1. Перед использованием библиотеки проверить, есть ли она уже в активных imports и зафиксирована ли она в `requirements.txt`/`requirements-dev.txt`.
2. Runtime dependencies фиксируются в `requirements.txt`; test/build/dev dependencies — в `requirements-dev.txt`.
3. Версии внешних пакетов должны быть зафиксированы явно. При добавлении или обновлении зависимости синхронно обновлять соответствующий requirements file и проверять transitive closure.
4. При изменении версии приложения синхронно менять:
   - `APP_VERSION` в `Base/config.py`;
   - `name` в `Base/LiveLibCompare.spec`;
   - при необходимости user-visible version в frontend, если она там появится.
5. Перед правкой spec проверить absolute paths, hiddenimports, datas и pymorphy packaging.
6. Не удалять старые build artifacts массово без разрешения; они могут использоваться как reference.

## 15. Особые ловушки проекта

1. `CASE_STUDY.md` полезен исторически, но частично устарел. Нельзя использовать его как единственный источник истины.
2. `Base/app_old.py` выглядит полным backend'ом, но не является активным.
3. `Base/main.py` — не активный app entry point.
4. `GET /settings` возвращает raw password; не публиковать responses/devtools screenshots.
5. Текущая связка settings UI + `POST /settings` фактически перезаписывает пароль маской при обычном сохранении формы.
6. `/fill_content` игнорирует premod `best_match`/option selection в текущем снапшоте, хотя изменения самих `items` всё равно влияют.
7. Smart merge и update flow ведут себя по-разному относительно existing extra rows.
8. `read_existing_rows()` не читает pages и не отличает text row от separator по типу: `is_section` означает только отсутствие `/work/` link.
9. `normalize_content_list()` не удаляет обычную арабскую нумерацию `1.` в начале строки.
10. Comparison contents основаны только на linked `/work/` rows; text-only rows/separators/pages не участвуют в сравнении изданий.
11. Parallel browser tabs не обязательно одинаково участвуют в raw response capture.
12. Task IDs основаны на времени и не являются криптографически уникальными/авторизационными.
13. Flask debug mode/reloader может усложнять диагностику browser automation.
14. В UI не везде есть escaping; не расширять unsafe HTML interpolation.

## 16. Документация при изменениях

После любого значимого изменения:

1. проверить, не стали ли устаревшими уже существующие утверждения, цепочки, контракты и ограничения в `docs/PROJECT_MAP.md`, а не только решить, требуется ли добавление новой информации;
2. если изменилась архитектура, бизнес-логика, API, структура данных или поведение операций — обновить соответствующие разделы карты;
3. обновить `docs/DEVELOPMENT_GUIDELINES.md`, если появилась новая project-specific ловушка или правило;
4. не создавать отдельные разрозненные заметки, если информация относится к этим картам;
5. разделять фактически проверенное поведение и непроверенные предположения; не добавлять предположения как подтверждённые факты.

## 17. Минимальный чеклист перед завершением задачи

Перед тем как сообщить пользователю о завершении, ответить себе на вопросы:

1. Какие файлы фактически изменены?
2. Какие callers и consumers затронуты?
3. Есть ли дублирующая реализация, которую также нужно было учесть?
4. Не нарушены ли result keys/API contracts?
5. Не появились ли destructive side effects?
6. Не записались ли secrets в логи/документы/artifacts?
7. Какие проверки запускались и каков их результат?
8. Что осталось непроверенным и почему?

Если на один из вопросов нет ответа — указать это явно в итоговом сообщении, а не скрывать неопределённость.
