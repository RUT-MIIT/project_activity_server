"""Репозиторий чтения информации об участнике команды в семестре."""

from __future__ import annotations

from teams.models import TeamSemesterMember
from workflow.constants import ARCHIVED_STATUS_ID
from workflow.models import ProjectTaskArtifact, ProjectTaskComment


class WorkflowMemberRepository:
    """ORM-запросы карточки участника команды (без N+1)."""

    def get_member(
        self, *, team_semester_id: int, user_id: int
    ) -> TeamSemesterMember | None:
        return (
            TeamSemesterMember.objects.select_related("user", "user__study_group")
            .filter(team_semester_id=team_semester_id, user_id=user_id)
            .first()
        )

    def get_member_comments(
        self, *, team_semester_id: int, user_id: int, limit: int
    ) -> tuple[int, list[ProjectTaskComment]]:
        queryset = ProjectTaskComment.objects.filter(
            task__team_semester_id=team_semester_id, author_id=user_id
        ).exclude(task__status_id=ARCHIVED_STATUS_ID)
        total = queryset.count()
        items = list(
            queryset.select_related("author", "task")
            .defer("task__description")
            .order_by("-id")[:limit]
        )
        return total, items

    def get_member_artifacts(
        self, *, team_semester_id: int, user_id: int, limit: int
    ) -> tuple[int, list[ProjectTaskArtifact]]:
        queryset = ProjectTaskArtifact.objects.filter(
            task__team_semester_id=team_semester_id, author_id=user_id
        ).exclude(task__status_id=ARCHIVED_STATUS_ID)
        total = queryset.count()
        items = list(
            queryset.select_related("author", "task")
            .defer("task__description")
            .order_by("-id")[:limit]
        )
        return total, items
