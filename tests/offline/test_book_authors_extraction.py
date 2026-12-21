"""Тесты извлечения авторов книги: новая вёрстка Next.js + legacy + inheritance."""
import sys

import pytest

sys.path.insert(0, 'Base')

from livelib_compare.infrastructure.work_search_http import parse_book_authors_html

pytestmark = pytest.mark.offline


NEW_MARKUP = '''
<html><body>
<div class="_1vP3eG_BookPageLayout">
  <nav><ol class="czdXTq_BreadcrumbsList">
    <li><a class="czdXTq_BreadcrumbsLink" href="/author/352841-kuzma-chornyj">
      <span>Кузьма Чорны</span></a></li>
  </ol></nav>
  <h1>Зборнік твораў</h1>
  <a href="https://www.livelib.ru/author/352841-kuzma-chornyj" tabindex="0"
     class="_aJAQa_BookAuthorLink">Кузьма Чорны</a>
</div>
<div class="recommendations">
  <a href="/author/111-other">Посторонний Автор</a>
  <a href="/author/222-other2">Ещё Один</a>
</div>
</body></html>
'''

LEGACY_MARKUP = '''
<html><body>
<div class="bc-header">
  <a href="/author/123-lev-kassil">Лев Кассиль</a>
</div>
<div class="bc-body">
  <a href="/author/999-noise">Шум Рекомендаций</a>
</div>
</body></html>
'''

MULTI_AUTHOR_NEW = '''
<html><body>
<a class="_xYz_BookAuthorLink" href="/author/1-aaa">Первый Автор</a>
<a class="_xYz_BookAuthorLink" href="/author/2-bbb">Второй Автор</a>
</body></html>
'''


def test_new_markup_single_author():
    """Новая вёрстка: автор из BookAuthorLink, breadcrumbs и рекомендации не попадают."""
    assert parse_book_authors_html(NEW_MARKUP) == ["Кузьма Чорны"]


def test_new_markup_multi_author():
    """Несколько BookAuthorLink — все авторы по порядку."""
    assert parse_book_authors_html(MULTI_AUTHOR_NEW) == ["Первый Автор", "Второй Автор"]


def test_legacy_markup_bc_header():
    """Legacy вёрстка: только .bc-header, шум рекомендаций отсечён."""
    assert parse_book_authors_html(LEGACY_MARKUP) == ["Лев Кассиль"]


def test_empty_and_garbage():
    assert parse_book_authors_html("") == []
    assert parse_book_authors_html("<html><body>nothing</body></html>") == []


def test_hash_prefix_independence():
    """Хеш-префикс CSS-модуля меняется между деплоями — матч по суффиксу."""
    html = '<a class="_qWeRtY_BookAuthorLink" href="/author/1-x">Имя Автора</a>'
    assert parse_book_authors_html(html) == ["Имя Автора"]
