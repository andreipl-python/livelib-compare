# -*- coding: utf-8 -*-
"""ISBN: валидация, конверсия форм, приоритет в контуре импорта."""
import sys
import os

import pytest

pytestmark = pytest.mark.offline

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Base"))

from livelib_compare.domain.isbn import (
    normalize, valid_checksum, to_isbn10, to_isbn13, both_forms,
)


class TestNormalize:
    def test_strips_hyphens(self):
        assert normalize("5-17-016267-7") == "5170162677"

    def test_x_uppercased(self):
        assert normalize("0-8044-2957-x") == "080442957X"

    def test_garbage_empty(self):
        assert normalize("нет isbn") == ""
        assert normalize("12345") == ""


class TestChecksum:
    def test_valid_isbn10(self):
        assert valid_checksum("5-17-016267-7") is True

    def test_valid_isbn13(self):
        assert valid_checksum("978-5-17-016267-3") is True

    def test_typo_detected(self):
        assert valid_checksum("5-17-016267-8") is False
        assert valid_checksum("978-5-17-016267-4") is False


class TestConversion:
    def test_10_to_13(self):
        assert to_isbn13("5170162677") == "9785170162673"

    def test_13_to_10(self):
        assert to_isbn10("9785170162673") == "5170162677"

    def test_roundtrip(self):
        assert to_isbn10(to_isbn13("5170162677")) == "5170162677"

    def test_both_forms(self):
        forms = both_forms("5-17-016267-7")
        assert forms == ["5170162677", "9785170162673"]

    def test_979_no_isbn10(self):
        # 979-префикс неконвертируем в 10 — возвращается сам 13
        assert to_isbn10("9791234567896") == "9791234567896"
