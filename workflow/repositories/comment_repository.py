"""Репозиторий комментариев к задачам проекта."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from django.db.models import QuerySet

from workflow.models import ProjectTask, ProjectTaskComment


class WorkflowTaskCommentRepository:
    """ORM-операции над комментариями к задачам проекта."""

    def get_task_comments_queryset(self, task_id: int) -> QuerySet[ProjectTaskComment]:
        return (
            ProjectTaskComment.objects.select_related("author")
            .filter(task_id=task_id)
            .order_by("id")
        )

    def create_comment(
        self, *, task: ProjectTask, author: Any, text: str
    ) -> ProjectTaskComment:
        return ProjectTaskComment.objects.create(task=task, author=author, text=text)

    def get_comment_for_update(
        self,
        *,
        comment_id: int,
        task_id: int,
        team_semester_id: int,
    ) -> ProjectTaskComment | None:
        return (
            ProjectTaskComment.objects.select_for_update(of=("self",))
            .select_related(
                "task",
                "task__team_semester",
                "task__team_semester__team__home_study_group",
                "author",
            )
            .filter(
                pk=comment_id,
                task_id=task_id,
                task__team_semester_id=team_semester_id,
            )
            .first()
        )

    def update_comment_text(
        self,
        comment: ProjectTaskComment,
        *,
        text: str,
        updated_at: datetime,
    ) -> ProjectTaskComment:
        comment.text = text
        comment.updated_at = updated_at
        comment.save(update_fields=["text", "updated_at"])
        return comment

    def delete_comment(self, comment: ProjectTaskComment) -> None:
        comment.delete()
