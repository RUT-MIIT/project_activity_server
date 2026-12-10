"""Сервис получения информации о команде в семестре для workflow."""

from __future__ import annotations

from typing import Any

from accounts.models import User
from teams.domain.team_semester_mentors import is_eligible_mentor_user
from teams.models import StudyGroupSemester, TeamSemester
from workflow.domain.exceptions import WorkflowNotFoundError, WorkflowPermissionError
from workflow.domain.task_access import can_view_workflow_team_info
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
        mentors_by_id: dict[int, User] = {}
        for mentor in direct_mentors:
            if is_eligible_mentor_user(mentor):
                mentors_by_id[mentor.pk] = mentor
        if team_semester.mentor is not None and is_eligible_mentor_user(
            team_semester.mentor
        ):
            mentors_by_id[team_semester.mentor.pk] = team_semester.mentor

        home_group = team_semester.team.home_study_group
        if home_group is not None:
            if not home_group_semester_loaded:
                home_group_semester = self.team_repo.get_home_study_group_semester(
                    study_group_id=home_group.pk,
                    semester_id=team_semester.semester_id,
                )
            if home_group_semester is not None:
                for mentor in home_group_semester.mentors.all():
                    if is_eligible_mentor_user(mentor):
                        mentors_by_id[mentor.pk] = mentor
            elif home_group.mentor is not None and is_eligible_mentor_user(
                home_group.mentor
            ):
                mentors_by_id[home_group.mentor.pk] = home_group.mentor

        return sorted(mentors_by_id.values(), key=lambda user: user.pk)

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

        if team_semester.team.home_study_group_id is not None:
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
