"""Offline tests доменного аудита самосогласованности серии."""

import pytest

from livelib_compare.domain.series_audit import audit_series_index, audit_summary_lines

pytestmark = pytest.mark.offline


def _card(edition, number=None, isbn="", year="2001", publisher="Пример", title="Книга"):
    return {
        "edition_id": edition,
        "number": number,
        "isbn": isbn,
        "year": year,
        "publisher": publisher,
        "title": title,
    }


def test_ideal_series_no_anomalies():
    cards = [_card(str(100 + i), number=i, isbn=f"isbn-{i}") for i in range(1, 6)]
    report = audit_series_index(cards, declared_count=5)
    assert report["counter_diff"] == 0
    assert report["numbering"]["gaps"] == []
    assert report["numbering"]["duplicate_numbers"] == {}
    assert report["numbering"]["without_number"] == 0
    assert report["publishers"]["foreign"] == []
    lines = audit_summary_lines(report)
    assert any("сходится" in l for l in lines)
    assert any("непрерывна" in l for l in lines)


def test_counter_mismatch_detected():
    """Кейс 267/256: заявлено больше, чем собрано."""
    cards = [_card(str(i), number=i) for i in range(1, 257)]
    report = audit_series_index(cards, declared_count=267)
    assert report["counter_diff"] == 11
    lines = audit_summary_lines(report)
    assert any("расхождение" in l for l in lines)


def test_numbering_gaps_and_duplicates():
    cards = [
        _card("1", number=1),
        _card("2", number=2),
        _card("3", number=2),   # дубликат номера
        _card("4", number=5),   # пропуски 3 и 4
        _card("5", number=None),  # без номера
    ]
    report = audit_series_index(cards)
    num = report["numbering"]
    assert num["gaps"] == [3, 4]
    assert num["duplicate_numbers"] == {2: ["2", "3"]}
    assert num["without_number"] == 1
    assert num["without_number_editions"] == ["5"]
    assert num["max_number"] == 5


def test_foreign_publishers_and_duplicates():
    cards = [
        _card("1", number=1, publisher="Основное"),
        _card("2", number=2, publisher="Основное"),
        _card("3", number=3, publisher="Чужое", title="Инородная"),
        _card("3", number=4, publisher="Основное"),  # дубликат edition_id
        _card("4", number=5, isbn="x", publisher="Основное"),
        _card("5", number=6, isbn="x", publisher="Основное"),  # дубликат ISBN
    ]
    report = audit_series_index(cards)
    pub = report["publishers"]
    assert pub["majority"] == "Основное"
    assert len(pub["foreign"]) == 1
    assert pub["foreign"][0]["edition_id"] == "3"
    assert pub["duplicate_editions"] == {"3": 2}
    assert pub["duplicate_isbns"] == {"x": 2}


def test_missing_isbn_year():
    cards = [
        _card("1", number=1, isbn="", year="2001"),
        _card("2", number=2, isbn="x", year=""),
    ]
    report = audit_series_index(cards)
    assert report["missing"]["no_isbn"] == ["1"]
    assert report["missing"]["no_year"] == ["2"]


def test_empty_input():
    report = audit_series_index([], declared_count=10)
    assert report["actual_count"] == 0
    assert report["counter_diff"] == 10
    assert audit_summary_lines(report)  # не падает


def test_publisher_variants_clustered():
    """Варианты набора одного издательства сливаются в кластер с каноническим написанием."""
    cards = [
        _card("1", number=1, publisher="Мастацкая літаратура"),
        _card("2", number=2, publisher="Мастацкая лiтаратура"),  # латинская i
        _card("3", number=3, publisher="Мастацкая літаратура."),  # точка в конце
        _card("4", number=4, publisher="Звязда"),
    ]
    report = audit_series_index(cards, declared_count=4)
    variants = report["publishers"]["variants"]
    assert len(variants) == 1
    v = variants[0]
    assert v["canonical"] == "Мастацкая літаратура"
    assert sorted(v["noncanonical_editions"]) == ["2", "3"]
    lines = audit_summary_lines(report)
    assert any("записано по-разному" in l for l in lines)


def test_publisher_joint_imprint_not_a_variant():
    """Совместный импринт («X,Вигма») — не опечатка, а другое издательство."""
    cards = [
        _card("1", number=1, publisher="Мастацкая літаратура"),
        _card("2", number=2, publisher="Мастацкая літаратура,Вигма"),
    ]
    report = audit_series_index(cards, declared_count=2)
    assert report["publishers"]["variants"] == []


def test_publisher_clean_series_no_variants():
    cards = [_card(str(i), number=i, publisher="Беларусь") for i in range(1, 4)]
    report = audit_series_index(cards, declared_count=3)
    assert report["publishers"]["variants"] == []
