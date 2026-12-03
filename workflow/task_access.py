"""Обратная совместимость: реэкспорт доменных правил доступа к задачам."""

from workflow.domain.task_access import (
    can_comment_project_task,
    can_create_project_task,
    can_delete_project_task_comment,
    can_edit_project_task,
    can_edit_project_task_comment,
    can_move_project_task,
    can_view_project_task,
    can_view_project_task_comments,
)

__all__ = [
    "can_comment_project_task",
    "can_create_project_task",
    "can_delete_project_task_comment",
    "can_edit_project_task",
    "can_edit_project_task_comment",
    "can_move_project_task",
    "can_view_project_task",
    "can_view_project_task_comments",
]
