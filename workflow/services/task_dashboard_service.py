"""Сервис загрузки данных персонального дашборда работы над проектом."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from workflow.constants import (
    ARCHIVED_STATUS_ID,
    DONE_STATUS_ID,
    IN_REVIEW_STATUS_ID,
)
from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.domain.progress import calculate_progress_percent
from workflow.domain.stage_sets import resolve_project_stage_set
from workflow.domain.task_access import (
    can_review_project_tasks,
    can_view_project_task,
)
from workflow.dto.dashboard import (
    ProjectDashboardDTO,
    ProjectDashboardStageProgressDTO,
    ProjectDashboardSubtaskDTO,
    ProjectDashboardTaskDTO,
    ProjectDashboardTeamProgressDTO,
)
from workflow.dto.subtask import subtask_sort_key
from workflow.models import ProjectTask
from workflow.repositories.board_repository import WorkflowBoardRepository
from workflow.repositories.dashboard_repository import WorkflowDashboardRepository
from workflow.repositories.reference_repository import WorkflowReferenceRepository


def _my_task_sort_key(task: ProjectTask) -> tuple[int, int, date, int, int]:
    """Сортирует задачи: активные выше выполненных, затем по ближайшему сроку и обязательности."""
    return (
        1 if task.status_id == DONE_STATUS_ID else 0,
        0 if task.due_date is not None else 1,
        task.due_date or date.max,
        0 if task.is_required else 1,
        task.pk,
    )


def build_dashboard_task_dtos(
    tasks_raw: list[ProjectTask],
    *,
    board_repo: WorkflowBoardRepository,
    dashboard_repo: WorkflowDashboardRepository,
    can_toggle_completed: bool = True,
) -> list[ProjectDashboardTaskDTO]:
    """Пакетно собирает DTO карточек задач без N+1 запросов."""
    if not tasks_raw:
        return []
    task_ids = [task.pk for task in tasks_raw]
    assignees_map = board_repo.get_task_assignee_ids_map(task_ids)
    areas_map = board_repo.get_task_activity_area_ids_map(task_ids)
    comments_count_map = board_repo.get_task_comments_count_map(task_ids)
    artifacts_count_map = board_repo.get_task_artifacts_count_map(task_ids)
    subtasks_map = dashboard_repo.get_task_subtasks_map(task_ids)

    result: list[ProjectDashboardTaskDTO] = []
    for task in tasks_raw:
        subtask_dtos = [
            ProjectDashboardSubtaskDTO(
                subtask,
                can_toggle_completed=can_toggle_completed,
            )
            for subtask in sorted(
                subtasks_map.get(task.pk, []),
                key=subtask_sort_key,
            )
        ]
        result.append(
            ProjectDashboardTaskDTO(
                task,
                assignee_ids=assignees_map.get(task.pk, []),
                activity_area_ids=areas_map.get(task.pk, []),
                comments_count=comments_count_map.get(task.pk, 0),
                artifacts_count=artifacts_count_map.get(task.pk, 0),
                subtasks=subtask_dtos,
            )
        )
    return result


class ProjectTaskDashboardService:
    """Оркестрация чтения дашборда без N+1 и с досозданием обязательных задач."""

    def __init__(
        self,
        *,
        board_repo: WorkflowBoardRepository | None = None,
        dashboard_repo: WorkflowDashboardRepository | None = None,
        reference_repo: WorkflowReferenceRepository | None = None,
    ) -> None:
        self.board_repo = board_repo or WorkflowBoardRepository()
        self.dashboard_repo = dashboard_repo or WorkflowDashboardRepository()
        self.reference_repo = reference_repo or WorkflowReferenceRepository()

    def get_dashboard(
        self,
        *,
        actor: Any,
        team_semester_id: int,
    ) -> ProjectDashboardDTO:
        team_semester = self.board_repo.get_team_semester_for_board(team_semester_id)
        if team_semester is None:
            raise WorkflowNotFoundError("Команда в семестре не найдена.")
        if not can_view_project_task(actor, team_semester):
            raise WorkflowPermissionError("Нет доступа к дашборду задач этой команды.")
        if team_semester.project_application_id is None:
            raise WorkflowValidationError(
                {"team_semester_id": "Команда ещё не записана на проект."}
            )

        stage_set = resolve_project_stage_set(
            team_semester, reference_repo=self.reference_repo
        )
        stage_items = (
            self.board_repo.get_stage_set_items(stage_set.pk)
            if stage_set is not None
            else []
        )
        stage_ids = {item.stage_id for item in stage_items}

        tasks = self.dashboard_repo.get_dashboard_tasks(team_semester.pk)

        if stage_set is not None and stage_ids:
            active_template_ids = self.board_repo.get_active_required_template_ids(
                stage_set.pk, stage_ids
            )
            if active_template_ids:
                existing_template_ids = {
                    task.required_template_id
                    for task in tasks
                    if task.required_template_id is not None
                }
                if active_template_ids - existing_template_ids:
                    self.board_repo.materialize_missing_required_tasks(
                        team_semester_id=team_semester.pk,
                        stage_set_id=stage_set.pk,
                        stage_ids=stage_ids,
                    )
                    tasks = self.dashboard_repo.get_dashboard_tasks(team_semester.pk)

        self.board_repo.ensure_required_subtasks_materialized(
            team_semester_id=team_semester.pk,
            tasks=tasks,
        )

        non_archived_tasks = [
            task for task in tasks if task.status_id != ARCHIVED_STATUS_ID
        ]

        stage_totals: dict[int, int] = defaultdict(int)
        stage_completed: dict[int, int] = defaultdict(int)
        for task in non_archived_tasks:
            if task.stage_id not in stage_ids:
                continue
            stage_totals[task.stage_id] += 1
            if task.status_id == DONE_STATUS_ID:
                stage_completed[task.stage_id] += 1

        stages_progress = [
            ProjectDashboardStageProgressDTO(
                item,
                total_tasks=stage_totals[item.stage_id],
                completed_tasks=stage_completed[item.stage_id],
                progress_percent=calculate_progress_percent(
                    stage_completed[item.stage_id], stage_totals[item.stage_id]
                ),
            )
            for item in stage_items
        ]

        overall_total = sum(stage_totals.values())
        overall_completed = sum(stage_completed.values())
        team_progress = ProjectDashboardTeamProgressDTO(
            total_tasks=overall_total,
            completed_tasks=overall_completed,
            progress_percent=calculate_progress_percent(
                overall_completed, overall_total
            ),
        )

        if can_review_project_tasks(actor, team_semester):
            my_tasks_raw = sorted(
                (
                    task
                    for task in non_archived_tasks
                    if task.status_id == IN_REVIEW_STATUS_ID
                ),
                key=_my_task_sort_key,
            )
        else:
            non_archived_ids = [task.pk for task in non_archived_tasks]
            assigned_task_ids = self.dashboard_repo.get_assigned_task_ids(
                non_archived_ids, actor.pk
            )
            my_tasks_raw = sorted(
                (task for task in non_archived_tasks if task.pk in assigned_task_ids),
                key=_my_task_sort_key,
            )

        my_tasks = build_dashboard_task_dtos(
            my_tasks_raw,
            board_repo=self.board_repo,
            dashboard_repo=self.dashboard_repo,
            can_toggle_completed=True,
        )

        return ProjectDashboardDTO(
            team_semester_id=team_semester.pk,
            stage_set=stage_set,
            my_tasks=my_tasks,
            team_progress=team_progress,
            stages_progress=stages_progress,
        )
