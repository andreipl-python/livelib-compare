"""Конвертация snapshot/content rows в update items (LLC-093).

Canonical production implementation — shared с live-write validation helpers.
Rows (legacy dicts с content_id/title/work_id/is_section/pages) становятся
items формата update pipeline; planner строит diff против текущего состояния
сайта — restore есть частный случай update.
"""


def rows_to_items(rows):
    """Items, соответствующие переданным rows — для restore/keep semantics.

    Separators передаются с полным dashed title для точного keep-matching
    (norm comparison не strip'ает em-dashes). Work rows сохраняют work_id —
    update pipeline привязывает произведение без повторного поиска.
    """
    items = []
    for r in rows:
        pages = r.get("pages", "") or ""
        title = r.get("title", "") or ""
        # separator и text row — один платформенный тип (is_section radio=1);
        # различимы только форматом названия: separators dashed «———…———».
        # Без различия text rows при re-add превращались бы в separators
        # (dash-wrapping в workflows).
        is_dashed = title.startswith("———") or title.startswith("---")
        if r.get("is_section") and is_dashed:
            items.append(
                {
                    "search_title": r["title"],
                    "title": r["title"],
                    "work_id": "",
                    "is_separator": True,
                    "is_text": False,
                    "author": "",
                    "translator": "",
                    "pages": pages,
                }
            )
        elif r.get("work_id"):
            items.append(
                {
                    "search_title": r["title"],
                    "title": r["title"],
                    "work_id": str(r["work_id"]),
                    "is_separator": False,
                    "is_text": False,
                    "author": "",
                    "translator": "",
                    "pages": pages,
                }
            )
        else:
            items.append(
                {
                    "search_title": r["title"],
                    "title": r["title"],
                    "work_id": "",
                    "is_separator": False,
                    "is_text": True,
                    "author": "",
                    "translator": "",
                    "pages": pages,
                }
            )
    return items
