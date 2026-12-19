# Live read-only release gate (LLC-083)

Системная проверка совместимости с реальным LiveLib перед релизом и после
изменений browser automation (selectors, Browser Adapter, parsers, content
workflows). Документ определяет обязательный минимальный suite и порядок
обработки blocked/external outage.

## Команда

```powershell
.\venv312\Scripts\python.exe scripts\live_regression_gate.py
```

## Обязательный минимальный suite

Release-blocking — весь `tests/live/readonly` целиком. Состав (по файлам):

| Проверка | Что фиксирует | Критичность для релиза |
|---|---|---|
| `test_public_pages.py` | структура публичных страниц книги/издания/автора, пагинация | блокирующая — parsing workflows |
| `test_editor_readonly.py` | структура rows редактора содержания, typed rows spec | блокирующая — content workflows |
| `test_live_readonly_infrastructure.py` | session/navigation/readiness infrastructure | блокирующая — все browser операции |

Любое сокращение suite перед релизом должно быть осознанным решением
с задокументированным обоснованием в release notes — не молчаливым skip.

## Классификация результатов

| Исход | Значение | Действие |
|---|---|---|
| `passed` | contract подтверждён | — |
| `failed` | страница загрузилась, contract нарушен | **regression или изменение LiveLib — релиз блокируется** до разбора |
| `blocked` | captcha/DDoS challenge, нужен человек | пройти challenge в visible browser и повторить; НЕ regression |
| `external_outage` | сеть/browser infrastructure недоступна | повторить позже; НЕ regression и НЕ блокер при классифицированной причине |

## Порядок обработки verdict

- `compatible` (exit 0) — все проверки passed; релиз не блокируется.
- `regressions_detected` (exit 1) — хотя бы один failed; **обязательный разбор**:
  сравнить diagnostics events и artifacts report, определить — изменился LiveLib
  (обновить selectors/inventory) или regression кода (исправить).
- `inconclusive` (exit 2) — все проверки blocked/outage; релиз **не заблокирован
  автоматически**, но решение принимает человек с учётом классификации причин.
  Ключевой принцип: временная недоступность LiveLib не парализует release
  процесс, но и не маскируется как успех.

Повторный запуск после blocked: если challenge пройден человеком вручную,
profile сохраняет сессию — повторный gate обычно показывает реальное состояние.

## Архивирование результатов

- JSON report: `tests/live/artifacts/regression_gate/<timestamp>.json`;
- diagnostics event `live_regression_gate` в diagnostics store (sanitized);
- перед релизом рекомендуется 2+ прогона в разное время — повторяемость
  результата важнее одиночного зелёного прогона.

## Взаимосвязь с другими gates

1. `tests/run_offline_gate.py` — обязателен перед каждым значимым изменением;
2. live read-only gate (этот документ) — перед релизом и изменениями browser automation;
3. live write validation — только по отдельному контролируемому протоколу (LLC-084);
4. post-build smoke — после каждой сборки дистрибутива.
