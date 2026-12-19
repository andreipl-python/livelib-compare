# REFACTORING_ROADMAP — LiveLib Compare

> Это планируемая целевая архитектура и дорожная карта модернизации. Она **не описывает текущее состояние проекта**. Текущее состояние описано в `docs/PROJECT_MAP.md`. Практический список задач находится в `docs/REFACTORING_BACKLOG.md`.

## 1. Цель модернизации

Привести LiveLib Compare к поддерживаемой, тестируемой и воспроизводимо собираемой архитектуре, сохранив существующие пользовательские сценарии и модель локального Windows-приложения.

Модернизация является последовательным рефакторингом, а не полной переписью приложения. Поведение меняется только там, где это явно согласовано.

## 2. Согласованные технологические решения

1. Flask остаётся backend framework.
2. Миграция на Django или FastAPI не выполняется.
3. Приложение остаётся локальным single-user Windows-приложением.
4. UI остаётся web-интерфейсом, открываемым в браузере.
5. Playwright и Chromium остаются основой browser automation.
6. Chromium не обязан входить в дистрибутив; приложение автоматически скачивает совместимую версию при первом запуске и затем переиспользует её.
7. JSON остаётся основным форматом локального persistence; SQLite/ORM не вводятся без отдельного решения.
8. Frontend постепенно разделяется на модули. Полный переход на React/Vue не является обязательной частью первого этапа модернизации.
9. Smart Merge и Update сохраняют разные пользовательские политики.
10. Одновременно выполняется не более одной browser-heavy задачи; остальные задачи ожидают в FIFO-очереди.

## 3. Принципы рефакторинга

1. **Сначала safety net, потом опасные изменения.** До рефакторинга merge/update/browser logic должны быть созданы regression tests и live read-only checks.
2. **Бизнес-решения отдельно от браузера.** Matching, scoring, нормализация и построение плана изменений не должны зависеть от Playwright.
3. **План изменений отдельно от исполнения.** Сначала формируется объяснимый план действий, затем пользователь подтверждает его, затем browser adapter исполняет его.
4. **Smart Merge и Update — разные политики.** Общими являются модели и matching primitives, а не решения о сохранении/удалении строк.
5. **Нет скрытых destructive actions.** destructive operations должны быть видны в плане и протоколироваться.
6. **Маленькие обратимо проверяемые шаги.** Каждая задача должна завершаться проверками и оставлять приложение рабочим.
7. **Live compatibility — часть разработки.** Реальный LiveLib проверяется read-only tests после значимых изменений selectors, browser adapter или parsers.
8. **Диагностика без секретов.** Сохраняются технические данные и sanitized artifacts, но не пароли, cookies, session tokens или секретные токены.
9. **EXE не является вторичным артефактом.** Требования сборки учитываются при каждом архитектурном решении.
10. **Нет архитектуры ради архитектуры.** Не вводятся распределённые системы, микросервисы, БД или сложные framework migrations без необходимости.

## 4. Целевая архитектура

### 4.1. Логические слои

```text
frontend modules
      │ HTTP/SSE
      ▼
interfaces/api              Flask blueprints, request/response DTO
      │
      ▼
application                 use cases, TaskManager, BrowserWorkloadCoordinator
      │
      ├──► domain           модели, нормализация, matching, scoring, merge policies
      │
      └──► infrastructure   browser runtime, LiveLib adapter, persistence, Telegram, diagnostics
```

Правила зависимостей:

- `domain` не импортирует Flask, Playwright, файловую систему или frontend;
- `application` orchestrates use cases и работает через ports/interfaces;
- `infrastructure` реализует доступ к браузеру, LiveLib DOM, файлам и внешним сервисам;
- `api` не содержит browser automation и бизнес-решений;
- `frontend` не дублирует backend business rules, а использует API contracts.

### 4.2. Пример целевой структуры

```text
app/
  main.py
  factory.py
  api/
    routes_editions.py
    routes_books.py
    routes_author.py
    routes_content.py
    routes_saved.py
    routes_settings.py
    routes_tasks.py
    routes_diagnostics.py
    schemas.py
  application/
    task_manager.py
    browser_workload_coordinator.py
    use_cases/
      compare_editions.py
      compare_books.py
      parse_author.py
      normalize_content.py
      premoderate_content.py
      fill_content.py
      update_content.py
      copy_content.py
      load_existing_content.py
  domain/
    editions.py
    content/
      models.py
      normalization.py
      scoring.py
      matching.py
      merge_plan.py
      policies/
        smart_merge_policy.py
        update_policy.py
  infrastructure/
    browser/
      runtime_manager.py
      session.py
      anti_bot.py
      diagnostics.py
    livelib/
      selectors.py
      gateway.py
      book_page.py
      author_page.py
      editions_page.py
      content_editor_page.py
    persistence/
      atomic_json.py
      paths.py
      settings_store.py
      saved_store.py
      visualization_store.py
      diagnostics_store.py
    notifications/
      telegram.py
  desktop/
    tray.py
    logging_setup.py
frontend/
  src/
    main.js или main.ts
    api/
    tasks/
    ui/
    features/
      editions/
      books/
      authorViz/
      content/
      premod/
      editContent/
      saved/
      favorites/
      settings/
      diagnostics/
tests/
  offline/
  live/
    readonly/
    write/
  fixtures/
build/
```

Структура может корректироваться при реализации, но границы слоёв должны сохраняться.

## 5. Согласованные политики Smart Merge и Update

### 5.1. Smart Merge

Smart Merge — консервативное дополнение и обновление содержания.

Основные правила:

- существующие строки, которых нет в новом списке, **сохраняются**;
- новые строки добавляются;
- совпавшие строки по возможности сохраняются;
- если доступен `work_id`, он является приоритетным способом сопоставления произведений;
- title matching сохраняется для случаев, когда `work_id` отсутствует или недостаточен;
- решения matching должны быть объяснимыми.

### 5.2. Update

Update — авторитетная синхронизация содержания с подготовленным пользователем списком.

Основные правила:

- результат должен соответствовать списку, подтверждённому пользователем;
- лишние существующие строки удаляются;
- перед выполнением пользователь должен видеть предварительный план;
- удаление должно быть явно представлено в плане;
- нельзя скрыто удалять строки из-за неуверенного matching.

### 5.3. Общие механизмы, но разные policy

Общими должны быть:

- модели `ContentItem`, `ExistingContentRow`, `WorkSearchOption`;
- нормализация заголовков;
- кандидаты matching с типом совпадения и объяснением;
- представление плана изменений;
- execution primitives browser adapter.

Разными остаются:

- решение о судьбе unmatched existing rows;
- допустимость fuzzy/cross-type matching в конкретном сценарии;
- правила replace/update pages;
- необходимость пользовательского подтверждения.

### 5.4. Pages

Согласованная цель: если изменились только `pages`, предпочтительно обновлять существующую строку, а не удалять и создавать её заново.

Это пока **нельзя считать технически подтверждённым**. До live read-only/research проверки реальных возможностей LiveLib текущее поведение не меняется.

### 5.5. Типы строк

В целевой модели обязаны различаться минимум:

- linked work;
- обычная текстовая строка;
- separator/section.

Текущее `is_section = отсутствие work link` недостаточно. Требуется исследование реального HTML редактора LiveLib.

## 6. Предварительный план Update

Перед выполнением Update пользователь должен видеть plan preview:

- строки без изменений;
- добавляемые строки;
- изменяемые строки;
- перемещаемые строки;
- удаляемые строки;
- строки с неуверенным matching;
- предупреждения о потенциальной потере данных.

До подтверждения плана изменения на LiveLib не выполняются.

Текущее UI-предупреждение «Все текущие пункты содержания будут удалены и заполнены заново» не соответствует фактической реализации и должно быть заменено в рамках задачи по новому preview/update flow, а не как изолированная косметическая правка.

## 7. Стратегия тестирования

### 7.1. Уровни тестов

1. **Offline tests** — unit, integration, API, storage, parser fixtures, mock browser/page tests. Выполняются быстро и по умолчанию.
2. **Live read-only tests** — автоматические проверки реального LiveLib через Playwright без изменения данных. Запускаются отдельной командой и после значимых изменений browser/parsers/selectors.
3. **Live write tests** — операции изменения содержания. Только с отдельным разрешением оператора, на тестовой книге/аккаунте, с snapshot и отчётом.

### 7.2. Live read-only scope

Автоматические проверки должны покрывать:

- публичные страницы книг;
- страницы авторов;
- страницы изданий;
- пагинацию;
- извлечение содержания;
- состояние авторизации;
- открытие редактора содержания;
- открытие/закрытие поискового popup;
- поиск произведения без сохранения;
- наличие ключевых DOM-элементов;
- актуальность selectors;
- обнаружение CAPTCHA и DDoS-Guard;
- поведение навигации и таймаутов.

Live read-only tests не должны входить в быстрый offline regression suite по умолчанию.

### 7.3. Live write protocol

Для write tests обязательны:

- отдельная команда запуска;
- явное подтверждение оператора;
- конкретная тестовая книга;
- snapshot текущего содержания;
- отображение планируемых изменений;
- минимально необходимый набор операций;
- отчёт о фактических действиях;
- по возможности восстановление исходного состояния.

### 7.4. Диагностические материалы тестов

Разрешено локально сохранять:

- screenshots;
- sanitized HTML fragments;
- browser console errors;
- navigation history без секретов;
- список отсутствующих selector keys;
- технические данные Playwright.

Не сохранять намеренно:

- пароли;
- cookies;
- session tokens;
- секретные токены;
- полные HAR/traces, если они содержат чувствительные данные, кроме явного debug режима с предупреждением.

## 8. Диагностика проблем LiveLib

### 8.1. Формат

Основной журнал: append-only JSONL, например:

```text
%LOCALAPPDATA%/LiveLibCompare/diagnostics/browser-events.jsonl
```

Каждая запись содержит тип события, время, операцию, stage workflow, длительность, результат, категорию ошибки и технические версии. Секреты не записываются.

### 8.2. Категории событий

- CAPTCHA detected/resolved/timeout;
- DDoS-Guard detected/resolved/timeout;
- auth required/failed/succeeded;
- rate limiting/site unavailable;
- navigation timeout/failure;
- DOM structure changed/selector missing;
- browser launch/crash;
- Chromium download/verification failure;
- browser operation failure;
- save result unknown/failure.

### 8.3. Ротация и хранение

Рекомендуемые начальные значения для single-user local app:

- активный `browser-events.jsonl` — до 10 МБ;
- хранить до 5 rotated файлов;
- суммарный лимит событий — около 60 МБ;
- retention — до 180 дней, если лимит размера не достигнут раньше;
- failure artifacts — не более 20 последних incident bundles или 200 МБ суммарно;
- artifacts старше 30 дней можно очищать автоматически, если они не связаны с открытой/повторяющейся проблемой;
- обычные application logs продолжают использовать собственную rotation policy.

Эти значения являются стартовыми и могут быть скорректированы после наблюдения реального объёма событий.

### 8.4. UI диагностики

В интерфейсе целесообразен отдельный раздел диагностики:

- состояние Chromium и Playwright;
- доступность LiveLib;
- последние категории проблем;
- частота проблем по операциям;
- последние ошибки без секретов;
- экспорт diagnostic bundle.

Не требуется сложная realtime analytics. Достаточно локального summary, построенного из JSONL.

## 9. Очередь browser-heavy задач

Целевая модель:

- одновременно не более одной browser-heavy задачи;
- остальные browser-heavy задачи автоматически помещаются в FIFO-очередь;
- после завершения текущей задачи запускается следующая;
- пользователь видит состояние и позицию задачи;
- отмена queued task удаляет её из очереди;
- отмена running task выполняется cooperative cancellation на безопасной границе;
- browser resources освобождаются в `finally` после завершения, отмены или ошибки;
- параллельные вкладки внутри одной задачи парсинга разрешены;
- non-browser operations не блокируются этой очередью.

Не требуется persistent distributed queue. In-memory queue достаточно для local single-user app, но состояние должно быть явным и понятным.

## 10. Chromium и распространение

Целевая схема:

- PyInstaller onedir как основной формат сборки;
- installer и/или portable ZIP;
- Chromium не включён обязательно в дистрибутив;
- Browser Runtime Manager проверяет наличие и работоспособность Chromium;
- при отсутствии браузер автоматически скачивается;
- версия Playwright и соответствующая browser revision фиксируются;
- после успешной установки браузер переиспользуется;
- при повреждении выполняется verification/repair;
- если браузер недоступен, приложение сообщает об ошибке, но позволяет использовать non-browser функции.

Пользователь не должен вручную устанавливать Python, Playwright или выполнять команды.

## 11. Этапы модернизации

Нумерация этапов не означает, что абсолютно все задачи этапа должны завершиться до начала любой задачи следующего этапа. Критический путь определяется зависимостями в backlog.

### Этап 0 — Baseline, тестовая инфраструктура и окружение

Цель: зафиксировать текущее поведение и сделать изменения проверяемыми.

Основные результаты:

- pytest infrastructure;
- структура tests;
- baseline contracts;
- fixtures для normalization/matching/parsing;
- locked dependencies;
- documented dev commands.

### Этап 1 — Browser diagnostics, Runtime Manager и live read-only foundation

Цель: создать безопасную основу для работы с реальным LiveLib.

Основные результаты:

- JSONL diagnostics;
- sanitizer;
- Chromium verification/download/repair;
- live test framework;
- selector inventory;
- первые live read-only tests.

### Этап 2 — Backend architectural skeleton

Цель: создать package/application factory/blueprints без изменения пользовательского поведения.

Основные результаты:

- `create_app()`;
- разделённые blueprints;
- initial DTO/models;
- wiring use cases;
- отсутствие side effects при импорте конфигурации.

### Этап 3 — TaskManager и BrowserWorkloadCoordinator

Цель: формализовать задачи, очередь, отмену и освобождение ресурсов.

Основные результаты:

- uuid task ids;
- statuses/result schema;
- FIFO queue для browser-heavy задач;
- non-browser operations вне очереди;
- heartbeat/SSE compatibility;
- корректное завершение browser resources.

### Этап 4 — Domain model и политики содержания

Цель: вынести нормализацию, matching и policy из browser workflows.

Основные результаты:

- domain models;
- общий matching layer;
- `smart_merge_policy` и `update_policy`;
- merge plan;
- characterization tests;
- исследование pages in-place update и различения text/separator.

### Этап 5 — LiveLib Browser Adapter и parsers

Цель: изолировать Playwright/DOM LiveLib.

Основные результаты:

- selector registry;
- page objects;
- browser session adapter;
- instrumented operations;
- parser extraction separated from navigation;
- live read-only regression после изменений.

### Этап 6 — Content workflows и destructive safety

Цель: перевести fill/search/update/copy на новые use cases и adapter без потери поведения.

Основные результаты:

- единый premoderation contract;
- execution engine merge plans;
- update preview/confirmation;
- destructive safeguards;
- snapshot/reporting;
- исправление UI warning в согласованном новом flow.

### Этап 7 — Settings, security и persistence

Цель: устранить известные security/persistence проблемы.

Основные результаты:

- settings service;
- корректный password masking;
- secrets remediation;
- atomic JSON;
- path traversal protection;
- schema versioning/migrations;
- API validation hardening.

### Этап 8 — Frontend modularization

Цель: разделить монолитный `index.html` на поддерживаемые модули.

Основные результаты:

- static JS/CSS extraction;
- API client и task stream;
- feature modules;
- queue/diagnostics UI;
- постепенное удаление global state/inline handlers.

### Этап 9 — Packaging, distribution и clean Windows validation

Цель: воспроизводимый дистрибутив.

Основные результаты:

- onedir PyInstaller build;
- build script;
- installer/portable ZIP;
- first-run Chromium UX;
- post-build smoke test;
- clean Windows validation.

### Этап 10 — Final regression, documentation и cleanup

Цель: стабилизировать результат и удалить устаревший технический долг.

Основные результаты:

- полный offline regression;
- live read-only regression;
- согласованные live write validation;
- актуализация PROJECT_MAP/guidelines;
- legacy cleanup;
- release checklist.

### 11.1. Карта задач по этапам

Подробные описания задач, зависимости, приоритеты и критерии приёмки находятся в `docs/REFACTORING_BACKLOG.md`.

| Этап | Задачи | Основной результат |
|---|---|---|
| 0 — Baseline и окружение | `LLC-001`–`LLC-008` | pytest, contracts, characterization tests, dependency baseline |
| 1 — Diagnostics, runtime, live readonly | `LLC-009`–`LLC-017` | JSONL diagnostics, Browser Runtime Manager, live read-only foundation |
| 2 — Backend skeleton | `LLC-018`–`LLC-023` | app factory, blueprints, DTO, composition root, smoke regression |
| 3 — Tasks и очередь | `LLC-024`–`LLC-030` | TaskManager, SSE compatibility, cancellation, FIFO browser queue |
| 4 — Domain content policies | `LLC-031`–`LLC-039` | live research, models, matching, Smart Merge/Update policies, MergePlan |
| 5 — LiveLib adapter и parsers | `LLC-040`–`LLC-047` | selector registry, browser adapter, page objects, parser separation |
| 6 — Content workflows | `LLC-048`–`LLC-058` | unified premoderation, execution engine, fill/update/copy migration, preview, decomposition of `content_editor.py` |
| 7 — Settings/security/persistence | `LLC-059`–`LLC-064` | settings service, secrets remediation, atomic JSON, API hardening |
| 8 — Frontend modularization | `LLC-065`–`LLC-075` | static assets, API client, feature modules, diagnostics/queue UI |
| 9 — Packaging | `LLC-076`–`LLC-081` | reproducible onedir build, installer/ZIP, first-run Chromium validation |
| 10 — Final regression/cleanup | `LLC-082`–`LLC-087` | offline/live gates, controlled write validation, docs and legacy cleanup |

### 11.2. Критерии завершения этапов

| Этап | Критерий завершения |
|---|---|
| 0 | Offline tests запускаются одной командой; текущие matching/update/parser/storage contracts зафиксированы; зависимости воспроизводимо описаны. |
| 1 | Chromium runtime имеет понятные состояния и diagnostics; live read-only tests можно запустить отдельной командой; секреты не попадают в artifacts. |
| 2 | Backend проходит smoke regression без прямого запуска монолитного `app.py`; URL/result contracts не изменились. |
| 3 | Одновременно активна не более одной browser-heavy задачи; очередь, отмена и cleanup проверены; SSE reconnect/heartbeat работают. |
| 4 | Smart Merge и Update имеют раздельные pure policies и объяснимый MergePlan; pages/type uncertainties исследованы или явно зафиксированы. |
| 5 | LiveLib selectors централизованы; parser extraction тестируется fixtures; adapter проходит live read-only regression. |
| 6 | Fill/Update/Copy используют plan/executor separation; destructive actions видны заранее и протоколируются; premod contract исправлен. |
| 7 | Raw password не возвращается и не перезаписывается маской; secrets удалены из активного кода; JSON writes атомарны; path traversal закрыт. |
| 8 | Основные пользовательские режимы перенесены в feature modules без регрессий; diagnostics/queue видны в UI; legacy global script минимизирован. |
| 9 | Onedir build воспроизводится без machine-specific paths; Chromium first-run проверен; clean Windows validation пройдена. |
| 10 | Offline regression и live read-only gates стабильны; согласованные write validations выполнены; документация соответствует фактическому состоянию. |

### 11.3. Приоритеты

В backlog используются три уровня:

- **P0** — безопасность данных, воспроизводимость, regression baseline, destructive correctness, browser lifecycle, packaging viability;
- **P1** — основная целевая архитектура, удобство сопровождения, UX очереди/диагностики, воспроизводимая сборка;
- **P2** — очистка legacy и улучшения после стабилизации.

По этапам приоритетность распределяется так:

1. Этапы 0–1 — наивысший практический приоритет, потому что создают safety net и live observability.
2. Этапы 2–6 — основной критический путь архитектурной модернизации.
3. Этап 7 — критичен по security/persistence, но часть задач можно выполнять параллельно после backend skeleton.
4. Этап 8 — важен для поддержки UI, но не должен опережать стабилизацию API contracts.
5. Этап 9 — критичен для конечного распространения; ранний prototype допустим и желателен.
6. Этап 10 — финальный gate, а не необязательная косметика.

## 12. Порядок перехода от текущей архитектуры к целевой

Переход выполняется стратегией постепенного обёртывания и замещения, а не big-bang rewrite:

1. Зафиксировать текущие contracts и characterization behavior.
2. Создать diagnostics/runtime/live-readonly фундамент, не меняя destructive workflows.
3. Ввести backend skeleton и compatibility layer поверх существующих endpoints.
4. Формализовать TaskManager/queue и перевести запуск browser workflows без изменения внутренней логики.
5. Вынести domain matching/policies и проверить их offline.
6. Обернуть текущие browser interactions adapter/page objects.
7. По одному переводить workflows на planner/executor, сохраняя пользовательскую совместимость.
8. После стабилизации API мигрировать frontend по feature modules.
9. Параллельно подготовить packaging runtime path и проверить сборку.
10. Только после regression gates удалять или архивировать legacy.

На каждом шаге активное приложение должно оставаться работоспособным. Если новый и старый механизм временно сосуществуют, compatibility boundary должна быть явной и удаляться отдельной задачей.

## 13. Критический путь

Наиболее зависимая последовательность:

```text
LLC-001–008 test/dependency baseline
  → LLC-009–017 diagnostics/runtime/live-readonly foundation
  → LLC-018–023 backend skeleton
  → LLC-024–030 task/coordinator
  → LLC-031–039 domain models/matching/policies
  → LLC-040–047 LiveLib adapter/page objects
  → LLC-048–058 content workflows/update preview
  → LLC-065–075 frontend integration
  → LLC-076–081 packaging/clean validation
  → LLC-082–087 final regression
```

Security/persistence задачи этапа 7 частично могут выполняться параллельно после этапа 2, но security settings затрагивает API/frontend и не должен конфликтовать с modularization.

## 14. Независимые и частично параллельные направления

После завершения baseline можно параллелить:

- diagnostics JSONL и dependency lock;
- parser fixtures и backend skeleton;
- persistence hardening и frontend extraction;
- packaging research и content domain characterization.

Нельзя безопасно параллелить без координации:

- разные изменения `content_editor.py`;
- одновременную миграцию task system и rewrite content workflows;
- frontend content modules и изменение API contracts;
- browser adapter и live write flows.

## 15. Основные риски и способы снижения

| Риск | Влияние | Снижение |
|---|---|---|
| Ошибочный matching приведёт к удалению/замене правильной строки | Критическое | characterization tests, explainable matching, preview plan, conservative unmatched rules |
| LiveLib изменит DOM | Высокое | selector registry, live read-only tests, diagnostics, fixtures |
| CAPTCHA/DDoS сделает live tests нестабильными | Среднее/высокое | маркировка blocked, retry policy, operator-assisted mode, diagnostics |
| Рефакторинг frontend сломает скрытые связи глобального состояния | Высокое | поэтапное extraction, feature-by-feature migration, UI smoke tests |
| Переход на новый TaskManager изменит API stream/results | Высокое | compatibility layer, contract tests, миграция frontend после стабилизации backend |
| Автоматическая загрузка Chromium не сработает у пользователя | Высокое | runtime verification, retry, понятные ошибки, diagnostics bundle |
| PyInstaller/Playwright packaging окажется хрупким | Высокое | ранняя проверка onedir prototype, clean Windows smoke test |
| Существующие пользовательские JSON/settings будут несовместимы | Среднее | schema versioning, migrations, backward-compatible reads |
| Write operations оставят содержание в промежуточном состоянии | Критическое | план, batch checkpoints, cancellation boundaries, snapshot, post-operation report |
| Логирование случайно запишет секреты | Высокое | centralized sanitizer, tests на redaction, запрет raw settings в logs |

## 16. Открытые вопросы

Эти вопросы не блокируют начало модернизации, но должны быть закрыты до соответствующих этапов:

1. Какие конкретные книги использовать для live write tests.
2. Поддерживает ли LiveLib in-place редактирование `pages` у существующей строки и как именно.
3. Как надёжно отличать text row от separator в актуальном HTML редактора.
4. Какой installer предпочтителен в первую очередь: Inno Setup, portable ZIP или оба варианта.
5. Нужно ли сохранять тестовый аккаунт в будущей системе секретов отдельно от основного аккаунта.
6. Достаточно ли предложенных лимитов diagnostics retention после нескольких недель реального использования.

## 17. Правило актуализации roadmap

Roadmap и backlog должны обновляться, когда:

- изменяется согласованная policy;
- задача выполнена или существенно изменилась;
- обнаружено новое архитектурное ограничение;
- результаты live research опровергают предположение;
- меняются требования к Windows distribution.

`docs/PROJECT_MAP.md` по-прежнему описывает текущее состояние. После завершения значимых этапов карта обновляется отдельно, а не переписывается заранее под будущее состояние.
