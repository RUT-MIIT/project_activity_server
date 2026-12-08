"""Сервис управления артефактами задач проекта."""

from __future__ import annotations

from contextlib import suppress
import mimetypes
import posixpath
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator
from django.db import transaction

from workflow.constants import (
    ARTIFACT_ALLOWED_EXTENSIONS,
    ARTIFACT_INLINE_EXTENSIONS,
    ARTIFACT_MAX_FILE_SIZE_BYTES,
    ARTIFACT_TITLE_MAX_LENGTH,
    ARTIFACT_URL_MAX_LENGTH,
    RECENT_ARTIFACTS_DEFAULT_LIMIT,
    RECENT_ARTIFACTS_MAX_LIMIT,
)
from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.domain.task_access import (
    can_add_project_task_artifact,
    can_view_project_task,
    can_view_project_task_artifacts,
)
from workflow.domain.task_history import record_task_artifact_creation
from workflow.dto.artifact import (
    ArtifactDownloadDTO,
    ProjectTaskArtifactDTO,
    TeamArtifactDTO,
    build_artifact_url,
)
from workflow.models import ProjectTaskArtifact
from workflow.repositories.artifact_repository import WorkflowTaskArtifactRepository
from workflow.repositories.task_repository import WorkflowTaskRepository

_EXTERNAL_URL_VALIDATOR = URLValidator(schemes=["http", "https"])


class ProjectTaskArtifactService:
    """Оркестрация операций чтения, добавления и защищённого скачивания артефактов."""

    def __init__(
        self,
        *,
        task_repo: WorkflowTaskRepository | None = None,
        artifact_repo: WorkflowTaskArtifactRepository | None = None,
        max_file_size_bytes: int = ARTIFACT_MAX_FILE_SIZE_BYTES,
    ) -> None:
        self.task_repo = task_repo or WorkflowTaskRepository()
        self.artifact_repo = artifact_repo or WorkflowTaskArtifactRepository()
        self.max_file_size_bytes = max_file_size_bytes

    def _normalize_title(self, title: Any) -> str:
        if not isinstance(title, str):
            raise WorkflowValidationError(
                {"title": "Название артефакта должно быть строкой."}
            )
        normalized = title.strip()
        if not normalized:
            raise WorkflowValidationError(
                {"title": "Название артефакта не может быть пустым."}
            )
        if len(normalized) > ARTIFACT_TITLE_MAX_LENGTH:
            raise WorkflowValidationError(
                {
                    "title": (
                        f"Название артефакта не может превышать "
                        f"{ARTIFACT_TITLE_MAX_LENGTH} символов."
                    )
                }
            )
        return normalized

    def _normalize_type(self, artifact_type: Any) -> str:
        if artifact_type not in (
            ProjectTaskArtifact.Type.FILE,
            ProjectTaskArtifact.Type.LINK,
        ):
            raise WorkflowValidationError(
                {"type": "Укажите допустимый тип артефакта: 'file' или 'link'."}
            )
        return str(artifact_type)

    def _validate_external_url(self, url: Any) -> str:
        if not isinstance(url, str):
            raise WorkflowValidationError(
                {"url": "Для артефакта типа 'link' необходимо указать URL."}
            )
        normalized = url.strip()
        if not normalized:
            raise WorkflowValidationError(
                {"url": "Для артефакта типа 'link' необходимо указать URL."}
            )
        if len(normalized) > ARTIFACT_URL_MAX_LENGTH:
            raise WorkflowValidationError(
                {
                    "url": (
                        f"Длина URL не может превышать "
                        f"{ARTIFACT_URL_MAX_LENGTH} символов."
                    )
                }
            )
        try:
            _EXTERNAL_URL_VALIDATOR(normalized)
        except DjangoValidationError as exc:
            raise WorkflowValidationError(
                {"url": "Укажите корректный URL со схемой http:// или https://."}
            ) from exc
        return normalized

    def _extract_file_metadata(self, uploaded_file: Any) -> tuple[str, str, int]:
        if uploaded_file is None:
            raise WorkflowValidationError(
                {"file": "Для артефакта типа 'file' необходимо прикрепить файл."}
            )

        raw_name = getattr(uploaded_file, "name", "") or ""
        base_name = posixpath.basename(str(raw_name).replace("\\", "/")).strip()
        _, raw_ext = posixpath.splitext(base_name)
        ext = raw_ext.lstrip(".").lower()
        if not base_name or not ext or ext not in ARTIFACT_ALLOWED_EXTENSIONS:
            raise WorkflowValidationError({"file": "Недопустимый формат файла."})

        file_size = getattr(uploaded_file, "size", None)
        if not isinstance(file_size, int) or file_size <= 0:
            raise WorkflowValidationError({"file": "Файл не может быть пустым."})
        if file_size > self.max_file_size_bytes:
            max_mb = self.max_file_size_bytes // (1024 * 1024)
            raise WorkflowValidationError(
                {"file": f"Размер файла не должен превышать {max_mb} МБ."}
            )

        if len(base_name) > ARTIFACT_TITLE_MAX_LENGTH:
            stem = base_name[: ARTIFACT_TITLE_MAX_LENGTH - len(raw_ext)]
            base_name = f"{stem}{raw_ext}"

        raw_ct = (
            (getattr(uploaded_file, "content_type", "") or "")
            .split(";", 1)[0]
            .strip()
            .lower()
        )
        guessed_ct, _ = mimetypes.guess_type(base_name)
        mime_type = (guessed_ct or raw_ct or "application/octet-stream")[:255]
        return base_name, mime_type, file_size

    def _get_accessible_team_semester_for_artifacts(
        self,
        *,
        actor: Any,
        team_semester_id: int,
    ):
        team_semester = self.artifact_repo.get_team_semester_for_artifacts(
            team_semester_id
        )
        if team_semester is None:
            raise WorkflowNotFoundError("Команда в семестре не найдена.")
        if not can_view_project_task(actor, team_semester):
            raise WorkflowPermissionError("Нет доступа к артефактам этой команды.")
        if team_semester.project_application_id is None:
            raise WorkflowValidationError(
                {"team_semester_id": "Команда ещё не записана на проект."}
            )
        return team_semester

    def _normalize_optional_type(self, artifact_type: Any) -> str | None:
        if artifact_type is None:
            return None
        if not isinstance(artifact_type, str):
            return self._normalize_type(artifact_type)
        stripped = artifact_type.strip()
        if not stripped:
            return None
        return self._normalize_type(stripped)

    def _normalize_recent_limit(self, raw_limit: Any) -> int:
        error_msg = (
            f"Укажите целое число от 1 до {RECENT_ARTIFACTS_MAX_LIMIT}."
        )
        if raw_limit is None:
            return RECENT_ARTIFACTS_DEFAULT_LIMIT
        if isinstance(raw_limit, bool):
            raise WorkflowValidationError({"limit": error_msg})
        if isinstance(raw_limit, int):
            limit = raw_limit
        elif isinstance(raw_limit, str):
            stripped = raw_limit.strip()
            if not stripped:
                return RECENT_ARTIFACTS_DEFAULT_LIMIT
            try:
                limit = int(stripped)
            except ValueError as exc:
                raise WorkflowValidationError({"limit": error_msg}) from exc
        else:
            raise WorkflowValidationError({"limit": error_msg})

        if not (1 <= limit <= RECENT_ARTIFACTS_MAX_LIMIT):
            raise WorkflowValidationError({"limit": error_msg})
        return limit

    def list_team_artifacts(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        artifact_type: str | None = None,
    ) -> list[TeamArtifactDTO]:
        team_semester = self._get_accessible_team_semester_for_artifacts(
            actor=actor,
            team_semester_id=team_semester_id,
        )
        normalized_type = self._normalize_optional_type(artifact_type)
        artifacts = self.artifact_repo.get_team_artifacts_queryset(
            team_semester.pk, artifact_type=normalized_type
        )
        return [
            TeamArtifactDTO(artifact, team_semester_id=team_semester.pk)
            for artifact in artifacts
        ]

    def list_recent_team_artifacts(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        limit: Any = None,
        artifact_type: str | None = None,
    ) -> list[TeamArtifactDTO]:
        team_semester = self._get_accessible_team_semester_for_artifacts(
            actor=actor,
            team_semester_id=team_semester_id,
        )
        normalized_limit = self._normalize_recent_limit(limit)
        normalized_type = self._normalize_optional_type(artifact_type)
        artifacts = self.artifact_repo.get_recent_team_artifacts(
            team_semester.pk,
            limit=normalized_limit,
            artifact_type=normalized_type,
        )
        return [
            TeamArtifactDTO(artifact, team_semester_id=team_semester.pk)
            for artifact in artifacts
        ]

    def list_artifacts(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
    ) -> list[ProjectTaskArtifactDTO]:
        task = self.task_repo.get_task_with_team_semester(task_id, team_semester_id)
        if task is None:
            raise WorkflowNotFoundError("Задача не найдена.")
        if not can_view_project_task_artifacts(actor, task):
            raise WorkflowPermissionError("Нет доступа к артефактам этой задачи.")
        artifacts = self.artifact_repo.get_task_artifacts_queryset(task.pk)
        return [
            ProjectTaskArtifactDTO(artifact, team_semester_id=task.team_semester_id)
            for artifact in artifacts
        ]

    def add_artifact(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
        artifact_type: Any,
        title: Any,
        url: Any = None,
        uploaded_file: Any = None,
    ) -> ProjectTaskArtifactDTO:
        saved_storage: Any = None
        saved_file_name: str | None = None

        try:
            with transaction.atomic():
                task = self.task_repo.get_task_with_team_semester_for_update(
                    task_id, team_semester_id
                )
                if task is None:
                    raise WorkflowNotFoundError("Задача не найдена.")
                if not can_add_project_task_artifact(actor, task):
                    raise WorkflowPermissionError(
                        "Нет доступа к добавлению артефактов этой задачи."
                    )

                normalized_type = self._normalize_type(artifact_type)
                normalized_title = self._normalize_title(title)

                if normalized_type == ProjectTaskArtifact.Type.LINK:
                    if uploaded_file is not None:
                        raise WorkflowValidationError(
                            {
                                "file": (
                                    "Для артефакта типа 'link' нельзя передавать файл."
                                )
                            }
                        )
                    normalized_url = self._validate_external_url(url)
                    artifact = self.artifact_repo.create_link_artifact(
                        task=task,
                        author=actor,
                        title=normalized_title,
                        external_url=normalized_url,
                    )
                else:
                    if url is not None and str(url).strip() != "":
                        raise WorkflowValidationError(
                            {
                                "url": (
                                    "Для артефакта типа 'file' нельзя передавать "
                                    "внешнюю ссылку."
                                )
                            }
                        )
                    original_name, mime_type, file_size = self._extract_file_metadata(
                        uploaded_file
                    )
                    artifact = self.artifact_repo.create_file_artifact(
                        task=task,
                        author=actor,
                        title=normalized_title,
                        uploaded_file=uploaded_file,
                        original_name=original_name,
                        mime_type=mime_type,
                        file_size=file_size,
                    )
                    saved_storage = artifact.file.storage
                    saved_file_name = artifact.file.name

                artifact_url = build_artifact_url(
                    artifact, team_semester_id=task.team_semester_id
                )
                record_task_artifact_creation(
                    artifact,
                    actor=actor,
                    url=artifact_url,
                    task_repo=self.task_repo,
                )
                return ProjectTaskArtifactDTO(
                    artifact, team_semester_id=task.team_semester_id
                )
        except Exception:
            if saved_storage is not None and saved_file_name:
                with suppress(Exception):
                    saved_storage.delete(saved_file_name)
            raise

    def open_artifact_file(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
        artifact_id: int,
        inline: bool = False,
    ) -> ArtifactDownloadDTO:
        artifact = self.artifact_repo.get_artifact_with_task(
            artifact_id=artifact_id,
            task_id=task_id,
            team_semester_id=team_semester_id,
        )
        if artifact is None:
            raise WorkflowNotFoundError("Артефакт не найден.")
        if not can_view_project_task_artifacts(actor, artifact.task):
            raise WorkflowPermissionError("Нет доступа к артефактам этой задачи.")
        if artifact.type != ProjectTaskArtifact.Type.FILE or not artifact.file.name:
            raise WorkflowNotFoundError("Файл артефакта не найден.")

        try:
            if not artifact.file.storage.exists(artifact.file.name):
                raise WorkflowNotFoundError("Файл артефакта отсутствует в хранилище.")
            file_handle = artifact.file.open("rb")
        except FileNotFoundError as exc:
            raise WorkflowNotFoundError(
                "Файл артефакта отсутствует в хранилище."
            ) from exc

        filename = artifact.original_name or posixpath.basename(artifact.file.name)
        _, raw_ext = posixpath.splitext(filename)
        ext = raw_ext.lstrip(".").lower()
        allow_inline = inline and ext in ARTIFACT_INLINE_EXTENSIONS
        content_type = artifact.mime_type or "application/octet-stream"
        return ArtifactDownloadDTO(
            file_handle=file_handle,
            filename=filename,
            content_type=content_type,
            as_attachment=not allow_inline,
        )
