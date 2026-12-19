# Решение по консолидации logging (LLC-090)

Дата: этап 10. Статус: documented retention — plaintext file logging сохраняется осознанно.

## Два pipeline и их разделение ответственности

| | File logging (`logging_system.py`) | Diagnostics (store/export/UI) |
|---|---|---|
| Назначение | хронологический narrative задач для troubleshooting | структурированные operational events, деградации, поддержка |
| Жизненный цикл | **durable** — переживает перезапуск и падение процесса | in-memory ring buffer, теряется при перезапуске |
| Санитизация | `_SanitizingFormatter` + `_safe_log_value` на каждой записи | `diagnostics_sanitizer` |
| Ограничение размера | RotatingFileHandler: 5 МБ × 3 файла | ring buffer по количеству событий |
| Выгрузка | кнопка «Скачать логи» (`/logs/download`, in-memory, LLC-089) | `/diagnostics/export` (sanitized JSON) |

## Почему file logging не удалён

1. **Уникальная функция — durability.** При падении или принудительном завершении
   приложения in-memory diagnostics теряется полностью; именно file log остаётся
   единственным источником post-mortem информации. Это критично для пользовательской
   поддержки desktop-приложения без удалённой телеметрии.
2. **Security surface контролируется.** Весь вывод санитизируется при записи,
   размер ограничен rotation, файлы лежат в user-local `LOCALAPPDATA`.
3. **Tap point единственный.** Сообщения задач пишутся в file log только из drain-цикла
   `tasks.py` — несогласованной параллельной записи из множества мест нет.

## Retroactive проверка старых логов

Выполнена при консолидации (этап 10): действующие файлы `livelib_compare.log` и backup
не содержат plaintext credentials. Логи, писавшиеся до введения sanitization (LLC-015/017),
уже вытеснены rotation.

## Когда пересмотреть решение

Если diagnostics store получит durable backend (например, JSONL с rotation и sanitization),
plaintext pipeline можно будет удалить вместе с `/logs/info`, `/logs/download` и кнопкой
«Скачать логи» — это согласованный API/UI breaking change, требующий отдельной задачи.
