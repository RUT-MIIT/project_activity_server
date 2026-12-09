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
    RequiredProjectTaskSubtaskTemplate,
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

    def get_active_required_subtask_template_pairs(
        self, task_template_ids: set[int]
    ) -> dict[int, list[int]]:
        if not task_template_ids:
            return {}
        result: dict[int, list[int]] = defaultdict(list)
        for task_tpl_id, sub_tpl_id in (
            RequiredProjectTaskSubtaskTemplate.objects.filter(
                task_template_id__in=task_template_ids,
                is_active=True,
            )
            .order_by("task_template_id", "position", "id")
            .values_list("task_template_id", "pk")
        ):
            result[task_tpl_id].append(sub_tpl_id)
        return dict(result)

    def get_existing_required_subtask_pairs(
        self, task_ids: list[int]
    ) -> set[tuple[int, int]]:
        if not task_ids:
            return set()
        return set(
            ProjectTaskSubtask.objects.filter(
                task_id__in=task_ids,
                required_template_id__isnull=False,
            ).values_list("task_id", "required_template_id")
        )

    def materialize_missing_required_subtasks(
        self,
        *,
        team_semester_id: int,
        required_task_ids: list[int],
    ) -> int:
        """Атомарно и идемпотентно досоздаёт недостающие обязательные подзадачи команды."""
        if not required_task_ids:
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

                tasks = list(
                    ProjectTask.objects.filter(
                        pk__in=required_task_ids,
                        team_semester_id=team_semester_id,
                        required_template_id__isnull=False,
                    ).only("id", "required_template_id")
                )
                if not tasks:
                    return 0

                task_ids = [t.pk for t in tasks]
                existing_pairs = set(
                    ProjectTaskSubtask.objects.filter(
                        task_id__in=task_ids,
                        required_template_id__isnull=False,
                    ).values_list("task_id", "required_template_id")
                )

                task_template_ids = {
                    t.required_template_id
                    for t in tasks
                    if t.required_template_id is not None
                }
                templates_by_task_tpl: dict[
                    int, list[RequiredProjectTaskSubtaskTemplate]
                ] = defaultdict(list)
                for tpl in RequiredProjectTaskSubtaskTemplate.objects.filter(
                    task_template_id__in=task_template_ids,
                    is_active=True,
                ).order_by("position", "id"):
                    templates_by_task_tpl[tpl.task_template_id].append(tpl)

                missing_pairs: list[tuple[int, RequiredProjectTaskSubtaskTemplate]] = []
                for task in tasks:
                    if task.required_template_id is None:
                        continue
                    for tpl in templates_by_task_tpl.get(task.required_template_id, ()):
                        if (task.pk, tpl.pk) not in existing_pairs:
                            missing_pairs.append((task.pk, tpl))
                if not missing_pairs:
                    return 0

                sub_tpl_ids = {tpl.pk for _, tpl in missing_pairs}
                tpl_area_map: dict[int, list[int]] = defaultdict(list)
                for tpl_id, area_id in (
                    RequiredProjectTaskSubtaskTemplate.activity_areas.through.objects.filter(
                        requiredprojecttasksubtasktemplate_id__in=sub_tpl_ids
                    )
                    .order_by(
                        "requiredprojecttasksubtasktemplate_id", "activityarea_id"
                    )
                    .values_list(
                        "requiredprojecttasksubtasktemplate_id", "activityarea_id"
                    )
                ):
                    tpl_area_map[tpl_id].append(area_id)

                new_subtasks = [
                    ProjectTaskSubtask(
                        task_id=task_id,
                        author_id=tpl.created_by_id,
                        text=tpl.text,
                        is_completed=False,
                        required_template=tpl,
                        is_required=True,
                    )
                    for task_id, tpl in missing_pairs
                ]
                created_subtasks = ProjectTaskSubtask.objects.bulk_create(new_subtasks)

                subtask_area_through = ProjectTaskSubtask.activity_areas.through
                through_rows = [
                    subtask_area_through(
                        projecttasksubtask_id=subtask.pk, activityarea_id=area_id
                    )
                    for subtask in created_subtasks
                    if subtask.required_template_id is not None
                    for area_id in tpl_area_map.get(subtask.required_template_id, ())
                ]
                if through_rows:
                    subtask_area_through.objects.bulk_create(through_rows)
                return len(created_subtasks)
        except IntegrityError:
            # Конкурентный запрос успел вставить те же шаблоны (например, на SQLite без row locks).
            return 0

    def ensure_required_subtasks_materialized(
        self,
        *,
        team_semester_id: int,
        tasks: list[ProjectTask],
    ) -> int:
        required_tasks = [t for t in tasks if t.required_template_id is not None]
        if not required_tasks:
            return 0
        task_template_ids = {
            t.required_template_id
            for t in required_tasks
            if t.required_template_id is not None
        }
        active_map = self.get_active_required_subtask_template_pairs(task_template_ids)
        if not active_map:
            return 0
        expected_pairs = {
            (t.pk, sub_tpl_id)
            for t in required_tasks
            if t.required_template_id is not None
            for sub_tpl_id in active_map.get(t.required_template_id, ())
        }
        if not expected_pairs:
            return 0
        required_task_ids = [t.pk for t in required_tasks]
        existing_pairs = self.get_existing_required_subtask_pairs(required_task_ids)
        if expected_pairs - existing_pairs:
            return self.materialize_missing_required_subtasks(
                team_semester_id=team_semester_id,
                required_task_ids=required_task_ids,
            )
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
