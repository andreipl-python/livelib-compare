# Инвентарь legacy artifacts (LLC-086)

Дата инвентаризации: этап 10. Разрешение на архивацию получено от пользователя.
**Обновлено 19.12.2026:** в ходе финальной уборки `archive/` удалён целиком
по решению пользователя. Все legacy файлы были закоммичены до архивации и
восстановимы из git history (`git show HEAD:Base/app_old.py` и т.п.).

## Удалено из активного дерева

| Артефакт | Было | Recovery path |
|---|---|---|
| `Base/app_old.py` | legacy монолит v2.2.0, заменён модульным `app.py` + factory/blueprints | git history |
| `Base/main.py` | старый CLI entry point, заменён `app.py` | git history |
| `Base/test_connection.py` | ручной диагностический сценарий, заменён live regression gate | git history |
| `Base/dump_livelib.py` | diagnostic script; **содержал plaintext credentials — секреты удалены ещё при архивации** | git history (без секретов) |
| `Base/dump_duplicate.py` | diagnostic script, задача исследования завершена | git history |
| `Base/results.json` | старый выходной артефакт | git history |
| `Base/project.zip` | старый снапшот проекта | git history |
| `Base/_dump/` | session_dumps: research session dumps (LLC-031/032); ценное перенесено в `tests/fixtures/dumps/` | git history |
| `Base/dist/LiveLibCompare_v3.2.5.exe` | старый onefile артефакт до onedir сборки | не восстановим, не нужен |
| `Base/build/`, `Base/dist/` | промежуточные и выходные артефакты PyInstaller | воспроизводимы `build.py` |
| корневые `_extract_*.py`, `_patch*.py`, `C:Temp*.txt`, `nul` | одноразовые скрипты рефакторинга и артефакты shell-ошибок | не нужны |

## Перенесено в fixtures (не удалено)

| Артефакт | Куда |
|---|---|
| `content_edit_page_dump.html` | `tests/fixtures/dumps/` — fixture test_content_editor_page.py |
| `page_book.html` | `tests/fixtures/dumps/` — fixture test_parsing_extraction.py |

Проверено: секретов в dumps нет.
