"""DTO для подзадач карточки задачи проекта."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any

from django.utils import timezone

from workflow.domain.task_access import (
    can_manage_project_task_subtasks,
    can_toggle_project_task_subtask,
)
from workflow.dto.common import serialize_workflow_author
from workflow.models import ProjectTaskSubtask


@dataclass(frozen=True)
class CreateProjectTaskSubtaskInputDTO:
    """Входные данные для создания подзадачи."""

    text: str
    assignee_ids: list[int] = field(default_factory=list)
    activity_area_ids: list[int] = field(default_factory=list)

    @classmethod
    def from_validated_data(
        cls, data: dict[str, Any]
    ) -> CreateProjectTaskSubtaskInputDTO:
        return cls(
            text=data["text"],
            assignee_ids=list(data.get("assignee_ids") or []),
            activity_area_ids=list(data.get("activity_area_ids") or []),
        )


@dataclass(frozen=True)
class UpdateProjectTaskSubtaskInputDTO:
    """Входные данные для частичного редактирования подзадачи."""

    provided_fields: frozenset[str]
    text: str | None = None
    is_completed: bool | None = None
    assignee_ids: list[int] | None = None
    activity_area_ids: list[int] | None = None

    @classmethod
    def from_validated_data(
        cls, data: dict[str, Any]
    ) -> UpdateProjectTaskSubtaskInputDTO:
        provided = set()
        if "text" in data:
            provided.add("text")
        if "isCompleted" in data:
            provided.add("is_completed")
        if "assignee_ids" in data:
            provided.add("assignee_ids")
        if "activity_area_ids" in data:
            provided.add("activity_area_ids")
        return cls(
            provided_fields=frozenset(provided),
            text=data.get("text"),
            is_completed=data.get("isCompleted"),
            assignee_ids=(
                list(data["assignee_ids"]) if "assignee_ids" in data else None
            ),
            activity_area_ids=(
                list(data["activity_area_ids"])
                if "activity_area_ids" in data
                else None
            ),
        )


def subtask_sort_key(subtask: ProjectTaskSubtask) -> tuple[int, int, int]:
    """Сортирует подзадачи: обязательные по (position шаблона, id), затем обычные по id."""
    if subtask.is_required:
        template_position = (
            subtask.required_template.position
            if subtask.required_template_id is not None
            and subtask.required_template is not None
            else sys.maxsize
        )
        return (0, template_position, subtask.pk)
    return (1, 0, subtask.pk)


class ProjectTaskSubtaskDTO:
    """DTO ответа с данными подзадачи."""

    def __init__(
        self,
        subtask: ProjectTaskSubtask,
        *,
        actor: Any,
        can_manage: bool | None = None,
        can_toggle: bool | None = None,
        assignee_ids: list[int] | None = None,
        activity_area_ids: list[int] | None = None,
    ) -> None:
        self.id = subtask.pk
        self.task_id = subtask.task_id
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
        self.assignee_ids = (
            assignee_ids
            if assignee_ids is not None
            else list(subtask.assignees.order_by("pk").values_list("pk", flat=True))
        )
        self.activity_area_ids = (
            activity_area_ids
            if activity_area_ids is not None
            else list(subtask.activity_areas.order_by("pk").values_list("pk", flat=True))
        )
        self.author = serialize_workflow_author(subtask.author)
        self.created_at = timezone.localtime(subtask.created_at).isoformat()
        self.updated_at = (
            timezone.localtime(subtask.updated_at).isoformat()
            if subtask.updated_at is not None
            else None
        )
        has_manage_access = (
            can_manage
            if can_manage is not None
            else can_manage_project_task_subtasks(actor, subtask.task)
        )
        self.can_edit = False if subtask.is_required else has_manage_access
        self.can_delete = False if subtask.is_required else has_manage_access
        self.can_toggle_completed = (
            can_toggle
            if can_toggle is not None
            else (True if has_manage_access else can_toggle_project_task_subtask(actor, subtask))
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "text": self.text,
            "isCompleted": self.is_completed,
            "isRequired": self.is_required,
            "completed_by": self.completed_by,
            "completed_at": self.completed_at,
            "assignee_ids": self.assignee_ids,
            "activity_area_ids": self.activity_area_ids,
            "author": self.author,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "can_edit": self.can_edit,
            "can_delete": self.can_delete,
            "can_toggle_completed": self.can_toggle_completed,
        }
