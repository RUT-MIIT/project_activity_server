"""Обратная совместимость: реэкспорт доменных правил доступа к задачам."""

from workflow.domain.task_access import (
    can_create_project_task,
    can_edit_project_task,
    can_move_project_task,
    can_view_project_task,
)

__all__ = [
    "can_create_project_task",
    "can_edit_project_task",
    "can_move_project_task",
    "can_view_project_task",
]
