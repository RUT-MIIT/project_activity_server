"""Обратная совместимость: реэкспорт доменной логики истории изменений задач."""

from workflow.domain.task_history import (
    build_artifact_addition_changes,
    build_comment_addition_changes,
    build_creation_changes,
    build_task_snapshot,
    build_update_changes,
    capture_task_update,
    record_task_artifact_creation,
    record_task_comment_creation,
    record_task_creation,
)
from workflow.models import ProjectTaskEvent

__all__ = [
    "ProjectTaskEvent",
    "build_artifact_addition_changes",
    "build_comment_addition_changes",
    "build_creation_changes",
    "build_task_snapshot",
    "build_update_changes",
    "capture_task_update",
    "record_task_artifact_creation",
    "record_task_comment_creation",
    "record_task_creation",
]
