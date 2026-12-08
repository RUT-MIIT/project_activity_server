"""Доменные правила доступа к справочнику типов и мероприятиям workflow."""

from __future__ import annotations

from django.db.models import Q

from accounts.models import User
from teams.domain.institute_access import get_role_code, get_user_institute_codes
from teams.models import StudyGroup, StudyGroupSemester, TeamSemester
from workflow.models import EventType, WorkflowEvent


def is_workflow_event_admin(user: User) -> bool:
    """Проверяет, имеет ли пользователь глобальные права управления мероприятиями."""
    return bool(user.is_staff) or get_role_code(user) in {"admin", "cpds"}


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
    role_code = get_role_code(user)
    if not role_code:
        return False
    if allowed_role_codes is not None:
        return role_code in allowed_role_codes
    return event_type.allowed_creator_roles.filter(code=role_code).exists()


def can_list_manageable_events(user: User) -> bool:
    """Проверяет доступ к управленческому списку мероприятий (/api/workflow/events/)."""
    return is_workflow_event_admin(user) or get_role_code(user) in {
        "institute_validator",
        "mentor",
    }


def can_target_study_group(
    user: User,
    study_group: StudyGroup,
    semester_id: int,
) -> bool:
    """Проверяет право назначить мероприятие учебной группе в указанном семестре."""
    if is_workflow_event_admin(user):
        return True
    role_code = get_role_code(user)
    if role_code == "institute_validator":
        return study_group.institute_id in set(get_user_institute_codes(user))
    if role_code == "mentor":
        return StudyGroupSemester.objects.filter(
            study_group_id=study_group.pk,
            semester_id=semester_id,
            mentors=user,
        ).exists()
    return False


def can_target_team_semester(user: User, team_semester: TeamSemester) -> bool:
    """Проверяет право назначить мероприятие конкретной команде в семестре."""
    if is_workflow_event_admin(user):
        return True
    role_code = get_role_code(user)
    if role_code == "institute_validator":
        group = team_semester.team.home_study_group
        return group is not None and group.institute_id in set(
            get_user_institute_codes(user)
        )
    if role_code == "mentor":
        if (
            team_semester.mentor_id == user.pk
            or team_semester.mentors.filter(pk=user.pk).exists()
        ):
            return True
        if team_semester.team.home_study_group_id is not None:
            return StudyGroupSemester.objects.filter(
                study_group_id=team_semester.team.home_study_group_id,
                semester_id=team_semester.semester_id,
                mentors=user,
            ).exists()
    return False


def can_edit_event(user: User, event: WorkflowEvent) -> bool:
    """Проверяет право редактирования и отмены мероприятия."""
    if is_workflow_event_admin(user):
        return True
    if event.created_by_id == user.pk:
        return True
    if get_role_code(user) != "institute_validator":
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

    role_code = get_role_code(user)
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

    if role_code == "mentor":
        if group_ids and StudyGroupSemester.objects.filter(
            study_group_id__in=group_ids,
            semester_id=event.semester_id,
            mentors=user,
        ).exists():
            return True
        if ts_ids and TeamSemester.objects.filter(
            pk__in=ts_ids,
        ).filter(Q(mentor_id=user.pk) | Q(mentors=user)).exists():
            return True
        ts_home_group_ids = [
            ts.team.home_study_group_id
            for ts in team_semesters
            if ts.team.home_study_group_id is not None
        ]
        if ts_home_group_ids and StudyGroupSemester.objects.filter(
            study_group_id__in=ts_home_group_ids,
            semester_id=event.semester_id,
            mentors=user,
        ).exists():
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
