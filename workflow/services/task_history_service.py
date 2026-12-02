"""Сервис чтения истории изменений задачи."""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet

from workflow.domain.exceptions import WorkflowNotFoundError, WorkflowPermissionError
from workflow.domain.task_access import can_view_project_task
from workflow.models import ProjectTaskEvent
from workflow.repositories.task_repository import WorkflowTaskRepository


class ProjectTaskHistoryService:
    """Оркестрация доступа и получения истории событий задачи."""

    def __init__(self, *, task_repo: WorkflowTaskRepository | None = None) -> None:
        self.task_repo = task_repo or WorkflowTaskRepository()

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
