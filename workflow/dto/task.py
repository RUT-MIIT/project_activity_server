"""DTO для задач проекта и истории их изменений."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from django.utils import timezone

from workflow.models import ProjectTask, ProjectTaskEvent


@dataclass(frozen=True)
class CreateProjectTaskInputDTO:
    """Входные данные для создания задачи проекта."""

    title: str
    description: str
    stage_id: int
    status_id: int
    activity_area_ids: list[int]
    assignee_ids: list[int] = field(default_factory=list)
    start_date: date | None = None
    due_date: date | None = None

    @classmethod
    def from_validated_data(cls, data: dict[str, Any]) -> CreateProjectTaskInputDTO:
        return cls(
            title=data["title"],
            description=data["description"],
            stage_id=data["stage_id"],
            status_id=data["status_id"],
            assignee_ids=list(data.get("assignee_ids") or []),
            activity_area_ids=list(data["activity_area_ids"]),
            start_date=data.get("start_date"),
            due_date=data.get("due_date"),
        )


@dataclass(frozen=True)
class UpdateProjectTaskInputDTO:
    """Входные данные для частичного редактирования задачи проекта."""

    provided_fields: frozenset[str]
    title: str | None = None
    description: str | None = None
    status_id: int | None = None
    assignee_ids: list[int] | None = None
    activity_area_ids: list[int] | None = None
    start_date: date | None = None
    due_date: date | None = None

    @classmethod
    def from_validated_data(cls, data: dict[str, Any]) -> UpdateProjectTaskInputDTO:
        return cls(
            provided_fields=frozenset(data.keys()),
            title=data.get("title"),
            description=data.get("description"),
            status_id=data.get("status_id"),
            assignee_ids=(
                list(data["assignee_ids"]) if "assignee_ids" in data else None
            ),
            activity_area_ids=(
                list(data["activity_area_ids"])
                if "activity_area_ids" in data
                else None
            ),
            start_date=data.get("start_date"),
            due_date=data.get("due_date"),
        )


class ProjectTaskDTO:
    """DTO ответа с данными задачи проекта."""

    def __init__(self, task: ProjectTask) -> None:
        self.id = task.pk
        self.team_semester_id = task.team_semester_id
        self.stage_id = task.stage_id
        self.status_id = task.status_id
        self.created_by_id = task.created_by_id
        self.title = task.title
        self.description = task.description
        self.assignee_ids = list(task.assignees.values_list("pk", flat=True))
        self.activity_area_ids = list(task.activity_areas.values_list("pk", flat=True))
        self.start_date = task.start_date.isoformat() if task.start_date else None
        self.due_date = task.due_date.isoformat() if task.due_date else None
        self.is_required = task.is_required

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "team_semester_id": self.team_semester_id,
            "stage_id": self.stage_id,
            "status_id": self.status_id,
            "created_by_id": self.created_by_id,
            "title": self.title,
            "description": self.description,
            "assignee_ids": self.assignee_ids,
            "activity_area_ids": self.activity_area_ids,
            "start_date": self.start_date,
            "due_date": self.due_date,
            "isRequired": self.is_required,
        }


class ProjectTaskEventDTO:
    """DTO события истории изменений задачи."""

    def __init__(self, event: ProjectTaskEvent) -> None:
        self.id = event.pk
        self.kind = event.kind
        self.created_at = timezone.localtime(event.created_at).isoformat()
        self.actor = {
            "id": event.actor["id"],
            "name": event.actor["name"],
        }
        self.changes = event.changes

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "created_at": self.created_at,
            "actor": self.actor,
            "changes": self.changes,
        }


class TeamActivityEventDTO:
    """DTO события ленты активности команды."""

    def __init__(self, event: ProjectTaskEvent) -> None:
        self.id = event.pk
        self.kind = event.kind
        self.created_at = timezone.localtime(event.created_at).isoformat()
        self.actor = {
            "id": event.actor["id"],
            "name": event.actor["name"],
        }
        self.task = {
            "id": event.task_id,
            "title": event.task.title,
        }
        self.changes = event.changes

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "created_at": self.created_at,
            "actor": self.actor,
            "task": self.task,
            "changes": self.changes,
        }
