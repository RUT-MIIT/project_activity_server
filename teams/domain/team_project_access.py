"""Доступ к витринным данным проекта команды в семестре."""

from __future__ import annotations

from accounts.models import User
from teams.domain.institute_access import (
    application_belongs_to_institutes,
    get_accessible_institute_codes,
)
from teams.models import TeamSemester


def can_view_team_project(user: User, team_semester: TeamSemester) -> bool:
    """Участник, наставник, ответственный института команды/проекта, admin/cpds/staff."""
    if team_semester.members.filter(user_id=user.id).exists():
        return True
    if (
        team_semester.mentor_id == user.id
        or team_semester.mentors.filter(pk=user.pk).exists()
    ):
        return True

    codes = get_accessible_institute_codes(user)
    if codes is None:
        return True
    if not codes:
        return False

    group = team_semester.team.home_study_group
    if group is not None and group.institute_id in codes:
        return True

    application = team_semester.project_application
    return application is not None and application_belongs_to_institutes(
        application, codes
    )
