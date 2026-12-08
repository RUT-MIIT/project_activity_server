"""DTO для артефактов задач проекта."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.urls import reverse
from django.utils import timezone

from workflow.dto.common import serialize_workflow_author
from workflow.models import ProjectTaskArtifact


def build_artifact_url(
    artifact: ProjectTaskArtifact, *, team_semester_id: int | None = None
) -> str:
    """Возвращает внешнюю ссылку для link или защищённый API-путь скачивания для file."""
    if artifact.type == ProjectTaskArtifact.Type.LINK:
        return artifact.external_url or ""
    ts_id = (
        team_semester_id
        if team_semester_id is not None
        else artifact.task.team_semester_id
    )
    return reverse(
        "workflow:task-artifact-download",
        args=[ts_id, artifact.task_id, artifact.pk],
    )


class ProjectTaskArtifactDTO:
    """DTO ответа с данными артефакта карточки задачи."""

    def __init__(
        self,
        artifact: ProjectTaskArtifact,
        *,
        team_semester_id: int | None = None,
    ) -> None:
        self.id = artifact.pk
        self.task_id = artifact.task_id
        self.title = artifact.title
        self.type = artifact.type
        self.url = build_artifact_url(artifact, team_semester_id=team_semester_id)
        self.original_name = artifact.original_name
        self.mime_type = artifact.mime_type
        self.size = artifact.file_size
        self.author = serialize_workflow_author(artifact.author)
        self.created_at = timezone.localtime(artifact.created_at).isoformat()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "title": self.title,
            "type": self.type,
            "url": self.url,
            "original_name": self.original_name,
            "mime_type": self.mime_type,
            "size": self.size,
            "author": self.author,
            "created_at": self.created_at,
        }


class TeamArtifactDTO:
    """DTO элемента сводного списка артефактов команды."""

    def __init__(
        self,
        artifact: ProjectTaskArtifact,
        *,
        team_semester_id: int | None = None,
    ) -> None:
        self.id = artifact.pk
        self.title = artifact.title
        self.type = artifact.type
        self.url = build_artifact_url(artifact, team_semester_id=team_semester_id)
        self.original_name = artifact.original_name
        self.mime_type = artifact.mime_type
        self.size = artifact.file_size
        self.author = serialize_workflow_author(artifact.author)
        self.task = {
            "id": artifact.task_id,
            "title": artifact.task.title,
        }
        self.created_at = timezone.localtime(artifact.created_at).isoformat()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "type": self.type,
            "url": self.url,
            "original_name": self.original_name,
            "mime_type": self.mime_type,
            "size": self.size,
            "author": self.author,
            "task": self.task,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class ArtifactDownloadDTO:
    """DTO потоковой выдачи файла артефакта."""

    file_handle: Any
    filename: str
    content_type: str
    as_attachment: bool
