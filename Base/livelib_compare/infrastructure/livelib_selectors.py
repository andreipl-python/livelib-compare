"""Централизованный selector registry для LiveLib DOM (LLC-040).

Единый источник истины для fragile DOM knowledge: logical keys,
описания, risk levels и явные fallback variants. Сгенерирован из
`docs/selector_inventory.json` (LLC-014) — sync проверяется тестом;
при изменении DOM обновляются оба источника в одном коммите.

Fallback selectors — явные ordered variants: consumers должны
перебирать `entry.variants` по порядку, а не прятать запасные
selectors в коде.
"""

from dataclasses import dataclass

REGISTRY_VERSION = 1


@dataclass(frozen=True)
class SelectorVariant:
    """Один explicit вариант selector: kind (direct/bs4/embedded_js),
    methods использования и literal value."""

    kind: str
    methods: tuple
    value: str


@dataclass(frozen=True)
class SelectorEntry:
    """Logical key -> ordered variants + metadata."""

    key: str
    description: str
    risk: str
    variants: tuple

    @property
    def primary(self):
        return self.variants[0]

    @property
    def fallbacks(self):
        """Явные fallback variants после primary; пусто, если их нет."""
        return self.variants[1:]


def _v(variants):
    return tuple(
        SelectorVariant(kind=s["kind"], methods=tuple(s["methods"]), value=s["value"])
        for s in variants
    )


REGISTRY = {
    'auth.email_login_text_fallback': SelectorEntry(
        key='auth.email_login_text_fallback',
        description='форма входа LiveLib; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["get_by_text"], "value": "Войти по почте или логину"}]),
    ),
    'auth.email_login_trigger': SelectorEntry(
        key='auth.email_login_trigger',
        description='форма входа LiveLib; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "button:has-text('Войти по почте'), a:has-text('Войти по почте')"}]),
    ),
    'auth.login_input': SelectorEntry(
        key='auth.login_input',
        description='форма входа LiveLib; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[type='text'], input[type='email']"}]),
    ),
    'auth.login_state_control': SelectorEntry(
        key='auth.login_state_control',
        description='форма входа LiveLib; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "a:has-text('Войти'), button:has-text('Войти')"}]),
    ),
    'auth.password_input': SelectorEntry(
        key='auth.password_input',
        description='форма входа LiveLib; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[type='password']"}]),
    ),
    'auth.submit_button': SelectorEntry(
        key='auth.submit_button',
        description='форма входа LiveLib; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "button[type='submit']:has-text('Войти'), button:has-text('Войти')"}]),
    ),
    'author_books.book_item': SelectorEntry(
        key='author_books.book_item',
        description='карточки книг на странице автора; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "li,class_=book-item__item"}]),
    ),
    'author_books.cover_image': SelectorEntry(
        key='author_books.cover_image',
        description='карточки книг на странице автора; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "img"}]),
    ),
    'author_books.edition_label_cell': SelectorEntry(
        key='author_books.edition_label_cell',
        description='карточки книг на странице автора; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "td,class_=book-item-edition__col1"}]),
    ),
    'author_books.edition_metadata_row': SelectorEntry(
        key='author_books.edition_metadata_row',
        description='карточки книг на странице автора; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "tr"}]),
    ),
    'author_books.edition_publisher_anchor': SelectorEntry(
        key='author_books.edition_publisher_anchor',
        description='карточки книг на странице автора; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "a"}]),
    ),
    'author_books.edition_series_anchors': SelectorEntry(
        key='author_books.edition_series_anchors',
        description='ссылки серий в label/value строке «Серия» стандартного списка автора; может быть несколько серий через запятую',
        risk='medium',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "a"}]),
    ),
    'author_listing.standard_edition_first_column': SelectorEntry(
        key='author_listing.standard_edition_first_column',
        description='переключение и таблица стандартного списка автора; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "td.book-item-edition__col1"}]),
    ),
    'author_listing.standard_editions_table': SelectorEntry(
        key='author_listing.standard_editions_table',
        description='переключение и таблица стандартного списка автора; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "table.book-item-edition"}]),
    ),
    'author_listing.standard_list_toggle': SelectorEntry(
        key='author_listing.standard_list_toggle',
        description='переключение и таблица стандартного списка автора; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "a.lists__toggle--large"}, {"kind": "embedded_js", "methods": ["querySelector"], "value": "a.lists__toggle--large"}]),
    ),
    'author_pagination.last_page_link': SelectorEntry(
        key='author_pagination.last_page_link',
        description='пагинация страницы автора; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "a,class_=pagination__page,title=Последняя страница"}]),
    ),
    'author_pagination.page_links': SelectorEntry(
        key='author_pagination.page_links',
        description='пагинация страницы автора; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "a,class_=pagination__page"}]),
    ),
    'book_content.closed_details': SelectorEntry(
        key='book_content.closed_details',
        description='содержание книги и аккордеон информации; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "li.bc-info__item_with_sections details:not([open])"}]),
    ),
    'book_content.details_summary': SelectorEntry(
        key='book_content.details_summary',
        description='содержание книги и аккордеон информации; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "summary"}]),
    ),
    'book_content.section_content': SelectorEntry(
        key='book_content.section_content',
        description='содержание книги и аккордеон информации; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "div,class_=bc-info__content"}, {"kind": "direct", "methods": ["locator"], "value": "li.bc-info__item_with_sections .bc-info__content"}, {"kind": "embedded_js", "methods": ["querySelectorAll"], "value": "li.bc-info__item_with_sections .bc-info__content"}]),
    ),
    'book_content.section_header': SelectorEntry(
        key='book_content.section_header',
        description='содержание книги и аккордеон информации; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "li.bc-info__item_with_sections .bc-info__header"}]),
    ),
    'book_content.section_item': SelectorEntry(
        key='book_content.section_item',
        description='содержание книги и аккордеон информации; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "li,class_=bc-info__item_with_sections"}]),
    ),
    'book_listing.title_link': SelectorEntry(
        key='book_listing.title_link',
        description='элемент списка книг или изданий; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find", "find_all"], "value": "a,class_=book-item__title,href=True"}]),
    ),
    'book_page.series_classic': SelectorEntry(
        key='book_page.series_classic',
        description='Ссылки на авторские циклы (/series/) и издательские серии (/pubseries/) в классической серверной разметке страницы книги (блок bc-edition); при изменении вёрстки серии не извлекаются',
        risk='medium',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "ul,class_=bc-edition"}, {"kind": "bs4", "methods": ["find_all"], "value": "a,href=re.compile('^/(series|pubseries)/')"}]),
    ),
    'common.author_link': SelectorEntry(
        key='common.author_link',
        description='общий элемент или ссылка LiveLib; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "a,href=RE_AUTHOR_HREF"}, {"kind": "bs4", "methods": ["find_all"], "value": "a,href=RE_AUTHOR_HREF"}]),
    ),
    'common.page_title': SelectorEntry(
        key='common.page_title',
        description='общий элемент или ссылка LiveLib; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "h1"}]),
    ),
    'common.work_link': SelectorEntry(
        key='common.work_link',
        description='общий элемент или ссылка LiveLib; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "a,href=RE_WORK_LINK"}, {"kind": "embedded_js", "methods": ["querySelector"], "value": "a[href*=\"/work/\"]"}, {"kind": "embedded_js", "methods": ["querySelector"], "value": "a[href^=\"/work/\"], a[href^=\"/author/\"]"}]),
    ),
    'content_edit.add_item_button': SelectorEntry(
        key='content_edit.add_item_button',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "#content-add"}]),
    ),
    'content_edit.edit_page_link': SelectorEntry(
        key='content_edit.edit_page_link',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "li.bc-info__item_with_sections a[href*='contents']"}]),
    ),
    'content_edit.page_ready_marker': SelectorEntry(
        key='content_edit.page_ready_marker',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "a:has-text('Добавить новый пункт'), span:has-text('Добавить новый пункт')"}]),
    ),
    'content_edit.pages_input': SelectorEntry(
        key='content_edit.pages_input',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[name='content[pages]'], input[name='pages'], #content-pages"}, {"kind": "direct", "methods": ["locator"], "value": "input[name='content\\[pages\\]'], input[name='pages'], #content-pages"}]),
    ),
    'content_edit.popup_close_link': SelectorEntry(
        key='content_edit.popup_close_link',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "a.a-close"}]),
    ),
    'content_edit.popup_container': SelectorEntry(
        key='content_edit.popup_container',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "embedded_js", "methods": ["getElementById"], "value": "content0"}]),
    ),
    'content_edit.popup_overlay_cleanup': SelectorEntry(
        key='content_edit.popup_overlay_cleanup',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "embedded_js", "methods": ["querySelectorAll"], "value": ".fancybox-overlay, .fancybox-wrap, .fancybox-opened"}]),
    ),
    'content_edit.row_delete_candidates': SelectorEntry(
        key='content_edit.row_delete_candidates',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "a[href*='delete_content'], a:has-text('удалить'), a.content-delete, a[onclick*='delete']"}]),
    ),
    'content_edit.row_drag_handle': SelectorEntry(
        key='content_edit.row_drag_handle',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "#content-tr{dynamic} .handle-drag-content"}]),
    ),
    'content_edit.row_edit_action': SelectorEntry(
        key='content_edit.row_edit_action',
        description='строка содержания и ссылка редактирования в ней; in-place обновление страниц через popup',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "tr#content-tr{dynamic}"}, {"kind": "direct", "methods": ["locator"], "value": "a.action:has-text('редактировать')"}]),
    ),
    'content_edit.row_title_cell': SelectorEntry(
        key='content_edit.row_title_cell',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "embedded_js", "methods": ["querySelectorAll"], "value": "td.p"}, {"kind": "embedded_js", "methods": ["querySelectorAll"], "value": "td"}, {"kind": "embedded_js", "methods": ["querySelector"], "value": "a.small"}]),
    ),
    'content_edit.rows_js': SelectorEntry(
        key='content_edit.rows_js',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "embedded_js", "methods": ["querySelectorAll"], "value": "#content-table tr[name=\"drag_content\"]"}]),
    ),
    'content_edit.save_button': SelectorEntry(
        key='content_edit.save_button',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[name='btn_save']"}]),
    ),
    'content_edit.section_author_input': SelectorEntry(
        key='content_edit.section_author_input',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[name='content\\[author\\]']"}]),
    ),
    'content_edit.section_name_input': SelectorEntry(
        key='content_edit.section_name_input',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[name='content\\[name\\]']"}]),
    ),
    'content_edit.work_translator_input': SelectorEntry(
        key='content_edit.work_translator_input',
        description='popup создания/добавления содержания; поле переводчика формы произведения',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[name='content\\[translator\\]']"}]),
    ),
    'content_edit.work_pages_input': SelectorEntry(
        key='content_edit.work_pages_input',
        description='popup создания произведения; standalone поле страниц (в add_as_text используется compound-вариант)',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[name='content\\[pages\\]']"}]),
    ),
    'content_edit.section_type_radio': SelectorEntry(
        key='content_edit.section_type_radio',
        description='страница или popup редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[name='content\\[is_section\\]'][value='1']"}]),
    ),
    'content_search.current_selection': SelectorEntry(
        key='content_search.current_selection',
        description='поиск произведения внутри редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "div.current-select-work"}]),
    ),
    'content_search.query_input': SelectorEntry(
        key='content_search.query_input',
        description='поиск произведения внутри редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "#search-work"}]),
    ),
    'content_search.result_options': SelectorEntry(
        key='content_search.result_options',
        description='поиск произведения внутри редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "#result-work-holder span.select-option[data-value]:not([data-value='0'])"}]),
    ),
    'content_search.submit_button': SelectorEntry(
        key='content_search.submit_button',
        description='поиск произведения внутри редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "#searchbtn"}]),
    ),
    'content_search.work_type_radio': SelectorEntry(
        key='content_search.work_type_radio',
        description='поиск произведения внутри редактирования содержания; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[name='content\\[is_section\\]'][value='0']"}]),
    ),
    'edition_list.book_link_fallback': SelectorEntry(
        key='edition_list.book_link_fallback',
        description='элемент страницы списка изданий; логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "a,href=True"}]),
    ),
    'edition_metadata.publisher_link': SelectorEntry(
        key='edition_metadata.publisher_link',
        description='метаданные издания; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "a,class_=bc-info__link,href=RE_PUBLISHER"}, {"kind": "bs4", "methods": ["find"], "value": "a,href=RE_PUBLISHER"}]),
    ),
    'edition_metadata.series_links': SelectorEntry(
        key='edition_metadata.series_links',
        description="серия издания: heading «Серия:» + ссылки bc-edition__link; разметка подтверждена реальным dump-файлом страницы книги",
        risk='medium',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "span,class_=bc-edition__heading"}, {"kind": "bs4", "methods": ["find_all"], "value": "a,class_=bc-edition__link"}]),
    ),
    'common.next_flight_script': SelectorEntry(
        key='common.next_flight_script',
        description='современные script-теги Next.js/React Query с dehydrated state; логическая DOM-зависимость текущего кода',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "script"}]),
    ),    'content_edit.section_type_radio_generic': SelectorEntry(
        key='content_edit.section_type_radio_generic',
        description='popup редактирования содержания; presence check для переиспользования popup (ensure_add_popup) — логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "input[name='content\\[is_section\\]']"}]),
    ),
    'content_search.result_holder_element': SelectorEntry(
        key='content_search.result_holder_element',
        description='контейнер результатов поиска; очистка stale-результатов при переиспользовании popup — логическая DOM-зависимость текущего кода',
        risk='medium',
        variants=_v([{"kind": "embedded_js", "methods": ["getElementById"], "value": "result-work-holder"}]),
    ),
    'series_page.card_rows': SelectorEntry(
        key='series_page.card_rows',
        description='Строки карточек книг на странице издательской серии /pubseries/<id> (div с id вида my-selection-book-list-tr-<rowid>); при изменении вёрстки индекс серии не собирается',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "div,id=re.compile('^my-selection-book-list-tr-\\\\d+$')"}]),
    ),
    'series_page.card_fields': SelectorEntry(
        key='series_page.card_fields',
        description='Поля внутри карточки серии: номер в серии (.brow-topno), название (a.brow-book-name), автор (a.brow-book-author), детали (.brow-details table.compact с парами label/значение: ISBN itemprop, год, издательство itemprop, серия, язык)',
        risk='high',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "a,class_=brow-book-name,href=re.compile('^/book/\\\\d+')"}, {"kind": "bs4", "methods": ["find"], "value": "a,class_=brow-book-author"}, {"kind": "bs4", "methods": ["find"], "value": "div,class_=brow-topno"}, {"kind": "bs4", "methods": ["find"], "value": "div,class_=brow-details"}, {"kind": "bs4", "methods": ["find_all"], "value": "tr"}, {"kind": "bs4", "methods": ["find_all"], "value": "td"}, {"kind": "bs4", "methods": ["find"], "value": "span"}]),
    ),
    'series_page.pagination_tilde': SelectorEntry(
        key='series_page.pagination_tilde',
        description='Серверная пагинация серии/листингов LiveLib: ссылки вида /<slug>/~N; параметр ?page=N не работает',
        risk='medium',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "a,href=True"}]),
    ),
    'series_page.header_meta': SelectorEntry(
        key='series_page.header_meta',
        description='Шапка страницы серии: заявленное число книг из H1 и владелец серии из meta-тега («Серию добавил пользователь …»)',
        risk='medium',
        variants=_v([{"kind": "bs4", "methods": ["find"], "value": "h1"}, {"kind": "bs4", "methods": ["find_all"], "value": "meta"}]),
    ),
    'series_history.event_rows': SelectorEntry(
        key='series_history.event_rows',
        description='События истории изменений серии /selection/<id>/history: строки tr.row, в каждой первая непустая ячейка — операция (метки float-span + значения в div), ссылки /book/<id>, span.author, span.reader',
        risk='medium',
        variants=_v([{"kind": "bs4", "methods": ["find_all"], "value": "td"}, {"kind": "bs4", "methods": ["find_all"], "value": "span"}, {"kind": "bs4", "methods": ["find_all"], "value": "a,href=re.compile('/book/\\\\d+')"}, {"kind": "bs4", "methods": ["find"], "value": "span,class_=author"}, {"kind": "bs4", "methods": ["find_all"], "value": "a"}, {"kind": "bs4", "methods": ["find"], "value": "span,class_=reader"}]),
    ),
    'content_edit.checked_toggle': SelectorEntry(
        key='content_edit.checked_toggle',
        description='Переключатель «Содержание проверено» в редакторе содержания: включённый скрывает правку, снимается на время заполнения',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "a[onclick*='contents_check']"}, {"kind": "embedded_js", "methods": ["querySelector"], "value": "a[onclick*='contents_check']"}]),
    ),
    'content_edit.work_edit_form': SelectorEntry(
        key='content_edit.work_edit_form',
        description='Форма правки произведения /work/edit/<id>: сверка номера произведения перед сохранением языка и формы',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "#edit-form"}, {"kind": "embedded_js", "methods": ["querySelector"], "value": "#edit-form"}]),
    ),
    'content_edit.work_edit_save_button': SelectorEntry(
        key='content_edit.work_edit_save_button',
        description='Кнопка «Сохранить» формы правки произведения (язык и форма)',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "#edit-form input[type='submit']"}]),
    ),
    'content_edit.work_edit_language': SelectorEntry(
        key='content_edit.work_edit_language',
        description='Список «Язык» формы правки произведения: признак того, что форма загрузилась',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "#edit-form select[name='work[lang_alias]']"}]),
    ),
    'content_edit.setauthors_rows': SelectorEntry(
        key='content_edit.setauthors_rows',
        description='Строки авторов на /book/<id>/setauthors: inforow по id book|edition-author-<aid>-inforow, внутри ссылка author-name с видимым текстом «Отображаемое (Каноническое)» — hidden input real-name не существует, скобки разбираются кодом',
        risk='high',
        variants=_v([{"kind": "embedded_js", "methods": ["querySelectorAll"], "value": "[id$=-inforow]"}, {"kind": "embedded_js", "methods": ["querySelector"], "value": "a[id*=author-name-], a[href*='/author/']:not(.arow-avatar)"}]),
    ),
    'content_edit.setauthors_search': SelectorEntry(
        key='content_edit.setauthors_search',
        description='Поиск авторской записи на setauthors: поле имени и кнопка «Искать»; результаты — блоки found-author-<id> либо текст «Авторы не найдены»',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "#input-search-book"}, {"kind": "direct", "methods": ["locator"], "value": "#btn-search-new"}, {"kind": "embedded_js", "methods": ["querySelectorAll"], "value": "[id^=author-name-found-]"}, {"kind": "embedded_js", "methods": ["getElementById"], "value": "real-name-found-"}]),
    ),
    'content_edit.setauthors_add_button': SelectorEntry(
        key='content_edit.setauthors_add_button',
        description='Кнопка «Добавить» найденной авторской записи — вызов author_add_to_book; тип привязки по умолчанию «для всей связки»',
        risk='high',
        variants=_v([{"kind": "direct", "methods": ["locator"], "value": "#found-author-{dynamic} a[onclick*='author_add_to_book']"}]),
    ),
}


def get(key):
    """Возвращает entry по logical key; KeyError со списком близких keys."""
    try:
        return REGISTRY[key]
    except KeyError:
        prefix = key.split(".")[0]
        nearby = sorted(k for k in REGISTRY if k.startswith(prefix))
        raise KeyError(f"неизвестный selector key {key!r}; близкие: {nearby}") from None


def keys():
    return sorted(REGISTRY)
