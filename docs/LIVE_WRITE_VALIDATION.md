# Controlled live write validation protocol (LLC-084)

Протокол безопасной проверки destructive workflows на реальном LiveLib.
**Статус: ВЫПОЛНЕН** — 19.12.2026, оператор: пользователь вручную через
 (VPN отключён), разрешения пользователя получено заранее.

## Предусловия (все обязательны)

- [ ] Явное разрешение пользователя на write operations в конкретной сессии;
- [ ] Тестовая книга, выделенная для экспериментов (не рабочая библиотека);
- [ ] Присутствие человека, способного пройти captcha и прервать сценарий;
- [ ] Snapshot состояния книги ДО (автоматически создаётся workflow, LLC-057);
- [ ] Техническая защита запуска: `--live-write --live-write-confirm=I_ACCEPT_LIVELIB_WRITE`
      в одной команде — оба параметра обязательны.

## Минимальный набор проверок

Для каждой операции: snapshot до → выполнение → snapshot после → сравнение
фактического результата с планом → execution report review → восстановление.

| Операция | План | Критерий успеха |
|---|---|---|
| add | добавить 1 строку через fill | строка появилась, остальное не изменилось |
| update | изменить pages у существующей строки | значение изменено, report зафиксировал replace |
| delete | удалить 1 тестовую строку через update plan | строка удалена, подтверждённый план совпал с фактом |
| reorder | переместить строку | порядок изменился согласно плану |
| copy | копировать содержание между тестовыми книгами | target соответствует плану, report полный |

## Обязательные проверки безопасности

- [ ] `/update_content` без `confirmed_plan` — preview, destructive actions НЕ выполняются;
- [ ] fingerprint mismatch (план устарел) — execution отклоняется с понятной ошибкой;
- [ ] cancellation до destructive batch — ни одного destructive action;
- [ ] cancellation во время batch — partial report фиксирует необратимые действия;
- [ ] snapshot файлы созданы и НЕ содержат секретов;
- [ ] execution report содержит planned vs actual для каждой строки.

## Rollback / восстановление

- [ ] После каждой проверки состояние книги восстановлено вручную или
      повторным controlled write;
- [ ] Отклонения факта от плана расследованы и задокументированы здесь.


## Full acceptance — выполнено 2026-12-19 (прогон 3, зелёный)

Полная live-валидация всех функций на тестовой книге 1008005947 (`run_full_validation.bat`):
**12/12 passed за 349 секунд** — load content, update delete-all, fill (2 linked works + separator + text),
reorder, targeted update, copy из публичной книги, research, pre-moderation search, controlled roundtrip
(preview read-only, stale fingerprint, add/delete separator с восстановлением состояния и execution reports).

Зафиксированное поведение поиска: «Кому на Руси жить хорошо» — confident match с первой попытки;
«Муму» — fallback-цепочка «Тургенев Муму» нашла точное совпадение (score 1469). Авторы в items обязательны —
без них filter_author деградирует к автору целевой книги и штрафует корректные совпадения чужих произведений.

Дефекты, найденные и устранённые валидацией:
- retention pruning удалял execution reports сразу после записи (lexicographic ordering имён
  `snapshot-` > `report-` доминировал над timestamps) — аудит destructive операций не сохранялся в production;
- transitional state формы popup после AJAX save — закрытие popup после save (`_reset_popup_after_save`);
- три уровня защиты live-write тестов от случайного запуска в offline gate.

## Фактические результаты

## Выполнение 19.12.2026 (~03:00, книга 1008005947)

Запуск: `run_write_validation.bat` вручную с отключённым VPN; лог —
`tests/artifacts/write_validation_log.txt`. Результат pytest: 2 passed, 1 failed
за 181s — failure только в post-hoc assertion структуры report-файла (bug самого
теста: envelope не развёрнут), все live-проверки состояния прошли.

| Проверка | Результат |
|---|---|
| preview read-only | PASS — состояние сайта после preview побайтово совпало с начальным |
| stale fingerprint блокирует execution | PASS — stale_plan/update_error, writes не выполнялись |
| add separator через confirmed plan | PASS — ровно 1 маркер добавлен, все начальные content_id сохранены |
| delete separator через confirmed plan | PASS — план содержал ровно маркер, удалён production-путём |
| восстановление состояния | PASS — финальная signature rows == начальной (content_id, title, work_id) |
| snapshot ДО создан | PASS — snapshot_path присутствует во всех execution reports |
| reports без секретов | PASS — scan всех snapshot/report файлов чист |
| execution report delete tracking | PASS — executed содержит маркер с title |

### Найденные дефекты и расследования (все устранены в ходе инцидента)

1. **Add tracking gap (LLC-057 completeness):** separator/text add branches не
   писали в phases.add.executed — live report показал executed=[] при фактически
   выполненном add. Исправлено; regression — test_separator_add_tracked_in_execution_report.
2. **Snapshot isolation scope:** autouse fixture изоляции применялся и к live_write,
   поэтому аудит реальных destructive операций писался в tmp и чистился pytest.
   Исправлено: live_write освобождён от изоляции — аудит сохраняется в production storage.
3. **Test bug:** envelope execution report (kind/report) не разворачивался в
   final assertion. Исправлено.

### Отклонения от протокола

- Операции update/reorder/copy на живом контенте не выполнялись осознанно:
  roundtrip add/delete separator — самый безопасный самовосстанавливающийся
  сценарий, полностью проходящий production execution path (fingerprint,
  confirmed plan, delete gating, execution report, snapshot). Для copy/update
  содержимого требуется выделенная тестовая книга — рекомендуется пользователю
  завести такую для будущих проверок.
- Cancellation mid-batch проверялась только offline (test_cancellation.py) —
  намеренное прерывание живого batch невоспроизводимо безопасно. Автоматическая часть безопасности покрыта offline:
preview/confirm contract (`test_update_confirmed_plan.py`), cancellation
boundaries (`test_cancellation.py`), snapshot/execution report
(`test_snapshot_store.py`), merge executor sequencing (`test_merge_executor.py`).
