"""Page object read operations редактора содержания LiveLib (LLC-043).

Только read operations: открытие edit page, typed чтение rows/positions,
состояние popup — без save/delete primitives (они изолируются в LLC-044).

Архитектура: pure parsing core (`parse_rows_html`) отделён от browser и
тестируется offline на реальных HTML fixtures; `ContentEditorPageReader` —
тонкий browser wrapper, использующий selector registry (LLC-040) и
ManagedBrowserSession (LLC-041).

Модель строк — подтверждённая спецификация docs/EXISTING_CONTENT_ROW_SPEC.md:
linked work vs separator по наличию work link; pages в DOM не выделены
отдельно от type label (open question 1) — extraction консервативен:
распознаются только явные pages-паттерны, остальное — `meta_text` как есть,
unknown явен, а не молча угадывается.
"""

import re

from bs4 import BeautifulSoup

from ..domain.content import ContentRowType, ExistingContentRow

ROW_SELECTOR = '#content-table tr[name="drag_content"]'

# Явные pages-паттерны: "5-31", "120–150", "с. 5-31", "с 5 по 31".
# Всё остальное в meta cell — тип произведения или неизвестный формат.
_PAGES_RE = re.compile(r"^(?:с\.\s*)?\d{1,4}\s*[-–—]\s*\d{1,4}$")
_PAGES_WITH_LABEL_RE = re.compile(
    r"^(?P<label>.*?)[,;]?\s*(?:с\.\s*)?(?P<pages>\d{1,4}\s*[-–—]\s*\d{1,4})\s*$"
)


def parse_meta_cell(text):
    """Разбирает содержимое td2 (type/pages cell).

    Возвращает (type_label, pages, pages_certain). Если формат не распознан
    как pages — текст остаётся type_label целиком и pages пуст: unknown
    не угадывается (spec open question 1).
    """
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if not text:
        return "", "", True
    if _PAGES_RE.match(text):
        return "", re.sub(r"^с\.\s*", "", text), True
    # комбинированный формат «тип, 5-31» — правдоподобен, но не подтверждён
    # на живых данных: pages_certain=False сигнализирует неопределённость
    combined = _PAGES_WITH_LABEL_RE.match(text)
    if combined and combined.group("label").strip() and not _PAGES_RE.match(combined.group("label").strip()):
        label = combined.group("label").strip()
        # короткие кириллические type labels известны из spec; всё остальное — unknown
        if label.lower() in {
            "рассказ", "повесть", "роман", "стихотворение", "поэма", "пьеса",
            "эссе", "сказка", "очерк", "новелла", "поэзия", "проза",
        }:
            return label, combined.group("pages").strip(), False
    return text, "", True


def parse_rows_html(html):
    """Pure parsing rows таблицы содержания в typed ExistingContentRow.

    Возвращает list[ExistingContentRow] в DOM order с 0-based positions.
    Логика типов — подтверждённая модель: linked work имеет work link,
    separator — plain text без ссылок; `row_type` всегда определён,
    pages — только при явном паттерне (иначе неопределённость видна
    в отсутствии значения).
    """
    soup = BeautifulSoup(html or "", "html.parser")
    rows = []
    for position, tr in enumerate(soup.select(ROW_SELECTOR)):
        row_id = tr.get("id", "")
        content_id = row_id.replace("content-tr", "", 1) if row_id.startswith("content-tr") else row_id
        tds = tr.find_all("td", recursive=False)
        title_td = tds[1] if len(tds) > 1 else None
        meta_td = tds[2] if len(tds) > 2 else None

        work_link = tr.find("a", href=re.compile(r"/work/\d+")) if tr else None
        work_id = ""
        title = ""
        if work_link:
            match = re.search(r"/work/(\d+)", work_link.get("href", ""))
            work_id = match.group(1) if match else ""
            title = work_link.get_text(strip=True)
            row_type = ContentRowType.LINKED_WORK
        else:
            if title_td:
                title = re.sub(r"\s+", " ", title_td.get_text(" ", strip=True))
            row_type = ContentRowType.SECTION

        meta_text = meta_td.get_text(" ", strip=True) if meta_td else ""
        _type_label, pages, _certain = parse_meta_cell(meta_text)

        rows.append(
            ExistingContentRow(
                content_id=content_id,
                title=title,
                row_type=row_type,
                work_id=work_id,
                position=position,
                pages=pages,
            )
        )
    return rows


def parse_row_ids_html(html):
    """Текущий порядок content_ids — аналог legacy read_current_cids."""
    return [row.content_id for row in parse_rows_html(html)]


class ContentEditorPageReader:
    """Read-only browser wrapper над edit page.

    Не содержит save/delete primitives и never выполняет mutation requests.
    """

    def __init__(self, page):
        """`page` — Playwright page уже открытого редактора содержания."""
        self._page = page

    @staticmethod
    def contents_url(book_url):
        """Canonical numeric editor URL `/book/<id>/contents`."""
        base = book_url.split("?")[0].split("#")[0].rstrip("/")
        match = re.search(r"/book/(\d+)", base)
        if not match:
            raise ValueError(f"не удалось извлечь numeric book id из URL: {book_url}")
        return f"https://www.livelib.ru/book/{match.group(1)}/contents"

    def read_rows(self):
        """Typed rows в DOM order. HTML таблицы извлекается одним evaluate,
        parsing — pure Python (offline-тестируемый)."""
        html = self._page.evaluate(
            """
            () => {
                const table = document.querySelector('#content-table');
                return table ? table.outerHTML : '';
            }
            """
        )
        return parse_rows_html(html)

    def read_rows_legacy_dicts(self):
        """Legacy contract совместимости с текущим `read_existing_rows`."""
        return [row.to_dict() for row in self.read_rows()]

    def read_current_cids(self):
        """Текущий порядок content_ids."""
        return [row.content_id for row in self.read_rows()]

    def popup_state(self):
        """Read-only snapshot состояния popup добавления/редактирования.

        Без каких-либо действий: только visibility/content presence —
        нужен workflows для explicit state checks.
        """
        return self._page.evaluate(
            """
            () => {
                const add = document.querySelector('#content-add');
                const popup = document.querySelector('#content0');
                const inner = document.querySelector('#content-table-inner');
                return {
                    add_visible: Boolean(add) && getComputedStyle(add).display !== 'none',
                    popup_open: Boolean(popup) && Boolean(popup.innerHTML.trim()),
                    table_visible: Boolean(inner) && getComputedStyle(inner).display !== 'none',
                };
            }
            """
        )
