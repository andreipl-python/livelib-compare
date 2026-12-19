# Спецификация existing rows редактора содержания LiveLib

Источник: live read-only probes (LLC-031/LLC-032), `docs/research/editor_rows/`,
анализ реального editor bundle JS (module 776: `get_content`/`save_content`/
`drag_content`/`searchwork_content`/`contents_check`/`content_confirm`).

Статус: подтверждено наблюдением реального DOM и platform JS. Mutation requests
во время исследования не выполнялись (`mutations=[]`, `blocked=[]`).

## Структура row в `#content-table`

Каждая строка — `tr[name="drag_content"]` с id вида `content-tr<content_id>`,
`onmousedown="drag_content();"`. Ровно 4 ячейки:

| # | class | содержимое |
|---|-------|-----------|
| td0 | `center middle content-actionbar` | drag handle: `span.handle-drag-content.i-drag.ui-sortable-handle`, `title="Переместить"` |
| td1 | `p` (`width:300px; padding-left:30px`) | title/author: для linked work — `<a href="https://www.livelib.ru/work/<work_id>">title</a><br><a class="small" href="/author/<author_id>-<slug>">author</a>` |
| td2 | `p small` | текстовая информация + `<br>`; у linked rows без pages содержит тип произведения (например `рассказ`). **Формат при наличии pages не подтверждён — open question** |
| td3 | `p` | actionbar + `span#content<content_id>` (пустая точка внедрения edit form) |

### Actions (td3)

- **Edit**: `<a class="action" onclick="get_content(<content_id>, <edition_id>);">` со `span.i-edit`.
  `get_content` — POST `/content/index` `{content_id, edition_id, search, is_new_design}`,
  ответ `t.content` (HTML формы) внедряется в `span#content<cid>`. Read-only операция.
- **Delete**: `<a class="action" onclick="if (confirm('...')) location.href = '/content/delete/<cid>'">`
  со `span.i-delete`. **Важно: delete — это GET-навигация, а не AJAX POST.**
  Mutation guards должны блокировать путь `/content/delete` явно, а не только по методу.

### Reorder

`drag_content()` инициализирует jQuery UI `sortable` на `#content-table`
(handle `.handle-drag-content`). При `update` — POST `/content/sort`
`{content_id, no: <1-based позиция>}` для перемещённой строки.

## Подтверждённые platform constants: тип пункта содержания

Radio group `content[is_section]` в форме редактирования/добавления:

| value | input id | label (дословно) | смысл |
|-------|----------|------------------|-------|
| `0` | `content[is_work_new]` | «Существующее произведение» | linked work, поиск через `/content/searchwork` |
| `1` | `content[is_section_yes]` | «Не произведение (название раздела книги, темы, части и т.д.)» | **separator/section — текстовая строка без work link** |
| `2` | `content[is_work_isset]` | «Новое произведение, добавить на сайт» | создание нового work на платформе |
| `3` | (без id, `display:none`) | — | checked по умолчанию в edit mode существующей строки; предположительно «сохранить текущее состояние связи» — **inferred, не подтверждено** |

Внимание: id inputs вводят в заблуждение (`is_work_new` имеет value=0 и label
«Существующее произведение»). Истина — numeric values, не ids.

## Edit form существующей строки (`form-content<cid>`)

Заголовок: «Редактирование пункта содержания». Поля:

- `search[text]` + кнопка `searchwork_content(<cid>)` — поиск произведения для перелинковки;
- `select#result-work[name="content[search_work_id]"]` — результаты поиска;
- radio `content[is_section]` (см. таблицу выше);
- hidden `content[work_id]`, `content[author_id]`, `content[edition_id]`, `content[content_id]`;
- **`input[type=text][name="content[pages]"]`** — label «Страницы: например, 120-150»;
- `textarea[name="content[comments]"]` — label «Комментарии:» (у rows есть комментарии!);
- `input[type=button][name=btn_save]` — `onclick="save_content(<cid>);"`.

## In-place editing (вывод LLC-032: **supported**)

`save_content(cid)` сериализует `form-content<cid>` (включая hidden
`content[content_id]`) и отправляет POST `/content/save`. В success handler:

- `t.is_new` false → `$("#content-tr"+cid).html(t.content)` — **server возвращает
  обновлённый HTML той же строки, замена происходит in-place без delete+add**;
- `t.is_new` true → append в `#content-table` или `#content-table-unconfirmed`.

Вывод: платформа поддерживает in-place редактирование существующей строки,
включая `content[pages]` — без delete+add. End-to-end write probe не выполнялся
(требует разрешения пользователя, не входит в обычный запуск); заключение
основано на platform JS и реальной форме. Поведение приложения до
пользовательского подтверждения не меняется.

## Unconfirmed content workflow

Существует отдельная таблица `#content-table-unconfirmed` и блок `#content-maybe`:
новые rows могут попадать в unconfirmed (`t.is_confirmed` false), подтверждение —
POST `/content/confirm` (`content_confirm`). `contents_check` (POST `/content/check`)
переключает edition-level статус «содержание проверено» и скрывает/показывает
`.content-actionbar` (в т.ч. drag handles и actions).

## Separator rows — подтверждено (offline dump `content_edit_page_dump.html`)

Реальные separator rows («Стихотворения», «Поэмы») из dump реальной editor
страницы (`docs/research/editor_rows/dump_rows_analysis.json`,
`row_separator_dump.html`):

- **те же 4 ячейки**, те же edit/delete actions, тот же `span#content<cid>`;
- title cell: **plain text + `<br>`, без единой ссылки** (`title_links: []`);
- отличие разметки: у linked rows td1 имеет `padding-left: 30px`, у separators — нет
  (визуальный indent; дополнительный, но не primary marker — inline style);
- td2 (type/pages cell) у separators **пустая**;
- эвристика `is_section = not workLink` в `read_existing_rows` — **верифицирована
  на реальных separators**;
- td2 у linked rows без pages содержит **тип произведения** («рассказ»,
  «стихотворение», «поэма»), а не pages.

## Open questions (явно зафиксированные неопределённости)

1. **Формат pages в td2 при наличии значения** — ни в live тестовой книге, ни в
   локальном dump нет rows с pages. Известно: ячейка td2 несёт тип произведения;
   pages при редактировании вводятся в `content[pages]` (label «Страницы:
   например, 120-150»). Как server рендерит pages в строке таблицы — неизвестно
   (возможно `стихотворение, с. 5-31` или отдельной строкой). Extraction pages
   из DOM до resolution этого вопроса ненадёжен. Нужен probe книги с pages.
2. **Смысл hidden radio value=3** — inferred «keep current link state»,
   не подтверждено.
3. **Comments в row display** — textarea существует в форме, но отображение
   комментариев в таблице не исследовано.

## Соответствие текущей extraction-логике (`content_editor.read_existing_rows`)

- `content_id` из `tr.id` — подтверждено корректным.
- `work_id` из `a[href*="/work/"]` — подтверждено; href absolute с host.
- `is_section = not workLink` — **верифицирована на реальных separators**
  (см. раздел про separator rows).
- **pages не читаются вообще** — ячейка td2 игнорируется; формат не подтверждён.
- position — индекс в DOM order, совпадает с `no` в `/content/sort` (1-based там,
  0-based в extraction).
