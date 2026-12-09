"""DTO для персонального дашборда работы команды над проектом."""

from __future__ import annotations

from typing import Any

from django.utils import timezone

from workflow.dto.common import serialize_workflow_author
from workflow.models import (
    ProjectStageSet,
    ProjectStageSetItem,
    ProjectTask,
    ProjectTaskSubtask,
)


class ProjectDashboardSubtaskDTO:
    """Компактное представление подзадачи в блоке «Мои задачи» дашборда."""

    def __init__(
        self,
        subtask: ProjectTaskSubtask,
        *,
        can_toggle_completed: bool,
    ) -> None:
        self.id = subtask.pk
        self.text = subtask.text
        self.is_completed = subtask.is_completed
        self.is_required = subtask.is_required
        self.completed_by = (
            serialize_workflow_author(subtask.completed_by)
            if subtask.completed_by_id is not None and subtask.completed_by is not None
            else None
        )
        self.completed_at = (
            timezone.localtime(subtask.completed_at).isoformat()
            if subtask.completed_at is not None
            else None
        )
        self.can_toggle_completed = can_toggle_completed

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "isCompleted": self.is_completed,
            "isRequired": self.is_required,
            "completed_by": self.completed_by,
            "completed_at": self.completed_at,
            "can_toggle_completed": self.can_toggle_completed,
        }


class ProjectDashboardTaskDTO:
    """Карточка задачи в блоке «Мои задачи» дашборда (без description)."""

    def __init__(
        self,
        task: ProjectTask,
        *,
        assignee_ids: list[int],
        activity_area_ids: list[int],
        comments_count: int,
        artifacts_count: int,
        subtasks: list[ProjectDashboardSubtaskDTO],
    ) -> None:
        self.id = task.pk
        self.stage_id = task.stage_id
        self.stage_title = task.stage.title
        self.status_id = task.status_id
        self.created_by_id = task.created_by_id
        self.title = task.title
        self.start_date = task.start_date.isoformat() if task.start_date else None
        self.due_date = task.due_date.isoformat() if task.due_date else None
        self.is_required = task.is_required
        self.assignee_ids = assignee_ids
        self.activity_area_ids = activity_area_ids
        self.comments_count = comments_count
        self.artifacts_count = artifacts_count
        self.subtasks = subtasks
        self.subtasks_count = len(subtasks)
        self.completed_subtasks_count = sum(
            1 for subtask in subtasks if subtask.is_completed
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "stage_id": self.stage_id,
            "stage_title": self.stage_title,
            "status_id": self.status_id,
            "created_by_id": self.created_by_id,
            "title": self.title,
            "start_date": self.start_date,
            "due_date": self.due_date,
            "isRequired": self.is_required,
            "assignee_ids": self.assignee_ids,
            "activity_area_ids": self.activity_area_ids,
            "comments_count": self.comments_count,
            "artifacts_count": self.artifacts_count,
            "subtasks_count": self.subtasks_count,
            "completed_subtasks_count": self.completed_subtasks_count,
            "subtasks": [subtask.to_dict() for subtask in self.subtasks],
        }


class ProjectDashboardTeamProgressDTO:
    """Общий прогресс выполнения задач команды по этапам набора."""

    def __init__(
        self,
        *,
        total_tasks: int,
        completed_tasks: int,
        progress_percent: int,
    ) -> None:
        self.total_tasks = total_tasks
        self.completed_tasks = completed_tasks
        self.progress_percent = progress_percent

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_tasks": self.total_tasks,
            "completed_tasks": self.completed_tasks,
            "progress_percent": self.progress_percent,
        }


class ProjectDashboardStageProgressDTO:
    """Прогресс выполнения задач команды по конкретному этапу."""

    def __init__(
        self,
        item: ProjectStageSetItem,
        *,
        total_tasks: int,
        completed_tasks: int,
        progress_percent: int,
    ) -> None:
        self.id = item.stage_id
        self.title = item.stage.title
        self.position = item.position
        self.total_tasks = total_tasks
        self.completed_tasks = completed_tasks
        self.progress_percent = progress_percent

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "position": self.position,
            "total_tasks": self.total_tasks,
            "completed_tasks": self.completed_tasks,
            "progress_percent": self.progress_percent,
        }


class ProjectDashboardDTO:
    """Ответ эндпоинта дашборда работы команды над проектом."""

    def __init__(
        self,
        *,
        team_semester_id: int,
        stage_set: ProjectStageSet | None,
        my_tasks: list[ProjectDashboardTaskDTO],
        team_progress: ProjectDashboardTeamProgressDTO,
        stages_progress: list[ProjectDashboardStageProgressDTO],
    ) -> None:
        self.team_semester_id = team_semester_id
        self.stage_set = (
            {"id": stage_set.pk, "title": stage_set.title}
            if stage_set is not None
            else None
        )
        self.my_tasks = my_tasks
        self.team_progress = team_progress
        self.stages_progress = stages_progress

    def to_dict(self) -> dict[str, Any]:
        return {
            "team_semester_id": self.team_semester_id,
            "stage_set": self.stage_set,
            "my_tasks": [task.to_dict() for task in self.my_tasks],
            "team_progress": self.team_progress.to_dict(),
            "stages_progress": [stage.to_dict() for stage in self.stages_progress],
        }
