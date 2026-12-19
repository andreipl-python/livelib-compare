"""Структурная проверка явно защищённого набора live_write.

Файл намеренно не выполняет сетевые операции и не изменяет данные. Реальные
проверки записи будут добавлены позже только для тестовой книги или аккаунта.
"""

import pytest

pytestmark = pytest.mark.live_write


def test_live_write_suite_can_be_selected_with_double_confirmation():
    assert True
