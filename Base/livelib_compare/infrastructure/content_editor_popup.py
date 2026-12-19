"""Page object popup/search operations редактора содержания (LLC-044).

Инкапсулирует popup lifecycle: открытие/закрытие, ввод поискового запроса,
сбор options, выбор option, duplicate detection. Selectors — только из
registry (LLC-040) или подтверждённой спецификации (LLC-031); после каждой
операции — explicit state check (popup хрупок, риск зафиксирован в backlog).

Граница read/write: read-only operations (open/close/search/collect/select)
не выполняют mutation requests — выбор option лишь заполняет форму.
Save/delete primitives изолированы в конце класса, явно named с префиксом
`mutate_` и задокументированы как destructive: они тестируются только с
разрешения пользователя и никогда не вызываются из read paths.
"""

import re

from ..domain.content import WorkSearchOption

POPUP_CONTAINER = "#content0"
ADD_BUTTON = "#content-add"
SEARCH_INPUT = "#search-work"
RESULT_OPTIONS = "#result-work-holder span.select-option[data-value]"
CLOSE_LINK = "#content0 a.a-close"


class PopupStateError(Exception):
    """Explicit state check failed — popup не в ожидаемом состоянии."""


class ContentEditorPopup:
    """Popup operations поверх уже открытой editor page."""

    def __init__(self, page, edition_id=None):
        self._page = page
        self.edition_id = edition_id

    # ── read-only popup lifecycle ──

    def is_open(self):
        return self._page.evaluate(
            """
            () => {
                const popup = document.querySelector('#content0');
                return Boolean(popup) && Boolean(popup.innerHTML.trim());
            }
            """
        )

    def open(self, timeout=8000):
        """Открывает popup добавления и проверяет состояние.

        Ready-сигнал — radio типа, а не `#search-work`: wrapper
        `.content-section-work-div` при повторном открытии скрыт до выбора
        типа (подтверждено live probe), поэтому search input может быть
        legitimately hidden сразу после open.
        """
        if self.is_open():
            return
        self._page.click(ADD_BUTTON)
        self._page.wait_for_selector(
            "input[name='content\[is_section\]'][value='0']",
            state="visible",
            timeout=timeout,
        )
        if not self.is_open():
            raise PopupStateError("popup не открылся после click #content-add")

    def close(self):
        """Закрывает popup через тот же handler, что и UI (.a-close onclick),
        и проверяет очистку container."""
        if not self.is_open():
            return
        self._page.evaluate(
            """
            () => {
                const close = document.querySelector('#content0 a.a-close');
                if (close) close.dispatchEvent(new MouseEvent('click', {bubbles: true}));
            }
            """
        )
        self._page.wait_for_function(
            """
            () => {
                const popup = document.querySelector('#content0');
                return !popup || !popup.innerHTML.trim();
            }
            """,
            timeout=5000,
        )

    # ── type selection (read-only: заполняет форму, не сохраняет) ──

    def select_type_existing_work(self, timeout=5000):
        """Выбирает тип «Существующее произведение» (radio value=0) — это
        раскрывает search form, которая изначально `display:none`.
        Explicit state check: `#search-work` должен стать visible."""
        self._page.check("input[name='content\[is_section\]'][value='0']")
        self._page.wait_for_selector(SEARCH_INPUT, state="visible", timeout=timeout)

    # ── read-only search operations ──

    def type_search_query(self, query):
        """Вводит поисковый запрос в поле поиска."""
        self._page.fill(SEARCH_INPUT, query)

    def submit_search(self, timeout=10000):
        """Отправляет поиск (read-only POST `/content/searchwork`) и ждёт
        результатов. Mutation guard подтверждённо пропускает этот endpoint
        как read-only.

        Ready-сигнал — attached options, а не visibility holder: на реальном
        LiveLib `#result-work-holder` остаётся hidden даже с результатами
        (подтверждено live probe) — видимость управляется wrapper'ом."""
        self._page.click("#searchbtn")
        self._page.wait_for_selector(
            "#result-work-holder span.select-option[data-value]",
            state="attached",
            timeout=timeout,
        )

    def collect_options(self):
        """Собирает typed options результатов поиска.

        `data-value` — numeric work id; "0" — non-work вариант (см.
        WorkSearchOption.is_work). Порядок — DOM order результатов.
        """
        raw = self._page.evaluate(
            """
            () => Array.from(document.querySelectorAll(
                '#result-work-holder span.select-option[data-value]'
            )).map(el => ({
                value: el.getAttribute('data-value') || '',
                label: (el.textContent || '').trim(),
            }))
            """
        )
        return [WorkSearchOption.from_dict(item) for item in raw]

    def select_option(self, value):
        """Выбирает option по numeric value — заполняет форму, но НЕ
        сохраняет: mutation происходит только в mutate_save."""
        locator = self._page.locator(
            f"#result-work-holder span.select-option[data-value='{value}']"
        )
        if locator.count() == 0:
            raise PopupStateError(f"option data-value={value} не найдена")
        locator.first.click()

    def has_duplicate_warning(self):
        """Duplicate detection: проверяет наличие предупреждения о дубликате
        в popup после выбора option."""
        return self._page.evaluate(
            """
            () => {
                const popup = document.querySelector('#content0');
                if (!popup) return false;
                const text = popup.textContent || '';
                return text.includes('уже есть') || text.includes('дубликат')
                    || text.includes('уже добавлен');
            }
            """
        )

    # ── mutation primitives: НЕ вызывать без разрешения пользователя ──
    # Изолированы и явно named: любой вызов — destructive action над реальным
    # содержанием книги. Read-only tests/workflows никогда не используют их.

    def mutate_fill_pages(self, pages):
        """MUTATION-adjacent: заполняет поле pages формы. Само по себе не
        сохраняет, но является частью write flow — изолировано здесь,
        а не в read operations."""
        self._page.fill("input[name='content[pages]']", pages)

    def mutate_save(self, content_id="0"):
        """DESTRUCTIVE: вызывает save_content — POST `/content/save`.
        Только с разрешения пользователя; read-only tests не покрывают."""
        self._page.evaluate(
            f"() => save_content({int(content_id) if str(content_id).isdigit() else 0})"
        )

    def mutate_delete_row(self, content_id):
        """DESTRUCTIVE: навигация `/content/delete/<cid>` — удаляет строку
        издания. Только с разрешения пользователя."""
        self._page.evaluate(
            f"() => {{ window.location.href = '/content/delete/{int(content_id)}'; }}"
        )
