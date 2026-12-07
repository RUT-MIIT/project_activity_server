"""Обратная совместимость: реэкспорт доменной логики истории изменений задач."""

from workflow.domain.task_history import (
    build_artifact_addition_changes,
    build_comment_addition_changes,
    build_creation_changes,
    build_subtask_creation_changes,
    build_subtask_deletion_changes,
    build_subtask_snapshot,
    build_subtask_update_changes,
    build_task_snapshot,
    build_update_changes,
    capture_task_update,
    record_task_artifact_creation,
    record_task_comment_creation,
    record_task_creation,
    record_task_subtask_creation,
    record_task_subtask_deletion,
    record_task_subtask_update,
)
from workflow.models import ProjectTaskEvent

__all__ = [
    "ProjectTaskEvent",
    "build_artifact_addition_changes",
    "build_comment_addition_changes",
    "build_creation_changes",
    "build_subtask_creation_changes",
    "build_subtask_deletion_changes",
    "build_subtask_snapshot",
    "build_subtask_update_changes",
    "build_task_snapshot",
    "build_update_changes",
    "capture_task_update",
    "record_task_artifact_creation",
    "record_task_comment_creation",
    "record_task_creation",
    "record_task_subtask_creation",
    "record_task_subtask_deletion",
    "record_task_subtask_update",
]
