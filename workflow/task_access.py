"""Обратная совместимость: реэкспорт доменных правил доступа к задачам."""

from workflow.domain.task_access import (
    can_add_project_task_artifact,
    can_comment_project_task,
    can_create_project_task,
    can_create_project_task_subtask,
    can_delete_project_task_comment,
    can_delete_project_task_subtask,
    can_edit_project_task,
    can_edit_project_task_comment,
    can_edit_project_task_subtask,
    can_manage_project_task_subtasks,
    can_move_project_task,
    can_view_project_task,
    can_view_project_task_artifacts,
    can_view_project_task_comments,
    can_view_project_task_subtasks,
)

__all__ = [
    "can_add_project_task_artifact",
    "can_comment_project_task",
    "can_create_project_task",
    "can_create_project_task_subtask",
    "can_delete_project_task_comment",
    "can_delete_project_task_subtask",
    "can_edit_project_task",
    "can_edit_project_task_comment",
    "can_edit_project_task_subtask",
    "can_manage_project_task_subtasks",
    "can_move_project_task",
    "can_view_project_task",
    "can_view_project_task_artifacts",
    "can_view_project_task_comments",
    "can_view_project_task_subtasks",
]
