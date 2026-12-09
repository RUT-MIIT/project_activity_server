"""Репозиторий пакетных запросов для дашборда работы над проектом."""

from __future__ import annotations

from collections import defaultdict

from workflow.models import ProjectTask, ProjectTaskSubtask


class WorkflowDashboardRepository:
    """Оптимизированные пакетные ORM-запросы для дашборда без N+1."""

    def get_dashboard_tasks(self, team_semester_id: int) -> list[ProjectTask]:
        """Загружает карточки команды с названием этапа и без тяжёлого description."""
        return list(
            ProjectTask.objects.filter(team_semester_id=team_semester_id)
            .select_related("stage")
            .only(
                "id",
                "stage_id",
                "stage__title",
                "status_id",
                "created_by_id",
                "title",
                "start_date",
                "due_date",
                "is_required",
                "required_template_id",
            )
            .order_by("id")
        )

    def get_assigned_task_ids(self, task_ids: list[int], user_id: int) -> set[int]:
        if not task_ids:
            return set()
        return set(
            ProjectTask.assignees.through.objects.filter(
                projecttask_id__in=task_ids,
                user_id=user_id,
            ).values_list("projecttask_id", flat=True)
        )

    def get_task_subtasks_map(
        self, task_ids: list[int]
    ) -> dict[int, list[ProjectTaskSubtask]]:
        if not task_ids:
            return {}
        result: dict[int, list[ProjectTaskSubtask]] = defaultdict(list)
        for subtask in (
            ProjectTaskSubtask.objects.select_related(
                "completed_by", "required_template"
            )
            .filter(task_id__in=task_ids)
            .order_by("task_id", "id")
        ):
            result[subtask.task_id].append(subtask)
        return dict(result)
