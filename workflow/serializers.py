import json
import re

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from workflow.constants import (
    ARTIFACT_TITLE_MAX_LENGTH,
    ARTIFACT_URL_MAX_LENGTH,
    COMMENT_MAX_LENGTH,
    CREATE_ALLOWED_STATUS_IDS,
    EVENT_DESCRIPTION_MAX_LENGTH,
    EVENT_FILE_TITLE_MAX_LENGTH,
    EVENT_LOCATION_MAX_LENGTH,
    EVENT_TITLE_MAX_LENGTH,
    STARTER_STATUSES,
    SUBTASK_TEXT_MAX_LENGTH,
)
from workflow.models import ActivityArea, ProjectTaskArtifact, TaskStatus, WorkflowEvent


class TaskStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaskStatus
        fields = ("id", "code")


class ActivityAreaSerializer(serializers.ModelSerializer):
    class Meta:
        model = ActivityArea
        fields = ("id", "title", "description")


@extend_schema_field({"type": "string", "format": "date"})
class TaskDateField(serializers.DateField):
    def to_internal_value(self, value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise serializers.ValidationError("Укажите дату в формате YYYY-MM-DD.")
        return super().to_internal_value(value)


class TaskIdentifierField(serializers.IntegerField):
    def __init__(self, **kwargs):
        super().__init__(min_value=1, max_value=2**63 - 1, **kwargs)


_STATUS_ID_CHOICES = [identifier for identifier, _ in STARTER_STATUSES]


class ProjectTaskCreateSerializer(serializers.Serializer):
    """Лёгкий input-сериализатор: только валидация типов и формата полей."""

    title = serializers.CharField(max_length=255)
    description = serializers.CharField()
    stage_id = TaskIdentifierField()
    status_id = serializers.ChoiceField(choices=CREATE_ALLOWED_STATUS_IDS)
    assignee_ids = serializers.ListField(
        child=TaskIdentifierField(), required=False, default=list
    )
    activity_area_ids = serializers.ListField(
        child=TaskIdentifierField(), allow_empty=False
    )
    start_date = TaskDateField(required=False, allow_null=True)
    due_date = TaskDateField(required=False, allow_null=True)


class ProjectTaskUpdateSerializer(serializers.Serializer):
    """Лёгкий input-сериализатор для частичного редактирования карточки задачи."""

    title = serializers.CharField(max_length=255, required=False)
    description = serializers.CharField(required=False)
    status_id = serializers.ChoiceField(choices=_STATUS_ID_CHOICES, required=False)
    assignee_ids = serializers.ListField(child=TaskIdentifierField(), required=False)
    activity_area_ids = serializers.ListField(
        child=TaskIdentifierField(), allow_empty=False, required=False
    )
    start_date = TaskDateField(required=False, allow_null=True)
    due_date = TaskDateField(required=False, allow_null=True)


class ProjectTaskMoveStageSerializer(serializers.Serializer):
    """Лёгкий input-сериализатор для перемещения карточки в другой этап."""

    stage_id = TaskIdentifierField()


class ProjectTaskCommentWriteSerializer(serializers.Serializer):
    """Лёгкий input-сериализатор для создания и редактирования комментария."""

    text = serializers.CharField(max_length=COMMENT_MAX_LENGTH)


class ProjectTaskArtifactCreateSerializer(serializers.Serializer):
    """Лёгкий input-сериализатор для добавления артефакта (ссылки или файла)."""

    type = serializers.ChoiceField(choices=ProjectTaskArtifact.Type.values)
    title = serializers.CharField(max_length=ARTIFACT_TITLE_MAX_LENGTH)
    url = serializers.CharField(
        max_length=ARTIFACT_URL_MAX_LENGTH,
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    file = serializers.FileField(
        required=False,
        allow_null=True,
        allow_empty_file=True,
    )


class ProjectTaskSubtaskCreateSerializer(serializers.Serializer):
    """Лёгкий input-сериализатор для создания подзадачи."""

    text = serializers.CharField(max_length=SUBTASK_TEXT_MAX_LENGTH)
    assignee_ids = serializers.ListField(
        child=TaskIdentifierField(), required=False, default=list
    )
    activity_area_ids = serializers.ListField(
        child=TaskIdentifierField(), required=False, default=list
    )


class ProjectTaskSubtaskUpdateSerializer(serializers.Serializer):
    """Лёгкий input-сериализатор для частичного редактирования подзадачи."""

    text = serializers.CharField(max_length=SUBTASK_TEXT_MAX_LENGTH, required=False)
    isCompleted = serializers.BooleanField(required=False)
    assignee_ids = serializers.ListField(child=TaskIdentifierField(), required=False)
    activity_area_ids = serializers.ListField(
        child=TaskIdentifierField(), required=False
    )


class FlexibleIdentifierListField(serializers.ListField):
    """Список целых ID, поддерживающий JSON-массивы и multipart/form-data."""

    def get_value(self, dictionary):
        if self.field_name not in dictionary:
            return serializers.empty
        if hasattr(dictionary, "getlist"):
            raw_items = dictionary.getlist(self.field_name)
            if len(raw_items) == 1 and isinstance(raw_items[0], str):
                return self._parse_string_list(raw_items[0])
            return raw_items
        value = dictionary.get(self.field_name)
        if isinstance(value, str):
            return self._parse_string_list(value)
        return value

    def _parse_string_list(self, raw_value: str):
        stripped = raw_value.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            try:
                parsed = json.loads(stripped)
            except ValueError:
                return raw_value
            if isinstance(parsed, list):
                return parsed
            return raw_value
        if "," in stripped:
            return [part.strip() for part in stripped.split(",") if part.strip()]
        return [stripped]


@extend_schema_field({"type": "string", "format": "date", "nullable": True})
class OptionalEventDateField(TaskDateField):
    """Поле даты для мероприятий, преобразующее пустую строку multipart в None."""

    def to_internal_value(self, value):
        if value == "":
            return None
        return super().to_internal_value(value)


class OptionalEventDateTimeField(serializers.DateTimeField):
    """Поле даты и времени для мероприятий, преобразующее пустую строку multipart в None."""

    def to_internal_value(self, value):
        if value == "":
            return None
        return super().to_internal_value(value)


class WorkflowEventCreateSerializer(serializers.Serializer):
    """Лёгкий input-сериализатор для создания мероприятия."""

    title = serializers.CharField(max_length=EVENT_TITLE_MAX_LENGTH)
    event_type_id = TaskIdentifierField()
    semester_id = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )
    format = serializers.ChoiceField(choices=WorkflowEvent.Format.values)
    location = serializers.CharField(
        max_length=EVENT_LOCATION_MAX_LENGTH,
        required=False,
        allow_blank=True,
        allow_null=True,
        default="",
    )
    description = serializers.CharField(
        max_length=EVENT_DESCRIPTION_MAX_LENGTH,
        required=False,
        allow_blank=True,
        allow_null=True,
        default="",
    )
    date_type = serializers.ChoiceField(choices=WorkflowEvent.DateType.values)
    starts_at = OptionalEventDateTimeField(required=False, allow_null=True)
    start_date = OptionalEventDateField(required=False, allow_null=True)
    end_date = OptionalEventDateField(required=False, allow_null=True)
    team_semester_ids = FlexibleIdentifierListField(
        child=TaskIdentifierField(), required=False, default=list
    )
    study_group_ids = FlexibleIdentifierListField(
        child=TaskIdentifierField(), required=False, default=list
    )
    file = serializers.FileField(
        required=False, allow_null=True, allow_empty_file=True
    )
    file_title = serializers.CharField(
        max_length=EVENT_FILE_TITLE_MAX_LENGTH,
        required=False,
        allow_blank=True,
        allow_null=True,
        default="",
    )


class WorkflowEventUpdateSerializer(serializers.Serializer):
    """Лёгкий input-сериализатор для частичного редактирования мероприятия."""

    title = serializers.CharField(max_length=EVENT_TITLE_MAX_LENGTH, required=False)
    event_type_id = TaskIdentifierField(required=False)
    status = serializers.ChoiceField(
        choices=WorkflowEvent.Status.values, required=False
    )
    format = serializers.ChoiceField(
        choices=WorkflowEvent.Format.values, required=False
    )
    location = serializers.CharField(
        max_length=EVENT_LOCATION_MAX_LENGTH,
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    description = serializers.CharField(
        max_length=EVENT_DESCRIPTION_MAX_LENGTH,
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    date_type = serializers.ChoiceField(
        choices=WorkflowEvent.DateType.values, required=False
    )
    starts_at = OptionalEventDateTimeField(required=False, allow_null=True)
    start_date = OptionalEventDateField(required=False, allow_null=True)
    end_date = OptionalEventDateField(required=False, allow_null=True)
    team_semester_ids = FlexibleIdentifierListField(
        child=TaskIdentifierField(), required=False
    )
    study_group_ids = FlexibleIdentifierListField(
        child=TaskIdentifierField(), required=False
    )
    file = serializers.FileField(
        required=False, allow_null=True, allow_empty_file=True
    )
    file_title = serializers.CharField(
        max_length=EVENT_FILE_TITLE_MAX_LENGTH,
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    remove_file = serializers.BooleanField(required=False, default=False)
