"""Доменные правила синхронизации и определения наставников команды в семестре."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Exists, OuterRef, Q

from accounts.models import Semester
from teams.models import StudyGroup, StudyGroupSemester, TeamSemester

if TYPE_CHECKING:
    from accounts.models import User


def get_user_role_code_fast(user: User | None) -> str | None:
    """Возвращает код роли пользователя без лишнего SQL-запроса к Role."""
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    role_id = getattr(user, "role_id", None)
    if role_id is not None:
        return str(role_id)
    role = getattr(user, "role", None)
    return getattr(role, "code", None) if role is not None else None


def is_eligible_mentor_user(user: User | None) -> bool:
    """Проверяет, что пользователь аутентифицирован и не является студентом."""
    if user is None or not getattr(user, "is_authenticated", False) or user.pk is None:
        return False
    return get_user_role_code_fast(user) != "student"


def is_study_group_mentor(
    user: User,
    *,
    study_group_id: int,
    semester_id: int,
    study_group: StudyGroup | None = None,
    home_group_semester: StudyGroupSemester | None = None,
    home_group_semester_loaded: bool = False,
) -> bool:
    """Проверяет, назначен ли пользователь наставником учебной группы в семестре.

    Если для (study_group, semester) существует StudyGroupSemester, учитываются
    только её наставники без отката к legacy StudyGroup.mentor.
    """
    if not is_eligible_mentor_user(user):
        return False
    if home_group_semester_loaded:
        if home_group_semester is not None:
            return any(m.pk == user.pk for m in home_group_semester.mentors.all())
        if study_group is not None:
            return study_group.mentor_id == user.pk
        return StudyGroup.objects.filter(pk=study_group_id, mentor_id=user.pk).exists()

    sgs = (
        StudyGroupSemester.objects.filter(
            study_group_id=study_group_id,
            semester_id=semester_id,
        )
        .only("id")
        .first()
    )
    if sgs is not None:
        return sgs.mentors.filter(pk=user.pk).exists()
    if study_group is not None:
        return study_group.mentor_id == user.pk
    return StudyGroup.objects.filter(pk=study_group_id, mentor_id=user.pk).exists()


def is_team_semester_mentor(
    user: User,
    team_semester: TeamSemester,
    *,
    home_group_semester: StudyGroupSemester | None = None,
    home_group_semester_loaded: bool = False,
) -> bool:
    """Проверяет наставничество команды как объединение прямых и групповых наставников."""
    if not is_eligible_mentor_user(user):
        return False
    if team_semester.mentor_id == user.pk:
        return True
    prefetched = getattr(team_semester, "_prefetched_objects_cache", {})
    if "mentors" in prefetched:
        if any(m.pk == user.pk for m in team_semester.mentors.all()):
            return True
    elif team_semester.mentors.filter(pk=user.pk).exists():
        return True

    team = team_semester.team
    home_study_group_id = team.home_study_group_id
    if home_study_group_id is None:
        return False
    home_group = team._state.fields_cache.get("home_study_group")
    return is_study_group_mentor(
        user,
        study_group_id=home_study_group_id,
        semester_id=team_semester.semester_id,
        study_group=home_group,
        home_group_semester=home_group_semester,
        home_group_semester_loaded=home_group_semester_loaded,
    )


def has_any_mentor_assignment(user: User) -> bool:
    """Проверяет, назначен ли пользователь наставником хотя бы одной команды или группы."""
    if not is_eligible_mentor_user(user):
        return False
    if TeamSemester.objects.filter(Q(mentor_id=user.pk) | Q(mentors=user)).exists():
        return True
    if StudyGroupSemester.objects.filter(mentors=user).exists():
        return True
    if StudyGroup.objects.filter(mentor_id=user.pk).exists():
        return Semester.objects.filter(
            Exists(
                StudyGroup.objects.filter(mentor_id=user.pk).exclude(
                    semester_enrollments__semester_id=OuterRef("pk")
                )
            )
        ).exists()
    return False


class TeamSemesterMentorsDomain:
    """Синхронизация M2M mentors и основного FK mentor."""

    @staticmethod
    def resolve_primary_mentor(mentors: list[User]) -> User | None:
        """Основной наставник — с минимальным id (стабильный порядок)."""
        if not mentors:
            return None
        return min(mentors, key=lambda user: user.id)

    @staticmethod
    def ensure_mentor_roles(mentors: list[User]) -> None:
        """Все пользователи должны иметь роль mentor."""
        for user in mentors:
            role_code = user.role.code if user.role else None
            if role_code != "mentor":
                raise ValueError(
                    f"Пользователь {user.get_full_name() or user.email} "
                    "не является наставником"
                )


def sync_team_semester_primary_mentor(team_semester: TeamSemester) -> None:
    """Выставляет FK mentor по первому из M2M mentors (без лишних save)."""
    primary = team_semester.mentors.order_by("id").only("id").first()
    primary_id = primary.id if primary is not None else None
    if team_semester.mentor_id != primary_id:
        type(team_semester).objects.filter(pk=team_semester.pk).update(
            mentor_id=primary_id
        )
        team_semester.mentor_id = primary_id
