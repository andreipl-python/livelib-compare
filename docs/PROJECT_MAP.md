# PROJECT_MAP — LiveLib Compare

> Техническая карта проекта по состоянию рабочего дерева на момент аудита. Документ описывает фактическое текущее состояние, а не только исторический замысел. Номера строк являются ориентиром для текущего снапшота и могут смещаться после правок.

> **Важно:** этот документ описывает текущую архитектуру и текущие контракты. Планируемая целевая архитектура и этапы модернизации находятся в `docs/REFACTORING_ROADMAP.md`; конкретный исполняемый список задач — в `docs/REFACTORING_BACKLOG.md`. Не интерпретировать roadmap как уже существующую реализацию.

## 1. Назначение проекта

**LiveLib Compare** — локальное Windows-приложение для работы с сайтом LiveLib.ru. Оно сочетает локальный Flask-сервер, одностраничный HTML/JS-интерфейс и автоматизацию Chromium через Playwright.

Основные возможности:

1. сравнение содержания разных изданий одной книги;
2. массовый разбор списка URL книг;
3. разбор библиографии автора и построение визуализации;
4. нормализация вставленного пользователем содержания;
5. автоматизированное заполнение, обновление, копирование и редактирование содержания книги на LiveLib;
6. сохранение результатов сравнения и визуализаций в локальные JSON-файлы;
7. клиентские избранные книги, история запусков и тема интерфейса через `localStorage`;
8. ведение локальных логов и необязательные уведомления в Telegram.

Это **не клиент-серверное production-приложение с пользовательскими аккаунтами**. Flask является локальной control-plane для SPA и фоновых browser automation workers. Внешней «базой данных» фактически является LiveLib, а локальное persistence — JSON-файлы в `%LOCALAPPDATA%`.

## 2. Технологический стек

| Область | Фактический стек | Где подтверждено |
|---|---|---|
| Язык backend | Python | Python-файлы каталога `Base/` |
| Активная разработческая версия Python | Python 3.12.8 в `venv312` | `venv312/Scripts/python.exe --version` |
| Web backend | Flask 3.1.2 | `Base/livelib_compare/factory.py`, `Base/livelib_compare/interfaces/api/` blueprints, установленные пакеты `venv312` |
| Browser automation | Playwright 1.58.0, Chromium | `Base/browser.py` |
| HTML parsing | BeautifulSoup4 4.14.3 | `Base/parsers.py`, `Base/content_editor.py` |
| Русская морфология | pymorphy3 2.0.6 | `Base/text_processing.py` |
| Frontend | Модульный vanilla JS SPA без framework/bundler: feature-модули в `Base/static/js/`, стили в `Base/static/css/`, shell в template | `Base/templates/index.html`, `Base/static/js/`, `Base/static/css/` |
| Realtime logs | Server-Sent Events через Flask `Response` с generator-функцией | `Base/livelib_compare/interfaces/api/tasks_routes.py`, `Base/tasks.py` |
| Windows tray | pystray + Pillow | `Base/tray.py` |
| Packaging | PyInstaller 6.18.0, one-file EXE | `Base/LiveLibCompare.spec` |
| Test runner | pytest 8.3.4, default offline suite через `pytest.ini` | `pytest.ini`, `tests/`, `venv312` |
| HTTP к внешним сервисам | `urllib.request` для Telegram; основной сайт обходится браузером, а не requests | `Base/config.py`, `Base/browser.py` |
| Persistence | JSON/JSONL-файлы, без СУБД | `Base/storage.py`, `Base/config.py`, `Base/diagnostics_store.py` |
| Legacy/эксперименты | `requests` используется только в legacy `Base/main.py`; `cloudscraper`, `curl_cffi` установлены, но не импортируются в активных Python-файлах каталога `Base/` | `Base/main.py`, `venv312` |

После выполнения `LLC-002` зависимости зафиксированы в корневых `requirements.txt` и `requirements-dev.txt`; целевая версия Python указана в `.python-version` как 3.12.8. `pyproject.toml` и корневой `README.md` отсутствуют. Актуальная среда существует как локальный `venv312`.

## 3. Высокоуровневая архитектура

```text
Пользователь
   |
   v
Base/templates/index.html  (SPA shell: layout + script tags)
Base/static/js/            (feature modules: api-client, bindings, task-stream,
                           compare, viz, content, premod, edit-content, saved,
                           favorites, settings, diagnostics, polling, utils, ui, app)
Base/static/css/app.css    (все стили UI)
   |
   v
Base/app.py                (compatibility entry point, debug/frozen startup)
   |
   v
Base/livelib_compare/factory.py  (create_app)
   |
   v
Base/livelib_compare/interfaces/api/routes.py  (blueprint aggregator, no-cache headers)
Base/livelib_compare/interfaces/api/*_routes.py  (blueprints: валидация URL, создание задач)
   |
   +--> Base/tasks.py       (in-memory task registry, очередь логов, cancel Event)
   |
   +--> Base/parsers.py     (парсинг изданий/книг/авторов/содержания)
   |       |
   |       +--> Base/browser.py  (BrowserSession, Playwright, retry, captcha/DDoS handling)
   |
   +--> Base/text_processing.py (нормализация и scoring пользовательского содержания)
   |
   +--> Base/content_editor.py  (авторизация на LiveLib и редактирование содержания)
   |       |
   |       +--> Base/browser.py / Playwright persistent profile
   |       +--> Base/parsers.py::parse_source_content
   |       +--> Base/text_processing.py
   |
   +--> Base/storage.py     (saved JSON / viz JSON)
   +--> Base/logging_system.py
   +--> Base/diagnostics_store.py (append-only JSONL diagnostics events)
   +--> Base/diagnostics_analyzer.py (summary/problem grouping/export bundle поверх JSONL)
   +--> Base/diagnostics_sanitizer.py (centralized redaction diagnostics/logging)
   +--> Base/config.py      (paths, regex, settings, Telegram)
```

Ключевые архитектурные свойства:

- Backend и browser automation сильно связаны с DOM/JS LiveLib. Это не стабильный публичный API, а интеграция по HTML-селекторам и поведению страниц.
- Фоновые операции исполняются в обычных `threading.Thread`, без worker queue, процессов или persistent task storage.
- Результаты задач хранятся только в памяти процесса. После перезапуска приложения активные/завершённые task results исчезают.
- Flask не имеет собственной аутентификации. Он слушает `127.0.0.1:5000`, но любые локальные процессы/страницы могут обращаться к endpoints, если нет внешних ограничений.
- Доступ к LiveLib выполняется через браузерный профиль и cookies/session в `%LOCALAPPDATA%/LiveLibCompare/pw_profile` или temporary profile.
- Нет БД, ORM, миграций или транзакций. Локальные JSON writes не атомарны.

## 4. Точки входа и запуск

### 4.1 Активная точка входа

- `Base/app.py` является compatibility entry point:
  - импортирует `create_app()` из `Base/livelib_compare/factory.py` и сохраняет compatibility global `app` для старых импортов;
  - маршруты разделены на blueprints bounded contexts (`misc/settings/parsing/content/tasks/saved/viz/diagnostics/logs`) и регистрируются функцией `register_routes()` в `Base/livelib_compare/interfaces/api/routes.py`;
  - в frozen/PyInstaller режиме запускает `tray.run_with_tray(app)`;
  - в обычном режиме запускает Flask debug server на `127.0.0.1:5000`.

Ожидаемый локальный запуск из корня проекта:

```powershell
.\venv312\Scripts\python.exe Base\app.py
```

Затем интерфейс открывается по адресу:

```text
http://127.0.0.1:5000/
```

Это подтверждено кодом, но отдельной документации запуска в репозитории нет.

### 4.2 Сборка и дистрибуция

Единая команда воспроизводимой сборки (LLC-077):

```powershell
.\venv312\Scripts\python.exe Base\build.py
```

Pipeline: pre-build проверки (версия из единственного источника `config.APP_VERSION`,
compileall, structural spec tests, offline suite) → PyInstaller **onedir** build по
`Base/LiveLibCompare.spec` → post-build проверки компонентов → post-build smoke
(`Base/postbuild_smoke.py`, LLC-080: запуск exe, endpoints, secrets scan, browser
runtime offline) → опционально portable ZIP (`--zip`).

Дистрибуция (LLC-078):

- **installer** (primary): `Base/installer.iss` для Inno Setup 6/7 (`iscc installer.iss`) —
  user-local install в `%LOCALAPPDATA%\Programs`, без прав администратора;
- **portable ZIP**: `Base/dist/LiveLibCompare-<version>-portable.zip`;
- `Base/release.py` — полный релиз-пайплайн: build → installer → git tag →
  публикация в GitHub Releases через gh CLI или `GITHUB_TOKEN`.

Автообновление и запуск (2025-12):

- `Base/updater.py` — проверка GitHub Releases (`andreipl-python/livelib-compare`,
  публичный repo, API без аутентификации; IPv4-first и fallback через github.com
  HTML — часть машин с битым IPv6 не достигает api.github.com из Python) при старте
  и далее раз в час (`CHECK_INTERVAL_SECONDS`); скачивание setup.exe в temp;
  `launch_installer()` запускает Inno `/VERYSILENT` не напрямую, а через
  batch-посредник с задержкой ~5с — Inno проверяет `AppMutex` в первые
  миллисекунды старта и в тихом режиме молча прерывается, если приложение ещё
  живо (подтверждено логами `/LOG`); задержка даёт приложению умереть и
  освободить mutex. Две ловушки batch-посредника (доказаны end-to-end
  воспроизведением боевого пути запуска): (1) путь к batch в Popen НЕЛЬЗЯ
  обрамлять кавычками вручную — subprocess сам экранирует аргумент, удвоенные
  кавычки ""path"" cmd не исполняет вовсе (rc=1, тихий no-op); (2) задержка
  через ping -n 6, а не timeout.exe — timeout при отсутствии консольного stdin
  завершается мгновенно («Input redirection is not supported»). При применении обновления app-окно закрывается
  (`appwindow.close_app_window`) — иначе перезапущенная версия активирует
  старое мёртвое окно по совпадению заголовка; при свободном mutex тихая
  установка проходит и postinstall перезапускает приложение даже в /VERYSILENT;
- `Base/single_instance.py` — win32 named mutex: повторный запуск exe не создаёт
  второй сервер/иконку, а открывает окно уже работающего экземпляра;
- `Base/appwindow.py` — интерфейс открывается в app-окне Chrome/Edge
  (`--app=url`): отдельное окно без вкладок со своей иконкой в панели задач
  и Alt+Tab; fallback — браузер по умолчанию. Окно запускается с отдельным
  `--user-data-dir` (`%LOCALAPPDATA%\LiveLibCompare\appwindow_profile`) и
  `--force-dark-mode`: только в собственном экземпляре флаг применяется
  (в уже запущенном браузере пользователя он игнорируется) — тёмная строка
  заголовка независимо от темы Windows; плата — окно не разделяет сессии
  основного браузера;
- фирменная иконка `Base/static/icons/` (PNG + app.ico): exe, ярлыки, трей,
  favicon и PWA-manifest (`static/manifest.json`) — Chrome/Edge берут иконку
  app-окна из манифеста;
- endpoints `/api/update/status|check|download|apply`, blueprint `update`,
  баннер в шапке (`static/js/update.js`), опрос раз в 30 секунд; настройка
  `check_updates` (по умолчанию включена) и ручная проверка в настройках.

Ключевые свойства:

- spec НЕ содержит machine-specific absolute paths; playwright/pymorphy собираются
  через `collect_all` (driver binaries включены);
- версия НЕ дублируется в spec/template — единственный источник `config.APP_VERSION`,
  consistency проверяется тестами;
- user data всегда в `%LOCALAPPDATA%\LiveLibCompare` — install location отделён от
  данных, uninstall не удаляет пользовательские данные;
- `Base/dist/LiveLibCompare_v3.2.5.exe` — устаревший onefile artifact старой сборки,
  не используется; `Base/build/` — артефакты сборки, не исходники.

### 4.3 Устаревшие точки входа

- `Base/main.py` — старый CLI/prototype на `requests`; не является активным веб-приложением.
- `Base/app_old.py` — старый монолит примерно на 4500 строк. Активный `Base/app.py` его не импортирует.
- `Base/test_connection.py` — не unit test, а ручной диагностический сценарий с реальным браузером/сетью.

## 5. Структура проекта

| Путь | Статус | Назначение |
|---|---|---|
| `Base/app.py` | активный compatibility entry point | создаёт compatibility global `app` через factory и сохраняет прежние debug/frozen startup paths |
| `Base/livelib_compare/factory.py` | активный | Flask application factory `create_app()`; создаёт независимые app instances для runtime/tests |
| `Base/livelib_compare/interfaces/api/routes.py` | активный | aggregator: регистрирует blueprints bounded contexts и app-level no-cache headers без изменения URL/response contracts |
| `Base/livelib_compare/interfaces/api/*_routes.py` | активный | blueprints bounded contexts: `misc` (index/fun-fact), `settings`, `parsing` (editions/books/author), `content`, `tasks` (SSE/cancel/results), `saved`, `viz`, `diagnostics`, `logs`; тонкие контроллеры с валидацией и делегированием legacy modules |
| `Base/livelib_compare/interfaces/api/schemas.py` | активный | typed payload dataclasses и централизованная validation boundary: `ValidationError` → uniform JSON error через app errorhandler, parse-функции воспроизводят существующие messages/statuses byte-in-byte |
| `Base/livelib_compare/application/` | активный | lightweight composition root: `ports.py` (Protocols зависимостей), `use_cases.py` (NormalizeContent/LaunchParserTask/LaunchContentTask), `composition.py` (Container + legacy wiring); routes получают container через `interfaces/api/dependencies.py` и `create_app(container=...)` |
| `Base/livelib_compare/domain/`, `infrastructure/` | активный package skeleton | целевые layer packages для последующих задач этапа 3+; пока без переноса логики |
| `Base/config.py` | активный | версия, пути, regex, константы, settings, credentials, Telegram; import без filesystem/env side effects, явная `init_runtime_paths()` вызывается из factory/browser startup |
| `Base/browser.py` | активный | запуск Chromium через runtime manager, блокировка ресурсов, captcha/DDoS/retry, `BrowserSession` |
| `Base/browser_runtime.py` | активный | Browser Runtime Manager: manifest Playwright/Chromium, discovery, verification, controlled install/repair, пользовательские progress/retry/error events, quarantine повреждённых installations, diagnostics events |
| `Base/parsers.py` | активный | parsing editions/books/authors/source content, modern LiveLib dehydrated React Query extraction с legacy DOM fallback, параллельные tabs, orchestration parser tasks |
| `Base/text_processing.py` | активный | очистка пользовательского текста, нормализация произведений, scoring search options |
| `Base/content_editor.py` | compatibility facade (LLC-058): ре-экспорт; логика перенесена, подлежит удалению после миграции consumers |
| `Base/livelib_compare/infrastructure/content_editor_live.py` | browser adapter редактора содержания: unified `ContentEditor` class, matching helpers |
| `Base/livelib_compare/application/content_workflows.py` | content workflows: fill/update/copy/research/search/preview workers |
| `Base/tasks.py` | активный | TaskManager: uuid ids, lifecycle queued/running/completed/failed/cancelled, thread-safe registry, expiry cleanup, production-side event sink (file logging + sanitized in-memory history независимо от SSE), SSE generator; module-level `tasks`/`create_task`/`start_background` — compatibility layer |
| `Base/cancellation.py` | активный | единый cancellation protocol: `CancellationToken` поверх threading.Event, `TaskCancelledError`, фазы preparation/destructive_batch/finalize, batch boundary checks с протоколированием необратимых действий, user-visible уведомление о кооперативной отмене |
| `Base/storage.py` | активный | JSON persistence сохранённых сравнений и визуализаций |
| `Base/logging_system.py` | активный legacy | файловое логирование, экспорт логов; новые записи sanitizes, компонент подлежит будущей консолидации с diagnostics/event sink |
| `Base/diagnostics_store.py` | активный | append-only JSONL diagnostics store, validation, rotation/retention, backend API events |
| `Base/diagnostics_analyzer.py` | активный | deterministic summary/problem grouping поверх diagnostics JSONL и sanitized export bundle для backend-only API |
| `Base/diagnostics_sanitizer.py` | активный | centralized redaction secrets/credentials в diagnostics events и legacy file logging |
| `Base/fun_facts.py` | активный | список фактов для прогресс-экрана |
| `Base/tray.py` | активный | tray icon, app-window opening, update menu, graceful shutdown |
| `Base/templates/index.html` | активный | SPA shell: layout, DOM-структура экранов, script tags; inline handlers устранены (LLC-075) — события через data-action делегирование |
| `Base/static/js/api-client.js` | активный | typed API client `LLC.api` — централизованная обработка ошибок, все backend вызовы |
| `Base/static/js/bindings.js` | активный | центральное делегирование событий: реестр actions, data-action/change/input dispatch |
| `Base/static/js/task-stream.js` | активный | SSE TaskStream controller: EventSource lifecycle, terminal detection, reconnect |
| `Base/static/js/compare.js` | активный | compare feature: input rows, results render, selection, detail modal |
| `Base/static/js/viz.js` | активный | визуализации автора: cards, фильтры, view modes, delete/undo |
| `Base/static/js/content.js` | активный | content input/normalization/preview, drag&drop, copy fill |
| `Base/static/js/premod.js` | активный | premod result editing перед fill |
| `Base/static/js/edit-content.js` | активный | edit existing content + Update plan preview/confirmation |
| `Base/livelib_compare/infrastructure/work_card_store.py` | активный | какие карточки произведений уже пересохранены с языком для книги; сам шаг — `_save_work_cards()` в `content_workflows.py` и `ContentEditor.update_work_card()` |
| `Base/static/js/fill-report.js` | активный | итоговый отчёт заполнения (`LLC.fillReport`): сводка-фильтр, строки со ссылками на произведения; данные собирает `application/fill_report.py` |
| `Base/static/js/saved.js`, `favorites.js` | активный | saved/history/favorites UI |
| `Base/static/js/settings.js` | активный | settings overlay, theme |
| `Base/static/js/diagnostics.js` | активный | diagnostics/browser queue панель в settings shell |
| `Base/static/js/ui.js` | активный | общие UI-примитивы `LLC.ui`: масштаб интерфейса (CSS zoom, режим «Авто»), прокрутка активного экрана, сортировка карточек и перетаскивание строк таблиц с учётом zoom и автопрокруткой, детали единого компонента таблиц мастера `.dt` |
| `tests/ui_snapshots.py` | инструмент разработчика | скриншоты всех экранов (1920×1080, 1366×768 × масштаб 100/120/140%) с проверкой геометрии; не входит в offline gate |
| `Base/static/js/polling.js` | активный | shared polling infrastructure task results |
| `Base/static/js/app.js` | активный | shell infrastructure: mode switch, terminal, keyboard, stream delegation |
| `Base/LiveLibCompare.spec` | активный | PyInstaller spec |
| `pytest.ini` | активный test config | default offline pytest suite, markers `offline`/`live_readonly`/`live_write` |
| `conftest.py` | активный test config | защита live suites: явные параметры `--live-readonly`, двойное подтверждение `--live-write`, path-based guard даже при забытом marker |
| `.python-version` | активный environment metadata | целевая версия Python 3.12.8 |
| `requirements.txt` | активный dependency lock | pinned runtime dependencies и locked transitive closure |
| `requirements-dev.txt` | активный dependency lock | runtime + pinned pytest/PyInstaller dev/build dependencies |
| `tests/offline/` | активный test suite | offline tests, собираются pytest по умолчанию; включают API inventory, normalization/scoring, Smart Merge/Update matching, parser HTML fixture, persistence, diagnostics и Browser Runtime baselines |
| `tests/live/readonly/` | активный live test suite | explicit live read-only suite; запуск только с `--live-readonly`, включает structural smoke и проверки публичных страниц книги/изданий/автора/пагинации с failure artifacts; captcha fallback открывает видимое non-persistent окно для ручной проверки без authenticated profile |
| `tests/live/write/` | зарезервировано | write tests только с `--live-write` и точным `--live-write-confirm=I_ACCEPT_LIVELIB_WRITE`; сейчас только structural smoke без network/write operations |
| `tests/fixtures/` | активный test data | sanitized synthetic HTML/data fixtures для offline tests; parser fixtures описаны в `tests/fixtures/parser/manifest.json` |
| `Base/test_connection.py` | диагностический | ручная проверка доступа к LiveLib через Playwright; не pytest |
| `Base/main.py` | legacy | старый CLI/prototype |
| `Base/app_old.py` | legacy | старый монолитный backend; использовать только как исторический reference |
| `Base/dump_livelib.py`, `Base/dump_duplicate.py` | диагностические | playwright scripts для дампа LiveLib editing flow |
| `Base/_dump/` | диагностические данные | HTML/JS/JSON дампы edit page, popup, AJAX/dialogs |
| `Base/content_edit_page_dump.html`, `Base/page_book.html`, `Base/results.json` | артефакты/fixtures | сохранённые страницы/результаты для анализа |
| `Base/build/`, `Base/dist/` | артефакты | результаты PyInstaller; в `Base/build/LiveLibCompare/` лежат `.pkg` нескольких версий |
| `build/`, `dist/` в корне | пустые/служебные каталоги | не являются активным исходным кодом; корневой `build/LiveLibCompare` пуст |
| `CASE_STUDY.md` | историческая документация | полезна как контекст, но частично устарела и не отражает текущую модульную архитектуру |
| `venv312/` | локальная среда | Python 3.12 virtualenv, исключён через `.gitignore` |
| `Base/project.zip` | архив/артефакт | не является активным исходным кодом; в аудит не распаковывался |

## 6. Конфигурация, пути и внешнее состояние

Основной модуль: `Base/config.py`.

Важные константы:

- `APP_VERSION` — текущая версия приложения;
- `BASE_URL = "https://www.livelib.ru"`;
- `MAX_PARALLEL_TABS = 4` — степень параллелизма при массовом parsing;
- `TASK_EXPIRY_SECONDS` — TTL in-memory задач;
- `GARBAGE_WORDS` и regex filters — фильтрация служебных строк в содержании.

Runtime paths:

- `%LOCALAPPDATA%/LiveLibCompare/settings.json` — настройки и credentials;
- `%LOCALAPPDATA%/LiveLibCompare/saved/` — сохранённые сравнения;
- `%LOCALAPPDATA%/LiveLibCompare/viz/` — сохранённые визуализации;
- `%LOCALAPPDATA%/LiveLibCompare/logs/` — логи;
- `%LOCALAPPDATA%/LiveLibCompare/diagnostics/browser-events.jsonl` — structured diagnostics JSONL store;
- `%LOCALAPPDATA%/LiveLibCompare/pw_profile/` — persistent Playwright browser profile;
- `%LOCALAPPDATA%/ms-playwright/` — browsers path, выставляемый через `PLAYWRIGHT_BROWSERS_PATH`; Browser Runtime Manager проверяет там exact revision Playwright Chromium и пишет `livelib-runtime-manifest.json` после successful verification. Повреждённые exact-revision component directories не удаляются repair flow, а перемещаются в `livelib-quarantine-*` рядом с cache.

Функции:

- `load_settings()` читает settings JSON и дополняет defaults;
- `save_settings()` перезаписывает settings JSON целиком;
- `get_credentials()` возвращает login/password для LiveLib;
- `send_telegram_notification()` отправляет уведомление в Telegram, если настроены token/chat id.

Важно: в `Base/config.py` есть fallback/hard-coded Telegram token. В `Base/dump_livelib.py` есть plaintext credentials. Значения здесь намеренно не приводятся. Это подтверждённый security-sensitive факт.

## 7. Основные сущности и формы данных

Формальных классов моделей нет; данные передаются как словари/списки. Контракты не централизованы и не валидируются schema validation.

### 7.1 Edition — издание для сравнения

Формируется в `Base/parsers.py` (`_parse_edition_html`, `get_edition_contents`, `_error_edition`).

Типичные поля:

- `url`;
- `title`;
- `year`;
- `isbn`;
- `publisher`;
- `label` — короткая метка в списке изданий;
- `cover`;
- `contents` — массив строк;
- после `classify_editions()` дополнительно `status` и `group_key`.

Инвариант сравнения: `classify_editions()` сравнивает `contents` без учёта порядка (`tuple(sorted(...))`) и приводит строки только к `lower()`. Trim выполняется при формировании contents, но полноценной Unicode/punctuation normalization нет, поэтому различия в пробелах/пунктуации могут считаться разным содержанием.

Важное ограничение extraction: `_parse_edition_html()` и `get_edition_contents()` по-прежнему помещают в `contents` для comparison только произведения с `/work/...` ссылкой или modern contents row с `url` вида `/work/...`. Text-only rows, separators, авторы, переводчики и pages не входят в `contents` для comparison, даже если видны на странице LiveLib; более полная copy/load schema извлекается отдельно через `parse_source_content()`.

### 7.2 AuthorBook — книга в библиографии автора

Формируется в `parse_author_page_books()` и обогащается в `run_author_parser()`.

Поля:

- `url`;
- `title`;
- `year`;
- `publisher`;
- `series` — названия серий через запятую. В списке автора LiveLib серию не отдаёт ни в одном из видов; она вшита только в initial HTML страницы книги (dehydrated queryKey `["artEditions","detailed",<id>]`, объект `{"title","url"}`), поэтому после разбора списка `enrich_author_books_series()` догружает серии параллельными вкладками со страниц книг. Ошибки отдельных страниц не прерывают процесс — серия просто остаётся пустой;
- `cover`;
- `authors` — список авторов;
- `is_volume`;
- `is_anthology`;
- `is_collection`.

### 7.3 Normalized content item — пользовательская строка содержания

Формируется в `normalize_content_list()` (`Base/text_processing.py`).

Основные поля:

- `original` — исходная строка пользователя;
- `author`;
- `title`;
- `search_title` — основная поисковая строка; автор может быть добавлен только в отдельных nonfiction cases;
- `score_title` — очищенный title для scoring;
- `search_alt` — альтернативный поисковый запрос;
- `translator`;
- `is_separator` — в текущей реализации `normalize_content_list()` всегда возвращает `False`; separators появляются при ручном выборе типа в UI или при parsing существующего содержания.

Дополнительные динамические поля появляются на разных этапах:

- `is_text` — сохранять как текст, а не связанное произведение;
- `work_id` — известный/выбранный work id;
- `pages` — страницы вида `3-45`;
- `full_text` — текст строки, прочитанной с сайта;
- `_premod_value` — выбранный пользователем option value в premoderation/update flow;
- `_premod_text` — отображаемый текст выбранного option;
- `_force_text` — принудительно сохранить как текст.

Отсутствие централизованного типа/serializer является источником расхождений между маршрутами.

### 7.4 Existing row — строка уже существующего содержания LiveLib

Формируется `ContentEditor.read_existing_rows()`.

Поля:

- `content_id`;
- `work_id`;
- `title`;
- `is_section`;
- `position`.

`pages` в этой структуре не читается, поэтому merge не всегда может отличить реальное изменение страниц от совпадения.

Важно: `is_section` вычисляется как `!workLink`. То есть любая строка без ссылки `/work/` — и separator, и обычный text row — будет помечена как `is_section=True`. Функция не различает эти два типа, что напрямую влияет на same-type matching в `_smart_merge_content()`.

### 7.5 Search result item — результат предварительного поиска

Формируется `run_content_search()` и частично `research_items_sync()`.

Поля:

- `idx`;
- `search_title`;
- `is_separator`;
- `is_text`/`is_work` — не централизованные обязательные поля: часть веток backend их не возвращает, а frontend может дописать при изменении типа;
- `options` — список `{ text, value, score }`;
- `best_match`;
- `searched`.

### 7.6 Task — in-memory фоновая задача

Создаётся `create_task()` в `Base/tasks.py`.

Поля:

- `queue` — очередь строк для SSE;
- `result` — mutable dict для результата;
- `cancel` — `threading.Event`;
- `created` — timestamp;
- `task_type` — тип операции.

Инвариант завершения: worker должен положить в queue sentinel `__DONE__`. Без него SSE не завершается нормально.

### 7.7 Saved comparison record

`Base/storage.py::save_result()`:

- `id`;
- `name`;
- `url`;
- `mode`;
- `editions`;
- `created_at`;
- `updated_at`.

### 7.8 Visualization record

`Base/storage.py::save_viz()`:

- `id`;
- `name`;
- `author_name`;
- `source_url`;
- `books`;
- `created_at`;
- `updated_at`.

### 7.9 Settings record

`settings.json`:

- `livelib_login`;
- `livelib_password`;
- `telegram_chat_id`;
- `telegram_bot_token`.

`GET /settings` дополнительно формирует transient `livelib_password_masked`, но это поле не является канонической настройкой.

## 8. Карта «Где что искать»

| Если задача касается... | Где искать в первую очередь | Что обязательно проверить |
|---|---|---|
| Запуска приложения / entry point | `Base/app.py`, `Base/tray.py` | frozen vs debug режим, порт `5000`, Flask reloader, tray shutdown |
| Версии приложения | `Base/config.py`, `Base/LiveLibCompare.spec` | версии должны совпадать; имя EXE в spec |
| Flask route / API contract | `Base/livelib_compare/interfaces/api/*_routes.py`, `Base/livelib_compare/factory.py` | payload validation, тип задачи, result keys, cancel behavior, frontend caller в `static/js/api-client.js` + feature modules, registration через `create_app()` |
| SSE, прогресс, отмены | `Base/tasks.py`, `stream`/cancel routes в `Base/livelib_compare/interfaces/api/tasks_routes.py`, `static/js/task-stream.js` + delegation в `app.js` | sentinel `__DONE__`, event-sourced replay по `Last-Event-ID`, heartbeat `:hb` comments, named terminal event, `result_holder`, cooperative cancellation |
| Browser startup / Chromium | `Base/browser.py`, `Base/browser_runtime.py` | `ensure_chromium()`, runtime states missing/installing/verified/failed, exact Playwright revision, `PLAYWRIGHT_SKIP_BROWSER_GC`, пользовательские progress/retry/error events, quarantine repair, persistent profile locks |
| DDoS-Guard / captcha / redirects | `Base/browser.py`, особенно `fetch_page()` и `BrowserSession.start()` | DDoS-Guard challenge, RateLimitCaptcha, restart browser, interactive fallback, optional explicit persistent/non-persistent mode, JS redirect |
| Блокировки ресурсов/трекеров | `Base/browser.py::setup_page()` | блокируются resource types и tracker domains; captcha/DDoS URLs пропускаются; влияние на новые домены/iframe/scripts |
| Parallel parsing | `Base/parsers.py::_parallel_fetch_editions()` | `MAX_PARALLEL_TABS`, cancel не проверяется во время blocking navigation, ошибки вкладок, отдельная реализация redirect/DDoS waiting в `_collect_tab_html()` |
| Ссылки на издания | `Base/parsers.py::get_edition_links()` | современный путь: `art_id` из dehydrated detail state публичной книги, затем `/book/<art_id>/editions` и `/~N` пагинация; legacy fallback по `book-item__title`/общим book links |
| Метаданные издания | `Base/parsers.py::_parse_edition_html()` и `get_edition_contents()` | `get_edition_contents()` использует `_parse_edition_html()` как единственную реализацию; modern detail/contents читаются из dehydrated React Query state, legacy DOM остаётся fallback |
| Классификации same/different/empty | `Base/parsers.py::classify_editions()` | backend grouping, но frontend фактически игнорирует `status/group_key` и повторно группирует в `renderResults()` |
| UI сравнения изданий | `renderResults()`, `groupHTML()`, `showDetail()` в `Base/static/js/compare.js` | grouping, stripAuthor, HTML escaping, сохранение filtered data |
| Парсинга списка книг | `start_parse_books()` в `Base/livelib_compare/interfaces/api/parsing_routes.py`, `run_books_parser()` в `Base/parsers.py` | shared `_parallel_fetch_editions()`; отдельного label/url режима нет — books возвращаются в editions-like структуре |
| Библиографии автора | `run_author_parser()`, `parse_author_page_books()`, `get_author_page_count()`, `switch_to_standard_list()` | standard list switch, raw HTML merge, volume/anthology/collection flags |
| Визуализации | `static/js/viz.js` (cards/filters/delete/undo), `/viz/*` routes, `Base/storage.py` | contract полей книги, состояния `vizBooks`/`vizFiltered`/`vizAuthorName`/`vizSourceUrl`/`vizSaveId`, client-side reorder/delete/undo |
| Избранного/истории/темы | `static/js/favorites.js` (`toggleFavorite`/`showFavsScreen`/`renderFavCards`), theme в `static/js/settings.js` | browser `localStorage` keys `llc-favs`, `llc-history`, `llc-theme`; backend не участвует |
| Нормализации пользовательского списка | `normalize_content_list()` в `Base/text_processing.py` | очистка roman prefixes/pages/dot leaders/genre/translator/incipit/search_alt; Arabic numbering `1.` не удаляется; separators автоматически не распознаются |
| Scoring вариантов произведений | `score_content_option()` в `Base/text_processing.py` | author scoring + caller threshold, title score, translator penalty, length penalty; docstring обещает strict translator reject, но реализация только штрафует |
| Названия стихотворений с первой строкой | `Base/livelib_compare/domain/poem_titles.py` | вид карточки относительно «Название («Первая строка...»)»; поиск — `_poem_check()` в `content_workflows.py`, запись названия — `ContentEditor.update_work_card(rename=...)` |
| Fuzzy matching существующих строк | `Base/livelib_compare/domain/matching.py` | confidence-ranked global matching (LLC-036/051): exact сильнее fuzzy независимо от порядка rows, work_id участвует; legacy pass-order quirks устранены осознанно |
| Login LiveLib | `ContentEditor._login()` | persistent profile, cookies/session, captcha/manual intervention, credentials from settings |
| Открытия edit page/popup | `ContentEditor.open_edit_page()`, `close_popup()`, `_wait_page_ready()` | хрупкие DOM selectors, AJAX waits, overlays |
| Поиска произведения в popup | `ContentEditor.search_work()`, `_do_search_only()`, `collect_options()`, `select_best()` | option value=`work_id`, wait timings, selector `#result-work-holder` |
| Сохранения строки содержания | `ContentEditor.click_option_and_save()`, `add_as_text()` | поведение duplicate warning, AJAX `/content/save`, hidden inputs, page reload evidence |
| Smart merge/autofill | `run_content_filler()`/`_smart_merge_content()` в `Base/livelib_compare/application/content_workflows.py`, planners в `domain/policies.py` + `application/preview.py` | keep/replace/add/reorder из unified MergePlan (LLC-037/038), execution через `application/merge_executor.py` с verification/cancellation/uncertainty blocking; explainability в merge_report |
| Ручного редактирования содержания в SPA | `static/js/edit-content.js` + sections `content-step-edit` в template | state в edit-content.js; Update flow обязательно через preview → grouped plan → confirm (LLC-053/056/073), `/update_content` только с `confirmed_plan` |
| Обновления существующего содержания | `content_routes.py` (preview + confirm endpoints), `run_update_content()` в `application/content_workflows.py` | confirmed-plan contract с fingerprint protection (LLC-053): устаревший план отклоняется; delete gating; execution report и snapshots (LLC-057) |
| Загрузки содержания существующей книги | `/load_active_content`, `run_load_content()`, `parse_source_content()` | visible interactive browser, extraction `work_id`, separator/pages/full_text |
| Копирования содержания между книгами | `start_copy_content()`, `run_copy_content()` | source parse -> target `run_content_filler(clear_existing=True)`; destructive operation |
| Предмодерации поиска | `run_content_search()`, UI `premod*` в `static/js/premod.js` | `/fill_content` использует отредактированные `premod_results` пользователя (LLC-055) — контракт согласован |
| Повторного поиска строк | `/research_items` (async task, LLC-049), polling результата | background task через coordinator с cancellation; HTTP 200 contract сохранён |
| Сохранения результатов сравнения | `/save`, `/saved/*`, `Base/storage.py` | atomic writes (LLC-062), save_id whitelist validation (LLC-063), schema_version migrations |
| Сохранения визуализаций | `/viz/*`, `Base/storage.py` | schema fields, local JSON overwrite; централизованной validation нет |
| Настроек | `/settings` через `application/settings_service.py`, UI в `static/js/settings.js` | DPAPI secret storage для пароля (LLC-060), masked contract исправлен (empty=keep), validation через service schema |
| Логов | `Base/logging_system.py`, `/logs/info`, `/logs/download` | когда реально пишется task log, ошибки без task_id, encoding/export |
| Diagnostics events | `Base/diagnostics_store.py`, `diagnostics_analyzer.py`, `diagnostics_sanitizer.py`, `/diagnostics/*` routes, UI панель в `static/js/diagnostics.js` (LLC-074) | append-only JSONL, centralized sanitization, rotation/retention, summary/export; панель состояния browser runtime и очереди в settings shell |
| Fun facts | `Base/fun_facts.py`, `/api/fun-fact` | только UI progress screen |
| Tray/остановки приложения | `Base/tray.py` | cancel active tasks, os.kill, browser opening, thread lifecycle |
| Сборки EXE | `Base/LiveLibCompare.spec` | `collect_all('pymorphy3_dicts_ru')`, absolute node path, versioned EXE name |
| Проверки matching | `tests/offline/test_smart_merge_matching_baseline.py`, `tests/offline/test_update_content_matching_baseline.py` | pytest characterization suites реального Smart Merge/Update matching на in-memory rows без браузера |
| Исторических решений LiveLib DOM | `Base/_dump/`, `Base/content_edit_page_dump.html`, `Base/app_old.py` | использовать как reference, не как активную архитектуру |

## 9. Основные цепочки выполнения

### 9.1 Сравнение изданий книги

1. Пользователь вводит LiveLib URL в SPA.
2. Frontend вызывает `POST /parse`.
3. `Base/livelib_compare/interfaces/api/parsing_routes.py::start_parse()` валидирует URL regex и создаёт task `parse_edition`.
4. `start_background()` запускает `run_parser(url, log_queue, result_holder, cancel_event)` в thread.
5. `run_parser()` создаёт `BrowserSession(log_queue)` и вызывает `sess.start(visible=True)`; из-за этого браузер visible, а `self.interactive` становится `True`.
6. `get_edition_links()` открывает введённую публичную страницу книги/издания. На современном LiveLib она извлекает `art_id` из dehydrated detail state, открывает `/book/<art_id>/editions` и при необходимости проходит public `/~N` страницы; для старой разметки остаются `book-item__title` и generic book-link fallback.
7. `_parallel_fetch_editions()` создаёт до `MAX_PARALLEL_TABS` вкладок.
8. Для каждой книги `_parse_edition_html()` извлекает title/year/isbn/publisher/cover/contents. На современном LiveLib эти поля берутся прежде всего из dehydrated React Query `artEditions` state; старый DOM/regex parsing остаётся fallback.
9. `classify_editions()` вычисляет `same/different/empty` и `group_key`.
10. Worker пишет финальный payload в `result_holder` и sentinel в queue.
11. SSE `/stream/<task_id>` передаёт log lines и завершается.
12. Frontend вызывает `/results/<task_id>` и повторно группирует editions для UI.
13. Пользователь может выбрать 2+ карточки; `openCompare()` строит client-side union всех works, frequency per edition и matrix presence/missing. Это отдельная frontend логика сравнения, не backend endpoint.
14. Пользователь может сохранить результат вручную через `/save` в `storage.save_result()`; при refresh существующего saved result frontend дополнительно использует `parseSaveId` и автоматически обновляет ту же saved JSON запись после завершения parsing.

Побочные эффекты:

- запуск Chromium и browser profile;
- сетевые запросы к LiveLib;
- возможный restart browser при captcha/blocking;
- запись логов при подключенном SSE consumer;
- JSON write только при явном save.

### 9.2 Массовый parsing списка книг

1. `POST /parse_books` принимает список URL книг и допускает от 2 до 20 корректных ссылок.
2. `run_books_parser()` использует тот же `_parallel_fetch_editions()` без отдельного режима labels.
3. Результат — editions-like массив; `label` формируется как `title` плюс год, а не как исходный URL.
4. UI повторно использует экран сравнения изданий.

Критично: несмотря на название editions, часть полей и UX предполагают именно «издания», а не произвольные книги; contract смешан.

### 9.3 Парсинг автора и визуализация библиографии

1. `POST /parse_author` вызывает `run_author_parser()`.
2. `get_author_page_count()` определяет число страниц.
3. `switch_to_standard_list()` пытается переключить вид списка в стандартный.
4. `parse_author_page_books()` читает карточки `li.book-item__item` из DOM.
5. `run_author_parser()` дополнительно использует raw server HTML только для первой страницы; параллельные tabs последующих страниц не участвуют в `_raw_responses` capture и парсятся по DOM HTML.
6. Для каждой книги определяются authors и признаки volume/anthology/collection.
7. Результат возвращается в SPA для визуализации.
8. Сохранение выполняется через `/viz/save` в `storage.save_viz()`.
9. Дальнейшие filter/sort/pin/delete/undo/reorder операции выполняются client-side над `vizBooks`/`vizFiltered`; они не изменяются на LiveLib и попадают в backend только при явном `/viz/save`.
10. Favorite flags читаются/пишутся в browser `llc-favs` и также не являются backend persistence.

Особенность: функция `merge_parsed_books()` существует, но `run_author_parser()` реализует собственное частичное слияние raw/DOM данных. Это подтверждённое дублирование логики.

### 9.4 Нормализация пользовательского содержания

1. Пользователь вставляет список произведений в content UI.
2. Frontend вызывает `POST /normalize_content`.
3. `normalize_content_list()` построчно:
   - убирает римские префиксы (`I.`, `II.` и т.п.), dot leaders и номера страниц; обычная арабская нумерация списка вида `1.` в текущей реализации **не удаляется**;
   - распознает авторов, жанровые пометки, переводчиков, инципиты;
   - строит `search_title`, `score_title`, `search_alt`;
   - удаляет найденные номера страниц, но не сохраняет их в поле `pages`;
   - всегда возвращает `is_separator=False` — separators пользователь выбирает вручную на следующих шагах.
4. Результат показывается в preview и становится базовым `contentNormalizedItems`.

Эта функция чисто текстовая и не обращается к LiveLib. Важное следствие: номера страниц из вставленного пользователем списка удаляются как шум, но не сохраняются в `pages`; поэтому paste-based fill не переносит страницы и не вызывает `replace` по pages. Pages появляются в основном при parsing/copy существующего содержания.

### 9.5 Предварительный поиск / premoderation

1. `POST /search_content` создаёт task `search_content`.
2. `run_content_search()` напрямую открывает persistent visible browser через `init_browser()` и вручную переходит к edit page; класс `ContentEditor` и его `_login()` здесь не используются. Предполагается существующая browser session или ручное прохождение входа/доступа.
3. Для каждой строки выполняется поиск через локальную вложенную `_do_search_and_score()` — ещё одну копию popup/scoring logic.
4. Результаты включают options, score и best_match.
5. UI показывает таблицу premoderation, позволяет:
   - изменить выбранный вариант;
   - изменить тип строки work/separator/text;
   - редактировать search title/translator;
   - удалять/вставлять/перетаскивать строки;
   - повторно искать изменённые строки.
6. Кнопка подтверждения отправляет `POST /fill_content` вместе с `premod_results`.

**Подтверждённое расхождение контракта:** `Base/livelib_compare/interfaces/api/content_routes.py::start_fill_content()` читает только `url` и `items`; `premod_results` из payload не передаётся в `run_content_filler()`. В результате **выбранный пользователем `best_match`/option value** не используется в autofill fill flow, и backend выполняет собственный search/scoring заново. При этом ручные изменения search title/translator/type/order/insert/delete всё же влияют на результат, потому что frontend синхронно мутирует `contentNormalizedItems`, который передаётся как `items`. Для `/update_content` premod данные наоборот обрабатываются отдельно.

### 9.6 Автозаполнение содержания

1. `POST /fill_content` создаёт task `fill_content`.
2. `run_content_filler(book_url, works, log_queue, result_holder, cancel_event, clear_existing=False)` создаёт `ContentEditor` и вызывает `editor.start()`/`open_edit_page()`.
3. Editor открывает persistent visible browser, логинится и открывает edit page.
4. Если `clear_existing=False` и `read_existing_rows()` вернул строки, вызывается `_smart_merge_content()` и worker завершается после merge:
   - первичный matching по нормализованным titles; `work_id` используется позже для direct-add/reorder, но не как первичный ключ merge;
   - решения `keep`, `replace`, `add`, `reorder`;
   - extra existing rows в smart merge сохраняются;
   - pages не извлекаются в отдельное поле; для unlinked rows metadata/pages могут оставаться внутри `title` и искажать fuzzy matching.
5. Если содержимое пустое или `clear_existing=True`, выполняется direct-fill ветка: при `clear_existing=True` код пытается удалить строки, кликая видимые delete controls по нескольким selector candidates; затем каждая входная строка добавляется заново.
6. Для works выполняется popup search/select/save (или direct `work_id` lookup, если он уже есть в item); для text/separator — `add_as_text()`.
7. Результат возвращается в `result_holder`: direct-fill ветка пишет counts (`added_works`, `added_text`, `skipped`, `failed`), smart merge дополнительно пишет `merge_report`; детального machine-readable списка errors нет.

Побочные эффекты:

- реальные изменения содержания на LiveLib;
- удаление существующих строк при отдельных ветках;
- авторизация в persistent profile;
- возможные alert dialogs и duplicate warnings;
- network/DOM race conditions.

### 9.7 Smart merge — ключевая бизнес-логика

**Актуальное состояние (после LLC-036/037/038/051):** matching и планирование
перенесены в `livelib_compare/domain/matching.py` и `domain/policies.py`; execution —
`application/content_workflows.py` + `application/merge_executor.py`. Описание ниже —
исторический анализ pre-refactoring поведения; отмеченные quirks (pass-order,
first-match wins, игнорирование work_id) устранены осознанно в LLC-051, characterization
tests обновлены на целевое поведение.

Основная функция: `_smart_merge_content()` в `Base/content_editor.py`.

Подтверждённая логика (historical, pre-refactoring):

- Первичное сопоставление выполняется **не по `work_id`**, а по нормализованному title:
  - pass 1 — только same-type rows (separator/section против separator/section, обычные строки против обычных);
  - pass 2 — cross-type fallback;
  - внутри каждого pass: exact, substring, prefix, word overlap.
- Если match найден и у входного элемента есть `pages` — действие `replace`: старая строка удаляется GET `/content/delete/<cid>`, затем элемент добавляется заново.
- Если match найден и `pages` пустые — действие `keep` без проверки выбранного work/variant и без сравнения существующих страниц.
- Если match не найден — действие `add`.
- `work_id` во входном item не является merge key. Он используется в add flow только для поиска нужного option после открытия popup и для reorder mapping.
- Входной порядок используется для reorder в конце через drag-and-drop `.handle-drag-content`.
- Existing extra rows, которым не нашлось входного соответствия, **не удаляются**; они сохраняются и в reorder вставляются примерно на исходные относительные позиции.
- Встроенный docstring функции утверждает «DELETE existing items not matched», но реализация этого не делает — подтверждённое расхождение документации кода и поведения.

Важные ограничения:

- `read_existing_rows()` не извлекает pages в отдельное поле, поэтому нельзя точно определить, совпадают ли страницы; любые `pages` во входных данных вызывают replace matched row.
- Для unlinked existing rows pages/author/metadata могут оставаться частью extracted `title`, что дополнительно искажает matching.
- fuzzy title matching может ошибочно связать разные произведения, особенно короткие/похожие titles.
- separator и text строки имеют неоднозначную identity, потому что `is_section` означает фактически «нет `/work/` link»; padding variants для separators учитываются только во время reorder.
- duplicate response LiveLib переводит элемент в fallback `add_as_text()` — linked work в таком случае не создаётся.

### 9.8 Загрузка существующего содержания книги

1. `POST /load_active_content` вызывает `run_load_content()`.
2. Создаётся `BrowserSession(log_queue)` и запускается через `sess.start(interactive=True)` — браузер visible.
3. `parse_source_content()` открывает страницу книги и извлекает строки содержания. На современном LiveLib первым источником является dehydrated React Query `artEditions/contents` state: title, `work_id`, author/translator/comments, pages и rows без `/work/` как text items. Legacy accordion DOM/JS extraction остаётся fallback и дополнительно может распознавать separators:
   - linked works `/work/<id>`;
   - text rows;
   - separators в legacy markup;
   - pages/full_text.
4. Worker дополняет item defaults (`author`, `score_title`, `translator`, `original`, `work_id`, `full_text`) и кладёт массив в `result_holder["items"]`.
5. Frontend отображает строки в edit UI (`editItems` и связанные структуры) и разрешает ручную корректировку.

### 9.9 Обновление содержания из edit UI

1. SPA собирает локально отредактированные `editItems` вместе с `editSearchResults`, `editChangedRows` и `editDeletedRows`.
2. `POST /update_content` передаёт `url`, `items`, `premod_results`.
3. В `Base/livelib_compare/interfaces/api/content_routes.py` входные items дополняются `_premod_value`, `_premod_text`, `_force_text`; если `premod` не дал значение, но у work item уже есть `work_id`, он копируется в `_premod_value`.
4. `run_update_content()` открывает `ContentEditor` и читает existing rows.
5. Текущая matching policy `run_update_content()` отличается от Smart Merge:
   - строка считается non-work только по `is_separator` или `is_text`; `is_work` и `_force_text` в matching не участвуют;
   - work candidate сопоставляется только по exact `work_id` с existing linked row; title при этом игнорируется, а `_premod_value` в matching вообще не используется;
   - для work candidate нет fallback на exact/fuzzy title, даже если title совпадает;
   - non-work candidate сопоставляется только с existing rows, у которых `is_section=True`; при этом text и separator не различаются;
   - non-work title normalization ограничена `strip()` внешних пробелов, удалением только ASCII `-` по краям и `lower()`; punctuation, `ё/е`, em dash padding и повторные внутренние пробелы не нормализуются;
   - fuzzy matching (`substr`, `prefix`, `word overlap`) в Update не используется;
   - matched `content_id` одноразовые; duplicate desired rows после первого совпадения становятся `add`;
   - duplicate keys в existing maps перезаписываются последней строкой, поэтому более ранние duplicate rows остаются unmatched и удаляются.
6. Все unmatched existing rows удаляются перед добавлением новых строк, независимо от типа. Пустой `items` означает удаление всего содержания; это разрешено backend contract, а подтверждение существует только на frontend.
7. `pages` не участвуют в matching/keep decision и не обновляются у существующих строк: matched row всегда остаётся `keep` без replace/update pages. `pages` передаются только при добавлении новой строки.
8. После delete/add выполняется попытка reorder по `work_id` или той же простой exact-title normalization.
9. Итоговые counts выводятся только в лог/Telegram; `run_update_content()` **не заполняет `result_holder`** structured counts. Frontend фактически может узнать только завершение задачи, но не machine-readable added/deleted/reordered/errors.

Критично: `_smart_merge_content()` и `run_update_content()` — **две разные merge/update реализации с разными инвариантами**. Их нельзя менять как будто это одна функция. Smart Merge сохраняет unmatched extras и использует fuzzy title matching без `work_id` как первичного ключа; Update удаляет unmatched rows, использует `work_id` для work candidates и запрещает fuzzy/cross-type title fallback.

### 9.10 Копирование содержания между книгами

1. `POST /copy_content` принимает только `source_url` и `target_url`; поля `include_pages` в активном frontend/backend нет вообще. Pages из source items переносятся всегда, если `parse_source_content()` их извёк.
2. `run_copy_content()` открывает source через `BrowserSession` в non-interactive/headless режиме и `parse_source_content()`.
3. Затем в том же worker вызывается `run_content_filler(target_url, source_items, ..., clear_existing=True)`.
4. Target содержимое direct-fill ветка filler пытается удалить и затем пересоздаёт; smart merge здесь не используется.

Это потенциально destructive operation, потому что target rows могут быть удалены. Подтверждение находится только на UI уровне; backend не требует отдельного подтверждения/токена. Дополнительный риск: clear в direct-fill зависит от широких selector candidates (`a:has-text('удалить')`, `a[onclick*='delete']` и др.), а не от точного списка ранее прочитанных `content_id`, поэтому полная и корректная очистка не гарантируется.

### 9.11 Повторный поиск отдельных строк

1. `POST /research_items` вызывает `research_items_sync()` напрямую, без background task.
2. Открывается browser/editor и выполняется поиск для переданных indexes.
3. Ответ возвращается синхронно в том же HTTP request.

Риски:

- request может длиться долго;
- нет SSE/cancellation;
- browser automation занимает Flask request worker;
- при ошибке endpoint может вернуть HTTP 200 с полем `error`, поэтому frontend обязан проверять payload, а не только status code.

### 9.12 Настройки и авторизация LiveLib

1. Settings UI вызывает `GET /settings` и `POST /settings`.
2. `save_settings()` перезаписывает local JSON.
3. `ContentEditor._login()` берёт credentials из `get_credentials()`.
4. Если persistent profile уже авторизован, login может быть пропущен.
5. Если LiveLib требует captcha/verification, пользователь может завершить её вручную в visible browser.

Подтверждённые проблемы контракта:

- `GET /settings` возвращает одновременно raw password и masked variant;
- settings UI заполняет password input именно `livelib_password_masked`, а `POST /settings` сравнивает входящее значение с `current.get("livelib_password_masked")`, хотя `load_settings()` это поле не создаёт. Поэтому обычное сохранение settings после открытия формы фактически перезаписывает реальный пароль строкой из звёздочек — подтверждённый broken contract, а не только теоретический риск;
- `POST /settings` не обновляет `telegram_bot_token`, хотя `load_settings()` и Telegram notification logic такое поле поддерживают;
- settings хранятся plaintext.

### 9.13 Логи

1. Worker пишет сообщения напрямую через `log_queue.put(...)`; единой функции журналирования для workers нет.
2. `create_task()` сразу вызывает `log_task_start()`, если задан `task_type`.
3. SSE `stream_generator()` читает queue, вызывает `log_task_message()` для обычных сообщений и `log_task_end()` при sentinel `__DONE__`.
4. Endpoint `/logs/info` возвращает metadata файлов.
5. `/logs/download` экспортирует combined log.

Важно: если SSE client не подключился или оборвался, часть task messages может не попасть в файл, потому что запись связана с consumption queue в stream generator.

### 9.14 Diagnostics JSONL store и analyzer

После выполнения `LLC-009`/`LLC-010`/`LLC-017` в проекте есть structured diagnostics persistence в `Base/diagnostics_store.py`, centralized sanitizer в `Base/diagnostics_sanitizer.py` и минимальный analyzer в `Base/diagnostics_analyzer.py`:

1. `POST /diagnostics/events` sanitizes payload, валидирует его и добавляет одно событие в append-only JSONL file `%LOCALAPPDATA%/LiveLibCompare/diagnostics/browser-events.jsonl`.
2. Backend генерирует `schema_version`, `id`, UTC `timestamp` и technical versions (`app_version`, `python_version`, `platform`, `playwright_version`); caller-controlled id/timestamp/schema_version отклоняются.
3. Опциональные поля события: `operation`, `stage`, `result`, `duration_ms`, `error_category`, `message`, `task_id`, `context`.
4. `context` ограничен serialized size. Все diagnostics записи проходят единую фильтрацию: sensitive structured keys сохраняются со значением `<redacted>`, а string values/artifacts redact passwords, tokens, cookies, Authorization credentials, sensitive settings и password input values. Technical selectors/error details без explicit secret values сохраняются.
5. Active JSONL ограничен 10 MiB; поддерживаются до 5 rotated files (`.1` newest … `.5` oldest); rotated retention — 180 дней.
6. `GET /diagnostics/events` возвращает newest-first events, `count` и `stats` с числом scanned/corrupted lines, files и total bytes. Query params: `limit` (1..1000, default 100) и exact `type` filter. Events дополнительно sanitizes при чтении на случай legacy/manually written rows.
7. `GET /diagnostics/summary` возвращает deterministic summary по persisted events: состояние `empty|ok|issues_detected`, counters по type/operation/result/error_category, top problem groups и до 10 recent problem events. Это анализ retained diagnostics window, а не realtime health-check.
8. `GET /diagnostics/export` отдает newline-terminated `application/json` attachment `livelib-diagnostics-YYYYMMDD-HHMMSS.json` с `schema_version`, фиксированным `kind`, `generated_at`, `summary`, newest-first full events и scan `stats`; query param `limit` — 1..1000, default 1000. Весь bundle повторно sanitizes непосредственно перед export.
9. Повреждённые, non-object и strict-invalid JSONL строки (включая non-standard `NaN`/`Infinity`) пропускаются и считаются, чтобы одна bad line не ломала чтение diagnostics или export.
10. Внутри одного процесса append защищён lock и покрыт concurrent-write offline test. Cross-process locking не реализовано: store рассчитан на текущий single-user single-process desktop app.

Эти endpoints пока backend-only: frontend UI для просмотра diagnostics не добавлялся, frontend не читает diagnostics files напрямую. Browser Runtime Manager уже записывает install/verification/failure events; parser/content/browser navigation producers ещё не instrumented и будут подключаться в последующих задачах этапа 1.

## 10. Карта API

Все маршруты определены в blueprint modules `Base/livelib_compare/interfaces/api/*_routes.py` по bounded contexts и регистрируются aggregator `routes.py` на Flask instance через `Base/livelib_compare/factory.py::create_app()`. `Base/app.py` остаётся compatibility entry point.

После выполнения `LLC-003` фактический machine-readable inventory endpoints, payload keys, response keys, task types и result keys находится в `docs/api_contracts.json`; человекочитаемая версия — `docs/API_CONTRACTS.md`. Эти файлы являются regression baseline для refactoring API. Таблица ниже остаётся высокоуровневой навигацией и не заменяет детальный inventory.

| Endpoint | Methods | Handler | Назначение | Фоновая задача |
|---|---:|---|---|---|
| `/` | GET | `index` | отдать SPA | нет |
| `/settings` | GET | `get_settings` | получить настройки | нет |
| `/settings` | POST | `post_settings` | сохранить настройки | нет |
| `/parse` | POST | `start_parse` | сравнить издания по URL | `parse_edition` -> `run_parser` |
| `/parse_books` | POST | `start_parse_books` | разобрать список книг | `parse_books` -> `run_books_parser` |
| `/parse_author` | POST | `start_parse_author` | разобрать библиографию автора | `parse_author` -> `run_author_parser` |
| `/normalize_content` | POST | `api_normalize_content` | нормализовать текстовый список | нет |
| `/fill_content` | POST | `start_fill_content` | заполнить содержание книги | `fill_content` -> `run_content_filler` |
| `/search_content` | POST | `start_search_content` | предварительно найти варианты | `search_content` -> `run_content_search` |
| `/research_items` | POST | `api_research_items` | повторно искать выбранные строки | нет, синхронно |
| `/load_active_content` | POST | `api_load_active_content` | прочитать текущее содержание книги | `load_content` -> `run_load_content` |
| `/update_content` | POST | `start_update_content` | обновить существующее содержание | `update_content` -> `run_update_content` |
| `/copy_content` | POST | `start_copy_content` | скопировать содержание между книгами | `copy_content` -> `run_copy_content` |
| `/stream/<task_id>` | GET | `stream` | SSE поток логов задачи | нет |
| `/cancel/<task_id>` | POST | `cancel_task` | выставить cancel Event | нет |
| `/results/<task_id>` | GET | `get_results` | получить in-memory результат задачи | нет |
| `/api/fun-fact` | GET | `api_fun_fact` | случайный факт | нет |
| `/saved` | GET | `api_list_saved` | список сохранённых сравнений | нет |
| `/save` | POST | `api_save_results` | сохранить сравнение | нет |
| `/saved/<save_id>` | GET/DELETE | `api_load_saved`, `api_delete_saved` | чтение/удаление saved JSON | нет |
| `/saved/<save_id>/rename` | POST | `api_rename_saved` | rename saved record | нет |
| `/viz/list` | GET | `api_viz_list` | список визуализаций | нет |
| `/viz/save` | POST | `api_viz_save` | сохранить визуализацию | нет |
| `/viz/<save_id>` | GET/DELETE | `api_viz_load`, `api_viz_delete` | чтение/удаление viz JSON | нет |
| `/viz/<save_id>/rename` | POST | `api_viz_rename` | rename viz record | нет |
| `/diagnostics/events` | POST | `api_diagnostics_append_event` | append validated diagnostics event | нет |
| `/diagnostics/events` | GET | `api_diagnostics_read_events` | читать diagnostics events newest first | нет |
| `/diagnostics/summary` | GET | `api_diagnostics_summary` | summary состояния и последних проблем diagnostics | нет |
| `/diagnostics/export` | GET | `api_diagnostics_export` | скачать sanitized diagnostics JSON bundle | нет |
| `/logs/info` | GET | `api_logs_info` | metadata логов | нет |
| `/logs/download` | GET | `api_logs_download` | скачать combined logs | нет |

Общие особенности API:

- Нет единого error format. Большинство validation failures возвращают `{ "error": ... }` с HTTP 400/404, но `/research_items` при исключении возвращает HTTP 200 с `{ "error": ..., "results": {} }`; worker errors чаще попадают только в SSE/log, а unexpected exceptions в синхронных routes становятся generic Flask 500.
- Нет schema validation библиотекой; validation ручная и неполная.
- Нет CSRF/auth tokens.
- Task id создаётся из текущего времени в миллисекундах; теоретическая коллизия не обработана.
- Results доступны любому локальному клиенту, знающему task id.

## 11. Browser automation и контракт LiveLib

### 11.1 `Base/browser.py` и `Base/browser_runtime.py`

`BrowserRuntimeManager` является единственной точкой controlled проверки/install/repair bundled Chromium:

1. manifest совместимости читается из `driver/package/browsers.json` установленного пакета Playwright и связывает `playwright_version`, `chromium_revision` и `browser_version`; Chromium не обновляется независимо от pinned Playwright package.
2. Проверяются exact-revision directories `chromium-<revision>` и `chromium_headless_shell-<revision>`, наличие `INSTALLATION_COMPLETE` и platform-appropriate executable files.
3. Runtime различает состояния `missing`, `installing`, `verified` и `failed`; in-process concurrent `ensure_ready()` защищён lock и не запускает duplicate installer.
4. Installer по-прежнему выполняется через official Playwright node CLI, но с `PLAYWRIGHT_SKIP_BROWSER_GC=1`, чтобы standard Playwright cache cleanup не удалял чужие browser directories/files.
5. Перед repair повреждённые exact-revision component directories не удаляются, а переименовываются в `livelib-quarantine-*` внутри browser cache. Это сохраняет посторонние файлы даже если они оказались внутри corrupted installation.
6. После install выполняется static verification; `ensure_chromium()` дополнительно запрашивает local headless smoke launch после fresh install/repair и один раз на process для уже verified runtime. Launch verification переиспользуется по fingerprint executable files и повторяется, если executables заменились. Если static verified runtime не проходит smoke launch, exact-revision components перемещаются в quarantine и выполняется одна controlled переустановка с повторной verification. Уже verified runtime переиспользуется без повторной загрузки.
7. Success/failure events записываются в diagnostics JSONL: `chromium_runtime_missing`, `chromium_runtime_install_started`, `chromium_runtime_install_retry`, `chromium_runtime_verified`, `chromium_download_failed`, `chromium_verification_failed`. Проценты загрузки в diagnostics JSONL не записываются, чтобы не заполнять append-only журнал высокочастотными событиями.
8. Вывод official installer преобразуется во временный plain-string adapter текущего task log/SSE: пользователь видит этапы проверки, карантина и установки, проценты загрузки с throttling, повторные попытки и понятные объяснения ошибок. Ошибки классифицируются как network/write/generic download, verification, launch, installer start или quarantine failure; повторная browser операция может снова запустить repair после такого failure. До появления TaskManager это не является stable structured progress API.
9. Browser install/repair выполняется в background worker browser задачи. Его failure не должен падением всего приложения делать недоступными non-browser routes/functions; `ensure_chromium()` дополнительно сообщает пользователю, что функции без браузера продолжают работать.
10. После successful verification записывается informational `%LOCALAPPDATA%/ms-playwright/livelib-runtime-manifest.json`; он не является trusted source для пропуска filesystem verification.

Ключевые функции `Base/browser.py`:

- `ensure_chromium()` — делегирует проверку/install/repair `BrowserRuntimeManager` и возвращает runtime status; ошибки переводятся в понятное сообщение task log;
- `setup_page()` — route interception для блокировки трекеров/тяжёлых ресурсов и внешних доменов;
- `fetch_page()` — retry/navigation policy, DDoS-Guard waits, captcha classification, JS redirect handling;
- `BrowserSession` — высокоуровневый lifecycle browser/page/tabs/raw response capture/restart.

Важные детали:

- `visible=True` в parser flows фактически делает browser visible, persistent и interactive для captcha/verification logic, потому что `self.interactive = interactive or visible`;
- при этом `_block_resources` вычисляется от исходного параметра `interactive`, а не от `self.interactive`: parser calls `start(visible=True)` получают `_block_resources=True`, и `setup_page()` дополнительно применяется к main page и новым tabs;
- `ContentEditor` не использует `BrowserSession`; он напрямую вызывает `init_browser(headless=False, persistent=True)`, поэтому editor pages работают без `setup_page()` resource blocking;
- `run_load_content()` использует `BrowserSession.start(interactive=True)`, поэтому тоже не блокирует ресурсы; `run_copy_content()` для source использует `interactive=False` и headless blocking session;
- `_raw_responses` capture привязан к основной page, но не ко всем параллельным tabs;
- blocking Playwright waits не всегда прерываются мгновенно cancellation Event;
- повторный запуск может оставлять profile lock files, для этого есть `_cleanup_profile_locks()`.

### 11.2 Editing contract LiveLib

`ContentEditor` не вызывает стабильный LiveLib API напрямую. Он воспроизводит действия пользователя в DOM:

1. открыть страницу книги `book_url`;
2. перейти к редактированию через pencil link `a[href*='contents']` (практически `/contents`) и дождаться controls вида «Добавить новый пункт» / `#content-add`;
3. открыть add popup, выбрать тип work/text через `content[is_section]`;
4. заполнить `#search-work`;
5. дождаться `#result-work-holder .select-option` / `span.select-option[data-value]`;
6. выбрать option с value=`work_id`;
7. заполнить pages и submit `input[name='btn_save']`;
8. дождаться AJAX/update DOM;
9. удаление реализовано двумя разными путями: merge/update удаляют навигацией GET `/content/delete/<content_id>`, а bulk clear в `run_content_filler()` пытается кликать delete controls в DOM.

Дампы в `Base/_dump/` подтверждают, что LiveLib внутри использует AJAX endpoints:

- `/content/searchwork`;
- `/content/save`;
- `/content/index`.

Но приложение в основном работает не прямыми HTTP POST, а browser UI actions. Поэтому DOM selectors и JS behavior LiveLib — критическая часть контракта.

После выполнения `LLC-014` статическая карта этих зависимостей находится в `docs/selector_inventory.json`, а человекочитаемый обзор — в `docs/SELECTOR_INVENTORY.md`. Инвентарь фиксирует 47 логических ключей и 55 представлений зависимостей из `browser.py`, `parsers.py` и `content_editor.py`, включая селекторы во встроенном JavaScript и структурные запросы BeautifulSoup. Он не подтверждает актуальность селекторов на текущем LiveLib; для этого предназначены проверки реального сайта в режиме чтения.

Особо опасно: merge/update удаление реализовано навигацией по GET-like URL `/content/delete/<cid>`. Любая ошибка в `content_id` или ordering может удалить не ту строку. Bulk clear в direct-fill использует другой, менее deterministic механизм кликов по delete controls.

## 12. Persistence и миграции

В проекте **нет базы данных** и нет миграций.

Локальное persistence:

- saved comparisons — JSON files в `%LOCALAPPDATA%/LiveLibCompare/saved`;
- visualizations — JSON files в `%LOCALAPPDATA%/LiveLibCompare/viz`;
- settings — один JSON file;
- logs — текстовые файлы;
- diagnostics events — append-only JSONL в `%LOCALAPPDATA%/LiveLibCompare/diagnostics/browser-events.jsonl` с rotation/retention;
- frontend-only state в browser `localStorage`: `llc-favs` (избранные книги), `llc-history` (история запусков), `llc-theme` (тема UI). Эти данные не проходят через backend и не попадают в `%LOCALAPPDATA%/LiveLibCompare` напрямую.

После выполнения `LLC-008` детальный executable/documented baseline local persistence находится в `docs/PERSISTENCE_CONTRACTS.md` и `tests/offline/test_persistence_baseline.py`. Ключевые факты текущего поведения:

- JSON writes не атомарны; crash или JSON serialization error во время записи может оставить partial corrupt file;
- нет schema versioning/migrations для старых records; schema и types не валидируются;
- list operations silently пропускают invalid JSON/missing-id files, но direct load/rename corrupt JSON выбрасывают `JSONDecodeError` и через API дают generic HTTP 500 HTML;
- save operations используют existing valid JSON как fallback, reconstruct canonical record и удаляют unknown keys; rename сохраняет unknown keys;
- пустые значения в save payload не очищают старые name/url/mode/editions/books, а наследуют их;
- `save_id` используется в пути без централизованной sanitization; относительный id вида `../name` может выйти за пределы storage directory;
- timestamps локальные naive строки `YYYY-MM-DD HH:MM:SS`, не ISO с timezone;
- settings corrupt JSON silently заменяется defaults; unknown keys сохраняются; plaintext credentials;
- logs rotation contract — current file + `.1`/`.2`, 5 MiB max per file; export соединяет файлы без headers и silently пропускает undecodable files; `/logs/download` создаёт persistent temp export file без cleanup.

После выполнения `LLC-009` diagnostics persistence описывается отдельным контрактом в `docs/PERSISTENCE_CONTRACTS.md`: JSONL active file 10 MiB, 5 rotated files, retention 180 дней, compact UTF-8 JSON lines, corrupted-line tolerant read и validation секретоподобных keys. Это новый целевой компонент, а не characterization legacy persistence.

## 13. Авторизация, доступ и безопасность

Подтверждено:

- Flask не имеет собственной аутентификации и ролевой модели;
- сервер слушает только loopback `127.0.0.1`, но это не полная защита от локальных процессов или malicious browser pages;
- LiveLib credentials хранятся plaintext в local settings;
- browser session/cookies сохраняются в persistent profile;
- в исходниках присутствует hard-coded Telegram token и plaintext credentials в diagnostic script;
- `/logs/download` отдаёт логи без auth;
- endpoints, выполняющие реальные изменения на LiveLib, также не защищены auth/CSRF token.

Frontend rendering местами использует `escHtml()`, но не везде. Часть title/publisher/contents в comparison UI вставляется в HTML без последовательного escaping. Данные обычно проходят через BeautifulSoup text extraction, однако это не является полноценной XSS-защитой.

## 14. Обработка ошибок, логирование и отмена

### Ошибки

- Browser/network ошибки часто ретраятся в `fetch_page()`.
- Для parsing ошибки преобразуются в error edition objects.
- Для editing ошибки в основном попадают в SSE/log и иногда в счётчик `failed`; централизованного structured `errors`/details result contract нет, а `/update_content` вообще не заполняет `result_holder`.
- Во многих местах exception catching широкий (`except Exception`), поэтому первичная причина может теряться или превращаться в generic message.

### Логирование

- Файловое логирование настроено в `Base/logging_system.py` и пока используется пользовательской кнопкой «Скачать логи».
- После `LLC-010` public logging helpers и formatter используют centralized sanitizer для новых записей. Старые log files retroactively не очищаются.
- Legacy plaintext logging дублирует часть будущей diagnostics/event sink модели и подлежит консолидации/удалению после появления replacement export/UI; это вынесено в `LLC-090`.
- Обычный Python traceback централизованно не всегда сохраняется; часто логируется только message.
- Startup logging вызывается из `app.py` при запуске.

### Отмена

- Cancellation cooperative: worker должен периодически проверять `cancel.is_set()`.
- `POST /cancel/<task_id>` только выставляет Event, но не убивает thread/browser немедленно.
- Во время blocking Playwright navigation/wait отмена может задерживаться.
- Frontend закрывает EventSource после terminal status, но backend thread может продолжать завершение.

## 15. Тестовая инфраструктура и проверки

После выполнения `LLC-001` в проекте есть начальная pytest infrastructure:

- корневой `pytest.ini`;
- корневой `conftest.py` с live guard;
- `tests/offline/` — default offline suite;
- `tests/live/readonly/` — explicit live read-only suite, запускаемый только с `--live-readonly`; включает structural smoke и проверки публичных страниц книги/издания, списка изданий, автора и пагинации;
- `tests/live/write/` — write suite, пропускаемый без `--live-write` и точного `--live-write-confirm=I_ACCEPT_LIVELIB_WRITE`; пока только structural smoke без network/write operations;
- `tests/fixtures/` — sanitized synthetic HTML/data fixtures; parser fixtures описаны в `tests/fixtures/parser/manifest.json`;
- markers `offline`, `live_readonly`, `live_write`;
- pytest 8.3.4 установлен в `venv312` как dev/test dependency.

После выполнения `LLC-004` offline suite также включает `tests/offline/test_text_processing_baseline.py` — characterization baseline для `normalize_content_list()` и `score_content_option()`. Эти тесты фиксируют текущее поведение, включая известные quirks, и не являются подтверждением того, что все эти правила являются желаемыми.

После выполнения `LLC-005` offline suite включает `tests/offline/test_smart_merge_matching_baseline.py` — characterization baseline для `_normalize_title_for_match`, `_is_substr_match`, `_is_prefix_match`, `_word_overlap_match` и реального matching loop `_smart_merge_content()` на in-memory rows без браузера. Зафиксированные observed behaviors: короткий prefix ratio fallback (`Песня` → `Песня Ерёмушке`), single long shared word false positive, первичный matching игнорирует `work_id`, тип определяется только `is_separator`/`is_section`, same-type pass предшествует cross-type pass, а внутри pass выигрывает первая подходящая строка в existing order, а не глобально лучший exact/fuzzy candidate. Отдельно зафиксировано, что unmatched extra rows сохраняются, а extra row после последнего matched row сейчас дублируется в `merge_report.rows`, хотя считается один раз в `merge_report.extra`.

После выполнения `LLC-006` offline suite включает `tests/offline/test_update_content_matching_baseline.py` — characterization baseline реального `run_update_content()` с fake editor. Зафиксированная policy matrix: exact `work_id` только для work candidates, игнорирование `_premod_value`/`is_work`/`_force_text` в matching, простой exact title только для non-work rows без fuzzy/cross-type fallback, ASCII-only hyphen stripping, удаление всех unmatched existing rows перед additions, отсутствие pages update для matched rows и пустой `result_holder`.

После выполнения `LLC-007` offline suite включает `tests/offline/test_parser_html_fixtures.py` и reusable harness `tests/offline/helpers/parser_harness.py`. Parser fixtures находятся в `tests/fixtures/parser/` и инвентаризированы в `manifest.json`; это synthetic sanitized HTML, а не authenticated LiveLib dumps. Зафиксированные observed behaviors: editions links dedupe/sort/query cleanup, metadata/contents extraction с garbage filtering и case-insensitive dedupe, использование только первой non-empty content section, author book metadata/cover/pagination extraction, raw-author-list precedence в `merge_parsed_books()` с backfill только `year`/`publisher` (но не `cover`), а также content fallback quirks: duplicate work links сохраняются, `pages` в fallback schema отсутствует, а JS postprocessing не нормализует whitespace в `pages`.

После выполнения `LLC-008` offline suite включает `tests/offline/test_persistence_baseline.py` — 51 characterization test local persistence на временных каталогах. Документированный contract inventory находится в `docs/PERSISTENCE_CONTRACTS.md`. Baseline фиксирует saved/viz canonical records, list defaults, update fallback semantics, missing/corrupt JSON behavior, settings defaults/masked-password quirks, log rotation/export contract, non-deleted temp export files, path traversal через crafted ids и partial corrupt files после serialization errors.

После выполнения `LLC-009` offline suite включает `tests/offline/test_diagnostics_store.py` для diagnostics JSONL schema/validation, server-side enrichment, size limits, append/read order, corrupted/non-object/invalid-UTF8 lines, rotation/retention, concurrent in-process writes и HTTP API `/diagnostics/events`. API inventory обновлён до 31 endpoint/method pair.

После выполнения `LLC-010` offline suite дополнительно включает `tests/offline/test_diagnostics_sanitizer.py` — 75 тестов centralized redaction для assignments (включая quoted config/JS forms), serialized settings, headers, cookies, URL credentials, Telegram/JWT tokens, password input HTML/JS artifacts, structured context и сохранения technical selector/error details. Diagnostics store tests обновлены под модель redact-instead-of-reject и проверяют, что JSONL на диске не содержит исходных секретов, а read path повторно sanitizes legacy rows.

После выполнения `LLC-011` offline suite включает `tests/offline/test_browser_runtime.py` — 47 offline tests Browser Runtime Manager. Они покрывают чтение manifest Playwright, missing/corrupt discovery exact-revision full/headless Chromium, state machine `missing/installing/verified/failed`, fake installer command/env, reuse без duplicate install, concurrent ensure, installer/verification/launch failures, repair после failed smoke launch, diagnostics events, quarantine повреждённых directories и сохранение foreign files. Тесты не скачивают Chromium и не запускают браузер; реальный local smoke launch выполнялся отдельно вручную.

После выполнения `LLC-012` тот же файл дополнительно фиксирует пользовательские plain-string progress events установки, throttling процентов, повторные попытки загрузки и diagnostics retry event, классификацию network/write/verification failures с понятными объяснениями, повторную попытку после failure, а также доступность non-browser endpoint во время install и после browser install failure.

После выполнения `LLC-013` корневой `conftest.py` защищает live suites как по marker, так и по расположению файла. `live_readonly` запускается только явным `--live-readonly`; `live_write` требует два независимых подтверждения в одной команде — `--live-write` и `--live-write-confirm=I_ACCEPT_LIVELIB_WRITE`. Наличие тестового аккаунта или похожих переменных окружения не является разрешением. `tests/offline/test_pytest_infrastructure.py` проверяет dry-run discovery, отсутствие live tests в default collection, пропуск write suite без разрешения, запуск structural suites с правильными параметрами и защиту файлов даже при забытом marker.

После выполнения `LLC-014` автономный набор включает `tests/offline/test_selector_inventory.py` и вспомогательный `tests/offline/helpers/selector_scanner.py`. Они статически извлекают DOM-зависимости из `Base/browser.py`, `Base/parsers.py` и `Base/content_editor.py` и сравнивают их с `docs/selector_inventory.json`: проверяются прямые `locator`/`get_by_text`, селекторы внутри встроенного JavaScript и структурные запросы BeautifulSoup. Тесты также фиксируют основные повторяющиеся и наиболее хрупкие группы, а также то, что инвентарь не заменяет проверки реального сайта.

После выполнения `LLC-015` `tests/live/readonly/test_public_pages.py` проверяет реальные публичные страницы книги/издания, списка изданий, автора и пагинации. Набор запускается только с `--live-readonly`, использует один headless non-persistent `BrowserSession`, классифицирует captcha/network/browser-infrastructure проблемы как внешние blocked/skipped, а нарушения уже загруженной compatibility surface — как failed. При failure в игнорируемый каталог `tests/live/artifacts/readonly/` сохраняются `page.html` и `summary.json`. Проверки не выполняют editing actions и наблюдают network requests к известным mutation endpoints. Автономные structural tests в `tests/offline/test_live_public_pages_structure.py` фиксируют наличие покрытия, отсутствие прямых write actions, artifact/blocked classification и mutation observer.

Команда offline suite:

```powershell
.\venv312\Scripts\python.exe -m pytest
```

Default pytest run собирает только `tests/offline`; live suites не входят в быстрый offline regression.

Dry-run discovery live suites:

```powershell
.\venv312\Scripts\python.exe -m pytest tests/live --collect-only -q
```

Explicit live-readonly suite:

```powershell
.\venv312\Scripts\python.exe -m pytest tests/live/readonly --live-readonly
```

Protected live-write structural suite:

```powershell
.\venv312\Scripts\python.exe -m pytest tests/live/write --live-write --live-write-confirm=I_ACCEPT_LIVELIB_WRITE
```

Legacy standalone `Base/test_matching.py` удалён после переноса и расширения его real cases в `tests/offline/test_smart_merge_matching_baseline.py`; отдельная legacy проверка больше не требуется.

Ограничения текущего состояния:

- `Base/test_connection.py` — ручной network/browser diagnostic, не автоматизированный test.
- CI configuration отсутствует.
- linters/typecheckers configuration отсутствует.
- browser decision-function mocks как автоматизированные tests ещё не созданы; parser HTML fixtures уже есть, но они не заменяют live read-only compatibility checks.
- зависимости зафиксированы в `requirements.txt`/`requirements-dev.txt` после `LLC-002`; целевая версия Python указана в `.python-version`.

Дополнительная возможная быстрая проверка без изменения кода — AST parse всех Python-файлов каталога `Base/`; на момент аудита синтаксических ошибок нет.

## 16. Подтверждённые команды локальной разработки

Из корня проекта:

```powershell
# Установка runtime+dev/build dependencies в уже созданный venv
.\venv312\Scripts\python.exe -m pip install -r requirements-dev.txt

# Запуск web app
.\venv312\Scripts\python.exe Base\app.py

# Запуск offline pytest suite
.\venv312\Scripts\python.exe -m pytest
```

Из каталога `Base`:

```powershell
# Сборка EXE (команда выведена из окружения/spec, официальной инструкции нет)
..\venv312\Scripts\pyinstaller.exe LiveLibCompare.spec
```

Не использовать системный `python` по умолчанию: на машине аудита он был Python 3.10.0, тогда как рабочая среда проекта — `venv312` с Python 3.12.8.

## 17. Дублирование и особо опасные места

### 17.1 Дублирование логики

1. **Извлечение изданий**
   - `get_edition_contents()` и `_parse_edition_html()` частично повторяют metadata/content extraction.
   - Изменение selectors нужно проверять в обеих реализациях.

2. **Legacy parsing**
   - `Base/main.py` и `Base/app_old.py` содержат старые версии похожей логики.
   - Их нельзя путать с активным `parsers.py`.

3. **Grouping/classification**
   - Backend `classify_editions()` и frontend `renderResults()` оба группируют содержание.
   - Frontend фактически игнорирует backend `status/group_key` и пересчитывает группы. Кроме того, backend помечает largest group как `same` даже при размере группы 1, а frontend требует `eds.length > 1` для major/same label.

4. **Author merge**
   - `merge_parsed_books()` существует, но `run_author_parser()` реализует своё merge поведение.

5. **Search/scoring**
   - `ContentEditor.search_and_score()`, внутренний `_do_search_and_score()` в `run_content_search()` и повторная логика в `research_items_sync()` частично дублируются.

6. **Merge/update**
   - `_smart_merge_content()` и `run_update_content()` реализуют разные diff/update algorithms.

7. **Popup/search DOM interaction**
   - открытие/закрытие popup, ожидание options, заполнение search input повторяются в нескольких методах `ContentEditor`.

### 17.2 Подтверждённые/наиболее критичные риски

1. **Premoderation `best_match` не влияет на `/fill_content`** — payload передаётся frontend'ом, но backend route его игнорирует и повторно выполняет собственный scoring.
2. **Settings password masking contract сломан** — сохранение формы без изменения пароля может записать маску вместо пароля.
3. **Secrets в репозитории** — hard-coded Telegram token и plaintext credentials в diagnostic script.
4. **Destructive editing** — copy/update могут удалять строки на LiveLib; backend не требует отдельного подтверждения.
5. **Deletion через URL** — ошибка mapping `content_id` может привести к удалению не той строки.
6. **Нет auth/CSRF на локальном API** — локальные endpoints могут выполнять реальные действия.
7. **Path traversal риск в storage ids** — нет строгой sanitization.
8. **Неатомарные JSON writes** — возможна порча saved/settings файлов при crash.
9. **Task lifecycle непредсказуем** — memory-only tasks, timestamp ids, timeout SSE, cooperative cancellation.
10. **Логирование зависит от SSE consumption** — не все worker messages гарантированно попадают в файл.
11. **Hard-coded absolute node path в PyInstaller spec** — сборка зависит от конкретной машины.
12. **CASE_STUDY.md частично устарел** — описывает старый монолит и устаревшую версию/архитектуру.
13. **Scoring docstring не совпадает с реализацией** — translator mismatch описан как strict reject, но фактически является штрафом; решение зависит от caller thresholds.
14. **Обычная арабская нумерация списка не удаляется** — `normalize_content_list()` обрабатывает римские префиксы, но не `1.`/`2.` в начале строки.
15. **Short substring scoring получает двойной bonus** — из-за текущей indentation в `score_content_option()` substring match для запроса длиной до 8 символов не помечает `title_matched=True`, поэтому дополнительно срабатывает normalized fallback; более длинный substring помечает match и не получает fallback bonus. Это observed behavior, зафиксированное baseline tests, а не подтверждённая желаемая норма.
16. **Separators не распознаются normalization** — `normalize_content_list()` всегда возвращает `is_separator=False`; даже строки вида `----РАЗДЕЛ----` остаются обычными work/text candidates до ручного изменения типа или parsing существующего содержания.

## 18. Неочевидные эксплуатационные особенности

- При первом запуске может понадобиться скачивание Chromium; это длительная операция и зависит от node.exe. Установка controlled `BrowserRuntimeManager`: используется exact revision из `browsers.json` установленного Playwright, standard browser GC отключён, повреждённые directories quarantine, после install выполняется static verification и local smoke launch, а failed smoke launch verified runtime переводится в controlled repair.
- Persistent browser profile позволяет не логиниться каждый раз, но одновременно хранит чувствительную session.
- Parallel parsing может создавать заметную нагрузку на LiveLib и повышать вероятность rate-limit/captcha.
- Frontend — один очень большой HTML файл. Любые UI задачи почти всегда требуют поиска по функциям/строкам внутри `Base/templates/index.html`, а не по отдельным component files.
- В UI есть несколько неинкапсулированных mode/state variables (`currentMode`, `currentTaskId`, `currentEvtSource`, `parsingActive`, `pendingTaskId`, `allEditions`, `selectedSet`, `compareData`, `currentParseUrl`, `currentSaveId`, `parseSaveId`, `savedItemsCache`, `contentNormalizedItems`, `premodSearchResults`, `editItems`, `editSearchResults`, `editChangedRows`, `editDeletedRows`, `editBookUrl`, `vizBooks`, `vizFiltered`, `vizAuthorName`, `vizSourceUrl`, `vizSaveId`, `vizViewMode`, `vizUndoStack`, `favBooks`, `favFiltered`), которые могут протекать между сценариями.
- Flask debug mode может запускать reloader и создавать два процесса; для browser automation это потенциально усложняет диагностику.
- `GET /settings` возвращает raw password локальному клиенту, поэтому любые browser devtools/logs не должны публиковаться.

## 19. Что считать подтверждённым, а что предположением

Подтверждено чтением кода/запуском локальных проверок:

- активные модули и маршруты;
- dependency usage по imports;
- наличие pinned requirements после `LLC-002`; CI отсутствует; pytest config создан при `LLC-001`;
- прохождение offline pytest suite;
- успешная установка `requirements-dev.txt` и импорт активных модулей в отдельном временном Python 3.12.8 venv;
- отсутствие syntax errors во всех Python-файлах каталога `Base/` по AST parse;
- версии Python/Playwright/Flask/PyInstaller в окружении;
- описанные цепочки задач и persistence paths.

Выведено, но не проверялось live end-to-end в этом аудите:

- точное текущее поведение production LiveLib DOM в момент реального редактирования;
- успешность fresh Chromium install на чистой машине;
- корректность EXE runtime после сборки;
- реальная отправка Telegram уведомлений;
- все edge cases captcha/DDoS-Guard;
- destructive copy/update на реальных книгах.

## 20. Области, не исследованные полностью

- `Base/app_old.py` изучен как legacy/inventory, но не line-by-line как активная архитектура.
- `Base/project.zip` не распаковывался, поскольку это архивный артефакт, а не текущий source tree.
- `Base/build/` не анализировался детально: это generated PyInstaller artifacts.
- HTML/JS дампы в `Base/_dump/` изучены выборочно и использованы для подтверждения LiveLib contract, но не каждый сохранённый файл разобран построчно.
- Live network/editing операции не выполнялись, чтобы не изменять реальные данные LiveLib.
