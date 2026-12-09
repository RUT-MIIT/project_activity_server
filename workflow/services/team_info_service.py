"""Сервис получения информации о команде в семестре для workflow."""

from __future__ import annotations

from typing import Any

from accounts.models import User
from teams.domain.institute_access import get_role_code
from teams.models import StudyGroupSemester, TeamSemester
from workflow.domain.exceptions import WorkflowNotFoundError, WorkflowPermissionError
from workflow.domain.task_access import (
    can_view_project_task,
    can_view_workflow_team_info,
)
from workflow.dto.team import WorkflowTeamInfoDTO
from workflow.repositories.team_repository import WorkflowTeamRepository


class WorkflowTeamInfoService:
    """Оркестрация доступа и сборки карточки информации о команде."""

    def __init__(self, *, team_repo: WorkflowTeamRepository | None = None) -> None:
        self.team_repo = team_repo or WorkflowTeamRepository()

    def _resolve_mentors(
        self,
        team_semester: TeamSemester,
        *,
        direct_mentors: list[User],
        home_group_semester: StudyGroupSemester | None,
        home_group_semester_loaded: bool,
    ) -> list[User]:
        if direct_mentors:
            return direct_mentors
        if team_semester.mentor is not None:
            return [team_semester.mentor]
        home_group = team_semester.team.home_study_group
        if home_group is None:
            return []
        if not home_group_semester_loaded:
            home_group_semester = self.team_repo.get_home_study_group_semester(
                study_group_id=home_group.pk,
                semester_id=team_semester.semester_id,
            )
        if home_group_semester is not None:
            return list(home_group_semester.mentors.all())
        if home_group.mentor is not None:
            return [home_group.mentor]
        return []

    def get_team_info(
        self,
        *,
        actor: Any,
        team_semester_id: int,
    ) -> WorkflowTeamInfoDTO:
        team_semester = self.team_repo.get_team_semester_detail(team_semester_id)
        if team_semester is None:
            raise WorkflowNotFoundError("Команда в семестре не найдена.")

        direct_mentors = list(team_semester.mentors.all())
        home_group_semester: StudyGroupSemester | None = None
        home_group_semester_loaded = False

        if (
            get_role_code(actor) == "mentor"
            and team_semester.team.home_study_group_id is not None
            and not can_view_project_task(actor, team_semester)
        ):
            home_group_semester = self.team_repo.get_home_study_group_semester(
                study_group_id=team_semester.team.home_study_group_id,
                semester_id=team_semester.semester_id,
            )
            home_group_semester_loaded = True

        if not can_view_workflow_team_info(
            actor,
            team_semester,
            home_group_semester=home_group_semester,
            home_group_semester_loaded=home_group_semester_loaded,
        ):
            raise WorkflowPermissionError("Нет доступа к информации об этой команде.")

        mentors = self._resolve_mentors(
            team_semester,
            direct_mentors=direct_mentors,
            home_group_semester=home_group_semester,
            home_group_semester_loaded=home_group_semester_loaded,
        )
        return WorkflowTeamInfoDTO(
            team_semester,
            viewer_id=actor.pk,
            mentors=mentors,
        )
