"""Доменные правила доступа к задачам проекта."""

from __future__ import annotations

from accounts.models import User
from teams.domain.institute_access import get_role_code, get_user_institute_codes
from teams.models import StudyGroupSemester, TeamSemester
from workflow.constants import DONE_STATUS_ID
from workflow.models import ProjectTask, ProjectTaskComment, ProjectTaskSubtask


def _is_team_mentor(user: User, team_semester: TeamSemester) -> bool:
    return get_role_code(user) == "mentor" and (
        team_semester.mentor_id == user.pk
        or team_semester.mentors.filter(pk=user.pk).exists()
    )


def _is_team_staff_or_mentor(user: User, team_semester: TeamSemester) -> bool:
    return get_role_code(user) in {"admin", "cpds"} or _is_team_mentor(
        user, team_semester
    )


def _is_task_manager(user: User, team_semester: TeamSemester) -> bool:
    return team_semester.captain_id == user.pk or _is_team_staff_or_mentor(
        user, team_semester
    )


def can_create_project_task(user: User, team_semester: TeamSemester) -> bool:
    """Проверяет право создания карточки задачи (капитан, наставник, admin, ЦПДС)."""
    return _is_task_manager(user, team_semester)


def can_view_project_task(user: User, team_semester: TeamSemester) -> bool:
    return _has_team_task_access(user, team_semester)


def can_move_project_task(user: User, task: ProjectTask) -> bool:
    """Проверяет право перемещения карточки между этапами."""
    return _is_task_manager(user, task.team_semester)


def can_edit_project_task(user: User, task: ProjectTask) -> bool:
    """Проверяет право редактирования карточки задачи."""
    return _is_task_manager(user, task.team_semester)


def can_delete_project_task(user: User, task: ProjectTask) -> bool:
    """Проверяет право удаления карточки задачи (ответственный своего института, admin, ЦПДС)."""
    role = get_role_code(user)
    if role in {"admin", "cpds"}:
        return True
    if role == "institute_validator":
        group = task.team_semester.team.home_study_group
        return group is not None and group.institute_id in get_user_institute_codes(
            user
        )
    return False


def can_change_project_task_status(
    user: User, task: ProjectTask, new_status_id: int
) -> bool:
    """Проверяет право на переход в статус new_status_id (приёмка и снятие Выполнено — только наставник/admin/ЦПДС)."""
    if not can_edit_project_task(user, task):
        return False
    if new_status_id == task.status_id:
        return True
    if _is_team_staff_or_mentor(user, task.team_semester):
        return True
    return task.status_id != DONE_STATUS_ID and new_status_id != DONE_STATUS_ID


def can_view_project_task_comments(user: User, task: ProjectTask) -> bool:
    """Проверяет право просмотра комментариев к задаче."""
    return can_view_project_task(user, task.team_semester)


def can_comment_project_task(user: User, task: ProjectTask) -> bool:
    """Проверяет право добавления комментария к задаче."""
    return can_view_project_task(user, task.team_semester)


def _can_manage_own_comment(user: User, comment: ProjectTaskComment) -> bool:
    if not can_view_project_task(user, comment.task.team_semester):
        return False
    return comment.author_id == user.pk


def can_edit_project_task_comment(user: User, comment: ProjectTaskComment) -> bool:
    """Проверяет право редактирования собственного комментария при активном доступе."""
    return _can_manage_own_comment(user, comment)


def can_delete_project_task_comment(user: User, comment: ProjectTaskComment) -> bool:
    """Проверяет право удаления собственного комментария при активном доступе."""
    return _can_manage_own_comment(user, comment)


def can_view_project_task_artifacts(user: User, task: ProjectTask) -> bool:
    """Проверяет право просмотра и скачивания артефактов задачи."""
    return can_view_project_task(user, task.team_semester)


def can_add_project_task_artifact(user: User, task: ProjectTask) -> bool:
    """Проверяет право добавления артефакта к задаче."""
    return can_view_project_task(user, task.team_semester)


def can_view_project_task_subtasks(user: User, task: ProjectTask) -> bool:
    """Проверяет право просмотра подзадач карточки."""
    return can_view_project_task(user, task.team_semester)


def can_manage_project_task_subtasks(user: User, task: ProjectTask) -> bool:
    """Проверяет право создания, редактирования и удаления подзадач карточки."""
    if not can_view_project_task(user, task.team_semester):
        return False
    if _is_task_manager(user, task.team_semester):
        return True
    return task.assignees.filter(pk=user.pk).exists()


def can_toggle_project_task_subtask(
    user: User, subtask: ProjectTaskSubtask
) -> bool:
    """Проверяет право переключения статуса выполнения подзадачи."""
    if not can_view_project_task(user, subtask.task.team_semester):
        return False
    if can_manage_project_task_subtasks(user, subtask.task):
        return True
    return subtask.assignees.filter(pk=user.pk).exists()


def can_create_project_task_subtask(user: User, task: ProjectTask) -> bool:
    """Проверяет право создания подзадачи."""
    return can_manage_project_task_subtasks(user, task)


def can_edit_project_task_subtask(
    user: User, target: ProjectTask | ProjectTaskSubtask
) -> bool:
    """Проверяет право редактирования подзадачи (обязательные подзадачи редактировать в API нельзя)."""
    if isinstance(target, ProjectTaskSubtask):
        if target.is_required:
            return False
        return can_manage_project_task_subtasks(user, target.task)
    return can_manage_project_task_subtasks(user, target)


def can_delete_project_task_subtask(
    user: User, target: ProjectTask | ProjectTaskSubtask
) -> bool:
    """Проверяет право удаления подзадачи (обязательные подзадачи удалять в API нельзя)."""
    if isinstance(target, ProjectTaskSubtask):
        if target.is_required:
            return False
        return can_manage_project_task_subtasks(user, target.task)
    return can_manage_project_task_subtasks(user, target)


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


def can_view_workflow_team_info(
    user: User,
    team_semester: TeamSemester,
    *,
    home_group_semester: StudyGroupSemester | None = None,
    home_group_semester_loaded: bool = False,
) -> bool:
    """Проверяет право просмотра карточки информации о команде (включая наставника домашней группы)."""
    if can_view_project_task(user, team_semester):
        return True
    if get_role_code(user) == "mentor" and team_semester.team.home_study_group_id is not None:
        home_group = team_semester.team.home_study_group
        if home_group_semester_loaded:
            if home_group_semester is not None:
                return any(m.pk == user.pk for m in home_group_semester.mentors.all())
            return home_group is not None and home_group.mentor_id == user.pk
        sgs = (
            StudyGroupSemester.objects.filter(
                study_group_id=team_semester.team.home_study_group_id,
                semester_id=team_semester.semester_id,
            )
            .only("id")
            .first()
        )
        if sgs is not None:
            return sgs.mentors.filter(pk=user.pk).exists()
        return home_group is not None and home_group.mentor_id == user.pk
    return False
