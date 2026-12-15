"""DTO сводки рабочего пространства студента в семестре."""

from __future__ import annotations

from typing import Any

from accounts.models import Semester
from teams.models import TeamSemester
from workflow.dto.dashboard import (
    ProjectDashboardTaskDTO,
    ProjectDashboardTeamProgressDTO,
)
from workflow.dto.member import MemberProgressDTO
from workflow.dto.mentor_teams import serialize_summary_project
from workflow.dto.team import WorkflowTeamMemberDTO


class StudentSummaryTeamDTO:
    """Краткая карточка команды студента в семестре."""

    def __init__(self, team_semester: TeamSemester, *, viewer_id: int) -> None:
        project = team_semester.project_application
        self.id = team_semester.id
        self.team_id = team_semester.team_id
        self.name = team_semester.team.name
        self.status = team_semester.status
        self.is_captain = team_semester.captain_id == viewer_id
        self.has_project = project is not None
        self.project = serialize_summary_project(project)
        self.members = [
            WorkflowTeamMemberDTO(member).to_dict()
            for member in team_semester.members.all()
        ]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "team_id": self.team_id,
            "name": self.name,
            "status": self.status,
            "is_captain": self.is_captain,
            "has_project": self.has_project,
            "project": self.project,
            "members": self.members,
        }


class StudentWorkflowSummaryDTO:
    """Сводка прогресса команды, личного прогресса и задач студента."""

    def __init__(
        self,
        *,
        semester: Semester,
        team: StudentSummaryTeamDTO | None,
        team_progress: ProjectDashboardTeamProgressDTO,
        my_progress: MemberProgressDTO,
        my_tasks: list[ProjectDashboardTaskDTO],
    ) -> None:
        self.semester = {
            "id": semester.id,
            "code": semester.code,
            "name": semester.name,
        }
        self.team = team
        self.team_progress = team_progress
        self.my_progress = my_progress
        self.my_tasks = my_tasks

    def to_dict(self) -> dict[str, Any]:
        return {
            "semester": self.semester,
            "team": self.team.to_dict() if self.team is not None else None,
            "team_progress": self.team_progress.to_dict(),
            "my_progress": self.my_progress.to_dict(),
            "my_tasks": [task.to_dict() for task in self.my_tasks],
        }
