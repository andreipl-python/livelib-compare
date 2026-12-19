# Release Readiness Review (LLC-087)

Дата проведения: 19.12.2026. Версия: 3.2.5. Ревизия: после завершения этапов 1–10
refactoring backlog (91 задача, 88 completed + 3 закрытых этим review).

## Вердикт

**Релиз готов** — критических блокеров нет. Оставшиеся ограничения задокументированы
в разделе «Известные ограничения» и не блокируют выпуск.

## Чеклист готовности

### 1. Offline regression gate — PASS

- `tests/run_offline_gate.py`: 1122 tests, 0 failures, ~34s (бюджет 120s).
- Категорийное покрытие: api / storage / parser / frontend / domain / browser / build.
- Gate воспроизводим и стабилен: многократные прогоны подряд зелёные.
- Flaky-policy: retry отсутствует намеренно — падения чинятся, а не маскируются.

### 2. Live read-only release gate — PASS

- `scripts/live_regression_gate.py`: verdict **compatible**, 9/9 passed,
  повторяемость подтверждена двумя последовательными прогонами (LLC-083).
- Покрытие: публичные страницы (книга/издания/автор/пагинация), legacy редактор,
  popup search — без write operations.

### 3. Controlled live write validation — PASS (LLC-084, 19.12.2026)

- Выполнена пользователем вручную (`run_write_validation.bat`) на книге 1008005947.
- preview read-only: состояние сайта побайтово неизменно после построения плана.
- stale fingerprint: destructive execution блокируется при устаревшем плане.
- add/delete roundtrip через confirmed-plan production path: маркер добавлен,
  удалён, финальное состояние == начальному (все content_id сохранены).
- Snapshots/execution reports созданы, секретов не содержат.
- Протокол и фактические результаты: `docs/LIVE_WRITE_VALIDATION.md`.
- Hardening по итогам: трёхуровневая защита controlled tests
  (`--live-write` + exact confirm + `--live-write-controlled`).

### 4. Security — PASS

- CSRF/DNS-rebinding: same-origin enforcement на всех mutation endpoints (LLC-064),
  матрица покрытия — regression tests.
- Секреты: plaintext credentials удалены из дерева (legacy `dump_livelib.py`
  заархивирован с redaction); хранение токена — DPAPI (LLC-060);
  masking contract API исправлен (empty = keep, не затирание).
- Sanitization: централизованная в diagnostics, file logging, snapshots.
- Path traversal: whitelist validation saved/viz ids + schema versioning (LLC-063).
- Secrets scan — часть offline gate.
- **Действие пользователю: сменить пароль LiveLib** — он продолжительное время
  находился в plaintext в дереве проекта (см. `docs/LEGACY_ARTIFACTS.md`).

### 5. Packaging — PASS

- Onedir PyInstaller build воспроизводим одной командой: `build.py` (LLC-076/077).
- Post-build smoke автоматизирован и проходит в pipeline (LLC-080): exe стартует,
  index 200, static assets и API endpoints отвечают, pymorphy включён.
- Portable ZIP дистрибутив собирается; Inno Setup script готов (`installer.iss`).
- First-run Chromium UX: Browser Runtime Manager с controlled install/repair,
  frozen-aware fallback, progress events (LLC-079).
- Clean Windows validation: автоматические проверки пройдены, manual checklist —
  `docs/CLEAN_WINDOWS_VALIDATION.md` (LLC-081).

### 6. Архитектура — PASS

- Backend: модульная структура по bounded contexts (blueprints), ports/adapters,
  composition root, use cases, централизованная validation boundary.
- Domain: pure planners/policies для merge/update/copy, typed rows,
  explainability в merge_report.
- Инфраструктура: BrowserWorkloadCoordinator (serialization/FIFO/cancel),
  event-sourced task stream с reconnect, cancellation boundaries,
  snapshot/execution report аудит destructive workflows.
- Frontend: модульный static/js (15 модулей), typed API client,
  централизованные event bindings без inline handlers, diagnostics UI.
- Legacy artifacts заархивированы с инвентарём (`docs/LEGACY_ARTIFACTS.md`).

### 7. Документация — PASS

- PROJECT_MAP актуализирован под модульную архитектуру (LLC-085).
- DEVELOPMENT_GUIDELINES включает offline gate.
- Decision records: LOGGING_DECISION, POLICY_MATRIX, EXISTING_CONTENT_ROW_SPEC,
  PERSISTENCE_CONTRACTS, LIVE_RELEASE_GATE, LIVE_WRITE_VALIDATION,
  CLEAN_WINDOWS_VALIDATION, LEGACY_ARTIFACTS.
- API contracts inventory синхронизирован с routes (regression test).

## Известные ограничения (не блокеры)

1. **Update/reorder/copy на живом контенте** валидированы только offline и частично
   через roundtrip separator — полная live validation требует выделенной тестовой
   книги (рекомендация пользователю: завести одну для будущих проверок).
2. **Cancellation mid-batch** проверен offline; намеренное прерывание живого batch
   невоспроизводимо безопасно — partial report механика покрыта тестами.
3. **Dehydrated React Query state** LiveLib — внутренний формат платформы, может
   измениться без изменения видимого DOM; parser имеет legacy DOM fallback,
   live gate обнаружит регрессию.
4. **Manual clean-Windows checklist** частично требует человека (first-run UX
   визуальная проверка) — автоматическая часть пройдена.
5. **Архив `archive/`** рекомендуется удалить после стабилизации релиза
   (сейчас сохранён для возможности восстановления).

## Пользовательские сценарии — подтверждение

| Сценарий | Подтверждение |
|---|---|
| Compare (parse/match) | offline contract tests + live readonly gate |
| Smart merge / fill | offline baseline (62+) + planner parity + preview live |
| Update с подтверждением плана | offline contract + live write validation roundtrip |
| Copy между книгами | offline contract (mock source/target), destructive warnings |
| Premod user selection | offline contract (LLC-055 fix) |
| Saved/viz/history/favorites | offline API/UI tests + node js tests |
| Settings incl. secrets | offline contract + DPAPI roundtrip |
| Diagnostics export/UI | offline + node tests + sanitized export |
| First-run на чистой системе | automated validation + post-build smoke |

## Рекомендации после релиза

1. Сменить пароль LiveLib (plaintext exposure в прошлом).
2. Завести тестовую книгу для полной live write validation update/copy.
3. Удалить `archive/` после недели стабильной работы релиза.
4. Выполнять offline gate перед каждым релизом; live readonly gate — при изменениях
   парсеров/adapter; write validation — при изменениях execution path.
