"""Доменные правила доступа к рабочему пространству команды в семестре."""

from __future__ import annotations

from accounts.models import User
from teams.domain.institute_access import get_user_institute_codes
from teams.domain.team_semester_mentors import (
    get_user_role_code_fast,
    is_team_semester_mentor,
)
from teams.models import StudyGroupSemester, TeamSemester


def can_access_team_semester(
    user: User | None,
    team_semester: TeamSemester,
    *,
    home_group_semester: StudyGroupSemester | None = None,
    home_group_semester_loaded: bool = False,
) -> bool:
    """Проверяет право доступа к команде в семестре (участники, капитан, наставники, ответственный института, admin, ЦПДС)."""
    if user is None or not getattr(user, "is_authenticated", False) or user.pk is None:
        return False
    role = get_user_role_code_fast(user)
    if role in {"admin", "cpds"} or team_semester.captain_id == user.pk:
        return True
    prefetched = getattr(team_semester, "_prefetched_objects_cache", {})
    if "members" in prefetched:
        if any(m.user_id == user.pk for m in team_semester.members.all()):
            return True
    elif team_semester.members.filter(user_id=user.pk).exists():
        return True
    if is_team_semester_mentor(
        user,
        team_semester,
        home_group_semester=home_group_semester,
        home_group_semester_loaded=home_group_semester_loaded,
    ):
        return True
    if role == "institute_validator":
        group = team_semester.team.home_study_group
        return group is not None and group.institute_id in get_user_institute_codes(
            user
        )
    return False
