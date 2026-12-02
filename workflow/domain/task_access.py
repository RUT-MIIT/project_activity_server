"""Доменные правила доступа к задачам проекта."""

from __future__ import annotations

from accounts.models import User
from teams.domain.institute_access import get_role_code, get_user_institute_codes
from teams.models import TeamSemester
from workflow.models import ProjectTask


def can_create_project_task(user: User, team_semester: TeamSemester) -> bool:
    return _has_team_task_access(user, team_semester)


def can_view_project_task(user: User, team_semester: TeamSemester) -> bool:
    return _has_team_task_access(user, team_semester)


def can_move_project_task(user: User, task: ProjectTask) -> bool:
    if not can_view_project_task(user, task.team_semester):
        return False
    return task.created_by_id == user.pk or task.assignees.filter(pk=user.pk).exists()


def _has_team_task_access(user: User, team_semester: TeamSemester) -> bool:
    role = get_role_code(user)
    if role in {"admin", "cpds"} or team_semester.captain_id == user.pk:
        return True
    if team_semester.members.filter(user_id=user.pk).exists():
        return True
    if role == "mentor":
        return (
            team_semester.mentor_id == user.pk
            or team_semester.mentors.filter(pk=user.pk).exists()
        )
    if role == "institute_validator":
        group = team_semester.team.home_study_group
        return group is not None and group.institute_id in get_user_institute_codes(user)
    return False
