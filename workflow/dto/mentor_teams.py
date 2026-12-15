"""DTO списка команд наставника в семестре со сводной статистикой."""

from __future__ import annotations

from typing import Any

from showcase.models import ProjectApplication
from teams.models import StudyGroup, TeamSemester
from workflow.domain.progress import TeamTaskStats
from workflow.dto.team import WorkflowTeamMemberDTO


def serialize_summary_project(
    project: ProjectApplication | None,
) -> dict[str, Any] | None:
    """Краткое представление проекта команды в сводных ответах."""
    if project is None:
        return None
    return {
        "id": project.id,
        "title": project.title,
        "applicationKind": project.application_kind,
        "customerType": project.customer_type,
        "caseDescription": project.case_description,
    }


def resolve_team_study_group(team_semester: TeamSemester) -> StudyGroup | None:
    """Возвращает учебную группу по капитану с фолбэком на домашнюю группу команды."""
    captain_group = getattr(team_semester.captain, "study_group", None)
    if captain_group is not None:
        return captain_group
    return team_semester.team.home_study_group


class MentorTeamTasksStatsDTO:
    """Статистика задач команды для карточки наставника."""

    def __init__(self, stats: TeamTaskStats) -> None:
        self.total_tasks = stats.total_tasks
        self.completed_tasks = stats.completed_tasks
        self.in_review_tasks = stats.in_review_tasks
        self.progress_percent = stats.progress_percent

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_tasks": self.total_tasks,
            "completed_tasks": self.completed_tasks,
            "in_review_tasks": self.in_review_tasks,
            "progress_percent": self.progress_percent,
        }


class MentorTeamSummaryDTO:
    """Карточка команды наставника в семестре."""

    def __init__(
        self,
        team_semester: TeamSemester,
        *,
        tasks_stats: TeamTaskStats,
    ) -> None:
        project = team_semester.project_application
        group = resolve_team_study_group(team_semester)
        self.id = team_semester.id
        self.team_id = team_semester.team_id
        self.name = team_semester.team.name
        self.status = team_semester.status
        self.has_project = project is not None
        self.study_group = (
            {"id": group.id, "name": group.name} if group is not None else None
        )
        self.project = serialize_summary_project(project)
        self.members = [
            WorkflowTeamMemberDTO(member).to_dict()
            for member in team_semester.members.all()
        ]
        self.tasks_stats = MentorTeamTasksStatsDTO(tasks_stats)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "team_id": self.team_id,
            "name": self.name,
            "status": self.status,
            "has_project": self.has_project,
            "study_group": self.study_group,
            "project": self.project,
            "members": self.members,
            "tasks_stats": self.tasks_stats.to_dict(),
        }
