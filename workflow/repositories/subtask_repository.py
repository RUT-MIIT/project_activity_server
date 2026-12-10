"""Репозиторий подзадач карточки задачи проекта."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from workflow.models import ProjectTask, ProjectTaskSubtask

_SCALAR_SUBTASK_UPDATE_FIELDS = {
    "text": "text",
    "is_completed": "is_completed",
    "completed_by": "completed_by",
    "completed_at": "completed_at",
    "updated_at": "updated_at",
}


class WorkflowTaskSubtaskRepository:
    """ORM-операции над подзадачами карточек задач."""

    def get_task_subtasks(self, task_id: int) -> list[ProjectTaskSubtask]:
        return list(
            ProjectTaskSubtask.objects.select_related(
                "author", "completed_by", "required_template"
            )
            .filter(task_id=task_id)
            .order_by("id")
        )

    def get_subtask_assignee_ids_map(
        self, subtask_ids: list[int]
    ) -> dict[int, list[int]]:
        if not subtask_ids:
            return {}
        result: dict[int, list[int]] = defaultdict(list)
        for subtask_id, user_id in (
            ProjectTaskSubtask.assignees.through.objects.filter(
                projecttasksubtask_id__in=subtask_ids
            )
            .order_by("projecttasksubtask_id", "user_id")
            .values_list("projecttasksubtask_id", "user_id")
        ):
            result[subtask_id].append(user_id)
        return dict(result)

    def get_subtask_activity_area_ids_map(
        self, subtask_ids: list[int]
    ) -> dict[int, list[int]]:
        if not subtask_ids:
            return {}
        result: dict[int, list[int]] = defaultdict(list)
        for subtask_id, area_id in (
            ProjectTaskSubtask.activity_areas.through.objects.filter(
                projecttasksubtask_id__in=subtask_ids
            )
            .order_by("projecttasksubtask_id", "activityarea_id")
            .values_list("projecttasksubtask_id", "activityarea_id")
        ):
            result[subtask_id].append(area_id)
        return dict(result)

    def create_subtask(
        self,
        *,
        task: ProjectTask,
        author: Any,
        text: str,
        assignee_ids: list[int],
        activity_area_ids: list[int],
    ) -> ProjectTaskSubtask:
        subtask = ProjectTaskSubtask.objects.create(
            task=task,
            author=author,
            text=text,
            is_completed=False,
        )
        if assignee_ids:
            subtask.assignees.set(assignee_ids)
        if activity_area_ids:
            subtask.activity_areas.set(activity_area_ids)
        return subtask

    def get_subtask_for_update(
        self,
        *,
        subtask_id: int,
        task_id: int,
        team_semester_id: int,
    ) -> ProjectTaskSubtask | None:
        # of=("self",): на PostgreSQL FOR UPDATE нельзя на nullable стороне OUTER JOIN (required_template).
        return (
            ProjectTaskSubtask.objects.select_for_update(of=("self",))
            .select_related(
                "task",
                "task__team_semester",
                "task__team_semester__team__home_study_group",
                "author",
                "required_template",
            )
            .filter(
                pk=subtask_id,
                task_id=task_id,
                task__team_semester_id=team_semester_id,
            )
            .first()
        )

    def get_subtask_assignee_ids(self, subtask: ProjectTaskSubtask) -> set[int]:
        return set(subtask.assignees.values_list("pk", flat=True))

    def get_subtask_activity_area_ids(self, subtask: ProjectTaskSubtask) -> set[int]:
        return set(subtask.activity_areas.values_list("pk", flat=True))

    def update_subtask(
        self,
        subtask: ProjectTaskSubtask,
        *,
        scalar_fields: dict[str, Any],
        assignee_ids: list[int] | None = None,
        activity_area_ids: list[int] | None = None,
    ) -> ProjectTaskSubtask:
        if scalar_fields:
            update_fields: list[str] = []
            for field_name, value in scalar_fields.items():
                setattr(subtask, field_name, value)
                update_fields.append(_SCALAR_SUBTASK_UPDATE_FIELDS[field_name])
            subtask.save(update_fields=update_fields)
        if assignee_ids is not None:
            subtask.assignees.set(assignee_ids)
        if activity_area_ids is not None:
            subtask.activity_areas.set(activity_area_ids)
        return subtask

    def delete_subtask(self, subtask: ProjectTaskSubtask) -> None:
        subtask.delete()
