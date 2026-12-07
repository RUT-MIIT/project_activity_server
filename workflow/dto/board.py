"""DTO для облегчённой доски задач команды."""

from __future__ import annotations

from typing import Any

from workflow.models import ProjectStageSet, ProjectStageSetItem, ProjectTask


class ProjectBoardTaskDTO:
    """Облегчённое представление карточки задачи на доске (без description)."""

    def __init__(
        self,
        task: ProjectTask,
        *,
        assignee_ids: list[int],
        activity_area_ids: list[int],
        comments_count: int,
        artifacts_count: int,
        subtasks_count: int = 0,
        completed_subtasks_count: int = 0,
    ) -> None:
        self.id = task.pk
        self.stage_id = task.stage_id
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
        self.subtasks_count = subtasks_count
        self.completed_subtasks_count = completed_subtasks_count

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "stage_id": self.stage_id,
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
        }


class ProjectBoardStageDTO:
    """Столбец (этап) доски задач с карточками."""

    def __init__(
        self,
        item: ProjectStageSetItem,
        *,
        tasks: list[ProjectBoardTaskDTO],
    ) -> None:
        self.id = item.stage_id
        self.title = item.stage.title
        self.description = item.stage.description
        self.position = item.position
        self.tasks = tasks

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "position": self.position,
            "tasks": [task.to_dict() for task in self.tasks],
        }


class ProjectBoardDTO:
    """Ответ эндпоинта доски задач команды."""

    def __init__(
        self,
        *,
        team_semester_id: int,
        stage_set: ProjectStageSet | None,
        stages: list[ProjectBoardStageDTO],
        out_of_set_tasks: list[ProjectBoardTaskDTO],
    ) -> None:
        self.team_semester_id = team_semester_id
        self.stage_set = (
            {"id": stage_set.pk, "title": stage_set.title}
            if stage_set is not None
            else None
        )
        self.stages = stages
        self.out_of_set_tasks = out_of_set_tasks

    def to_dict(self) -> dict[str, Any]:
        return {
            "team_semester_id": self.team_semester_id,
            "stage_set": self.stage_set,
            "stages": [stage.to_dict() for stage in self.stages],
            "out_of_set_tasks": [task.to_dict() for task in self.out_of_set_tasks],
        }
