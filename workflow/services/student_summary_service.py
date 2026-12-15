"""Сервис загрузки сводки прогресса и задач студента в семестре (read-only)."""

from __future__ import annotations

from typing import Any

from accounts.models import Semester
from teams.domain.team_semester_mentors import get_user_role_code_fast
from workflow.constants import ARCHIVED_STATUS_ID, DONE_STATUS_ID
from workflow.domain.exceptions import WorkflowPermissionError, WorkflowValidationError
from workflow.domain.progress import (
    TeamTaskStats,
    calculate_progress_percent,
    compute_team_task_stats,
)
from workflow.dto.dashboard import ProjectDashboardTeamProgressDTO
from workflow.dto.member import MemberProgressDTO
from workflow.dto.student_summary import (
    StudentSummaryTeamDTO,
    StudentWorkflowSummaryDTO,
)
from workflow.repositories.board_repository import WorkflowBoardRepository
from workflow.repositories.dashboard_repository import WorkflowDashboardRepository
from workflow.repositories.reference_repository import WorkflowReferenceRepository
from workflow.repositories.summary_repository import WorkflowSummaryRepository
from workflow.services.mentor_teams_service import resolve_batch_stage_set_ids
from workflow.services.task_dashboard_service import (
    _my_task_sort_key,
    build_dashboard_task_dtos,
)


class StudentSummaryService:
    """Только чтение: ничего не материализует и не пишет в БД."""

    def __init__(
        self,
        *,
        board_repo: WorkflowBoardRepository | None = None,
        dashboard_repo: WorkflowDashboardRepository | None = None,
        reference_repo: WorkflowReferenceRepository | None = None,
        summary_repo: WorkflowSummaryRepository | None = None,
    ) -> None:
        self.board_repo = board_repo or WorkflowBoardRepository()
        self.dashboard_repo = dashboard_repo or WorkflowDashboardRepository()
        self.reference_repo = reference_repo or WorkflowReferenceRepository()
        self.summary_repo = summary_repo or WorkflowSummaryRepository()

    def get_summary(
        self,
        *,
        actor: Any,
        semester_id_raw: str | None = None,
    ) -> StudentWorkflowSummaryDTO:
        if get_user_role_code_fast(actor) != "student":
            raise WorkflowPermissionError("Доступ только для студентов.")

        effective_raw = "actual" if semester_id_raw is None else semester_id_raw
        try:
            semester_id = Semester.resolve_list_semester_id(effective_raw)
        except ValueError as exc:
            raise WorkflowValidationError({"semester_id": str(exc)}) from exc

        semester = self.summary_repo.get_semester_by_id(semester_id)
        team_semester = self.summary_repo.get_student_team_semester(
            user_id=actor.pk,
            semester_id=semester.pk,
        )

        empty_team_progress = ProjectDashboardTeamProgressDTO(
            total_tasks=0,
            completed_tasks=0,
            progress_percent=0,
        )
        empty_my_progress = MemberProgressDTO(
            total_tasks=0,
            completed_tasks=0,
            progress_percent=0,
        )

        if team_semester is None:
            return StudentWorkflowSummaryDTO(
                semester=semester,
                team=None,
                team_progress=empty_team_progress,
                my_progress=empty_my_progress,
                my_tasks=[],
            )

        team_dto = StudentSummaryTeamDTO(team_semester, viewer_id=actor.pk)
        if team_semester.project_application_id is None:
            return StudentWorkflowSummaryDTO(
                semester=semester,
                team=team_dto,
                team_progress=empty_team_progress,
                my_progress=empty_my_progress,
                my_tasks=[],
            )

        tasks = self.dashboard_repo.get_dashboard_tasks(team_semester.pk)
        stage_set_id_by_ts = resolve_batch_stage_set_ids(
            [team_semester],
            semester=semester,
            reference_repo=self.reference_repo,
        )
        stage_set_id = stage_set_id_by_ts.get(team_semester.pk)
        stage_ids_by_set = (
            self.summary_repo.get_stage_ids_by_stage_set_ids({stage_set_id})
            if stage_set_id is not None
            else {}
        )
        active_template_ids_by_set = (
            self.summary_repo.get_active_required_template_ids_by_stage_sets(
                stage_ids_by_set
            )
            if stage_ids_by_set
            else {}
        )
        task_rows = [
            (
                team_semester.pk,
                task.stage_id,
                task.status_id,
                task.required_template_id,
            )
            for task in tasks
        ]
        stats = compute_team_task_stats(
            [team_semester],
            stage_set_id_by_ts=stage_set_id_by_ts,
            stage_ids_by_set=stage_ids_by_set,
            active_template_ids_by_set=active_template_ids_by_set,
            task_rows=task_rows,
        ).get(team_semester.pk, TeamTaskStats())

        team_progress = ProjectDashboardTeamProgressDTO(
            total_tasks=stats.total_tasks,
            completed_tasks=stats.completed_tasks,
            progress_percent=stats.progress_percent,
        )

        non_archived_tasks = [
            task for task in tasks if task.status_id != ARCHIVED_STATUS_ID
        ]
        assigned_task_ids = self.dashboard_repo.get_assigned_task_ids(
            [task.pk for task in non_archived_tasks],
            actor.pk,
        )
        my_tasks_raw = sorted(
            (task for task in non_archived_tasks if task.pk in assigned_task_ids),
            key=_my_task_sort_key,
        )
        my_completed = sum(
            1 for task in my_tasks_raw if task.status_id == DONE_STATUS_ID
        )
        my_progress = MemberProgressDTO(
            total_tasks=len(my_tasks_raw),
            completed_tasks=my_completed,
            progress_percent=calculate_progress_percent(
                my_completed, len(my_tasks_raw)
            ),
        )
        my_tasks = build_dashboard_task_dtos(
            my_tasks_raw,
            board_repo=self.board_repo,
            dashboard_repo=self.dashboard_repo,
            can_toggle_completed=True,
        )

        return StudentWorkflowSummaryDTO(
            semester=semester,
            team=team_dto,
            team_progress=team_progress,
            my_progress=my_progress,
            my_tasks=my_tasks,
        )
