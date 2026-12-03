"""Сервис управления комментариями к задачам проекта."""

from __future__ import annotations

from typing import Any

from django.db import transaction
from django.utils import timezone

from workflow.constants import COMMENT_MAX_LENGTH
from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.domain.task_access import (
    can_comment_project_task,
    can_delete_project_task_comment,
    can_edit_project_task_comment,
    can_view_project_task_comments,
)
from workflow.domain.task_history import record_task_comment_creation
from workflow.dto.comment import ProjectTaskCommentDTO
from workflow.repositories.comment_repository import WorkflowTaskCommentRepository
from workflow.repositories.task_repository import WorkflowTaskRepository


class ProjectTaskCommentService:
    """Оркестрация операций чтения, создания, редактирования и удаления комментариев."""

    def __init__(
        self,
        *,
        task_repo: WorkflowTaskRepository | None = None,
        comment_repo: WorkflowTaskCommentRepository | None = None,
    ) -> None:
        self.task_repo = task_repo or WorkflowTaskRepository()
        self.comment_repo = comment_repo or WorkflowTaskCommentRepository()

    def _normalize_text(self, text: Any) -> str:
        if not isinstance(text, str):
            raise WorkflowValidationError(
                {"text": "Текст комментария должен быть строкой."}
            )
        normalized = text.strip()
        if not normalized:
            raise WorkflowValidationError(
                {"text": "Текст комментария не может быть пустым."}
            )
        if len(normalized) > COMMENT_MAX_LENGTH:
            raise WorkflowValidationError(
                {
                    "text": (
                        f"Текст комментария не может превышать "
                        f"{COMMENT_MAX_LENGTH} символов."
                    )
                }
            )
        return normalized

    def list_comments(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
    ) -> list[ProjectTaskCommentDTO]:
        task = self.task_repo.get_task_with_team_semester(task_id, team_semester_id)
        if task is None:
            raise WorkflowNotFoundError("Задача не найдена.")
        if not can_view_project_task_comments(actor, task):
            raise WorkflowPermissionError("Нет доступа к комментариям этой задачи.")
        comments = self.comment_repo.get_task_comments_queryset(task.pk)
        return [
            ProjectTaskCommentDTO(comment, actor=actor, has_task_access=True)
            for comment in comments
        ]

    @transaction.atomic
    def add_comment(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
        text: Any,
    ) -> ProjectTaskCommentDTO:
        task = self.task_repo.get_task_with_team_semester_for_update(
            task_id, team_semester_id
        )
        if task is None:
            raise WorkflowNotFoundError("Задача не найдена.")
        if not can_comment_project_task(actor, task):
            raise WorkflowPermissionError("Нет доступа к комментированию этой задачи.")

        normalized_text = self._normalize_text(text)
        comment = self.comment_repo.create_comment(
            task=task, author=actor, text=normalized_text
        )
        record_task_comment_creation(comment, actor=actor, task_repo=self.task_repo)
        return ProjectTaskCommentDTO(comment, actor=actor, has_task_access=True)

    @transaction.atomic
    def update_comment(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
        comment_id: int,
        text: Any,
    ) -> ProjectTaskCommentDTO:
        comment = self.comment_repo.get_comment_for_update(
            comment_id=comment_id,
            task_id=task_id,
            team_semester_id=team_semester_id,
        )
        if comment is None:
            raise WorkflowNotFoundError("Комментарий не найден.")
        if not can_edit_project_task_comment(actor, comment):
            raise WorkflowPermissionError(
                "Нет доступа к редактированию этого комментария."
            )

        normalized_text = self._normalize_text(text)
        if normalized_text != comment.text:
            comment = self.comment_repo.update_comment_text(
                comment,
                text=normalized_text,
                updated_at=timezone.now(),
            )
        return ProjectTaskCommentDTO(comment, actor=actor, has_task_access=True)

    @transaction.atomic
    def delete_comment(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
        comment_id: int,
    ) -> None:
        comment = self.comment_repo.get_comment_for_update(
            comment_id=comment_id,
            task_id=task_id,
            team_semester_id=team_semester_id,
        )
        if comment is None:
            raise WorkflowNotFoundError("Комментарий не найден.")
        if not can_delete_project_task_comment(actor, comment):
            raise WorkflowPermissionError("Нет доступа к удалению этого комментария.")
        self.comment_repo.delete_comment(comment)
