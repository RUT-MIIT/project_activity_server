"""Доменные правила доступа к справочнику типов и мероприятиям workflow."""

from __future__ import annotations

from django.db.models import Q

from accounts.models import User
from teams.domain.institute_access import get_user_institute_codes
from teams.domain.team_semester_mentors import (
    get_user_role_code_fast,
    has_any_mentor_assignment,
    is_eligible_mentor_user,
    is_study_group_mentor,
    is_team_semester_mentor,
)
from teams.models import StudyGroup, TeamSemester
from workflow.models import EventType, WorkflowEvent


def is_workflow_event_admin(user: User) -> bool:
    """Проверяет, имеет ли пользователь глобальные права управления мероприятиями."""
    return bool(user.is_staff) or get_user_role_code_fast(user) in {"admin", "cpds"}


def can_create_event_type(
    user: User,
    event_type: EventType,
    *,
    allowed_role_codes: set[str] | None = None,
) -> bool:
    """Проверяет, может ли пользователь создавать мероприятия указанного типа."""
    if not event_type.is_active:
        return False
    if is_workflow_event_admin(user):
        return True
    role_code = get_user_role_code_fast(user)
    if allowed_role_codes is not None:
        codes = allowed_role_codes
    elif "allowed_creator_roles" in getattr(event_type, "_prefetched_objects_cache", {}):
        codes = {role.code for role in event_type.allowed_creator_roles.all()}
    else:
        codes = set(event_type.allowed_creator_roles.values_list("code", flat=True))
    if role_code and role_code in codes:
        return True
    if "mentor" in codes and is_eligible_mentor_user(user):
        return role_code == "mentor" or has_any_mentor_assignment(user)
    return False


def can_list_manageable_events(user: User) -> bool:
    """Проверяет доступ к управленческому списку мероприятий (/api/workflow/events/)."""
    return (
        is_workflow_event_admin(user)
        or get_user_role_code_fast(user) in {"institute_validator", "mentor"}
        or has_any_mentor_assignment(user)
    )


def can_target_study_group(
    user: User,
    study_group: StudyGroup,
    semester_id: int,
) -> bool:
    """Проверяет право назначить мероприятие учебной группе в указанном семестре."""
    if is_workflow_event_admin(user):
        return True
    if get_user_role_code_fast(user) == "institute_validator":
        if study_group.institute_id in set(get_user_institute_codes(user)):
            return True
    return is_study_group_mentor(
        user,
        study_group_id=study_group.pk,
        semester_id=semester_id,
        study_group=study_group,
    )


def can_target_team_semester(user: User, team_semester: TeamSemester) -> bool:
    """Проверяет право назначить мероприятие конкретной команде в семестре."""
    if is_workflow_event_admin(user):
        return True
    if get_user_role_code_fast(user) == "institute_validator":
        group = team_semester.team.home_study_group
        if group is not None and group.institute_id in set(
            get_user_institute_codes(user)
        ):
            return True
    return is_team_semester_mentor(user, team_semester)


def can_edit_event(user: User, event: WorkflowEvent) -> bool:
    """Проверяет право редактирования и отмены мероприятия."""
    if is_workflow_event_admin(user):
        return True
    if event.created_by_id == user.pk:
        return True
    if get_user_role_code_fast(user) != "institute_validator":
        return False

    inst_codes = set(get_user_institute_codes(user))
    if not inst_codes:
        return False

    study_groups = list(event.study_groups.all())
    team_semesters = list(event.team_semesters.all())
    if not study_groups and not team_semesters:
        return False

    for group in study_groups:
        if group.institute_id not in inst_codes:
            return False

    for team_semester in team_semesters:
        home_group = team_semester.team.home_study_group
        if home_group is None or home_group.institute_id not in inst_codes:
            return False

    return True


def can_view_event(user: User, event: WorkflowEvent) -> bool:
    """Проверяет право просмотра карточки мероприятия и скачивания его файла."""
    if can_edit_event(user, event):
        return True

    study_groups = list(event.study_groups.all())
    team_semesters = list(event.team_semesters.all())
    group_ids = [group.pk for group in study_groups]
    ts_ids = [ts.pk for ts in team_semesters]

    role_code = get_user_role_code_fast(user)
    if role_code == "institute_validator":
        inst_codes = set(get_user_institute_codes(user))
        if inst_codes:
            if any(group.institute_id in inst_codes for group in study_groups):
                return True
            if any(
                ts.team.home_study_group is not None
                and ts.team.home_study_group.institute_id in inst_codes
                for ts in team_semesters
            ):
                return True

    if is_eligible_mentor_user(user):
        if any(
            is_study_group_mentor(
                user,
                study_group_id=group.pk,
                semester_id=event.semester_id,
                study_group=group,
            )
            for group in study_groups
        ):
            return True
        if any(is_team_semester_mentor(user, ts) for ts in team_semesters):
            return True
        if group_ids and TeamSemester.objects.filter(
            semester_id=event.semester_id,
            team__home_study_group_id__in=group_ids,
        ).filter(Q(mentor_id=user.pk) | Q(mentors=user)).exists():
            return True

    # Участники / капитаны целевых команд или команд целевых групп в том же семестре
    audience_q = Q()
    if ts_ids:
        audience_q |= Q(pk__in=ts_ids)
    if group_ids:
        audience_q |= Q(
            semester_id=event.semester_id,
            team__home_study_group_id__in=group_ids,
        )
    if not audience_q:
        return False

    return (
        TeamSemester.objects.filter(audience_q)
        .filter(Q(captain_id=user.pk) | Q(members__user_id=user.pk))
        .exists()
    )
