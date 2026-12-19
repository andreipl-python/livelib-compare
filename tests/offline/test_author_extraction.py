"""Offline-тесты извлечения авторов книги и fallback-логики фильтра скоринга.

Регрессия по багу многовторых сборников: авторы извлекались из первой
/author/ ссылки всей страницы (включая рекомендации), а для сборников
с несколькими авторами единственная фамилия использовалась как фильтр
для произведений всех соавторов.
"""

import queue

import pytest

from livelib_compare.infrastructure.content_editor_live import ContentEditor

pytestmark = pytest.mark.offline


class FakePage:
    def __init__(self, html):
        self._html = html

    def content(self):
        return self._html


def make_editor(html):
    editor = ContentEditor("https://www.livelib.ru/book/1-x", queue.Queue(), None)
    editor.page = FakePage(html)
    return editor


BOOK_HEADER = """
<html><body>
<div class="bc-header">
  <div class="bc-header__book-author">
    {author_links}
  </div>
</div>
<article class="bc-selections">
  <a href="/author/999999-postоронний-avtor">Посторонний Автор</a>
  <a href="/author/888888-rekomenduemyj-pisatel">Рекомендуемый Писатель</a>
</article>
</body></html>
"""

SINGLE_AUTHOR = BOOK_HEADER.format(
    author_links='<a class="bc-header__book-author-link" href="/author/100-nekrasov">Н. А. Некрасов</a>'
)

MULTI_AUTHOR = BOOK_HEADER.format(
    author_links="""
    <a class="bc-header__book-author-link" href="/author/1-dragunskij">Виктор Драгунский</a>
    <a class="bc-header__book-author-link" href="/author/2-gajdar">Аркадий Гайдар</a>
    <a class="bc-header__book-author-link" href="/author/3-gorkij">Максим Горький</a>
    """
)

NO_AUTHOR = BOOK_HEADER.format(author_links="")


def test_single_author_extracted_and_used_as_fallback():
    editor = make_editor(SINGLE_AUTHOR)
    editor._extract_author()

    assert editor.author_surname == "Некрасов"
    assert editor.page_authors == ["Н. А. Некрасов"]
    # fallback: item без автора → автор книги
    assert editor.get_filter_author("") == "Некрасов"


def test_multi_author_all_collected_but_no_fallback_filter():
    editor = make_editor(MULTI_AUTHOR)
    editor._extract_author()

    assert len(editor.page_authors) == 3
    assert "Аркадий Гайдар" in editor.page_authors
    # ключевое: item без явного автора НЕ получает фамилию одного из соавторов —
    # иначе произведения остальных соавторов проигрывали бы в скоринге
    assert editor.get_filter_author("") == ""


def test_multi_author_item_author_still_wins():
    editor = make_editor(MULTI_AUTHOR)
    editor._extract_author()

    # явный автор произведения используется независимо от числа соавторов книги
    assert editor.get_filter_author("Юрий Казаков") == "Казаков"


def test_noise_authors_outside_header_ignored():
    """Безавторная книга: /author/ ссылки рекомендаций не должны попадать в фильтр."""
    editor = make_editor(NO_AUTHOR)
    editor._extract_author()

    assert editor.author_surname == ""
    assert editor.page_authors == []
    assert editor.get_filter_author("") == ""


def test_single_author_item_matching_surname_uses_page_author():
    editor = make_editor(SINGLE_AUTHOR)
    editor._extract_author()

    # фамилия item совпадает с автором книги → полная форма автора книги
    assert editor.get_filter_author("Николай Некрасов") == "Некрасов"
    # другой автор item → его фамилия
    assert editor.get_filter_author("Иван Тургенев") == "Тургенев"
