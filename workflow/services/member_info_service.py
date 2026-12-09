"""Сервис получения информации об участнике команды в семестре."""

from __future__ import annotations

from typing import Any

from workflow.constants import (
    ARCHIVED_STATUS_ID,
    DONE_STATUS_ID,
    MEMBER_INFO_RECENT_LIMIT,
)
from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.domain.task_access import can_view_project_task
from workflow.dto.artifact import TeamArtifactDTO
from workflow.dto.dashboard import ProjectDashboardSubtaskDTO, ProjectDashboardTaskDTO
from workflow.dto.member import (
    MemberCommentDTO,
    MemberProgressDTO,
    WorkflowMemberInfoDTO,
)
from workflow.dto.subtask import subtask_sort_key
from workflow.repositories.board_repository import WorkflowBoardRepository
from workflow.repositories.dashboard_repository import WorkflowDashboardRepository
from workflow.repositories.member_repository import WorkflowMemberRepository
from workflow.services.task_dashboard_service import (
    _calculate_progress_percent,
    _my_task_sort_key,
)


class WorkflowMemberInfoService:
    """Только чтение: ничего не материализует и не пишет в БД."""

    def __init__(
        self,
        *,
        board_repo: WorkflowBoardRepository | None = None,
        dashboard_repo: WorkflowDashboardRepository | None = None,
        member_repo: WorkflowMemberRepository | None = None,
    ) -> None:
        self.board_repo = board_repo or WorkflowBoardRepository()
        self.dashboard_repo = dashboard_repo or WorkflowDashboardRepository()
        self.member_repo = member_repo or WorkflowMemberRepository()

    def get_member_info(
        self, *, actor: Any, team_semester_id: int, user_id: int
    ) -> WorkflowMemberInfoDTO:
        team_semester = self.board_repo.get_team_semester_for_board(team_semester_id)
        if team_semester is None:
            raise WorkflowNotFoundError("Команда в семестре не найдена.")
        if not can_view_project_task(actor, team_semester):
            raise WorkflowPermissionError("Нет доступа к информации об участнике.")
        if team_semester.project_application_id is None:
            raise WorkflowValidationError(
                {"team_semester_id": "Команда ещё не записана на проект."}
            )
        member = self.member_repo.get_member(
            team_semester_id=team_semester.pk, user_id=user_id
        )
        if member is None:
            raise WorkflowNotFoundError("Участник команды не найден.")

        tasks = [
            task
            for task in self.dashboard_repo.get_dashboard_tasks(team_semester.pk)
            if task.status_id != ARCHIVED_STATUS_ID
        ]
        assigned_ids = self.dashboard_repo.get_assigned_task_ids(
            [task.pk for task in tasks], user_id
        )
        member_tasks = sorted(
            (task for task in tasks if task.pk in assigned_ids),
            key=_my_task_sort_key,
        )
        completed = sum(1 for task in member_tasks if task.status_id == DONE_STATUS_ID)
        progress = MemberProgressDTO(
            total_tasks=len(member_tasks),
            completed_tasks=completed,
            progress_percent=_calculate_progress_percent(completed, len(member_tasks)),
        )

        task_dtos = self._build_task_dtos(member_tasks)

        artifacts_total, artifacts = self.member_repo.get_member_artifacts(
            team_semester_id=team_semester.pk,
            user_id=user_id,
            limit=MEMBER_INFO_RECENT_LIMIT,
        )
        comments_total, comments = self.member_repo.get_member_comments(
            team_semester_id=team_semester.pk,
            user_id=user_id,
            limit=MEMBER_INFO_RECENT_LIMIT,
        )
        return WorkflowMemberInfoDTO(
            team_semester_id=team_semester.pk,
            member=member,
            progress=progress,
            tasks=task_dtos,
            artifacts_total=artifacts_total,
            artifacts=[
                TeamArtifactDTO(a, team_semester_id=team_semester.pk)
                for a in artifacts
            ],
            comments_total=comments_total,
            comments=[MemberCommentDTO(c) for c in comments],
        )

    def _build_task_dtos(self, member_tasks: list) -> list[ProjectDashboardTaskDTO]:
        if not member_tasks:
            return []
        task_ids = [task.pk for task in member_tasks]
        assignees_map = self.board_repo.get_task_assignee_ids_map(task_ids)
        areas_map = self.board_repo.get_task_activity_area_ids_map(task_ids)
        comments_count_map = self.board_repo.get_task_comments_count_map(task_ids)
        artifacts_count_map = self.board_repo.get_task_artifacts_count_map(task_ids)
        subtasks_map = self.dashboard_repo.get_task_subtasks_map(task_ids)
        return [
            ProjectDashboardTaskDTO(
                task,
                assignee_ids=assignees_map.get(task.pk, []),
                activity_area_ids=areas_map.get(task.pk, []),
                comments_count=comments_count_map.get(task.pk, 0),
                artifacts_count=artifacts_count_map.get(task.pk, 0),
                subtasks=[
                    ProjectDashboardSubtaskDTO(subtask, can_toggle_completed=False)
                    for subtask in sorted(
                        subtasks_map.get(task.pk, []), key=subtask_sort_key
                    )
                ],
            )
            for task in member_tasks
        ]
