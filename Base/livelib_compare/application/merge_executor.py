"""Execution layer для merge actions (LLC-050).

Executor отделён от planning: получает готовый `MergePlan` и исполняет его
механически — без бизнес-решений. Каждое destructive action протоколируется,
cancellation проверяется перед каждым действием, post-action verification
фиксирует фактический результат.

LiveLib не атомарен: частичное выполнение возможно. Report явно отражает,
какие irreversible действия уже совершены — это основа recovery/отчётности.
"""

from dataclasses import dataclass, field
from enum import Enum

from livelib_compare.domain.content import MergeActionType


class ExecutionStatus(Enum):
    """Исход исполнения одного действия плана."""

    EXECUTED = "executed"
    SKIPPED = "skipped"  # keep/no-op — ничего не требовалось
    FAILED = "failed"  # primitive завершился ошибкой
    VERIFICATION_FAILED = "verification_failed"  # выполнен, но не подтверждён чтением
    CANCELLED = "cancelled"  # не выполнялся из-за отмены
    BLOCKED_UNCERTAIN = "blocked_uncertain"  # uncertain destructive без подтверждения
    UNRESOLVED = "unresolved"  # в плане нет данных для механического исполнения


# destructive типы: после них состояние сайта необратимо изменено
DESTRUCTIVE_TYPES = frozenset(
    {MergeActionType.DELETE, MergeActionType.REPLACE, MergeActionType.UPDATE_IN_PLACE}
)


@dataclass
class ActionRecord:
    """Протокол исполнения одного действия."""

    action: object
    status: ExecutionStatus
    detail: str = ""
    irreversible: bool = False
    error: str = ""

    def to_dict(self):
        return {
            "action": self.action.action.value,
            "status": self.status.value,
            "detail": self.detail,
            "irreversible": self.irreversible,
            "error": self.error,
            "content_id": self.action.row.content_id if self.action.row else None,
            "reason": self.action.reason,
        }


@dataclass
class MergeExecutionReport:
    """Итог исполнения плана: per-action records + recovery information."""

    policy: str
    records: list = field(default_factory=list)
    cancelled: bool = False

    @property
    def completed_destructive(self):
        """Irreversible изменения, уже совершённые на сайте (для recovery).

        Включает FAILED records с irreversible=True: partial execution
        (например replace, где delete совершён, а add упал) — состояние
        сайта уже необратимо изменено, и recovery обязан это учитывать.
        """
        return [
            r
            for r in self.records
            if r.irreversible
            and r.status
            in (ExecutionStatus.EXECUTED, ExecutionStatus.VERIFICATION_FAILED, ExecutionStatus.FAILED)
        ]

    @property
    def failed(self):
        return [
            r
            for r in self.records
            if r.status in (ExecutionStatus.FAILED, ExecutionStatus.VERIFICATION_FAILED)
        ]

    @property
    def blocked(self):
        return [r for r in self.records if r.status is ExecutionStatus.BLOCKED_UNCERTAIN]

    def to_dict(self):
        return {
            "policy": self.policy,
            "atomic": False,  # LiveLib не поддерживает атомарность — явно
            "cancelled": self.cancelled,
            "records": [r.to_dict() for r in self.records],
            "summary": {
                "executed": sum(1 for r in self.records if r.status is ExecutionStatus.EXECUTED),
                "skipped": sum(1 for r in self.records if r.status is ExecutionStatus.SKIPPED),
                "failed": len(self.failed),
                "cancelled": sum(1 for r in self.records if r.status is ExecutionStatus.CANCELLED),
                "blocked_uncertain": len(self.blocked),
                "irreversible_completed": len(self.completed_destructive),
            },
        }


class MergeExecutionError(Exception):
    """Executor отклонил план: исполнение вне контракта невозможно."""


class MergeExecutor:
    """Механический исполнитель MergePlan через port primitives.

    Port — structural interface (ContentEditor или fake в tests):
      - delete_row(content_id) -> bool
      - add_item(item, work_id="") -> bool
      - update_pages_in_place(content_id, pages) -> bool
      - reorder(ordered_content_ids) -> bool
      - read_current_cids() -> list of content_id strings

    Executor НЕ принимает бизнес-решений: не ищет, не скорит, не выбирает
    matches, не выполняет действий, которых нет в плане.
    """

    def __init__(self, port, log_queue, cancel_event):
        self._port = port
        self._log = log_queue
        self._cancel = cancel_event

    def execute(self, plan, confirm_uncertain=False):
        """Исполнить план. uncertain destructive действия исполняются только
        при confirm_uncertain=True (явное подтверждение пользователя)."""
        report = MergeExecutionReport(policy=plan.policy)
        if not plan.actions:
            return report

        remaining = list(plan.actions)
        for action in plan.actions:
            remaining.pop(0)

            # checkpoint: cancellation перед каждым действием
            if self._cancel.is_set():
                report.cancelled = True
                report.records.append(
                    ActionRecord(
                        action=action,
                        status=ExecutionStatus.CANCELLED,
                        detail="отменено пользователем до начала действия",
                    )
                )
                # все оставшиеся тоже cancelled — explicit протокол
                for rest in remaining:
                    report.records.append(
                        ActionRecord(
                            action=rest,
                            status=ExecutionStatus.CANCELLED,
                            detail="отменено пользователем",
                        )
                    )
                self._log.put("[!] Исполнение плана отменено пользователем")
                break

            record = self._execute_one(action, confirm_uncertain)
            report.records.append(record)

        return report

    # ── internal ──

    def _execute_one(self, action, confirm_uncertain):
        atype = action.action
        destructive = atype in DESTRUCTIVE_TYPES

        # uncertainty gate: destructive uncertain требует явного подтверждения
        if destructive and action.uncertain and not confirm_uncertain:
            return ActionRecord(
                action=action,
                status=ExecutionStatus.BLOCKED_UNCERTAIN,
                detail="uncertain destructive действие без подтверждения не исполняется",
            )

        if atype is MergeActionType.KEEP:
            return ActionRecord(action=action, status=ExecutionStatus.SKIPPED, detail="keep")
        if atype is MergeActionType.DELETE:
            return self._execute_delete(action)
        if atype is MergeActionType.ADD:
            return self._execute_add(action)
        if atype is MergeActionType.REPLACE:
            return self._execute_replace(action)
        if atype is MergeActionType.UPDATE_IN_PLACE:
            return self._execute_update_in_place(action)
        if atype is MergeActionType.REORDER:
            return self._execute_reorder(action)
        raise MergeExecutionError(f"неизвестный тип действия: {atype}")

    def _execute_delete(self, action):
        if action.row is None or not action.row.content_id:
            return ActionRecord(
                action=action,
                status=ExecutionStatus.UNRESOLVED,
                detail="delete без content_id невозможен механически",
            )
        cid = action.row.content_id
        try:
            ok = self._port.delete_row(cid)
        except Exception as exc:
            return ActionRecord(action=action, status=ExecutionStatus.FAILED, error=str(exc))
        if not ok:
            return ActionRecord(
                action=action, status=ExecutionStatus.FAILED, detail="delete_row вернул False"
            )
        # post-action verification: строка должна исчезнуть
        verified = self._verify_absent(cid)
        status = ExecutionStatus.EXECUTED if verified else ExecutionStatus.VERIFICATION_FAILED
        return ActionRecord(
            action=action,
            status=status,
            irreversible=True,
            detail=f"delete cid={cid}" + ("" if verified else " (не подтверждено чтением)"),
        )

    def _execute_add(self, action):
        if action.item is None:
            return ActionRecord(
                action=action,
                status=ExecutionStatus.UNRESOLVED,
                detail="add без item невозможен механически",
            )
        work_id = getattr(action.item, "work_id", "") or ""
        try:
            ok = self._port.add_item(action.item, work_id=work_id)
        except Exception as exc:
            return ActionRecord(action=action, status=ExecutionStatus.FAILED, error=str(exc))
        if not ok:
            return ActionRecord(
                action=action, status=ExecutionStatus.FAILED, detail="add_item вернул False"
            )
        return ActionRecord(
            action=action,
            status=ExecutionStatus.EXECUTED,
            irreversible=True,
            detail=f"add «{getattr(action.item, 'search_title', '')[:60]}»",
        )

    def _execute_replace(self, action):
        """REPLACE по текущей стратегии = delete + re-add (POLICY_MATRIX Q7)."""
        delete_record = self._execute_delete(
            type(action)(action=MergeActionType.DELETE, row=action.row, reason=action.reason)
        )
        if delete_record.status is not ExecutionStatus.EXECUTED:
            delete_record.action = action  # протоколируем в терминах исходного действия
            delete_record.detail = "replace: delete-фаза — " + delete_record.detail
            return delete_record

        add_record = self._execute_add(
            type(action)(action=MergeActionType.ADD, item=action.item, reason=action.reason)
        )
        add_record.action = action
        if add_record.status is ExecutionStatus.EXECUTED:
            add_record.detail = "replace: delete+add выполнен"
        else:
            # delete уже необратимо совершён — partial execution явно в отчёте
            add_record.irreversible = True
            add_record.detail = "replace: delete выполнен, add — " + (
                add_record.detail or add_record.error
            )
        return add_record

    def _execute_update_in_place(self, action):
        if action.row is None or not action.row.content_id:
            return ActionRecord(
                action=action,
                status=ExecutionStatus.UNRESOLVED,
                detail="update_in_place без content_id невозможен",
            )
        pages = getattr(action.item, "pages", "") if action.item else ""
        try:
            ok = self._port.update_pages_in_place(action.row.content_id, pages)
        except Exception as exc:
            return ActionRecord(action=action, status=ExecutionStatus.FAILED, error=str(exc))
        if not ok:
            return ActionRecord(
                action=action,
                status=ExecutionStatus.FAILED,
                detail="update_pages_in_place вернул False",
            )
        return ActionRecord(
            action=action,
            status=ExecutionStatus.EXECUTED,
            irreversible=True,
            detail=f"update pages cid={action.row.content_id}",
        )

    def _execute_reorder(self, action):
        target = action.target_position
        ordered = target if isinstance(target, (list, tuple)) else None
        if not ordered:
            return ActionRecord(
                action=action,
                status=ExecutionStatus.UNRESOLVED,
                detail="reorder без ordered content_ids невозможен механически",
            )
        try:
            ok = self._port.reorder(list(ordered))
        except Exception as exc:
            return ActionRecord(action=action, status=ExecutionStatus.FAILED, error=str(exc))
        if not ok:
            return ActionRecord(
                action=action, status=ExecutionStatus.FAILED, detail="reorder вернул False"
            )
        # verification: фактический порядок совпадает с запрошенным
        verified = self._verify_order(list(ordered))
        status = ExecutionStatus.EXECUTED if verified else ExecutionStatus.VERIFICATION_FAILED
        return ActionRecord(
            action=action,
            status=status,
            irreversible=True,
            detail="reorder" + ("" if verified else " (порядок не подтверждён чтением)"),
        )

    # ── verification ──

    def _verify_absent(self, content_id):
        try:
            return str(content_id) not in [str(c) for c in self._port.read_current_cids()]
        except Exception:
            return False

    def _verify_order(self, ordered):
        try:
            current = [str(c) for c in self._port.read_current_cids()]
            wanted = [str(c) for c in ordered]
            # порядок подтверждён, если wanted — подпоследовательность current
            # в том же порядке (новые/удалённые строки могут отличаться)
            it = iter(current)
            return all(any(c == w for c in it) for w in wanted) if wanted else True
        except Exception:
            return False
