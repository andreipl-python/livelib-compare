"""Compatibility facade (LLC-058) — временный, подлежит удалению.

Вся логика перенесена в целевые слои без изменения поведения:

- browser adapter: `livelib_compare.infrastructure.content_editor_live`
  (ContentEditor class, matching helpers);
- application workflows: `livelib_compare.application.content_workflows`
  (fill/update/copy/research/search/preview workers).

Этот модуль сохраняет старые import paths (`from content_editor import X`)
для постепенной миграции оставшихся consumers. Новый код обязан импортировать
из целевых модулей напрямую. Срок удаления: после миграции composition root
и test seams на целевые модули (этап 6-7 roadmap).
"""

from livelib_compare.infrastructure.content_editor_live import (  # noqa: F401
    ContentEditor,
    _clean_search_query,
    _normalize_title_for_match,
    _is_substr_match,
    _is_prefix_match,
    _word_overlap_match,
)
from livelib_compare.application.content_workflows import (  # noqa: F401
    run_content_filler,
    run_content_search,
    run_update_preview,
    run_update_content,
    run_load_content,
    run_copy_content,
    run_research_items,
    _smart_merge_content,
)
