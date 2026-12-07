import re

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from workflow.constants import (
    ARTIFACT_TITLE_MAX_LENGTH,
    ARTIFACT_URL_MAX_LENGTH,
    COMMENT_MAX_LENGTH,
    CREATE_ALLOWED_STATUS_IDS,
    STARTER_STATUSES,
    SUBTASK_TEXT_MAX_LENGTH,
)
from workflow.models import ActivityArea, ProjectTaskArtifact, TaskStatus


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
