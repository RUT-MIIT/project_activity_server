"""DTO карточки информации о команде в семестре для workflow."""

from __future__ import annotations

from typing import Any

from accounts.models import User
from showcase.models import ProjectApplication
from teams.domain.team_lobby import TeamLobbyDomain
from teams.models import TeamSemester, TeamSemesterMember


class WorkflowTeamMemberDTO:
    """Участник команды в семестре."""

    def __init__(self, member: TeamSemesterMember) -> None:
        user = member.user
        group = user.study_group
        self.id = member.user_id
        self.full_name = TeamLobbyDomain.user_display_name(user)
        self.first_name = user.first_name
        self.last_name = user.last_name
        self.middle_name = user.middle_name
        self.role = member.role
        self.study_group = (
            {"id": group.id, "name": group.name} if group is not None else None
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "first_name": self.first_name,
            "last_name": self.last_name,
            "middle_name": self.middle_name,
            "role": self.role,
            "study_group": self.study_group,
        }


class WorkflowTeamMentorDTO:
    """Наставник команды в семестре."""

    def __init__(self, mentor: User) -> None:
        self.id = mentor.id
        self.full_name = TeamLobbyDomain.user_display_name(mentor)
        self.first_name = mentor.first_name
        self.last_name = mentor.last_name
        self.middle_name = mentor.middle_name
        self.email = mentor.email
        self.position = mentor.position
        self.academic_degree = mentor.academic_degree
        self.academic_title = mentor.academic_title

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "first_name": self.first_name,
            "last_name": self.last_name,
            "middle_name": self.middle_name,
            "email": self.email,
            "position": self.position,
            "academic_degree": self.academic_degree,
            "academic_title": self.academic_title,
        }


class WorkflowTeamInfoDTO:
    """Полная информация о команде в семестре (состав с ролями, наставники, проект)."""

    def __init__(
        self,
        team_semester: TeamSemester,
        *,
        viewer_id: int,
        mentors: list[User],
    ) -> None:
        team = team_semester.team
        semester = team_semester.semester
        home_group = team.home_study_group
        project: ProjectApplication | None = team_semester.project_application

        self.id = team_semester.id
        self.team_id = team.id
        self.name = team.name
        self.description = team.description
        self.status = team_semester.status
        self.is_captain = team_semester.captain_id == viewer_id
        self.has_project = project is not None
        self.project = (
            {
                "id": project.id,
                "title": project.title,
                "applicationKind": project.application_kind,
                "customerType": project.customer_type,
                "caseDescription": project.case_description,
            }
            if project is not None
            else None
        )
        self.semester = {
            "id": semester.id,
            "code": semester.code,
            "name": semester.name,
        }
        self.study_group = (
            {
                "id": home_group.id,
                "name": home_group.name,
                "institute": {
                    "code": home_group.institute.code,
                    "name": home_group.institute.name,
                },
            }
            if home_group is not None
            else None
        )
        self.members = [
            WorkflowTeamMemberDTO(member).to_dict()
            for member in team_semester.members.all()
        ]
        self.mentors = [
            WorkflowTeamMentorDTO(mentor).to_dict() for mentor in mentors
        ]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "team_id": self.team_id,
            "name": self.name,
            "description": self.description,
            "status": self.status,
            "is_captain": self.is_captain,
            "has_project": self.has_project,
            "project": self.project,
            "semester": self.semester,
            "study_group": self.study_group,
            "members": self.members,
            "mentors": self.mentors,
        }
