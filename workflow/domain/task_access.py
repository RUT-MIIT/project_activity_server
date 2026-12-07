"""Доменные правила доступа к задачам проекта."""

from __future__ import annotations

from accounts.models import User
from teams.domain.institute_access import get_role_code, get_user_institute_codes
from teams.models import TeamSemester
from workflow.models import ProjectTask, ProjectTaskComment


def can_create_project_task(user: User, team_semester: TeamSemester) -> bool:
    return _has_team_task_access(user, team_semester)


def can_view_project_task(user: User, team_semester: TeamSemester) -> bool:
    return _has_team_task_access(user, team_semester)


def _is_task_author_or_assignee(user: User, task: ProjectTask) -> bool:
    return task.created_by_id == user.pk or task.assignees.filter(pk=user.pk).exists()


def can_move_project_task(user: User, task: ProjectTask) -> bool:
    if not can_view_project_task(user, task.team_semester):
        return False
    return _is_task_author_or_assignee(user, task)


def can_edit_project_task(user: User, task: ProjectTask) -> bool:
    """Проверяет право редактирования карточки с учётом роли и признака обязательности."""
    if not can_view_project_task(user, task.team_semester):
        return False
    role = get_role_code(user)
    if role in {"admin", "cpds"} or task.team_semester.captain_id == user.pk:
        return True
    if task.is_required and task.team_semester.members.filter(user_id=user.pk).exists():
        return True
    return _is_task_author_or_assignee(user, task)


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
    return can_edit_project_task(user, task)


def can_create_project_task_subtask(user: User, task: ProjectTask) -> bool:
    """Проверяет право создания подзадачи."""
    return can_manage_project_task_subtasks(user, task)


def can_edit_project_task_subtask(user: User, task: ProjectTask) -> bool:
    """Проверяет право редактирования подзадачи."""
    return can_manage_project_task_subtasks(user, task)


def can_delete_project_task_subtask(user: User, task: ProjectTask) -> bool:
    """Проверяет право удаления подзадачи."""
    return can_manage_project_task_subtasks(user, task)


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
