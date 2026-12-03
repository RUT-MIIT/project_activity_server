"""DTO для комментариев к задачам проекта."""

from __future__ import annotations

from typing import Any

from django.utils import timezone

from workflow.domain.task_access import (
    can_delete_project_task_comment,
    can_edit_project_task_comment,
)
from workflow.models import ProjectTaskComment


def _serialize_comment_author(author: Any) -> dict[str, Any]:
    return {
        "id": author.pk,
        "first_name": author.first_name,
        "last_name": author.last_name,
        "full_name": author.get_full_name() or f"Пользователь №{author.pk}",
    }


class ProjectTaskCommentDTO:
    """DTO ответа с данными комментария к задаче."""

    def __init__(
        self,
        comment: ProjectTaskComment,
        *,
        actor: Any,
        has_task_access: bool | None = None,
    ) -> None:
        self.id = comment.pk
        self.task_id = comment.task_id
        self.text = comment.text
        self.author = _serialize_comment_author(comment.author)
        self.created_at = timezone.localtime(comment.created_at).isoformat()
        self.updated_at = (
            timezone.localtime(comment.updated_at).isoformat()
            if comment.updated_at is not None
            else None
        )
        self.is_edited = comment.updated_at is not None
        if has_task_access is None:
            self.can_edit = can_edit_project_task_comment(actor, comment)
            self.can_delete = can_delete_project_task_comment(actor, comment)
        else:
            is_author = comment.author_id == actor.pk
            self.can_edit = has_task_access and is_author
            self.can_delete = has_task_access and is_author

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "text": self.text,
            "author": self.author,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "is_edited": self.is_edited,
            "can_edit": self.can_edit,
            "can_delete": self.can_delete,
        }
