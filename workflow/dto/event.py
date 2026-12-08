"""DTO для справочника типов и мероприятий календаря workflow."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from django.urls import reverse
from django.utils import timezone

from workflow.domain.event_access import can_edit_event
from workflow.domain.event_rules import compute_event_status
from workflow.dto.common import serialize_workflow_author
from workflow.models import EventType, WorkflowEvent


def build_event_file_url(event: WorkflowEvent) -> str:
    """Возвращает защищённый API-путь скачивания файла мероприятия."""
    return reverse("workflow:event-file-download", args=[event.pk])


class EventTypeDTO:
    """DTO элемента справочника типов мероприятий."""

    def __init__(self, event_type: EventType, *, can_create: bool) -> None:
        self.id = event_type.pk
        self.code = event_type.code
        self.title = event_type.title
        self.description = event_type.description
        self.can_create = can_create

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "code": self.code,
            "title": self.title,
            "description": self.description,
            "can_create": self.can_create,
        }


class WorkflowEventFileDTO:
    """DTO прикреплённого к мероприятию файла."""

    def __init__(self, event: WorkflowEvent) -> None:
        self.title = event.file_title or event.file_original_name or ""
        self.url = build_event_file_url(event)
        self.original_name = event.file_original_name
        self.mime_type = event.file_mime_type
        self.size = event.file_size

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "original_name": self.original_name,
            "mime_type": self.mime_type,
            "size": self.size,
        }


class WorkflowEventListItemDTO:
    """Компактный DTO элемента списка мероприятий (календарь команды и список)."""

    def __init__(
        self,
        event: WorkflowEvent,
        *,
        now: datetime | None = None,
    ) -> None:
        self.id = event.pk
        self.title = event.title
        self.event_type = {
            "id": event.event_type_id,
            "code": event.event_type.code,
            "title": event.event_type.title,
        }
        self.status = compute_event_status(event, now=now)
        self.date_type = event.date_type
        self.starts_at = (
            timezone.localtime(event.starts_at).isoformat()
            if event.starts_at is not None
            else None
        )
        self.start_date = (
            event.start_date.isoformat() if event.start_date is not None else None
        )
        self.end_date = (
            event.end_date.isoformat() if event.end_date is not None else None
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "event_type": self.event_type,
            "status": self.status,
            "date_type": self.date_type,
            "starts_at": self.starts_at,
            "start_date": self.start_date,
            "end_date": self.end_date,
        }


class WorkflowEventDetailDTO(WorkflowEventListItemDTO):
    """Подробный DTO карточки мероприятия."""

    def __init__(
        self,
        event: WorkflowEvent,
        *,
        actor: Any,
        now: datetime | None = None,
        can_edit: bool | None = None,
    ) -> None:
        super().__init__(event, now=now)
        self.format = event.format
        self.location = event.location
        self.description = event.description
        self.semester_id = event.semester_id
        self.file = (
            WorkflowEventFileDTO(event).to_dict() if event.file else None
        )
        self.targets = {
            "study_groups": [
                {"id": group.pk, "name": group.name}
                for group in sorted(
                    event.study_groups.all(),
                    key=lambda item: (item.name, item.pk),
                )
            ],
            "team_semesters": [
                {
                    "id": ts.pk,
                    "team_id": ts.team_id,
                    "team_name": ts.team.name,
                }
                for ts in sorted(
                    event.team_semesters.all(),
                    key=lambda item: (item.team.name, item.pk),
                )
            ],
        }
        self.created_by = serialize_workflow_author(event.created_by)
        self.created_at = timezone.localtime(event.created_at).isoformat()
        self.updated_at = timezone.localtime(event.updated_at).isoformat()
        self.can_edit = (
            can_edit if can_edit is not None else can_edit_event(actor, event)
        )

    def to_dict(self) -> dict[str, Any]:
        payload = super().to_dict()
        payload.update(
            {
                "format": self.format,
                "location": self.location,
                "description": self.description,
                "semester_id": self.semester_id,
                "file": self.file,
                "targets": self.targets,
                "created_by": self.created_by,
                "created_at": self.created_at,
                "updated_at": self.updated_at,
                "can_edit": self.can_edit,
            }
        )
        return payload


@dataclass(frozen=True)
class CreateWorkflowEventInputDTO:
    """Входные данные для создания мероприятия."""

    title: str
    event_type_id: int
    format: str
    date_type: str
    semester_id: str | None = None
    location: str = ""
    description: str = ""
    starts_at: datetime | None = None
    start_date: date | None = None
    end_date: date | None = None
    team_semester_ids: list[int] = field(default_factory=list)
    study_group_ids: list[int] = field(default_factory=list)
    file: Any = None
    file_title: str = ""

    @classmethod
    def from_validated_data(
        cls, data: dict[str, Any]
    ) -> CreateWorkflowEventInputDTO:
        return cls(
            title=data["title"],
            event_type_id=data["event_type_id"],
            format=data["format"],
            date_type=data["date_type"],
            semester_id=data.get("semester_id"),
            location=data.get("location") or "",
            description=data.get("description") or "",
            starts_at=data.get("starts_at"),
            start_date=data.get("start_date"),
            end_date=data.get("end_date"),
            team_semester_ids=list(data.get("team_semester_ids") or []),
            study_group_ids=list(data.get("study_group_ids") or []),
            file=data.get("file"),
            file_title=data.get("file_title") or "",
        )


@dataclass(frozen=True)
class UpdateWorkflowEventInputDTO:
    """Входные данные для частичного редактирования мероприятия."""

    provided_fields: frozenset[str]
    title: str | None = None
    event_type_id: int | None = None
    status: str | None = None
    format: str | None = None
    location: str | None = None
    description: str | None = None
    date_type: str | None = None
    starts_at: datetime | None = None
    start_date: date | None = None
    end_date: date | None = None
    team_semester_ids: list[int] | None = None
    study_group_ids: list[int] | None = None
    file: Any = None
    file_title: str | None = None
    remove_file: bool = False

    @classmethod
    def from_validated_data(
        cls, data: dict[str, Any]
    ) -> UpdateWorkflowEventInputDTO:
        return cls(
            provided_fields=frozenset(data.keys()),
            title=data.get("title"),
            event_type_id=data.get("event_type_id"),
            status=data.get("status"),
            format=data.get("format"),
            location=data.get("location"),
            description=data.get("description"),
            date_type=data.get("date_type"),
            starts_at=data.get("starts_at"),
            start_date=data.get("start_date"),
            end_date=data.get("end_date"),
            team_semester_ids=(
                list(data["team_semester_ids"])
                if "team_semester_ids" in data
                else None
            ),
            study_group_ids=(
                list(data["study_group_ids"])
                if "study_group_ids" in data
                else None
            ),
            file=data.get("file"),
            file_title=data.get("file_title"),
            remove_file=bool(data.get("remove_file", False)),
        )
