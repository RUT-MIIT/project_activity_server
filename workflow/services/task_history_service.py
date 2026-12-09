"""Сервис чтения истории изменений задачи."""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet

from workflow.constants import (
    TEAM_ACTIVITY_DEFAULT_PAGE_SIZE,
    TEAM_ACTIVITY_MAX_PAGE_SIZE,
)
from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.domain.task_access import can_view_project_task
from workflow.models import ProjectTaskEvent
from workflow.repositories.task_repository import WorkflowTaskRepository

_MAX_BIGINT = 2**63 - 1


class ProjectTaskHistoryService:
    """Оркестрация доступа и получения истории событий задачи и активности команды."""

    def __init__(self, *, task_repo: WorkflowTaskRepository | None = None) -> None:
        self.task_repo = task_repo or WorkflowTaskRepository()

    def _parse_int_param(
        self,
        raw_value: Any,
        *,
        field_name: str,
        min_value: int,
        max_value: int,
        error_msg: str,
    ) -> int:
        if isinstance(raw_value, bool):
            raise WorkflowValidationError({field_name: error_msg})
        if isinstance(raw_value, int):
            parsed = raw_value
        elif isinstance(raw_value, str):
            stripped = raw_value.strip()
            try:
                parsed = int(stripped)
            except ValueError as exc:
                raise WorkflowValidationError({field_name: error_msg}) from exc
        else:
            raise WorkflowValidationError({field_name: error_msg})

        if not (min_value <= parsed <= max_value):
            raise WorkflowValidationError({field_name: error_msg})
        return parsed

    def _normalize_optional_kind(self, raw_kind: Any) -> str | None:
        if raw_kind is None:
            return None
        if not isinstance(raw_kind, str):
            raise WorkflowValidationError(
                {"kind": "Укажите допустимый тип события."}
            )
        stripped = raw_kind.strip()
        if not stripped:
            return None
        if stripped not in ProjectTaskEvent.Kind.values:
            raise WorkflowValidationError(
                {"kind": "Укажите допустимый тип события."}
            )
        return stripped

    def _normalize_optional_actor_id(self, raw_actor_id: Any) -> int | None:
        if raw_actor_id is None:
            return None
        if isinstance(raw_actor_id, str) and not raw_actor_id.strip():
            return None
        return self._parse_int_param(
            raw_actor_id,
            field_name="actor_id",
            min_value=1,
            max_value=_MAX_BIGINT,
            error_msg="Укажите корректный идентификатор пользователя.",
        )

    def normalize_page_size(self, raw_page_size: Any) -> int:
        if raw_page_size is None:
            return TEAM_ACTIVITY_DEFAULT_PAGE_SIZE
        if isinstance(raw_page_size, str) and not raw_page_size.strip():
            return TEAM_ACTIVITY_DEFAULT_PAGE_SIZE
        return self._parse_int_param(
            raw_page_size,
            field_name="page_size",
            min_value=1,
            max_value=TEAM_ACTIVITY_MAX_PAGE_SIZE,
            error_msg=f"Укажите целое число от 1 до {TEAM_ACTIVITY_MAX_PAGE_SIZE}.",
        )

    def get_task_history_queryset(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
    ) -> QuerySet[ProjectTaskEvent]:
        task = self.task_repo.get_task_with_team_semester(task_id, team_semester_id)
        if task is None:
            raise WorkflowNotFoundError("Задача не найдена.")
        if not can_view_project_task(actor, task.team_semester):
            raise WorkflowPermissionError("Нет доступа к истории этой задачи.")
        return self.task_repo.get_task_events_queryset(task.pk)

    def get_team_activity_queryset(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        actor_id: Any = None,
        kind: Any = None,
    ) -> QuerySet[ProjectTaskEvent]:
        team_semester = self.task_repo.get_team_semester_for_activity(team_semester_id)
        if team_semester is None:
            raise WorkflowNotFoundError("Команда в семестре не найдена.")
        if not can_view_project_task(actor, team_semester):
            raise WorkflowPermissionError("Нет доступа к активности этой команды.")
        if team_semester.project_application_id is None:
            raise WorkflowValidationError(
                {"team_semester_id": "Команда ещё не записана на проект."}
            )
        normalized_kind = self._normalize_optional_kind(kind)
        normalized_actor_id = self._normalize_optional_actor_id(actor_id)
        return self.task_repo.get_team_events_queryset(
            team_semester.pk,
            actor_id=normalized_actor_id,
            kind=normalized_kind,
        )
