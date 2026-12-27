"""Typed domain models содержания книг (LLC-034).

Чистый domain layer: только stdlib, без зависимостей от Flask/Playwright/browser.
Модели покрывают поля текущих dict-based contracts и подтверждённые в LLC-031
типы строк; адаптация legacy dicts происходит на границах через
`from_dict`/`to_dict` — ключи и значения legacy contract не изменяются.
"""

from dataclasses import asdict, dataclass, field
from enum import Enum


class ContentRowType(Enum):
    """Подтверждённые типы строк содержания (docs/EXISTING_CONTENT_ROW_SPEC.md).

    Platform values radio `content[is_section]`: 0 — существующее произведение,
    1 — не-произведение/раздел (separator), 2 — новое произведение,
    3 — hidden keep-current в edit mode (inferred).
    """

    LINKED_WORK = "linked_work"
    SECTION = "section"

    @property
    def is_section(self):
        """Legacy boolean contract: section <=> не linked work."""
        return self is ContentRowType.SECTION

    @classmethod
    def from_is_section(cls, is_section):
        return cls.SECTION if is_section else cls.LINKED_WORK


class PlatformTypeValue(Enum):
    """Numeric values `content[is_section]` — константы платформы LiveLib."""

    EXISTING_WORK = 0
    SECTION = 1
    NEW_WORK = 2
    KEEP_CURRENT = 3  # inferred, см. spec open question 2


@dataclass
class ExistingContentRow:
    """Строка существующего содержания в редакторе LiveLib.

    Подтверждённая структура: 4 ячейки, actions edit/delete, position —
    0-based индекс DOM order (в `/content/sort` позиции 1-based).
    `pages` пока не extractable из DOM (open question 1 спецификации) —
    поле присутствует для будущего использования, по умолчанию пустое.
    """

    content_id: str
    title: str
    row_type: ContentRowType = ContentRowType.LINKED_WORK
    work_id: str = ""
    position: int = 0
    pages: str = ""
    comments: str = ""
    # отображаемое в содержании имя автора — решает, нужна ли сверка
    # написания на странице setauthors (совпадает — сверять нечего)
    author: str = ""

    @property
    def is_section(self):
        """Legacy boolean view для совместимости с текущим merge/update кодом."""
        return self.row_type.is_section

    def to_dict(self):
        """Legacy dict contract текущего `read_existing_rows` плюс extras.

        Ключи content_id/work_id/title/is_section/position совпадают с
        существующим extraction; pages/comments/row_type — additive extras.
        """
        return {
            "content_id": self.content_id,
            "work_id": self.work_id,
            "title": self.title,
            "is_section": self.is_section,
            "position": self.position,
            "pages": self.pages,
            "comments": self.comments,
            "author": self.author,
            "row_type": self.row_type.value,
        }

    @classmethod
    def from_dict(cls, data):
        """Адаптация legacy extraction dict; tolerant к отсутствию extras."""
        return cls(
            content_id=str(data.get("content_id", "")),
            title=str(data.get("title", "")),
            row_type=ContentRowType.from_is_section(bool(data.get("is_section"))),
            work_id=str(data.get("work_id", "") or ""),
            position=int(data.get("position", 0) or 0),
            pages=str(data.get("pages", "") or ""),
            comments=str(data.get("comments", "") or ""),
            author=str(data.get("author", "") or ""),
        )


@dataclass
class ContentItem:
    """Source item желаемого содержания (из normalization/user input).

    Legacy flags (`is_work`, `is_text`, `_force_text`, `_premod_value`)
    сохраняются как passthrough — текущее поведение matching их игнорирует
    (см. POLICY_MATRIX open Q5), но данные не должны теряться на границах.
    """

    search_title: str
    is_separator: bool = False
    pages: str = ""
    work_id: str = ""
    flags: dict = field(default_factory=dict)

    def to_dict(self):
        data = {
            "search_title": self.search_title,
            "is_separator": self.is_separator,
            "pages": self.pages,
        }
        if self.work_id:
            data["work_id"] = self.work_id
        data.update(self.flags)
        return data

    @classmethod
    def from_legacy(cls, item):
        """Адаптация legacy source item: dict с dynamic fields или plain string."""
        if isinstance(item, str):
            return cls(search_title=item.strip())
        known = {"search_title", "is_separator", "pages", "work_id"}
        flags = {k: v for k, v in item.items() if k not in known}
        return cls(
            search_title=str(item.get("search_title", "")).strip(),
            is_separator=bool(item.get("is_separator", False)),
            pages=str(item.get("pages", "") or ""),
            work_id=str(item.get("work_id", "") or ""),
            flags=flags,
        )


@dataclass
class WorkSearchOption:
    """Опция результата поиска произведения (`/content/searchwork`).

    `value` — numeric work id строкой (platform contract `data-value`),
    "0" зарезервировано под non-work вариант и не является произведением.
    """

    value: str
    label: str = ""
    author: str = ""

    @property
    def is_work(self):
        return bool(self.value) and self.value != "0"

    def to_dict(self):
        return {"value": self.value, "label": self.label, "author": self.author}

    @classmethod
    def from_dict(cls, data):
        return cls(
            value=str(data.get("value", "")),
            label=str(data.get("label", "") or data.get("title", "") or ""),
            author=str(data.get("author", "") or ""),
        )


class MatchKind(Enum):
    """Способ сопоставления source item с existing row."""

    EXACT = "exact"
    SUBSTRING = "substring"
    PREFIX = "prefix"
    WORD_OVERLAP = "word_overlap"
    WORK_ID = "work_id"
    CROSS_TYPE_EXACT = "cross_type_exact"


@dataclass
class MatchCandidate:
    """Кандидат сопоставления source item ↔ existing row.

    `reason` — человекочитаемое объяснение, почему строки совпали (LLC-036).
    """

    row: ExistingContentRow
    kind: MatchKind
    same_type: bool = True
    score: float = 0.0
    reason: str = ""

    def to_dict(self):
        return {
            "content_id": self.row.content_id,
            "kind": self.kind.value,
            "same_type": self.same_type,
            "score": self.score,
            "reason": self.reason,
        }


class MergeActionType(Enum):
    """Действие merge/update над одной строкой или source item."""

    KEEP = "keep"
    REPLACE = "replace"  # текущая стратегия: delete + re-add (см. POLICY_MATRIX Q7)
    UPDATE_IN_PLACE = "update_in_place"  # возможно после решения Q7 (LLC-032)
    CONVERT = "convert"  # текстовая строка → произведение (delete текст + add work)
    ADD = "add"
    DELETE = "delete"
    REORDER = "reorder"


@dataclass
class MergeAction:
    """Одно решение политики: что делать с source item / existing row.

    `reason` — объяснение решения (LLC-037/038 объяснимый MergePlan);
    `confidence` — сила evidence underlying match (0 для add/delete);
    `uncertain` — True, если решение основано на low-confidence matching
    и требует пользовательского review перед destructive execution.
    """

    action: MergeActionType
    item: "ContentItem" = None
    row: "ExistingContentRow" = None
    target_position: int = None
    reason: str = ""
    confidence: float = 0.0
    uncertain: bool = False

    def to_dict(self):
        return {
            "action": self.action.value,
            "item": self.item.to_dict() if self.item else None,
            "content_id": self.row.content_id if self.row else None,
            "target_position": self.target_position,
            "reason": self.reason,
            "confidence": self.confidence,
            "uncertain": self.uncertain,
        }


@dataclass
class MergePlan:
    """Объяснимый план merge/update — pure planner output, ничего не исполняет.

    `policy` — имя политики ("smart_merge"/"update"); `actions` в порядке
    применения; `deferred` — решения, отложенные из-за uncertainty.
    """

    policy: str
    actions: list = field(default_factory=list)

    def by_type(self, action_type):
        return [a for a in self.actions if a.action is action_type]

    @property
    def uncertain_actions(self):
        return [a for a in self.actions if a.uncertain]

    @property
    def destructive_counts(self):
        """Counts потенциально destructive действий для preview/confirm UI.

        DELETE — irreversible; REPLACE — delete+re-add по текущей стратегии
        (до решения Q7), поэтому тоже считается destructive. Uncertain
        variants учитываются отдельно — они НЕ должны исполняться без review.
        """
        return {
            "delete": len(self.by_type(MergeActionType.DELETE)),
            "replace": len(self.by_type(MergeActionType.REPLACE)),
            "convert": len(self.by_type(MergeActionType.CONVERT)),
            "uncertain": len(self.uncertain_actions),
        }

    def to_dict(self):
        return {
            "policy": self.policy,
            "actions": [a.to_dict() for a in self.actions],
            "summary": {
                action_type.value: len(self.by_type(action_type))
                for action_type in MergeActionType
            },
            "destructive_counts": self.destructive_counts,
        }
