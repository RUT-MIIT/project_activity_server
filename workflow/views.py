from contextlib import contextmanager

from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.pagination import CursorPagination
from rest_framework.response import Response

from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.dto.task import (
    CreateProjectTaskInputDTO,
    ProjectTaskEventDTO,
    UpdateProjectTaskInputDTO,
)
from workflow.models import ActivityArea, TaskStatus
from workflow.serializers import (
    ActivityAreaSerializer,
    ProjectTaskCreateSerializer,
    ProjectTaskMoveStageSerializer,
    ProjectTaskUpdateSerializer,
    TaskStatusSerializer,
)
from workflow.services.task_history_service import ProjectTaskHistoryService
from workflow.services.task_service import ProjectTaskService

_PROJECT_TASK_RESPONSE_SCHEMA = inline_serializer(
    name="ProjectTask",
    fields={
        "id": serializers.IntegerField(),
        "team_semester_id": serializers.IntegerField(),
        "stage_id": serializers.IntegerField(),
        "status_id": serializers.IntegerField(),
        "created_by_id": serializers.IntegerField(),
        "title": serializers.CharField(),
        "description": serializers.CharField(),
        "assignee_ids": serializers.ListField(child=serializers.IntegerField()),
        "activity_area_ids": serializers.ListField(child=serializers.IntegerField()),
        "start_date": serializers.DateField(allow_null=True),
        "due_date": serializers.DateField(),
        "isRequired": serializers.BooleanField(),
    },
)

_PROJECT_TASK_EVENT_SCHEMA = inline_serializer(
    name="ProjectTaskEvent",
    fields={
        "id": serializers.IntegerField(),
        "kind": serializers.ChoiceField(choices=["created", "updated"]),
        "created_at": serializers.DateTimeField(),
        "actor": inline_serializer(
            name="ProjectTaskEventActor",
            fields={
                "id": serializers.IntegerField(),
                "name": serializers.CharField(),
            },
        ),
        "changes": serializers.JSONField(),
    },
)


@contextmanager
def _map_domain_errors():
    """Преобразует доменные исключения workflow в DRF-исключения."""
    try:
        yield
    except WorkflowNotFoundError as exc:
        raise NotFound(exc.message) from exc
    except WorkflowPermissionError as exc:
        raise PermissionDenied(exc.message) from exc
    except WorkflowValidationError as exc:
        raise ValidationError(exc.errors) from exc


class TaskStatusListView(ListAPIView):
    queryset = TaskStatus.objects.all()
    serializer_class = TaskStatusSerializer
    pagination_class = None


class ActivityAreaListView(ListAPIView):
    queryset = ActivityArea.objects.all()
    serializer_class = ActivityAreaSerializer
    pagination_class = None


class ProjectTaskCreateView(GenericAPIView):
    serializer_class = ProjectTaskCreateSerializer

    @extend_schema(
        request=ProjectTaskCreateSerializer,
        responses={201: _PROJECT_TASK_RESPONSE_SCHEMA},
    )
    def post(self, request, team_semester_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dto = CreateProjectTaskInputDTO.from_validated_data(serializer.validated_data)

        with _map_domain_errors():
            task_dto = ProjectTaskService().create_task(
                actor=request.user,
                team_semester_id=team_semester_id,
                data=dto,
            )

        return Response(task_dto.to_dict(), status=status.HTTP_201_CREATED)


class ProjectTaskUpdateView(GenericAPIView):
    serializer_class = ProjectTaskUpdateSerializer

    @extend_schema(
        request=ProjectTaskUpdateSerializer,
        responses={200: _PROJECT_TASK_RESPONSE_SCHEMA},
    )
    def patch(self, request, team_semester_id, task_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dto = UpdateProjectTaskInputDTO.from_validated_data(serializer.validated_data)

        with _map_domain_errors():
            task_dto = ProjectTaskService().update_task(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
                data=dto,
            )

        return Response(task_dto.to_dict(), status=status.HTTP_200_OK)


class ProjectTaskMoveStageView(GenericAPIView):
    serializer_class = ProjectTaskMoveStageSerializer

    @extend_schema(
        request=ProjectTaskMoveStageSerializer,
        responses={200: _PROJECT_TASK_RESPONSE_SCHEMA},
    )
    def patch(self, request, team_semester_id, task_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with _map_domain_errors():
            task_dto = ProjectTaskService().move_task_stage(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
                stage_id=serializer.validated_data["stage_id"],
            )

        return Response(task_dto.to_dict(), status=status.HTTP_200_OK)


class ProjectTaskHistoryPagination(CursorPagination):
    page_size = 20
    ordering = "-id"


class ProjectTaskHistoryView(GenericAPIView):
    serializer_class = type(_PROJECT_TASK_EVENT_SCHEMA)
    pagination_class = ProjectTaskHistoryPagination
    filter_backends = []

    @extend_schema(responses={200: type(_PROJECT_TASK_EVENT_SCHEMA)(many=True)})
    def get(self, request, team_semester_id, task_id):
        with _map_domain_errors():
            queryset = ProjectTaskHistoryService().get_task_history_queryset(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
            )

        page = self.paginate_queryset(queryset)
        if page is not None:
            payload = [ProjectTaskEventDTO(event).to_dict() for event in page]
            return self.get_paginated_response(payload)

        payload = [ProjectTaskEventDTO(event).to_dict() for event in queryset]
        return Response(payload)
