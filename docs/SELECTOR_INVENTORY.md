# Инвентарь DOM-зависимостей LiveLib

Основной машиночитаемый источник истины: `docs/selector_inventory.json`. Этот документ является человекочитаемым обзором и не дублирует все строки использования.

## Назначение и границы

Инвентарь фиксирует, от каких DOM-зависимостей текущий активный код фактически зависит. Он не доказывает, что эти зависимости актуальны на реальных страницах LiveLib. Актуальность проверяют только тесты реального сайта в режиме чтения.

В область охвата входят `Base/browser.py`, `Base/parsers.py` и `Base/content_editor.py`. Учитываются строковые аргументы `locator`/`get_by_text`, DOM-запросы внутри `page.evaluate`, а также структурные запросы BeautifulSoup `find`/`find_all`. XPath-селекторы в активном коде не обнаружены.

## Сводка

- Логических ключей: **48**.
- Уникальных представлений зависимостей: **56**.
- Уникальных связок ключ/файл/функция использования: **113**.
- Высокий риск означает зависимость от видимого русского текста, широкого запасного варианта, нестабильной структуры или динамического id; средний — зависимость от более конкретного id, name или class.

## Группы логических ключей

| Группа | Назначение | Ключи |
|---|---|---|
| `auth` | вход в LiveLib | `auth.email_login_text_fallback`, `auth.email_login_trigger`, `auth.login_input`, `auth.login_state_control`, `auth.password_input`, `auth.submit_button` |
| `author_books` | карточки книг автора | `author_books.book_item`, `author_books.cover_image`, `author_books.edition_label_cell`, `author_books.edition_metadata_row`, `author_books.edition_publisher_anchor` |
| `author_listing` | стандартный список автора | `author_listing.standard_edition_first_column`, `author_listing.standard_editions_table`, `author_listing.standard_list_toggle` |
| `author_pagination` | пагинация автора | `author_pagination.last_page_link`, `author_pagination.page_links` |
| `book_content` | содержание книги | `book_content.closed_details`, `book_content.details_summary`, `book_content.section_content`, `book_content.section_header`, `book_content.section_item` |
| `book_listing` | списки книг | `book_listing.title_link` |
| `common` | общие ссылки, заголовки и embedded state | `common.author_link`, `common.next_flight_script`, `common.page_title`, `common.work_link` |
| `content_edit` | редактирование содержания | `content_edit.add_item_button`, `content_edit.edit_page_link`, `content_edit.page_ready_marker`, `content_edit.pages_input`, `content_edit.popup_close_link`, `content_edit.popup_container`, `content_edit.popup_overlay_cleanup`, `content_edit.row_delete_candidates`, `content_edit.row_drag_handle`, `content_edit.row_title_cell`, `content_edit.rows_js`, `content_edit.save_button`, `content_edit.section_author_input`, `content_edit.section_name_input`, `content_edit.section_type_radio` |
| `content_search` | поиск произведения | `content_search.current_selection`, `content_search.query_input`, `content_search.result_options`, `content_search.submit_button`, `content_search.work_type_radio` |
| `edition_list` | страница изданий | `edition_list.book_link_fallback` |
| `edition_metadata` | метаданные издания | `edition_metadata.publisher_link` |

## Наиболее важные хрупкие места

1. `content_edit.add_item_button` повторяется более чем в двадцати мест из-за параллельных реализаций сценариев.
2. `content_search.result_options` повторяется в большинстве поисковых сценариев и зависит одновременно от `result-work-holder`, `select-option` и `data-value`.
3. `content_edit.row_delete_candidates` — широкий и потенциально опасный удалением набор кандидатов удаления строк; он не привязан к ранее прочитанным `content_id`.
4. `auth.*` и `content_edit.page_ready_marker` зависят от точной русской локализации интерфейса.
5. `book_content.section_content` представлен сразу в трёх слоях: Playwright, встроенный JavaScript и BeautifulSoup.
6. `content_edit.pages_input` записан двумя текстово разными, но семантически эквивалентными вариантами CSS.
7. `author_books.edition_metadata_row`, `author_books.cover_image` и `author_books.edition_publisher_anchor` частично зависят от общих `tr`, `img` и `a` внутри контекста.
8. Встроенный JavaScript использует `querySelector`, `querySelectorAll` и `getElementById` напрямую; при создании реестра селекторов эти места нельзя пропустить.
9. `common.next_flight_script` — это не CSS-селектор данных, а техническая зависимость от script-тегов Next.js/React Query dehydrated state; изменение `queryKey` или формата сериализации может сломать modern extraction без изменения видимого DOM.

## Правило обновления

При добавлении, удалении или изменении DOM-зависимости в трёх файлах области охвата нужно обновить `docs/selector_inventory.json` в том же изменении. Автономный набор тестов статически извлекает зависимости и сравнивает их с инвентарём; расхождение должно исправляться обновлением кода или инвентаря, а не ослаблением теста. Точные номера строк являются снимком для навигации и не являются самостоятельным контрактом.

## Проверка

```powershell
.\venv312\Scripts\python.exe -m pytest -q tests/offline/test_selector_inventory.py
```

Эта проверка не открывает LiveLib, не запускает браузер и не выполняет сетевые операции.
