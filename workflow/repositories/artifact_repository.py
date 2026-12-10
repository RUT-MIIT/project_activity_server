"""Репозиторий артефактов задач проекта."""

from __future__ import annotations

from contextlib import suppress
from typing import Any

from django.db.models import QuerySet

from teams.models import TeamSemester
from workflow.models import ProjectTask, ProjectTaskArtifact


class WorkflowTaskArtifactRepository:
    """ORM-операции над артефактами задач проекта."""

    def get_team_semester_for_artifacts(
        self, team_semester_id: int
    ) -> TeamSemester | None:
        return (
            TeamSemester.objects.select_related("team__home_study_group")
            .filter(pk=team_semester_id)
            .first()
        )

    def get_team_artifacts_queryset(
        self,
        team_semester_id: int,
        *,
        artifact_type: str | None = None,
    ) -> QuerySet[ProjectTaskArtifact]:
        queryset = (
            ProjectTaskArtifact.objects.select_related("author", "task")
            .defer("task__description")
            .filter(task__team_semester_id=team_semester_id)
            .order_by("-created_at", "-id")
        )
        if artifact_type is not None:
            queryset = queryset.filter(type=artifact_type)
        return queryset

    def get_recent_team_artifacts(
        self,
        team_semester_id: int,
        *,
        limit: int,
        artifact_type: str | None = None,
    ) -> list[ProjectTaskArtifact]:
        return list(
            self.get_team_artifacts_queryset(
                team_semester_id, artifact_type=artifact_type
            )[:limit]
        )

    def get_task_artifacts_queryset(
        self, task_id: int
    ) -> QuerySet[ProjectTaskArtifact]:
        return (
            ProjectTaskArtifact.objects.select_related("author", "task")
            .filter(task_id=task_id)
            .order_by("-id")
        )

    def get_artifact_with_task(
        self,
        *,
        artifact_id: int,
        task_id: int,
        team_semester_id: int,
    ) -> ProjectTaskArtifact | None:
        return (
            ProjectTaskArtifact.objects.select_related(
                "task",
                "task__team_semester",
                "task__team_semester__team__home_study_group",
                "author",
            )
            .filter(
                pk=artifact_id,
                task_id=task_id,
                task__team_semester_id=team_semester_id,
            )
            .first()
        )

    def create_link_artifact(
        self,
        *,
        task: ProjectTask,
        author: Any,
        title: str,
        external_url: str,
    ) -> ProjectTaskArtifact:
        return ProjectTaskArtifact.objects.create(
            task=task,
            author=author,
            type=ProjectTaskArtifact.Type.LINK,
            title=title,
            external_url=external_url,
            original_name=None,
            mime_type=None,
            file_size=None,
        )

    def create_file_artifact(
        self,
        *,
        task: ProjectTask,
        author: Any,
        title: str,
        uploaded_file: Any,
        original_name: str,
        mime_type: str,
        file_size: int,
    ) -> ProjectTaskArtifact:
        artifact = ProjectTaskArtifact(
            task=task,
            author=author,
            type=ProjectTaskArtifact.Type.FILE,
            title=title,
            external_url=None,
            file=uploaded_file,
            original_name=original_name,
            mime_type=mime_type,
            file_size=file_size,
        )
        try:
            artifact.save()
        except Exception:
            if artifact.file and artifact.file.name:
                with suppress(Exception):
                    artifact.file.storage.delete(artifact.file.name)
            raise
        return artifact
