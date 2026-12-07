"""Репозиторий доски задач и материализации обязательных задач приложения workflow."""

from __future__ import annotations

from collections import defaultdict

from django.db import IntegrityError, transaction
from django.db.models import Count, Q

from teams.models import TeamSemester
from workflow.constants import PLANNED_STATUS_ID
from workflow.models import (
    ProjectStageSetItem,
    ProjectTask,
    ProjectTaskArtifact,
    ProjectTaskComment,
    ProjectTaskSubtask,
    RequiredProjectTaskTemplate,
)


class WorkflowBoardRepository:
    """Оптимизированные пакетные ORM-запросы для доски задач без N+1."""

    def get_team_semester_for_board(
        self, team_semester_id: int
    ) -> TeamSemester | None:
        return (
            TeamSemester.objects.select_related(
                "team__home_study_group",
                "project_stage_set",
                "semester__default_project_stage_set",
            )
            .filter(pk=team_semester_id)
            .first()
        )

    def get_stage_set_items(self, stage_set_id: int) -> list[ProjectStageSetItem]:
        return list(
            ProjectStageSetItem.objects.select_related("stage")
            .filter(stage_set_id=stage_set_id)
            .order_by("position", "id")
        )

    def get_active_required_template_ids(
        self, stage_set_id: int, stage_ids: set[int]
    ) -> set[int]:
        if not stage_ids:
            return set()
        return set(
            RequiredProjectTaskTemplate.objects.filter(
                stage_set_id=stage_set_id,
                stage_id__in=stage_ids,
                is_active=True,
            ).values_list("pk", flat=True)
        )

    def get_board_tasks(self, team_semester_id: int) -> list[ProjectTask]:
        """Загружает облегчённые карточки доски без поля description."""
        return list(
            ProjectTask.objects.filter(team_semester_id=team_semester_id)
            .select_related("required_template")
            .only(
                "id",
                "stage_id",
                "status_id",
                "created_by_id",
                "title",
                "start_date",
                "due_date",
                "is_required",
                "required_template_id",
                "required_template__position",
            )
            .order_by("id")
        )

    def materialize_missing_required_tasks(
        self,
        *,
        team_semester_id: int,
        stage_set_id: int,
        stage_ids: set[int],
    ) -> int:
        """Атомарно и идемпотентно досоздаёт недостающие обязательные задачи команды."""
        if not stage_ids:
            return 0
        try:
            with transaction.atomic():
                locked_ts = (
                    TeamSemester.objects.select_for_update()
                    .filter(pk=team_semester_id)
                    .first()
                )
                if locked_ts is None:
                    return 0

                existing_template_ids = set(
                    ProjectTask.objects.filter(
                        team_semester_id=team_semester_id,
                        required_template_id__isnull=False,
                    ).values_list("required_template_id", flat=True)
                )
                missing_templates = list(
                    RequiredProjectTaskTemplate.objects.filter(
                        stage_set_id=stage_set_id,
                        stage_id__in=stage_ids,
                        is_active=True,
                    )
                    .exclude(pk__in=existing_template_ids)
                    .order_by("position", "id")
                )
                if not missing_templates:
                    return 0

                template_ids = [tpl.pk for tpl in missing_templates]
                template_area_map: dict[int, list[int]] = defaultdict(list)
                for tpl_id, area_id in (
                    RequiredProjectTaskTemplate.activity_areas.through.objects.filter(
                        requiredprojecttasktemplate_id__in=template_ids
                    )
                    .order_by("requiredprojecttasktemplate_id", "activityarea_id")
                    .values_list("requiredprojecttasktemplate_id", "activityarea_id")
                ):
                    template_area_map[tpl_id].append(area_id)

                new_tasks = [
                    ProjectTask(
                        team_semester_id=team_semester_id,
                        stage_id=tpl.stage_id,
                        status_id=PLANNED_STATUS_ID,
                        created_by=None,
                        required_template=tpl,
                        title=tpl.title,
                        description=tpl.description,
                        start_date=tpl.start_date,
                        due_date=tpl.due_date,
                        is_required=True,
                    )
                    for tpl in missing_templates
                ]
                created_tasks = ProjectTask.objects.bulk_create(new_tasks)

                task_area_through = ProjectTask.activity_areas.through
                through_rows = [
                    task_area_through(projecttask_id=task.pk, activityarea_id=area_id)
                    for task in created_tasks
                    if task.required_template_id is not None
                    for area_id in template_area_map.get(task.required_template_id, ())
                ]
                if through_rows:
                    task_area_through.objects.bulk_create(through_rows)
                return len(created_tasks)
        except IntegrityError:
            # Конкурентный запрос успел вставить те же шаблоны (например, на SQLite без row locks).
            return 0

    def get_task_assignee_ids_map(self, task_ids: list[int]) -> dict[int, list[int]]:
        if not task_ids:
            return {}
        result: dict[int, list[int]] = defaultdict(list)
        for task_id, user_id in (
            ProjectTask.assignees.through.objects.filter(projecttask_id__in=task_ids)
            .order_by("projecttask_id", "user_id")
            .values_list("projecttask_id", "user_id")
        ):
            result[task_id].append(user_id)
        return dict(result)

    def get_task_activity_area_ids_map(
        self, task_ids: list[int]
    ) -> dict[int, list[int]]:
        if not task_ids:
            return {}
        result: dict[int, list[int]] = defaultdict(list)
        for task_id, area_id in (
            ProjectTask.activity_areas.through.objects.filter(
                projecttask_id__in=task_ids
            )
            .order_by("projecttask_id", "activityarea_id")
            .values_list("projecttask_id", "activityarea_id")
        ):
            result[task_id].append(area_id)
        return dict(result)

    def get_task_comments_count_map(self, task_ids: list[int]) -> dict[int, int]:
        if not task_ids:
            return {}
        return {
            row["task_id"]: row["count"]
            for row in ProjectTaskComment.objects.filter(task_id__in=task_ids)
            .values("task_id")
            .annotate(count=Count("id"))
        }

    def get_task_artifacts_count_map(self, task_ids: list[int]) -> dict[int, int]:
        if not task_ids:
            return {}
        return {
            row["task_id"]: row["count"]
            for row in ProjectTaskArtifact.objects.filter(task_id__in=task_ids)
            .values("task_id")
            .annotate(count=Count("id"))
        }

    def get_task_subtasks_counts_map(
        self, task_ids: list[int]
    ) -> dict[int, tuple[int, int]]:
        if not task_ids:
            return {}
        return {
            row["task_id"]: (row["total"], row["completed"])
            for row in ProjectTaskSubtask.objects.filter(task_id__in=task_ids)
            .values("task_id")
            .annotate(
                total=Count("id"),
                completed=Count("id", filter=Q(is_completed=True)),
            )
        }
