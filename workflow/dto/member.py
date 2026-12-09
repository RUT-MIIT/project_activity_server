"""DTO карточки участника команды в семестре для workflow."""

from __future__ import annotations

from typing import Any

from django.utils import timezone

from teams.models import TeamSemesterMember
from workflow.dto.artifact import TeamArtifactDTO
from workflow.dto.common import serialize_workflow_author
from workflow.dto.dashboard import ProjectDashboardTaskDTO
from workflow.dto.team import WorkflowTeamMemberDTO
from workflow.models import ProjectTaskComment


class MemberProgressDTO:
    """Прогресс участника по его неархивным задачам."""

    def __init__(
        self, *, total_tasks: int, completed_tasks: int, progress_percent: int
    ) -> None:
        self.total_tasks = total_tasks
        self.completed_tasks = completed_tasks
        self.progress_percent = progress_percent

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_tasks": self.total_tasks,
            "completed_tasks": self.completed_tasks,
            "progress_percent": self.progress_percent,
        }


class MemberCommentDTO:
    """Комментарий участника с краткими данными задачи."""

    def __init__(self, comment: ProjectTaskComment) -> None:
        self.id = comment.pk
        self.text = comment.text
        self.author = serialize_workflow_author(comment.author)
        self.task = {"id": comment.task_id, "title": comment.task.title}
        self.created_at = timezone.localtime(comment.created_at).isoformat()
        self.updated_at = (
            timezone.localtime(comment.updated_at).isoformat()
            if comment.updated_at is not None
            else None
        )
        self.is_edited = comment.updated_at is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "author": self.author,
            "task": self.task,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "is_edited": self.is_edited,
        }


class WorkflowMemberInfoDTO:
    """Участник: профиль, задачи с подзадачами, прогресс, артефакты, комментарии."""

    def __init__(
        self,
        *,
        team_semester_id: int,
        member: TeamSemesterMember,
        progress: MemberProgressDTO,
        tasks: list[ProjectDashboardTaskDTO],
        artifacts_total: int,
        artifacts: list[TeamArtifactDTO],
        comments_total: int,
        comments: list[MemberCommentDTO],
    ) -> None:
        self.team_semester_id = team_semester_id
        self.member = WorkflowTeamMemberDTO(member)
        self.progress = progress
        self.tasks = tasks
        self.artifacts_total = artifacts_total
        self.artifacts = artifacts
        self.comments_total = comments_total
        self.comments = comments

    def to_dict(self) -> dict[str, Any]:
        return {
            "team_semester_id": self.team_semester_id,
            "member": self.member.to_dict(),
            "progress": self.progress.to_dict(),
            "tasks": [task.to_dict() for task in self.tasks],
            "artifacts_total": self.artifacts_total,
            "artifacts": [artifact.to_dict() for artifact in self.artifacts],
            "comments_total": self.comments_total,
            "comments": [comment.to_dict() for comment in self.comments],
        }
