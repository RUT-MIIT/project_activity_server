"""Доменная логика построения снимков и diff истории изменений задачи."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any

from django.db import transaction
from django.utils import timezone

from workflow.models import (
    ProjectTask,
    ProjectTaskArtifact,
    ProjectTaskComment,
    ProjectTaskEvent,
    ProjectTaskSubtask,
)
from workflow.repositories.task_repository import WorkflowTaskRepository


def _named_value(obj: Any, name: str) -> dict[str, Any]:
    return {"id": obj.pk, "name": name}


def _person(user: Any) -> dict[str, Any]:
    return _named_value(user, user.get_full_name() or f"Пользователь №{user.pk}")


def build_task_snapshot(task: ProjectTask) -> dict[str, Any]:
    """Строит нормализованный снимок полей и связей задачи для журнала событий."""
    return {
        "title": task.title,
        "description": task.description,
        "start_date": task.start_date.isoformat() if task.start_date else None,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "stage": _named_value(task.stage, task.stage.title),
        "status": _named_value(task.status, task.status.code),
        "assignees": [_person(user) for user in task.assignees.order_by("pk")],
        "activity_areas": [
            _named_value(area, area.title) for area in task.activity_areas.order_by("pk")
        ],
    }


def _identity(value: Any) -> Any:
    if isinstance(value, dict):
        return value["id"]
    if isinstance(value, list):
        return [item["id"] for item in value]
    return value


def build_creation_changes(task: ProjectTask) -> dict[str, Any]:
    return {
        field: {"before": None, "after": value}
        for field, value in build_task_snapshot(task).items()
    }


def build_update_changes(
    before: dict[str, Any], after: dict[str, Any]
) -> dict[str, Any]:
    return {
        field: {"before": before[field], "after": value}
        for field, value in after.items()
        if _identity(before[field]) != _identity(value)
    }


def record_task_creation(
    task: ProjectTask,
    *,
    actor: Any,
    task_repo: WorkflowTaskRepository | None = None,
) -> ProjectTaskEvent:
    repo = task_repo or WorkflowTaskRepository()
    return repo.create_task_event(
        task=task,
        kind=ProjectTaskEvent.Kind.CREATED,
        actor=_person(actor),
        changes=build_creation_changes(task),
    )


def build_comment_addition_changes(comment: ProjectTaskComment) -> dict[str, Any]:
    """Строит снимок добавленного комментария для события истории."""
    return {
        "comment": {
            "before": None,
            "after": {
                "id": comment.pk,
                "text": comment.text,
            },
        }
    }


def record_task_comment_creation(
    comment: ProjectTaskComment,
    *,
    actor: Any,
    task_repo: WorkflowTaskRepository | None = None,
) -> ProjectTaskEvent:
    repo = task_repo or WorkflowTaskRepository()
    return repo.create_task_event(
        task=comment.task,
        kind=ProjectTaskEvent.Kind.COMMENT_ADDED,
        actor=_person(actor),
        changes=build_comment_addition_changes(comment),
    )


def build_artifact_addition_changes(
    artifact: ProjectTaskArtifact, *, url: str
) -> dict[str, Any]:
    """Строит снимок добавленного артефакта для события истории."""
    return {
        "artifact": {
            "before": None,
            "after": {
                "id": artifact.pk,
                "title": artifact.title,
                "type": artifact.type,
                "url": url,
                "original_name": artifact.original_name,
            },
        }
    }


def record_task_artifact_creation(
    artifact: ProjectTaskArtifact,
    *,
    actor: Any,
    url: str,
    task_repo: WorkflowTaskRepository | None = None,
) -> ProjectTaskEvent:
    repo = task_repo or WorkflowTaskRepository()
    return repo.create_task_event(
        task=artifact.task,
        kind=ProjectTaskEvent.Kind.ARTIFACT_ADDED,
        actor=_person(actor),
        changes=build_artifact_addition_changes(artifact, url=url),
    )


def build_subtask_snapshot(subtask: ProjectTaskSubtask) -> dict[str, Any]:
    """Строит нормализованный снимок подзадачи для журнала событий."""
    return {
        "id": subtask.pk,
        "text": subtask.text,
        "isCompleted": subtask.is_completed,
        "completed_by": (
            _person(subtask.completed_by)
            if subtask.completed_by_id is not None and subtask.completed_by is not None
            else None
        ),
        "completed_at": (
            timezone.localtime(subtask.completed_at).isoformat()
            if subtask.completed_at is not None
            else None
        ),
        "assignees": [_person(user) for user in subtask.assignees.order_by("pk")],
        "activity_areas": [
            _named_value(area, area.title)
            for area in subtask.activity_areas.order_by("pk")
        ],
    }


def build_subtask_creation_changes(subtask: ProjectTaskSubtask) -> dict[str, Any]:
    """Строит снимок созданной подзадачи для события истории."""
    return {
        "subtask": {
            "before": None,
            "after": build_subtask_snapshot(subtask),
        }
    }


def build_subtask_update_changes(
    before: dict[str, Any], after: dict[str, Any]
) -> dict[str, Any]:
    """Строит снимок изменённой подзадачи для события истории."""
    return {
        "subtask": {
            "before": before,
            "after": after,
        }
    }


def build_subtask_deletion_changes(before: dict[str, Any]) -> dict[str, Any]:
    """Строит снимок удалённой подзадачи для события истории."""
    return {
        "subtask": {
            "before": before,
            "after": None,
        }
    }


def record_task_subtask_creation(
    subtask: ProjectTaskSubtask,
    *,
    actor: Any,
    task_repo: WorkflowTaskRepository | None = None,
) -> ProjectTaskEvent:
    repo = task_repo or WorkflowTaskRepository()
    return repo.create_task_event(
        task=subtask.task,
        kind=ProjectTaskEvent.Kind.SUBTASK_CREATED,
        actor=_person(actor),
        changes=build_subtask_creation_changes(subtask),
    )


def record_task_subtask_update(
    task: ProjectTask,
    *,
    before: dict[str, Any],
    after: dict[str, Any],
    actor: Any,
    task_repo: WorkflowTaskRepository | None = None,
) -> ProjectTaskEvent:
    repo = task_repo or WorkflowTaskRepository()
    return repo.create_task_event(
        task=task,
        kind=ProjectTaskEvent.Kind.SUBTASK_UPDATED,
        actor=_person(actor),
        changes=build_subtask_update_changes(before, after),
    )


def record_task_subtask_deletion(
    task: ProjectTask,
    *,
    before: dict[str, Any],
    actor: Any,
    task_repo: WorkflowTaskRepository | None = None,
) -> ProjectTaskEvent:
    repo = task_repo or WorkflowTaskRepository()
    return repo.create_task_event(
        task=task,
        kind=ProjectTaskEvent.Kind.SUBTASK_DELETED,
        actor=_person(actor),
        changes=build_subtask_deletion_changes(before),
    )


@contextmanager
def capture_task_update(
    task_id: int,
    *,
    actor: Any,
    task_repo: WorkflowTaskRepository | None = None,
):
    """Yield the locked card for saving field and relation changes."""
    repo = task_repo or WorkflowTaskRepository()
    with transaction.atomic():
        task = repo.get_task_for_update(task_id)
        before = build_task_snapshot(task)
        yield task
        task.refresh_from_db()
        after = build_task_snapshot(task)
        changes = build_update_changes(before, after)
        if changes:
            repo.create_task_event(
                task=task,
                kind=ProjectTaskEvent.Kind.UPDATED,
                actor=_person(actor),
                changes=changes,
            )
