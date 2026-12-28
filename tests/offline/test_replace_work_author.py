"""Тесты логики replace_work_author — замена автора произведения на /setauthors.

Имитация: FakePage воспроизводит DOM страницы авторов (строки, поиск каталога,
добавление, удаление) stateful-машиной — без браузера и сети.
"""

import pytest

pytestmark = pytest.mark.offline

from livelib_compare.infrastructure.content_editor_live import ContentEditor


class FakeLocator:
    def __init__(self, page, selector):
        self.page = page
        self.selector = selector

    def fill(self, value):
        self.page.search_query = value

    def click(self):
        if "btn-search-new" in self.selector:
            self.page.run_search()
        elif "author_add_to_book" in self.selector:
            self.page.add_found()


class FakePage:
    """Stateful-имитация /book/<id>/setauthors.

    rows: [{id, scope, name, real}] — как _read_setauthors.
    catalog: {написание: id} — что находит поиск «Добавить автора».
    """

    def __init__(self, rows, catalog=None):
        self.rows = list(rows)
        self.catalog = catalog or {}
        self.search_query = ""
        self.found_id = ""
        self.reloads = 0

    # --- навигация/таймеры — холостые ---
    def goto(self, *a, **kw):
        pass

    def reload(self, *a, **kw):
        self.reloads += 1

    def wait_for_selector(self, *a, **kw):
        pass

    def wait_for_timeout(self, *a, **kw):
        pass

    def wait_for_function(self, *a, **kw):
        pass

    def locator(self, selector):
        return FakeLocator(self, selector)

    # --- поведение сайта ---
    def run_search(self):
        # серверный поиск LiveLib е/ё не различает — как и сверка
        norm = lambda v: " ".join((v or "").split()).lower().replace("ё", "е")  # noqa: E731
        want = norm(self.search_query)
        for name, aid in self.catalog.items():
            if norm(name) == want:
                self.found_id = aid
                return
        self.found_id = ""

    def add_found(self):
        if self.found_id:
            name = next(n for n, i in self.catalog.items() if i == self.found_id)
            self.rows.append(
                {"id": self.found_id, "scope": "book", "name": name, "real": name}
            )

    def evaluate(self, script, arg=None):
        if "-inforow" in script:
            return [dict(r) for r in self.rows]
        if "author-name-found-" in script:
            # поиск написания в каталоге — как JS на странице (е/ё не различает)
            norm = lambda v: " ".join((v or "").split()).lower().replace("ё", "е")  # noqa: E731
            want_key = norm(arg)
            for name, aid in self.catalog.items():
                if norm(name) == want_key:
                    return aid
            return ""
        if "author_delete_from_book" in script:
            # author_delete_from_book(id, wid, 'scope') — confirm принят
            import re
            m = re.search(r"author_delete_from_book\((\d+), \d+, '(\w+)'\)", script)
            if m:
                aid, scope = m.group(1), m.group(2)
                self.rows = [
                    r for r in self.rows if not (r["id"] == aid and r["scope"] == scope)
                ]
            return None
        raise AssertionError("неожиданный evaluate: " + script[:80])


def editor_no_init():
    return ContentEditor.__new__(ContentEditor)


def gumilev_rows():
    # картина со скриншота пользователя (recon 27.12.2026, work 1018955014):
    # каноническая строка «для всей связки» + edition-строка с именем на языке
    # издания; hidden input нет — скобки разбираются постобработкой
    return [
        {"id": "179873", "scope": "book", "name": "Николай Гумилёв"},
        {"id": "179873", "scope": "edition", "name": "Н.С. Гумилев (Николай Гумилёв)"},
    ]


def test_already_clean_single_row_is_same():
    page = FakePage([
        {"id": "179873", "scope": "book", "name": "Николай Гумилёв"},
    ])
    r = editor_no_init().replace_work_author(page, 1018955020, "Николай Гумилёв")
    assert r["status"] == "same"
    assert len(page.rows) == 1


def test_canonical_row_present_junk_edition_removed():
    page = FakePage(gumilev_rows())
    r = editor_no_init().replace_work_author(page, 1018955014, "Николай Гумилёв")
    assert r["status"] == "replaced"
    assert len(page.rows) == 1
    assert page.rows[0]["scope"] == "book"
    assert page.rows[0]["name"] == "Николай Гумилёв"
    assert "Н.С. Гумилев" in r["old"]


def test_no_target_row_found_in_catalog_added_then_junk_removed():
    page = FakePage(
        [{"id": "900", "scope": "book", "name": "Н. С. Гумилев"}],
        catalog={"Николай Гумилёв": "179873"},
    )
    r = editor_no_init().replace_work_author(page, 555, "Николай Гумилёв")
    assert r["status"] == "replaced"
    assert len(page.rows) == 1
    assert page.rows[0]["id"] == "179873"
    assert page.rows[0]["scope"] == "book"


def test_not_found_in_catalog_escalates_nothing_deleted():
    page = FakePage(
        [{"id": "900", "scope": "book", "name": "Н. С. Гумилев"}],
        catalog={},
    )
    r = editor_no_init().replace_work_author(page, 555, "Никалай Гумилёв")
    assert r["status"] == "not_found"
    assert "не найдена" in r["detail"] or "невозможно" in r["detail"]
    # старая строка НЕ удалена — произведение не осиротело
    assert len(page.rows) == 1


def test_yo_e_not_distinguished():
    # поиск LiveLib сам не различает е/ё: «Гумилев» и «Гумилёв» — одно
    # написание, запись находится и привязывается, а не эскалируется
    page = FakePage(
        [{"id": "900", "scope": "book", "name": "Н. С. Гумилев"}],
        catalog={"Николай Гумилев": "111"},
    )
    r = editor_no_init().replace_work_author(page, 555, "Николай Гумилёв")
    assert r["status"] == "replaced"
    assert len(page.rows) == 1
    assert page.rows[0]["id"] == "111"


def test_yo_variant_in_card_not_replaced_needlessly():
    # в связке «Гумилёв», архивариус написал «Гумилев» — то же написание,
    # целевая строка уже есть; лишние edition-строки всё равно чистятся
    page = FakePage([
        {"id": "179873", "scope": "book", "name": "Николай Гумилёв"},
        {"id": "179873", "scope": "edition", "name": "Н.С. Гумилев (Николай Гумилёв)"},
    ])
    r = editor_no_init().replace_work_author(page, 555, "Николай Гумилев")
    assert r["status"] == "replaced"
    assert len(page.rows) == 1


def test_foreign_surname_escalates_multi():
    page = FakePage([
        {"id": "179873", "scope": "book", "name": "Николай Гумилёв"},
        {"id": "500", "scope": "book", "name": "Анна Ахматова"},
    ])
    r = editor_no_init().replace_work_author(page, 555, "Николай Гумилёв")
    assert r["status"] == "multi"
    # ничего не удалено — соавтор не тронут
    assert len(page.rows) == 2


def test_dry_run_changes_nothing():
    page = FakePage(gumilev_rows(), catalog={"Николай Гумилёв": "179873"})
    r = editor_no_init().replace_work_author(page, 555, "Николай Гумилёв", dry_run=True)
    assert r["status"] == "dry_run"
    assert len(page.rows) == 2
    assert page.reloads == 0

def test_only_edition_row_book_added_edition_removed():
    # кейс «Не нравится мне это, внук мой Куно…» (27.12.2026): единственная
    # строка — edition «только для этого произведения». Программа должна
    # найти каноническую запись, добавить её «для всей связки» и удалить
    # edition-строку — остаётся одна строка для всей связки
    page = FakePage(
        [{"id": "179873", "scope": "edition", "name": "Н.С. Гумилев (Николай Гумилёв)"}],
        catalog={"Николай Гумилёв": "179873"},
    )
    r = editor_no_init().replace_work_author(page, 555, "Николай Гумилёв")
    assert r["status"] == "replaced"
    assert len(page.rows) == 1
    assert page.rows[0]["scope"] == "book"
    assert page.rows[0]["id"] == "179873"


def test_edition_override_is_not_foreign_author():
    # edition-строка с override имени — тот же автор (та же запись каталога),
    # а не соавтор: эскалации multi быть не должно даже когда книжной строки
    # нет и каноническое имя видно только в скобках
    page = FakePage(
        [{"id": "179873", "scope": "edition", "name": "Н.С. Гумилев (Николай Гумилёв)"}],
        catalog={"Николай Гумилёв": "179873"},
    )
    r = editor_no_init().replace_work_author(page, 555, "Николай Гумилёв")
    assert r["status"] != "multi"


def test_new_work_with_empty_edition_name_is_cleaned_not_multi():
    # живая разметка нового произведения 1018956805 (28.12.2026): сервер сам
    # добавляет запись с пустым именем на языке издания — «(Николай Гумилёв)»
    page = FakePage([
        {"id": "179873", "scope": "book", "name": "Николай Гумилёв"},
        {"id": "179873", "scope": "edition", "name": "(Николай Гумилёв)"},
    ])
    r = editor_no_init().replace_work_author(page, 1018956805, "Николай Гумилёв")
    assert r["status"] == "cleaned"
    assert r["old"] == ""
    assert [x["scope"] for x in page.rows] == ["book"]


def test_foreign_author_is_named_in_detail():
    page = FakePage([
        {"id": "179873", "scope": "book", "name": "Николай Гумилёв"},
        {"id": "500", "scope": "book", "name": "Анна Ахматова"},
    ])
    r = editor_no_init().replace_work_author(page, 555, "Николай Гумилёв")
    assert "Анна Ахматова" in r["detail"] and "Гумилёв" not in r["detail"]


def test_transliterated_surname_is_not_foreign():
    page = FakePage(
        [{"id": "900", "scope": "book", "name": "Рей Бредбери"}],
        catalog={"Рэй Брэдбери": "15152"},
    )
    r = editor_no_init().replace_work_author(page, 555, "Рэй Брэдбери")
    assert r["status"] == "replaced"
    assert r["old"] == "Рей Бредбери"
