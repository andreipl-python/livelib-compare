"""
Text processing: content normalization, scoring, fuzzy surname matching, morphology.

Compatibility facade: реализации перенесены в domain layer
(`livelib_compare.domain.scoring` / `livelib_compare.domain.normalization`),
модуль сохраняет прежний import surface для legacy callers (LLC-035).
"""

from livelib_compare.domain.normalization import normalize_content_list
from livelib_compare.domain.scoring import (
    _get_morph,
    _normalize_for_compare,
    _single_surname_match,
    fuzzy_surname_match,
    score_content_option,
    score_content_option_detailed,
    surname_to_nominative,
)

__all__ = [
    "normalize_content_list",
    "score_content_option",
    "score_content_option_detailed",
    "surname_to_nominative",
    "fuzzy_surname_match",
    "_get_morph",
    "_normalize_for_compare",
    "_single_surname_match",
]
