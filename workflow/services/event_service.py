"""Сервис управления справочником типов и мероприятиями календаря workflow."""

from __future__ import annotations

from contextlib import suppress
from datetime import date
import mimetypes
import posixpath
from typing import Any

from django.db import transaction
from django.utils import timezone

from accounts.models import Semester
from teams.domain.institute_access import get_role_code, get_user_institute_codes
from workflow.constants import (
    EVENT_ALLOWED_EXTENSIONS,
    EVENT_DESCRIPTION_MAX_LENGTH,
    EVENT_FILE_TITLE_MAX_LENGTH,
    EVENT_INLINE_EXTENSIONS,
    EVENT_LOCATION_MAX_LENGTH,
    EVENT_MAX_FILE_SIZE_BYTES,
    EVENT_TITLE_MAX_LENGTH,
)
from workflow.domain.event_access import (
    can_create_event_type,
    can_edit_event,
    can_list_manageable_events,
    can_target_study_group,
    can_target_team_semester,
    can_view_event,
    is_workflow_event_admin,
)
from workflow.domain.event_rules import (
    compute_event_status,
    is_event_past,
    validate_event_dates,
)
from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.domain.task_access import can_view_project_task
from workflow.dto.artifact import ArtifactDownloadDTO
from workflow.dto.event import (
    CreateWorkflowEventInputDTO,
    EventTypeDTO,
    UpdateWorkflowEventInputDTO,
    WorkflowEventDetailDTO,
    WorkflowEventListItemDTO,
)
from workflow.models import EventType, WorkflowEvent
from workflow.repositories.event_repository import WorkflowEventRepository


class WorkflowEventService:
    """Оркестрация операций со справочником типов и мероприятиями workflow."""

    def __init__(
        self,
        *,
        repo: WorkflowEventRepository | None = None,
        max_file_size_bytes: int = EVENT_MAX_FILE_SIZE_BYTES,
    ) -> None:
        self.repo = repo or WorkflowEventRepository()
        self.max_file_size_bytes = max_file_size_bytes

    def _deduplicate_ids(self, ids: list[int]) -> list[int]:
        return list(dict.fromkeys(ids))

    def _normalize_title(self, title: Any) -> str:
        if not isinstance(title, str):
            raise WorkflowValidationError(
                {"title": "Название мероприятия должно быть строкой."}
            )
        normalized = title.strip()
        if not normalized:
            raise WorkflowValidationError(
                {"title": "Название мероприятия не может быть пустым."}
            )
        if len(normalized) > EVENT_TITLE_MAX_LENGTH:
            raise WorkflowValidationError(
                {
                    "title": (
                        f"Название мероприятия не может превышать "
                        f"{EVENT_TITLE_MAX_LENGTH} символов."
                    )
                }
            )
        return normalized

    def _normalize_optional_text(
        self,
        value: Any,
        *,
        field_name: str,
        label: str,
        max_length: int,
    ) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise WorkflowValidationError({field_name: f"{label} должно быть строкой."})
        normalized = value.strip()
        if len(normalized) > max_length:
            raise WorkflowValidationError(
                {field_name: f"{label} не может превышать {max_length} символов."}
            )
        return normalized

    def _validate_format(self, event_format: Any) -> str:
        if event_format not in WorkflowEvent.Format.values:
            raise WorkflowValidationError(
                {"format": "Укажите допустимый формат проведения: 'offline' или 'online'."}
            )
        return str(event_format)

    def _extract_file_metadata(self, uploaded_file: Any) -> tuple[str, str, int]:
        raw_name = getattr(uploaded_file, "name", "") or ""
        base_name = posixpath.basename(str(raw_name).replace("\\", "/")).strip()
        _, raw_ext = posixpath.splitext(base_name)
        ext = raw_ext.lstrip(".").lower()
        if not base_name or not ext or ext not in EVENT_ALLOWED_EXTENSIONS:
            raise WorkflowValidationError({"file": "Недопустимый формат файла."})

        file_size = getattr(uploaded_file, "size", None)
        if not isinstance(file_size, int) or file_size <= 0:
            raise WorkflowValidationError({"file": "Файл не может быть пустым."})
        if file_size > self.max_file_size_bytes:
            max_mb = self.max_file_size_bytes // (1024 * 1024)
            raise WorkflowValidationError(
                {"file": f"Размер файла не должен превышать {max_mb} МБ."}
            )

        if len(base_name) > EVENT_FILE_TITLE_MAX_LENGTH:
            stem = base_name[: EVENT_FILE_TITLE_MAX_LENGTH - len(raw_ext)]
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

    def _parse_optional_int(
        self, raw_value: Any, *, field_name: str, label: str
    ) -> int | None:
        if raw_value is None:
            return None
        if isinstance(raw_value, bool):
            raise WorkflowValidationError({field_name: f"{label} должен быть целым числом."})
        if isinstance(raw_value, int):
            parsed = raw_value
        elif isinstance(raw_value, str):
            stripped = raw_value.strip()
            if not stripped:
                return None
            try:
                parsed = int(stripped)
            except ValueError as exc:
                raise WorkflowValidationError(
                    {field_name: f"{label} должен быть целым числом."}
                ) from exc
        else:
            raise WorkflowValidationError({field_name: f"{label} должен быть целым числом."})
        if parsed <= 0:
            raise WorkflowValidationError(
                {field_name: f"{label} должен быть положительным целым числом."}
            )
        return parsed

    def _parse_optional_date(self, raw_value: Any, *, field_name: str) -> date | None:
        if raw_value is None:
            return None
        if isinstance(raw_value, date):
            return raw_value
        if isinstance(raw_value, str):
            stripped = raw_value.strip()
            if not stripped:
                return None
            try:
                return date.fromisoformat(stripped)
            except ValueError as exc:
                raise WorkflowValidationError(
                    {field_name: "Укажите дату в формате YYYY-MM-DD."}
                ) from exc
        raise WorkflowValidationError(
            {field_name: "Укажите дату в формате YYYY-MM-DD."}
        )

    def _parse_optional_status_filter(self, raw_status: Any) -> str | None:
        if raw_status is None:
            return None
        stripped = str(raw_status).strip()
        if not stripped:
            return None
        if stripped not in WorkflowEvent.Status.values:
            raise WorkflowValidationError(
                {
                    "status": (
                        "Укажите допустимый статус: 'planned', 'cancelled' или 'completed'."
                    )
                }
            )
        return stripped

    def _resolve_semester(self, raw_semester_id: str) -> Semester:
        try:
            semester_pk = Semester.resolve_list_semester_id(raw_semester_id)
        except ValueError as exc:
            raise WorkflowValidationError({"semester_id": str(exc)}) from exc
        return Semester.objects.get(pk=semester_pk)

    def _load_and_validate_event_type(
        self, actor: Any, event_type_id: int
    ) -> EventType:
        event_type = self.repo.get_event_type_by_id(event_type_id)
        if event_type is None:
            raise WorkflowValidationError(
                {"event_type_id": "Указанный тип мероприятия не найден."}
            )
        if not event_type.is_active:
            raise WorkflowValidationError(
                {"event_type_id": "Выбранный тип мероприятия неактивен."}
            )
        if not can_create_event_type(actor, event_type):
            raise WorkflowPermissionError(
                "Ваша роль не может создавать мероприятия этого типа."
            )
        return event_type

    def _validate_targets(
        self,
        *,
        actor: Any,
        semester_id: int,
        study_group_ids: list[int],
        team_semester_ids: list[int],
        check_study_groups_permission: bool = True,
        check_team_semesters_permission: bool = True,
    ) -> tuple[list[Any], list[Any]]:
        if not study_group_ids and not team_semester_ids:
            raise WorkflowValidationError(
                {
                    "targets": (
                        "Укажите хотя бы одну учебную группу (study_group_ids) "
                        "или команду в семестре (team_semester_ids)."
                    )
                }
            )

        study_groups = self.repo.get_study_groups_by_ids(study_group_ids)
        found_group_ids = {group.pk for group in study_groups}
        missing_group_ids = [gid for gid in study_group_ids if gid not in found_group_ids]
        if missing_group_ids:
            raise WorkflowValidationError(
                {"study_group_ids": "Некоторые из указанных учебных групп не найдены."}
            )

        team_semesters = self.repo.get_team_semesters_by_ids(team_semester_ids)
        found_ts_ids = {ts.pk for ts in team_semesters}
        missing_ts_ids = [tid for tid in team_semester_ids if tid not in found_ts_ids]
        if missing_ts_ids:
            raise WorkflowValidationError(
                {
                    "team_semester_ids": (
                        "Некоторые из указанных команд в семестре не найдены."
                    )
                }
            )

        for ts in team_semesters:
            if ts.semester_id != semester_id:
                raise WorkflowValidationError(
                    {
                        "team_semester_ids": (
                            "Все выбранные команды должны относиться к семестру мероприятия."
                        )
                    }
                )

        if check_study_groups_permission:
            for group in study_groups:
                if not can_target_study_group(actor, group, semester_id):
                    raise WorkflowPermissionError(
                        "Нет прав назначать мероприятие одной из выбранных учебных групп."
                    )

        if check_team_semesters_permission:
            for ts in team_semesters:
                if not can_target_team_semester(actor, ts):
                    raise WorkflowPermissionError(
                        "Нет прав назначать мероприятие одной из выбранных команд."
                    )

        return study_groups, team_semesters

    def list_event_types(
        self,
        *,
        actor: Any,
        creatable_only: bool = False,
    ) -> list[EventTypeDTO]:
        event_types = self.repo.list_active_event_types()
        result: list[EventTypeDTO] = []
        for event_type in event_types:
            allowed_codes = {
                role.code for role in event_type.allowed_creator_roles.all()
            }
            can_create = can_create_event_type(
                actor, event_type, allowed_role_codes=allowed_codes
            )
            if creatable_only and not can_create:
                continue
            result.append(EventTypeDTO(event_type, can_create=can_create))
        return result

    def list_team_events(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        status: Any = None,
        event_type_id: Any = None,
        date_from: Any = None,
        date_to: Any = None,
    ) -> list[WorkflowEventListItemDTO]:
        team_semester = self.repo.get_team_semester_by_id(team_semester_id)
        if team_semester is None:
            raise WorkflowNotFoundError("Команда в семестре не найдена.")
        if not can_view_project_task(actor, team_semester):
            raise WorkflowPermissionError("Нет доступа к календарю этой команды.")

        parsed_status = self._parse_optional_status_filter(status)
        parsed_event_type_id = self._parse_optional_int(
            event_type_id, field_name="event_type_id", label="ID типа мероприятия"
        )
        parsed_date_from = self._parse_optional_date(date_from, field_name="date_from")
        parsed_date_to = self._parse_optional_date(date_to, field_name="date_to")
        if (
            parsed_date_from is not None
            and parsed_date_to is not None
            and parsed_date_to < parsed_date_from
        ):
            raise WorkflowValidationError(
                {"date_to": "Дата окончания фильтра должна быть не раньше даты начала."}
            )

        now = timezone.now()
        events = self.repo.list_events_for_team_semester(
            team_semester,
            status_filter=parsed_status,
            event_type_id=parsed_event_type_id,
            date_from=parsed_date_from,
            date_to=parsed_date_to,
            now=now,
        )
        return [WorkflowEventListItemDTO(event, now=now) for event in events]

    def list_manageable_events(
        self,
        *,
        actor: Any,
        semester_id_raw: str | None = None,
        institute_code: str | None = None,
        study_group_id: Any = None,
        team_semester_id: Any = None,
        event_type_id: Any = None,
        status: Any = None,
        date_from: Any = None,
        date_to: Any = None,
    ) -> list[WorkflowEventListItemDTO]:
        if not can_list_manageable_events(actor):
            raise WorkflowPermissionError(
                "Нет доступа к управленческому списку мероприятий."
            )

        resolved_semester_id: int | None = None
        if semester_id_raw is not None and semester_id_raw.strip() != "":
            resolved_semester_id = self._resolve_semester(semester_id_raw).pk

        normalized_institute_code = (
            institute_code.strip() if isinstance(institute_code, str) else None
        ) or None

        role_code = get_role_code(actor)
        scoped_institute_codes: list[str] | None = None
        explicit_institute_codes: list[str] | None = None
        if is_workflow_event_admin(actor):
            if normalized_institute_code is not None:
                scoped_institute_codes = [normalized_institute_code]
                explicit_institute_codes = [normalized_institute_code]
        elif role_code == "institute_validator":
            user_codes = get_user_institute_codes(actor)
            if normalized_institute_code is not None:
                if normalized_institute_code not in user_codes:
                    raise WorkflowPermissionError(
                        "Нет доступа к мероприятиям указанного института."
                    )
                scoped_institute_codes = [normalized_institute_code]
                explicit_institute_codes = [normalized_institute_code]
            else:
                scoped_institute_codes = user_codes
        elif normalized_institute_code is not None:
            explicit_institute_codes = [normalized_institute_code]

        parsed_group_id = self._parse_optional_int(
            study_group_id, field_name="study_group_id", label="ID учебной группы"
        )
        parsed_ts_id = self._parse_optional_int(
            team_semester_id,
            field_name="team_semester_id",
            label="ID команды в семестре",
        )
        parsed_event_type_id = self._parse_optional_int(
            event_type_id, field_name="event_type_id", label="ID типа мероприятия"
        )
        parsed_status = self._parse_optional_status_filter(status)
        parsed_date_from = self._parse_optional_date(date_from, field_name="date_from")
        parsed_date_to = self._parse_optional_date(date_to, field_name="date_to")
        if (
            parsed_date_from is not None
            and parsed_date_to is not None
            and parsed_date_to < parsed_date_from
        ):
            raise WorkflowValidationError(
                {"date_to": "Дата окончания фильтра должна быть не раньше даты начала."}
            )

        filter_team_semester = None
        if parsed_ts_id is not None:
            filter_team_semester = self.repo.get_team_semester_by_id(parsed_ts_id)
            if filter_team_semester is None:
                return []

        now = timezone.now()
        events = self.repo.list_events_for_manager(
            actor,
            semester_id=resolved_semester_id,
            institute_codes=scoped_institute_codes,
            explicit_institute_codes=explicit_institute_codes,
            study_group_id=parsed_group_id,
            team_semester=filter_team_semester,
            event_type_id=parsed_event_type_id,
            status_filter=parsed_status,
            date_from=parsed_date_from,
            date_to=parsed_date_to,
            now=now,
        )
        return [WorkflowEventListItemDTO(event, now=now) for event in events]

    def get_event_detail(
        self,
        *,
        actor: Any,
        event_id: int,
    ) -> WorkflowEventDetailDTO:
        event = self.repo.get_event_by_id(event_id)
        if event is None:
            raise WorkflowNotFoundError("Мероприятие не найдено.")
        if not can_view_event(actor, event):
            raise WorkflowPermissionError("Нет доступа к этому мероприятию.")
        return WorkflowEventDetailDTO(event, actor=actor)

    def create_event(
        self,
        *,
        actor: Any,
        data: CreateWorkflowEventInputDTO,
    ) -> WorkflowEventDetailDTO:
        event_type = self._load_and_validate_event_type(actor, data.event_type_id)

        title = self._normalize_title(data.title)
        event_format = self._validate_format(data.format)
        location = self._normalize_optional_text(
            data.location,
            field_name="location",
            label="Место проведения",
            max_length=EVENT_LOCATION_MAX_LENGTH,
        )
        description = self._normalize_optional_text(
            data.description,
            field_name="description",
            label="Описание",
            max_length=EVENT_DESCRIPTION_MAX_LENGTH,
        )
        file_title = self._normalize_optional_text(
            data.file_title,
            field_name="file_title",
            label="Название файла",
            max_length=EVENT_FILE_TITLE_MAX_LENGTH,
        )

        now = timezone.now()
        validate_event_dates(
            date_type=data.date_type,
            starts_at=data.starts_at,
            start_date=data.start_date,
            end_date=data.end_date,
            require_not_past=True,
            now=now,
        )

        study_group_ids = self._deduplicate_ids(data.study_group_ids)
        team_semester_ids = self._deduplicate_ids(data.team_semester_ids)
        if not study_group_ids and not team_semester_ids:
            raise WorkflowValidationError(
                {
                    "targets": (
                        "Укажите хотя бы одну учебную группу (study_group_ids) "
                        "или команду в семестре (team_semester_ids)."
                    )
                }
            )

        if data.semester_id is not None and str(data.semester_id).strip() != "":
            semester = self._resolve_semester(str(data.semester_id))
        elif team_semester_ids:
            prelim_ts = self.repo.get_team_semesters_by_ids(team_semester_ids)
            if len(prelim_ts) != len(team_semester_ids):
                raise WorkflowValidationError(
                    {
                        "team_semester_ids": (
                            "Некоторые из указанных команд в семестре не найдены."
                        )
                    }
                )
            sem_ids = {ts.semester_id for ts in prelim_ts}
            if len(sem_ids) > 1:
                raise WorkflowValidationError(
                    {
                        "team_semester_ids": (
                            "Все выбранные команды должны относиться к одному семестру."
                        )
                    }
                )
            semester = prelim_ts[0].semester
        else:
            semester = self._resolve_semester("actual")

        study_groups, team_semesters = self._validate_targets(
            actor=actor,
            semester_id=semester.pk,
            study_group_ids=study_group_ids,
            team_semester_ids=team_semester_ids,
        )

        file_metadata: tuple[str, str, int] | None = None
        if data.file is not None:
            file_metadata = self._extract_file_metadata(data.file)

        saved_storage: Any = None
        saved_file_name: str | None = None

        try:
            with transaction.atomic():
                event = WorkflowEvent(
                    title=title,
                    event_type=event_type,
                    semester=semester,
                    created_by=actor,
                    is_cancelled=False,
                    format=event_format,
                    location=location,
                    description=description,
                    date_type=data.date_type,
                    starts_at=data.starts_at,
                    start_date=data.start_date,
                    end_date=data.end_date,
                )
                if data.file is not None and file_metadata is not None:
                    original_name, mime_type, file_size = file_metadata
                    event.file = data.file
                    event.file_title = file_title
                    event.file_original_name = original_name
                    event.file_mime_type = mime_type
                    event.file_size = file_size

                event.save()
                if event.file:
                    saved_storage = event.file.storage
                    saved_file_name = event.file.name

                if study_groups:
                    event.study_groups.set(study_groups)
                if team_semesters:
                    event.team_semesters.set(team_semesters)
        except Exception:
            if saved_storage is not None and saved_file_name:
                with suppress(Exception):
                    saved_storage.delete(saved_file_name)
            raise

        created = self.repo.get_event_by_id(event.pk)
        assert created is not None
        return WorkflowEventDetailDTO(created, actor=actor, now=now, can_edit=True)

    def update_event(
        self,
        *,
        actor: Any,
        event_id: int,
        data: UpdateWorkflowEventInputDTO,
    ) -> WorkflowEventDetailDTO:
        event = self.repo.get_event_by_id(event_id)
        if event is None:
            raise WorkflowNotFoundError("Мероприятие не найдено.")
        if not can_edit_event(actor, event):
            raise WorkflowPermissionError("Нет прав на редактирование этого мероприятия.")

        now = timezone.now()
        current_status = compute_event_status(event, now=now)

        if "event_type_id" in data.provided_fields:
            assert data.event_type_id is not None
            new_event_type = self._load_and_validate_event_type(
                actor, data.event_type_id
            )
            event.event_type = new_event_type

        if "title" in data.provided_fields:
            event.title = self._normalize_title(data.title)

        if "format" in data.provided_fields:
            event.format = self._validate_format(data.format)

        if "location" in data.provided_fields:
            event.location = self._normalize_optional_text(
                data.location,
                field_name="location",
                label="Место проведения",
                max_length=EVENT_LOCATION_MAX_LENGTH,
            )

        if "description" in data.provided_fields:
            event.description = self._normalize_optional_text(
                data.description,
                field_name="description",
                label="Описание",
                max_length=EVENT_DESCRIPTION_MAX_LENGTH,
            )

        # Обработка дат (с учётом переключения date_type)
        new_date_type = (
            data.date_type
            if "date_type" in data.provided_fields and data.date_type is not None
            else event.date_type
        )
        switching_date_type = (
            "date_type" in data.provided_fields and new_date_type != event.date_type
        )

        if "starts_at" in data.provided_fields:
            new_starts_at = data.starts_at
        elif switching_date_type and new_date_type == WorkflowEvent.DateType.DATE_RANGE:
            new_starts_at = None
        else:
            new_starts_at = event.starts_at

        if "start_date" in data.provided_fields:
            new_start_date = data.start_date
        elif switching_date_type and new_date_type == WorkflowEvent.DateType.DATETIME:
            new_start_date = None
        else:
            new_start_date = event.start_date

        if "end_date" in data.provided_fields:
            new_end_date = data.end_date
        elif switching_date_type and new_date_type == WorkflowEvent.DateType.DATETIME:
            new_end_date = None
        else:
            new_end_date = event.end_date

        date_fields_touched = bool(
            {"date_type", "starts_at", "start_date", "end_date"} & data.provided_fields
        )
        validate_event_dates(
            date_type=new_date_type,
            starts_at=new_starts_at,
            start_date=new_start_date,
            end_date=new_end_date,
            require_not_past=date_fields_touched,
            now=now,
        )
        event.date_type = new_date_type
        event.starts_at = new_starts_at
        event.start_date = new_start_date
        event.end_date = new_end_date

        # Обработка статуса (cancelled / planned)
        if "status" in data.provided_fields:
            if data.status == WorkflowEvent.Status.COMPLETED:
                raise WorkflowValidationError(
                    {
                        "status": (
                            "Статус 'completed' вычисляется автоматически по дате "
                            "мероприятия и не может быть установлен вручную."
                        )
                    }
                )
            if data.status == WorkflowEvent.Status.CANCELLED:
                if current_status == WorkflowEvent.Status.COMPLETED:
                    raise WorkflowValidationError(
                        {"status": "Нельзя отменить уже завершённое мероприятие."}
                    )
                event.is_cancelled = True
            elif data.status == WorkflowEvent.Status.PLANNED:
                if is_event_past(
                    date_type=new_date_type,
                    starts_at=new_starts_at,
                    end_date=new_end_date,
                    now=now,
                ):
                    raise WorkflowValidationError(
                        {
                            "status": (
                                "Нельзя вернуть в статус 'planned' мероприятие "
                                "с прошедшей датой."
                            )
                        }
                    )
                event.is_cancelled = False
            else:
                raise WorkflowValidationError(
                    {"status": "Допустимые статусы для изменения: 'planned' или 'cancelled'."}
                )

        # Целевая аудитория
        update_targets = (
            "study_group_ids" in data.provided_fields
            or "team_semester_ids" in data.provided_fields
        )
        new_study_groups = None
        new_team_semesters = None
        if update_targets:
            sg_ids = (
                self._deduplicate_ids(data.study_group_ids or [])
                if "study_group_ids" in data.provided_fields
                else [group.pk for group in event.study_groups.all()]
            )
            ts_ids = (
                self._deduplicate_ids(data.team_semester_ids or [])
                if "team_semester_ids" in data.provided_fields
                else [ts.pk for ts in event.team_semesters.all()]
            )
            new_study_groups, new_team_semesters = self._validate_targets(
                actor=actor,
                semester_id=event.semester_id,
                study_group_ids=sg_ids,
                team_semester_ids=ts_ids,
                check_study_groups_permission="study_group_ids" in data.provided_fields,
                check_team_semesters_permission="team_semester_ids" in data.provided_fields,
            )

        # Обработка файла
        if data.remove_file and data.file is not None:
            raise WorkflowValidationError(
                {"file": "Нельзя одновременно загрузить новый файл и удалить текущий."}
            )

        old_storage = event.file.storage if event.file else None
        old_file_name = event.file.name if event.file else None
        delete_old_file = False

        normalized_file_title: str | None = None
        if "file_title" in data.provided_fields:
            normalized_file_title = self._normalize_optional_text(
                data.file_title,
                field_name="file_title",
                label="Название файла",
                max_length=EVENT_FILE_TITLE_MAX_LENGTH,
            )

        new_file_metadata: tuple[str, str, int] | None = None
        if data.file is not None:
            new_file_metadata = self._extract_file_metadata(data.file)

        saved_storage: Any = None
        saved_file_name: str | None = None

        try:
            with transaction.atomic():
                if data.remove_file:
                    if old_file_name:
                        delete_old_file = True
                    event.file = None
                    event.file_title = ""
                    event.file_original_name = None
                    event.file_mime_type = None
                    event.file_size = None
                elif data.file is not None and new_file_metadata is not None:
                    if old_file_name:
                        delete_old_file = True
                    original_name, mime_type, file_size = new_file_metadata
                    event.file = data.file
                    event.file_title = (
                        normalized_file_title
                        if normalized_file_title is not None
                        else ""
                    )
                    event.file_original_name = original_name
                    event.file_mime_type = mime_type
                    event.file_size = file_size
                elif normalized_file_title is not None:
                    event.file_title = normalized_file_title

                event.save()
                if data.file is not None and event.file:
                    saved_storage = event.file.storage
                    saved_file_name = event.file.name

                if update_targets:
                    assert new_study_groups is not None and new_team_semesters is not None
                    if "study_group_ids" in data.provided_fields:
                        event.study_groups.set(new_study_groups)
                    if "team_semester_ids" in data.provided_fields:
                        event.team_semesters.set(new_team_semesters)

                if delete_old_file and old_storage is not None and old_file_name:
                    transaction.on_commit(
                        lambda s=old_storage, name=old_file_name: self._safe_delete_file(
                            s, name
                        )
                    )
        except Exception:
            if saved_storage is not None and saved_file_name:
                with suppress(Exception):
                    saved_storage.delete(saved_file_name)
            raise

        updated = self.repo.get_event_by_id(event.pk)
        assert updated is not None
        return WorkflowEventDetailDTO(updated, actor=actor, now=now)

    @staticmethod
    def _safe_delete_file(storage: Any, file_name: str) -> None:
        with suppress(Exception):
            storage.delete(file_name)

    def open_event_file(
        self,
        *,
        actor: Any,
        event_id: int,
        inline: bool = False,
    ) -> ArtifactDownloadDTO:
        event = self.repo.get_event_by_id(event_id)
        if event is None:
            raise WorkflowNotFoundError("Мероприятие не найдено.")
        if not can_view_event(actor, event):
            raise WorkflowPermissionError("Нет доступа к файлу этого мероприятия.")
        if not event.file or not event.file.name:
            raise WorkflowNotFoundError("Файл мероприятия не найден.")

        try:
            if not event.file.storage.exists(event.file.name):
                raise WorkflowNotFoundError("Файл мероприятия отсутствует в хранилище.")
            file_handle = event.file.open("rb")
        except FileNotFoundError as exc:
            raise WorkflowNotFoundError(
                "Файл мероприятия отсутствует в хранилище."
            ) from exc

        filename = event.file_original_name or posixpath.basename(event.file.name)
        _, raw_ext = posixpath.splitext(filename)
        ext = raw_ext.lstrip(".").lower()
        allow_inline = inline and ext in EVENT_INLINE_EXTENSIONS
        content_type = event.file_mime_type or "application/octet-stream"
        return ArtifactDownloadDTO(
            file_handle=file_handle,
            filename=filename,
            content_type=content_type,
            as_attachment=not allow_inline,
        )
