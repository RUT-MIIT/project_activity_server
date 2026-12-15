from contextlib import contextmanager
from typing import Any

from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.pagination import CursorPagination
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from teams.models import TeamSemester, TeamSemesterMember
from workflow.constants import (
    TEAM_ACTIVITY_DEFAULT_PAGE_SIZE,
    TEAM_ACTIVITY_MAX_PAGE_SIZE,
)
from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.dto.event import (
    CreateWorkflowEventInputDTO,
    UpdateWorkflowEventInputDTO,
)
from workflow.dto.subtask import (
    CreateProjectTaskSubtaskInputDTO,
    UpdateProjectTaskSubtaskInputDTO,
)
from workflow.dto.task import (
    CreateProjectTaskInputDTO,
    ProjectTaskEventDTO,
    TeamActivityEventDTO,
    UpdateProjectTaskInputDTO,
)
from workflow.models import (
    ActivityArea,
    ProjectTaskArtifact,
    ProjectTaskEvent,
    TaskStatus,
    WorkflowEvent,
)
from workflow.serializers import (
    ActivityAreaSerializer,
    ProjectTaskArtifactCreateSerializer,
    ProjectTaskCommentWriteSerializer,
    ProjectTaskCreateSerializer,
    ProjectTaskMoveStageSerializer,
    ProjectTaskSubtaskCreateSerializer,
    ProjectTaskSubtaskUpdateSerializer,
    ProjectTaskUpdateSerializer,
    TaskStatusSerializer,
    WorkflowEventCreateSerializer,
    WorkflowEventUpdateSerializer,
)
from workflow.services.event_service import WorkflowEventService
from workflow.services.member_info_service import WorkflowMemberInfoService
from workflow.services.mentor_teams_service import MentorTeamsService
from workflow.services.student_summary_service import StudentSummaryService
from workflow.services.task_artifact_service import ProjectTaskArtifactService
from workflow.services.task_board_service import ProjectTaskBoardService
from workflow.services.task_comment_service import ProjectTaskCommentService
from workflow.services.task_dashboard_service import ProjectTaskDashboardService
from workflow.services.task_history_service import ProjectTaskHistoryService
from workflow.services.task_service import ProjectTaskService
from workflow.services.task_subtask_service import ProjectTaskSubtaskService
from workflow.services.team_info_service import WorkflowTeamInfoService

_PROJECT_TASK_RESPONSE_SCHEMA = inline_serializer(
    name="ProjectTask",
    fields={
        "id": serializers.IntegerField(),
        "team_semester_id": serializers.IntegerField(),
        "stage_id": serializers.IntegerField(),
        "status_id": serializers.IntegerField(),
        "created_by_id": serializers.IntegerField(allow_null=True),
        "title": serializers.CharField(),
        "description": serializers.CharField(),
        "assignee_ids": serializers.ListField(child=serializers.IntegerField()),
        "activity_area_ids": serializers.ListField(child=serializers.IntegerField()),
        "start_date": serializers.DateField(allow_null=True),
        "due_date": serializers.DateField(allow_null=True),
        "isRequired": serializers.BooleanField(),
    },
)

_PROJECT_BOARD_TASK_SCHEMA = inline_serializer(
    name="ProjectBoardTask",
    fields={
        "id": serializers.IntegerField(),
        "stage_id": serializers.IntegerField(),
        "status_id": serializers.IntegerField(),
        "created_by_id": serializers.IntegerField(allow_null=True),
        "title": serializers.CharField(),
        "start_date": serializers.DateField(allow_null=True),
        "due_date": serializers.DateField(allow_null=True),
        "isRequired": serializers.BooleanField(),
        "assignee_ids": serializers.ListField(child=serializers.IntegerField()),
        "activity_area_ids": serializers.ListField(child=serializers.IntegerField()),
        "comments_count": serializers.IntegerField(),
        "artifacts_count": serializers.IntegerField(),
        "subtasks_count": serializers.IntegerField(),
        "completed_subtasks_count": serializers.IntegerField(),
    },
)

_PROJECT_BOARD_STAGE_SCHEMA = inline_serializer(
    name="ProjectBoardStage",
    fields={
        "id": serializers.IntegerField(),
        "title": serializers.CharField(),
        "description": serializers.CharField(),
        "position": serializers.IntegerField(),
        "tasks": type(_PROJECT_BOARD_TASK_SCHEMA)(many=True),
    },
)

_PROJECT_BOARD_RESPONSE_SCHEMA = inline_serializer(
    name="ProjectBoard",
    fields={
        "team_semester_id": serializers.IntegerField(),
        "stage_set": inline_serializer(
            name="ProjectBoardStageSet",
            allow_null=True,
            fields={
                "id": serializers.IntegerField(),
                "title": serializers.CharField(),
            },
        ),
        "stages": type(_PROJECT_BOARD_STAGE_SCHEMA)(many=True),
        "out_of_set_tasks": type(_PROJECT_BOARD_TASK_SCHEMA)(many=True),
    },
)

_PROJECT_DASHBOARD_SUBTASK_SCHEMA = inline_serializer(
    name="ProjectDashboardSubtask",
    fields={
        "id": serializers.IntegerField(),
        "text": serializers.CharField(),
        "isCompleted": serializers.BooleanField(),
        "isRequired": serializers.BooleanField(),
        "completed_by": inline_serializer(
            name="ProjectDashboardSubtaskCompletedBy",
            allow_null=True,
            fields={
                "id": serializers.IntegerField(),
                "first_name": serializers.CharField(),
                "last_name": serializers.CharField(),
                "full_name": serializers.CharField(),
            },
        ),
        "completed_at": serializers.DateTimeField(allow_null=True),
        "can_toggle_completed": serializers.BooleanField(),
    },
)

_EVENT_TYPE_SCHEMA = inline_serializer(
    name="WorkflowEventType",
    fields={
        "id": serializers.IntegerField(),
        "code": serializers.CharField(),
        "title": serializers.CharField(),
        "description": serializers.CharField(),
        "can_create": serializers.BooleanField(),
    },
)

_WORKFLOW_EVENT_TYPE_REF_SCHEMA = inline_serializer(
    name="WorkflowEventTypeRef",
    fields={
        "id": serializers.IntegerField(),
        "code": serializers.CharField(),
        "title": serializers.CharField(),
    },
)

_WORKFLOW_EVENT_LIST_ITEM_SCHEMA = inline_serializer(
    name="WorkflowEventListItem",
    fields={
        "id": serializers.IntegerField(),
        "title": serializers.CharField(),
        "event_type": _WORKFLOW_EVENT_TYPE_REF_SCHEMA,
        "status": serializers.ChoiceField(choices=WorkflowEvent.Status.values),
        "date_type": serializers.ChoiceField(choices=WorkflowEvent.DateType.values),
        "starts_at": serializers.DateTimeField(allow_null=True),
        "start_date": serializers.DateField(allow_null=True),
        "end_date": serializers.DateField(allow_null=True),
    },
)

_WORKFLOW_EVENT_FILE_SCHEMA = inline_serializer(
    name="WorkflowEventFile",
    allow_null=True,
    fields={
        "title": serializers.CharField(),
        "url": serializers.CharField(),
        "original_name": serializers.CharField(allow_null=True),
        "mime_type": serializers.CharField(allow_null=True),
        "size": serializers.IntegerField(allow_null=True),
    },
)

_WORKFLOW_EVENT_TARGET_STUDY_GROUP_SCHEMA = inline_serializer(
    name="WorkflowEventTargetStudyGroup",
    fields={
        "id": serializers.IntegerField(),
        "name": serializers.CharField(),
    },
)

_WORKFLOW_EVENT_TARGET_TEAM_SEMESTER_SCHEMA = inline_serializer(
    name="WorkflowEventTargetTeamSemester",
    fields={
        "id": serializers.IntegerField(),
        "team_id": serializers.IntegerField(),
        "team_name": serializers.CharField(),
    },
)

_WORKFLOW_EVENT_DETAIL_SCHEMA = inline_serializer(
    name="WorkflowEventDetail",
    fields={
        "id": serializers.IntegerField(),
        "title": serializers.CharField(),
        "event_type": _WORKFLOW_EVENT_TYPE_REF_SCHEMA,
        "status": serializers.ChoiceField(choices=WorkflowEvent.Status.values),
        "date_type": serializers.ChoiceField(choices=WorkflowEvent.DateType.values),
        "starts_at": serializers.DateTimeField(allow_null=True),
        "start_date": serializers.DateField(allow_null=True),
        "end_date": serializers.DateField(allow_null=True),
        "format": serializers.ChoiceField(choices=WorkflowEvent.Format.values),
        "location": serializers.CharField(),
        "description": serializers.CharField(),
        "semester_id": serializers.IntegerField(),
        "file": _WORKFLOW_EVENT_FILE_SCHEMA,
        "targets": inline_serializer(
            name="WorkflowEventTargets",
            fields={
                "study_groups": type(_WORKFLOW_EVENT_TARGET_STUDY_GROUP_SCHEMA)(
                    many=True
                ),
                "team_semesters": type(_WORKFLOW_EVENT_TARGET_TEAM_SEMESTER_SCHEMA)(
                    many=True
                ),
            },
        ),
        "created_by": inline_serializer(
            name="WorkflowEventAuthor",
            fields={
                "id": serializers.IntegerField(),
                "first_name": serializers.CharField(),
                "last_name": serializers.CharField(),
                "full_name": serializers.CharField(),
            },
        ),
        "created_at": serializers.DateTimeField(),
        "updated_at": serializers.DateTimeField(),
        "can_edit": serializers.BooleanField(),
    },
)

_WORKFLOW_TEAM_PROJECT_SCHEMA = inline_serializer(
    name="WorkflowTeamProject",
    allow_null=True,
    fields={
        "id": serializers.IntegerField(),
        "title": serializers.CharField(allow_null=True),
        "applicationKind": serializers.CharField(),
        "customerType": serializers.CharField(),
        "caseDescription": serializers.CharField(),
    },
)

_WORKFLOW_TEAM_SEMESTER_SCHEMA = inline_serializer(
    name="WorkflowTeamSemester",
    fields={
        "id": serializers.IntegerField(),
        "code": serializers.CharField(),
        "name": serializers.CharField(),
    },
)

_WORKFLOW_TEAM_STUDY_GROUP_SCHEMA = inline_serializer(
    name="WorkflowTeamStudyGroup",
    allow_null=True,
    fields={
        "id": serializers.IntegerField(),
        "name": serializers.CharField(),
        "institute": inline_serializer(
            name="WorkflowTeamInstitute",
            fields={
                "code": serializers.CharField(),
                "name": serializers.CharField(),
            },
        ),
    },
)

_WORKFLOW_TEAM_MEMBER_SCHEMA = inline_serializer(
    name="WorkflowTeamMember",
    fields={
        "id": serializers.IntegerField(),
        "full_name": serializers.CharField(),
        "first_name": serializers.CharField(),
        "last_name": serializers.CharField(),
        "middle_name": serializers.CharField(),
        "role": serializers.ChoiceField(choices=TeamSemesterMember.Role.values),
        "study_group": inline_serializer(
            name="WorkflowTeamMemberStudyGroup",
            allow_null=True,
            fields={
                "id": serializers.IntegerField(),
                "name": serializers.CharField(),
            },
        ),
    },
)

_WORKFLOW_TEAM_MENTOR_SCHEMA = inline_serializer(
    name="WorkflowTeamMentor",
    fields={
        "id": serializers.IntegerField(),
        "full_name": serializers.CharField(),
        "first_name": serializers.CharField(),
        "last_name": serializers.CharField(),
        "middle_name": serializers.CharField(),
        "email": serializers.EmailField(),
        "position": serializers.CharField(),
        "academic_degree": serializers.CharField(),
        "academic_title": serializers.CharField(),
    },
)

_WORKFLOW_TEAM_INFO_SCHEMA = inline_serializer(
    name="WorkflowTeamInfo",
    fields={
        "id": serializers.IntegerField(),
        "team_id": serializers.IntegerField(),
        "name": serializers.CharField(),
        "description": serializers.CharField(),
        "status": serializers.ChoiceField(choices=TeamSemester.Status.values),
        "is_captain": serializers.BooleanField(),
        "has_project": serializers.BooleanField(),
        "project": _WORKFLOW_TEAM_PROJECT_SCHEMA,
        "semester": _WORKFLOW_TEAM_SEMESTER_SCHEMA,
        "study_group": _WORKFLOW_TEAM_STUDY_GROUP_SCHEMA,
        "members": type(_WORKFLOW_TEAM_MEMBER_SCHEMA)(many=True),
        "mentors": type(_WORKFLOW_TEAM_MENTOR_SCHEMA)(many=True),
    },
)

_PROJECT_DASHBOARD_TASK_SCHEMA = inline_serializer(
    name="ProjectDashboardTask",
    fields={
        "id": serializers.IntegerField(),
        "stage_id": serializers.IntegerField(),
        "stage_title": serializers.CharField(),
        "status_id": serializers.IntegerField(),
        "created_by_id": serializers.IntegerField(allow_null=True),
        "title": serializers.CharField(),
        "start_date": serializers.DateField(allow_null=True),
        "due_date": serializers.DateField(allow_null=True),
        "isRequired": serializers.BooleanField(),
        "assignee_ids": serializers.ListField(child=serializers.IntegerField()),
        "activity_area_ids": serializers.ListField(child=serializers.IntegerField()),
        "comments_count": serializers.IntegerField(),
        "artifacts_count": serializers.IntegerField(),
        "subtasks_count": serializers.IntegerField(),
        "completed_subtasks_count": serializers.IntegerField(),
        "subtasks": type(_PROJECT_DASHBOARD_SUBTASK_SCHEMA)(many=True),
    },
)

_PROJECT_DASHBOARD_TEAM_PROGRESS_SCHEMA = inline_serializer(
    name="ProjectDashboardTeamProgress",
    fields={
        "total_tasks": serializers.IntegerField(),
        "completed_tasks": serializers.IntegerField(),
        "progress_percent": serializers.IntegerField(),
    },
)

_PROJECT_DASHBOARD_STAGE_PROGRESS_SCHEMA = inline_serializer(
    name="ProjectDashboardStageProgress",
    fields={
        "id": serializers.IntegerField(),
        "title": serializers.CharField(),
        "position": serializers.IntegerField(),
        "total_tasks": serializers.IntegerField(),
        "completed_tasks": serializers.IntegerField(),
        "progress_percent": serializers.IntegerField(),
    },
)

_PROJECT_DASHBOARD_RESPONSE_SCHEMA = inline_serializer(
    name="ProjectDashboard",
    fields={
        "team_semester_id": serializers.IntegerField(),
        "stage_set": inline_serializer(
            name="ProjectDashboardStageSet",
            allow_null=True,
            fields={
                "id": serializers.IntegerField(),
                "title": serializers.CharField(),
            },
        ),
        "my_tasks": type(_PROJECT_DASHBOARD_TASK_SCHEMA)(many=True),
        "team_progress": _PROJECT_DASHBOARD_TEAM_PROGRESS_SCHEMA,
        "stages_progress": type(_PROJECT_DASHBOARD_STAGE_PROGRESS_SCHEMA)(many=True),
    },
)

_MENTOR_TEAM_SUMMARY_SCHEMA = inline_serializer(
    name="MentorTeamSummary",
    fields={
        "id": serializers.IntegerField(),
        "team_id": serializers.IntegerField(),
        "name": serializers.CharField(),
        "status": serializers.ChoiceField(choices=TeamSemester.Status.values),
        "has_project": serializers.BooleanField(),
        "study_group": inline_serializer(
            name="MentorTeamSummaryStudyGroup",
            allow_null=True,
            fields={
                "id": serializers.IntegerField(),
                "name": serializers.CharField(),
            },
        ),
        "project": _WORKFLOW_TEAM_PROJECT_SCHEMA,
        "members": type(_WORKFLOW_TEAM_MEMBER_SCHEMA)(many=True),
        "tasks_stats": inline_serializer(
            name="MentorTeamTasksStats",
            fields={
                "total_tasks": serializers.IntegerField(),
                "completed_tasks": serializers.IntegerField(),
                "in_review_tasks": serializers.IntegerField(),
                "progress_percent": serializers.IntegerField(),
            },
        ),
    },
)

_STUDENT_WORKFLOW_SUMMARY_SCHEMA = inline_serializer(
    name="StudentWorkflowSummary",
    fields={
        "semester": _WORKFLOW_TEAM_SEMESTER_SCHEMA,
        "team": inline_serializer(
            name="StudentSummaryTeam",
            allow_null=True,
            fields={
                "id": serializers.IntegerField(),
                "team_id": serializers.IntegerField(),
                "name": serializers.CharField(),
                "status": serializers.ChoiceField(choices=TeamSemester.Status.values),
                "is_captain": serializers.BooleanField(),
                "has_project": serializers.BooleanField(),
                "project": _WORKFLOW_TEAM_PROJECT_SCHEMA,
                "members": type(_WORKFLOW_TEAM_MEMBER_SCHEMA)(many=True),
            },
        ),
        "team_progress": _PROJECT_DASHBOARD_TEAM_PROGRESS_SCHEMA,
        "my_progress": inline_serializer(
            name="StudentSummaryMyProgress",
            fields={
                "total_tasks": serializers.IntegerField(),
                "completed_tasks": serializers.IntegerField(),
                "progress_percent": serializers.IntegerField(),
            },
        ),
        "my_tasks": type(_PROJECT_DASHBOARD_TASK_SCHEMA)(many=True),
    },
)

_PROJECT_TASK_EVENT_SCHEMA = inline_serializer(
    name="ProjectTaskEvent",
    fields={
        "id": serializers.IntegerField(),
        "kind": serializers.ChoiceField(choices=ProjectTaskEvent.Kind.values),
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

_TEAM_ACTIVITY_EVENT_SCHEMA = inline_serializer(
    name="TeamActivityEvent",
    fields={
        "id": serializers.IntegerField(),
        "kind": serializers.ChoiceField(choices=ProjectTaskEvent.Kind.values),
        "created_at": serializers.DateTimeField(),
        "actor": inline_serializer(
            name="TeamActivityEventActor",
            fields={
                "id": serializers.IntegerField(),
                "name": serializers.CharField(),
            },
        ),
        "task": inline_serializer(
            name="TeamActivityEventTask",
            fields={
                "id": serializers.IntegerField(),
                "title": serializers.CharField(),
            },
        ),
        "changes": serializers.JSONField(),
    },
)

_PROJECT_TASK_ARTIFACT_SCHEMA = inline_serializer(
    name="ProjectTaskArtifact",
    fields={
        "id": serializers.IntegerField(),
        "task_id": serializers.IntegerField(),
        "title": serializers.CharField(),
        "type": serializers.ChoiceField(choices=ProjectTaskArtifact.Type.values),
        "url": serializers.CharField(),
        "original_name": serializers.CharField(allow_null=True),
        "mime_type": serializers.CharField(allow_null=True),
        "size": serializers.IntegerField(allow_null=True),
        "author": inline_serializer(
            name="ProjectTaskArtifactAuthor",
            fields={
                "id": serializers.IntegerField(),
                "first_name": serializers.CharField(),
                "last_name": serializers.CharField(),
                "full_name": serializers.CharField(),
            },
        ),
        "created_at": serializers.DateTimeField(),
    },
)

_PROJECT_TEAM_ARTIFACT_SCHEMA = inline_serializer(
    name="ProjectTeamArtifact",
    fields={
        "id": serializers.IntegerField(),
        "title": serializers.CharField(),
        "type": serializers.ChoiceField(choices=ProjectTaskArtifact.Type.values),
        "url": serializers.CharField(),
        "original_name": serializers.CharField(allow_null=True),
        "mime_type": serializers.CharField(allow_null=True),
        "size": serializers.IntegerField(allow_null=True),
        "author": inline_serializer(
            name="ProjectTeamArtifactAuthor",
            fields={
                "id": serializers.IntegerField(),
                "first_name": serializers.CharField(),
                "last_name": serializers.CharField(),
                "full_name": serializers.CharField(),
            },
        ),
        "task": inline_serializer(
            name="ProjectTeamArtifactTask",
            fields={
                "id": serializers.IntegerField(),
                "title": serializers.CharField(),
            },
        ),
        "created_at": serializers.DateTimeField(),
    },
)

_PROJECT_TASK_COMMENT_SCHEMA = inline_serializer(
    name="ProjectTaskComment",
    fields={
        "id": serializers.IntegerField(),
        "task_id": serializers.IntegerField(),
        "text": serializers.CharField(),
        "author": inline_serializer(
            name="ProjectTaskCommentAuthor",
            fields={
                "id": serializers.IntegerField(),
                "first_name": serializers.CharField(),
                "last_name": serializers.CharField(),
                "full_name": serializers.CharField(),
            },
        ),
        "created_at": serializers.DateTimeField(),
        "updated_at": serializers.DateTimeField(allow_null=True),
        "is_edited": serializers.BooleanField(),
        "can_edit": serializers.BooleanField(),
        "can_delete": serializers.BooleanField(),
    },
)

_PROJECT_TASK_SUBTASK_SCHEMA = inline_serializer(
    name="ProjectTaskSubtask",
    fields={
        "id": serializers.IntegerField(),
        "task_id": serializers.IntegerField(),
        "text": serializers.CharField(),
        "isCompleted": serializers.BooleanField(),
        "isRequired": serializers.BooleanField(),
        "completed_by": inline_serializer(
            name="ProjectTaskSubtaskCompletedBy",
            allow_null=True,
            fields={
                "id": serializers.IntegerField(),
                "first_name": serializers.CharField(),
                "last_name": serializers.CharField(),
                "full_name": serializers.CharField(),
            },
        ),
        "completed_at": serializers.DateTimeField(allow_null=True),
        "assignee_ids": serializers.ListField(child=serializers.IntegerField()),
        "activity_area_ids": serializers.ListField(child=serializers.IntegerField()),
        "author": inline_serializer(
            name="ProjectTaskSubtaskAuthor",
            fields={
                "id": serializers.IntegerField(),
                "first_name": serializers.CharField(),
                "last_name": serializers.CharField(),
                "full_name": serializers.CharField(),
            },
        ),
        "created_at": serializers.DateTimeField(),
        "updated_at": serializers.DateTimeField(allow_null=True),
        "can_edit": serializers.BooleanField(),
        "can_delete": serializers.BooleanField(),
        "can_toggle_completed": serializers.BooleanField(),
    },
)

_EVENT_TYPE_SCHEMA = inline_serializer(
    name="WorkflowEventType",
    fields={
        "id": serializers.IntegerField(),
        "code": serializers.CharField(),
        "title": serializers.CharField(),
        "description": serializers.CharField(),
        "can_create": serializers.BooleanField(),
    },
)

_WORKFLOW_EVENT_TYPE_REF_SCHEMA = inline_serializer(
    name="WorkflowEventTypeRef",
    fields={
        "id": serializers.IntegerField(),
        "code": serializers.CharField(),
        "title": serializers.CharField(),
    },
)

_WORKFLOW_EVENT_LIST_ITEM_SCHEMA = inline_serializer(
    name="WorkflowEventListItem",
    fields={
        "id": serializers.IntegerField(),
        "title": serializers.CharField(),
        "event_type": _WORKFLOW_EVENT_TYPE_REF_SCHEMA,
        "status": serializers.ChoiceField(choices=WorkflowEvent.Status.values),
        "date_type": serializers.ChoiceField(choices=WorkflowEvent.DateType.values),
        "starts_at": serializers.DateTimeField(allow_null=True),
        "start_date": serializers.DateField(allow_null=True),
        "end_date": serializers.DateField(allow_null=True),
    },
)

_WORKFLOW_EVENT_FILE_SCHEMA = inline_serializer(
    name="WorkflowEventFile",
    allow_null=True,
    fields={
        "title": serializers.CharField(),
        "url": serializers.CharField(),
        "original_name": serializers.CharField(allow_null=True),
        "mime_type": serializers.CharField(allow_null=True),
        "size": serializers.IntegerField(allow_null=True),
    },
)

_WORKFLOW_EVENT_TARGET_STUDY_GROUP_SCHEMA = inline_serializer(
    name="WorkflowEventTargetStudyGroup",
    fields={
        "id": serializers.IntegerField(),
        "name": serializers.CharField(),
    },
)

_WORKFLOW_EVENT_TARGET_TEAM_SEMESTER_SCHEMA = inline_serializer(
    name="WorkflowEventTargetTeamSemester",
    fields={
        "id": serializers.IntegerField(),
        "team_id": serializers.IntegerField(),
        "team_name": serializers.CharField(),
    },
)

_WORKFLOW_EVENT_DETAIL_SCHEMA = inline_serializer(
    name="WorkflowEventDetail",
    fields={
        "id": serializers.IntegerField(),
        "title": serializers.CharField(),
        "event_type": _WORKFLOW_EVENT_TYPE_REF_SCHEMA,
        "status": serializers.ChoiceField(choices=WorkflowEvent.Status.values),
        "date_type": serializers.ChoiceField(choices=WorkflowEvent.DateType.values),
        "starts_at": serializers.DateTimeField(allow_null=True),
        "start_date": serializers.DateField(allow_null=True),
        "end_date": serializers.DateField(allow_null=True),
        "format": serializers.ChoiceField(choices=WorkflowEvent.Format.values),
        "location": serializers.CharField(),
        "description": serializers.CharField(),
        "semester_id": serializers.IntegerField(),
        "file": _WORKFLOW_EVENT_FILE_SCHEMA,
        "targets": inline_serializer(
            name="WorkflowEventTargets",
            fields={
                "study_groups": type(_WORKFLOW_EVENT_TARGET_STUDY_GROUP_SCHEMA)(
                    many=True
                ),
                "team_semesters": type(_WORKFLOW_EVENT_TARGET_TEAM_SEMESTER_SCHEMA)(
                    many=True
                ),
            },
        ),
        "created_by": inline_serializer(
            name="WorkflowEventAuthor",
            fields={
                "id": serializers.IntegerField(),
                "first_name": serializers.CharField(),
                "last_name": serializers.CharField(),
                "full_name": serializers.CharField(),
            },
        ),
        "created_at": serializers.DateTimeField(),
        "updated_at": serializers.DateTimeField(),
        "can_edit": serializers.BooleanField(),
    },
)

_WORKFLOW_TEAM_PROJECT_SCHEMA = inline_serializer(
    name="WorkflowTeamProject",
    allow_null=True,
    fields={
        "id": serializers.IntegerField(),
        "title": serializers.CharField(allow_null=True),
        "applicationKind": serializers.CharField(),
        "customerType": serializers.CharField(),
        "caseDescription": serializers.CharField(),
    },
)

_WORKFLOW_TEAM_SEMESTER_SCHEMA = inline_serializer(
    name="WorkflowTeamSemester",
    fields={
        "id": serializers.IntegerField(),
        "code": serializers.CharField(),
        "name": serializers.CharField(),
    },
)

_WORKFLOW_TEAM_STUDY_GROUP_SCHEMA = inline_serializer(
    name="WorkflowTeamStudyGroup",
    allow_null=True,
    fields={
        "id": serializers.IntegerField(),
        "name": serializers.CharField(),
        "institute": inline_serializer(
            name="WorkflowTeamInstitute",
            fields={
                "code": serializers.CharField(),
                "name": serializers.CharField(),
            },
        ),
    },
)

_WORKFLOW_TEAM_MEMBER_SCHEMA = inline_serializer(
    name="WorkflowTeamMember",
    fields={
        "id": serializers.IntegerField(),
        "full_name": serializers.CharField(),
        "first_name": serializers.CharField(),
        "last_name": serializers.CharField(),
        "middle_name": serializers.CharField(),
        "role": serializers.ChoiceField(choices=TeamSemesterMember.Role.values),
        "study_group": inline_serializer(
            name="WorkflowTeamMemberStudyGroup",
            allow_null=True,
            fields={
                "id": serializers.IntegerField(),
                "name": serializers.CharField(),
            },
        ),
    },
)

_WORKFLOW_TEAM_MENTOR_SCHEMA = inline_serializer(
    name="WorkflowTeamMentor",
    fields={
        "id": serializers.IntegerField(),
        "full_name": serializers.CharField(),
        "first_name": serializers.CharField(),
        "last_name": serializers.CharField(),
        "middle_name": serializers.CharField(),
        "email": serializers.EmailField(),
        "position": serializers.CharField(),
        "academic_degree": serializers.CharField(),
        "academic_title": serializers.CharField(),
    },
)

_WORKFLOW_TEAM_INFO_SCHEMA = inline_serializer(
    name="WorkflowTeamInfo",
    fields={
        "id": serializers.IntegerField(),
        "team_id": serializers.IntegerField(),
        "name": serializers.CharField(),
        "description": serializers.CharField(),
        "status": serializers.ChoiceField(choices=TeamSemester.Status.values),
        "is_captain": serializers.BooleanField(),
        "has_project": serializers.BooleanField(),
        "project": _WORKFLOW_TEAM_PROJECT_SCHEMA,
        "semester": _WORKFLOW_TEAM_SEMESTER_SCHEMA,
        "study_group": _WORKFLOW_TEAM_STUDY_GROUP_SCHEMA,
        "members": type(_WORKFLOW_TEAM_MEMBER_SCHEMA)(many=True),
        "mentors": type(_WORKFLOW_TEAM_MENTOR_SCHEMA)(many=True),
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


class WorkflowTeamInfoView(GenericAPIView):
    serializer_class = type(_WORKFLOW_TEAM_INFO_SCHEMA)
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(responses={200: _WORKFLOW_TEAM_INFO_SCHEMA})
    def get(self, request, team_semester_id):
        with _map_domain_errors():
            team_dto = WorkflowTeamInfoService().get_team_info(
                actor=request.user,
                team_semester_id=team_semester_id,
            )

        return Response(team_dto.to_dict(), status=status.HTTP_200_OK)


class WorkflowMemberInfoView(GenericAPIView):
    serializer_class = type(_WORKFLOW_TEAM_MEMBER_SCHEMA)
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request, team_semester_id, user_id):
        with _map_domain_errors():
            member_dto = WorkflowMemberInfoService().get_member_info(
                actor=request.user,
                team_semester_id=team_semester_id,
                user_id=user_id,
            )

        return Response(member_dto.to_dict(), status=status.HTTP_200_OK)


class ProjectTaskBoardView(GenericAPIView):
    serializer_class = type(_PROJECT_BOARD_RESPONSE_SCHEMA)
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(responses={200: _PROJECT_BOARD_RESPONSE_SCHEMA})
    def get(self, request, team_semester_id):
        with _map_domain_errors():
            board_dto = ProjectTaskBoardService().get_board(
                actor=request.user,
                team_semester_id=team_semester_id,
            )

        return Response(board_dto.to_dict(), status=status.HTTP_200_OK)


class ProjectTaskDashboardView(GenericAPIView):
    serializer_class = type(_PROJECT_DASHBOARD_RESPONSE_SCHEMA)
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(responses={200: _PROJECT_DASHBOARD_RESPONSE_SCHEMA})
    def get(self, request, team_semester_id):
        with _map_domain_errors():
            dashboard_dto = ProjectTaskDashboardService().get_dashboard(
                actor=request.user,
                team_semester_id=team_semester_id,
            )

        return Response(dashboard_dto.to_dict(), status=status.HTTP_200_OK)


class MentorTeamListView(GenericAPIView):
    serializer_class = type(_MENTOR_TEAM_SUMMARY_SCHEMA)
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="semester_id",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
                description="ID семестра, 'actual' (по умолчанию) или 'next'",
            )
        ],
        responses={200: type(_MENTOR_TEAM_SUMMARY_SCHEMA)(many=True)},
    )
    def get(self, request):
        with _map_domain_errors():
            items = MentorTeamsService().list_my_teams(
                actor=request.user,
                semester_id_raw=request.query_params.get("semester_id"),
            )

        return Response(
            [item.to_dict() for item in items],
            status=status.HTTP_200_OK,
        )


class StudentWorkflowSummaryView(GenericAPIView):
    serializer_class = type(_STUDENT_WORKFLOW_SUMMARY_SCHEMA)
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="semester_id",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
                description="ID семестра, 'actual' (по умолчанию) или 'next'",
            )
        ],
        responses={200: _STUDENT_WORKFLOW_SUMMARY_SCHEMA},
    )
    def get(self, request):
        with _map_domain_errors():
            summary_dto = StudentSummaryService().get_summary(
                actor=request.user,
                semester_id_raw=request.query_params.get("semester_id"),
            )

        return Response(summary_dto.to_dict(), status=status.HTTP_200_OK)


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

    @extend_schema(responses={200: _PROJECT_TASK_RESPONSE_SCHEMA})
    def get(self, request, team_semester_id, task_id):
        with _map_domain_errors():
            task_dto = ProjectTaskService().get_task(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
            )

        return Response(task_dto.to_dict(), status=status.HTTP_200_OK)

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

    @extend_schema(responses={204: None})
    def delete(self, request, team_semester_id, task_id):
        with _map_domain_errors():
            ProjectTaskService().delete_task(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
            )

        return Response(status=status.HTTP_204_NO_CONTENT)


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


class TeamActivityPagination(CursorPagination):
    page_size = TEAM_ACTIVITY_DEFAULT_PAGE_SIZE
    page_size_query_param = "page_size"
    max_page_size = TEAM_ACTIVITY_MAX_PAGE_SIZE
    ordering = "-id"

    def get_page_size(self, request):
        raw = request.query_params.get(self.page_size_query_param)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return self.page_size
        return ProjectTaskHistoryService().normalize_page_size(raw)


class TeamActivityView(GenericAPIView):
    serializer_class = type(_TEAM_ACTIVITY_EVENT_SCHEMA)
    pagination_class = TeamActivityPagination
    filter_backends: list[Any] = []

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="actor_id",
                type=OpenApiTypes.INT,
                required=False,
                description="Фильтр по ID пользователя, выполнившего действие.",
            ),
            OpenApiParameter(
                name="kind",
                type=OpenApiTypes.STR,
                enum=ProjectTaskEvent.Kind.values,
                required=False,
                description="Фильтр по типу события активности.",
            ),
        ],
        responses={200: type(_TEAM_ACTIVITY_EVENT_SCHEMA)(many=True)},
    )
    def get(self, request, team_semester_id):
        with _map_domain_errors():
            queryset = ProjectTaskHistoryService().get_team_activity_queryset(
                actor=request.user,
                team_semester_id=team_semester_id,
                actor_id=request.query_params.get("actor_id"),
                kind=request.query_params.get("kind"),
            )
            page = self.paginate_queryset(queryset)

        if page is not None:
            payload = [TeamActivityEventDTO(event).to_dict() for event in page]
            return self.get_paginated_response(payload)

        payload = [TeamActivityEventDTO(event).to_dict() for event in queryset]
        return Response(payload)


class ProjectTaskCommentListCreateView(GenericAPIView):
    serializer_class = ProjectTaskCommentWriteSerializer
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(responses={200: type(_PROJECT_TASK_COMMENT_SCHEMA)(many=True)})
    def get(self, request, team_semester_id, task_id):
        with _map_domain_errors():
            comments = ProjectTaskCommentService().list_comments(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
            )

        payload = [comment.to_dict() for comment in comments]
        return Response(payload, status=status.HTTP_200_OK)

    @extend_schema(
        request=ProjectTaskCommentWriteSerializer,
        responses={201: _PROJECT_TASK_COMMENT_SCHEMA},
    )
    def post(self, request, team_semester_id, task_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with _map_domain_errors():
            comment_dto = ProjectTaskCommentService().add_comment(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
                text=serializer.validated_data["text"],
            )

        return Response(comment_dto.to_dict(), status=status.HTTP_201_CREATED)


class ProjectTaskCommentDetailView(GenericAPIView):
    serializer_class = ProjectTaskCommentWriteSerializer

    @extend_schema(
        request=ProjectTaskCommentWriteSerializer,
        responses={200: _PROJECT_TASK_COMMENT_SCHEMA},
    )
    def patch(self, request, team_semester_id, task_id, comment_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with _map_domain_errors():
            comment_dto = ProjectTaskCommentService().update_comment(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
                comment_id=comment_id,
                text=serializer.validated_data["text"],
            )

        return Response(comment_dto.to_dict(), status=status.HTTP_200_OK)

    @extend_schema(responses={204: None})
    def delete(self, request, team_semester_id, task_id, comment_id):
        with _map_domain_errors():
            ProjectTaskCommentService().delete_comment(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
                comment_id=comment_id,
            )

        return Response(status=status.HTTP_204_NO_CONTENT)


class ProjectTeamArtifactListView(GenericAPIView):
    serializer_class = type(_PROJECT_TEAM_ARTIFACT_SCHEMA)
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="type",
                type=OpenApiTypes.STR,
                enum=ProjectTaskArtifact.Type.values,
                required=False,
                description="Фильтр по типу артефакта: file или link.",
            )
        ],
        responses={200: type(_PROJECT_TEAM_ARTIFACT_SCHEMA)(many=True)},
    )
    def get(self, request, team_semester_id):
        with _map_domain_errors():
            artifacts = ProjectTaskArtifactService().list_team_artifacts(
                actor=request.user,
                team_semester_id=team_semester_id,
                artifact_type=request.query_params.get("type"),
            )

        payload = [artifact.to_dict() for artifact in artifacts]
        return Response(payload, status=status.HTTP_200_OK)


class ProjectTeamRecentArtifactListView(GenericAPIView):
    serializer_class = type(_PROJECT_TEAM_ARTIFACT_SCHEMA)
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="limit",
                type=OpenApiTypes.INT,
                required=False,
                description="Максимальное число последних артефактов (от 1 до 20, по умолчанию 5).",
            ),
            OpenApiParameter(
                name="type",
                type=OpenApiTypes.STR,
                enum=ProjectTaskArtifact.Type.values,
                required=False,
                description="Фильтр по типу артефакта: file или link.",
            ),
        ],
        responses={200: type(_PROJECT_TEAM_ARTIFACT_SCHEMA)(many=True)},
    )
    def get(self, request, team_semester_id):
        with _map_domain_errors():
            artifacts = ProjectTaskArtifactService().list_recent_team_artifacts(
                actor=request.user,
                team_semester_id=team_semester_id,
                limit=request.query_params.get("limit"),
                artifact_type=request.query_params.get("type"),
            )

        payload = [artifact.to_dict() for artifact in artifacts]
        return Response(payload, status=status.HTTP_200_OK)


class ProjectTaskArtifactListCreateView(GenericAPIView):
    serializer_class = ProjectTaskArtifactCreateSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(responses={200: type(_PROJECT_TASK_ARTIFACT_SCHEMA)(many=True)})
    def get(self, request, team_semester_id, task_id):
        with _map_domain_errors():
            artifacts = ProjectTaskArtifactService().list_artifacts(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
            )

        payload = [artifact.to_dict() for artifact in artifacts]
        return Response(payload, status=status.HTTP_200_OK)

    @extend_schema(
        request={
            "application/json": ProjectTaskArtifactCreateSerializer,
            "multipart/form-data": ProjectTaskArtifactCreateSerializer,
        },
        responses={201: _PROJECT_TASK_ARTIFACT_SCHEMA},
    )
    def post(self, request, team_semester_id, task_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with _map_domain_errors():
            artifact_dto = ProjectTaskArtifactService().add_artifact(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
                artifact_type=serializer.validated_data["type"],
                title=serializer.validated_data["title"],
                url=serializer.validated_data.get("url"),
                uploaded_file=serializer.validated_data.get("file"),
            )

        return Response(artifact_dto.to_dict(), status=status.HTTP_201_CREATED)


class ProjectTaskArtifactDownloadView(GenericAPIView):
    serializer_class = type(_PROJECT_TASK_ARTIFACT_SCHEMA)
    filter_backends: list[Any] = []

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="inline",
                type=OpenApiTypes.BOOL,
                required=False,
                description=(
                    "Если передано 1 или true — отдавать безопасные PDF и растровые "
                    "изображения с Content-Disposition: inline."
                ),
            )
        ],
        responses={200: OpenApiTypes.BINARY},
    )
    def get(self, request, team_semester_id, task_id, artifact_id):
        inline_raw = (request.query_params.get("inline") or "").strip().lower()
        inline = inline_raw in {"1", "true"}

        with _map_domain_errors():
            download = ProjectTaskArtifactService().open_artifact_file(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
                artifact_id=artifact_id,
                inline=inline,
            )

        response = FileResponse(
            download.file_handle,
            as_attachment=download.as_attachment,
            filename=download.filename,
            content_type=download.content_type,
        )
        response["X-Content-Type-Options"] = "nosniff"
        return response


class ProjectTaskSubtaskListCreateView(GenericAPIView):
    serializer_class = ProjectTaskSubtaskCreateSerializer
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(responses={200: type(_PROJECT_TASK_SUBTASK_SCHEMA)(many=True)})
    def get(self, request, team_semester_id, task_id):
        with _map_domain_errors():
            subtasks = ProjectTaskSubtaskService().list_subtasks(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
            )

        payload = [subtask.to_dict() for subtask in subtasks]
        return Response(payload, status=status.HTTP_200_OK)

    @extend_schema(
        request=ProjectTaskSubtaskCreateSerializer,
        responses={201: _PROJECT_TASK_SUBTASK_SCHEMA},
    )
    def post(self, request, team_semester_id, task_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dto = CreateProjectTaskSubtaskInputDTO.from_validated_data(
            serializer.validated_data
        )

        with _map_domain_errors():
            subtask_dto = ProjectTaskSubtaskService().create_subtask(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
                data=dto,
            )

        return Response(subtask_dto.to_dict(), status=status.HTTP_201_CREATED)


class ProjectTaskSubtaskDetailView(GenericAPIView):
    serializer_class = ProjectTaskSubtaskUpdateSerializer

    @extend_schema(
        request=ProjectTaskSubtaskUpdateSerializer,
        responses={200: _PROJECT_TASK_SUBTASK_SCHEMA},
    )
    def patch(self, request, team_semester_id, task_id, subtask_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dto = UpdateProjectTaskSubtaskInputDTO.from_validated_data(
            serializer.validated_data
        )

        with _map_domain_errors():
            subtask_dto = ProjectTaskSubtaskService().update_subtask(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
                subtask_id=subtask_id,
                data=dto,
            )

        return Response(subtask_dto.to_dict(), status=status.HTTP_200_OK)

    @extend_schema(responses={204: None})
    def delete(self, request, team_semester_id, task_id, subtask_id):
        with _map_domain_errors():
            ProjectTaskSubtaskService().delete_subtask(
                actor=request.user,
                team_semester_id=team_semester_id,
                task_id=task_id,
                subtask_id=subtask_id,
            )

        return Response(status=status.HTTP_204_NO_CONTENT)


class EventTypeListView(GenericAPIView):
    serializer_class = type(_EVENT_TYPE_SCHEMA)
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="creatable",
                type=OpenApiTypes.BOOL,
                required=False,
                description=(
                    "Если передано 1 или true — вернуть только типы мероприятий, "
                    "которые текущий пользователь может создавать."
                ),
            )
        ],
        responses={200: type(_EVENT_TYPE_SCHEMA)(many=True)},
    )
    def get(self, request):
        creatable_raw = (request.query_params.get("creatable") or "").strip().lower()
        creatable_only = creatable_raw in {"1", "true"}
        with _map_domain_errors():
            items = WorkflowEventService().list_event_types(
                actor=request.user,
                creatable_only=creatable_only,
            )
        return Response([item.to_dict() for item in items], status=status.HTTP_200_OK)


class TeamSemesterEventListView(GenericAPIView):
    serializer_class = type(_WORKFLOW_EVENT_LIST_ITEM_SCHEMA)
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="status",
                type=OpenApiTypes.STR,
                enum=WorkflowEvent.Status.values,
                required=False,
                description="Фильтр по вычисленному статусу: planned, cancelled, completed.",
            ),
            OpenApiParameter(
                name="event_type_id",
                type=OpenApiTypes.INT,
                required=False,
                description="Фильтр по ID типа мероприятия.",
            ),
            OpenApiParameter(
                name="date_from",
                type=OpenApiTypes.DATE,
                required=False,
                description="Нижняя граница периода выборки (YYYY-MM-DD).",
            ),
            OpenApiParameter(
                name="date_to",
                type=OpenApiTypes.DATE,
                required=False,
                description="Верхняя граница периода выборки (YYYY-MM-DD).",
            ),
        ],
        responses={200: type(_WORKFLOW_EVENT_LIST_ITEM_SCHEMA)(many=True)},
    )
    def get(self, request, team_semester_id):
        with _map_domain_errors():
            events = WorkflowEventService().list_team_events(
                actor=request.user,
                team_semester_id=team_semester_id,
                status=request.query_params.get("status"),
                event_type_id=request.query_params.get("event_type_id"),
                date_from=request.query_params.get("date_from"),
                date_to=request.query_params.get("date_to"),
            )
        return Response([item.to_dict() for item in events], status=status.HTTP_200_OK)


class WorkflowEventListCreateView(GenericAPIView):
    serializer_class = WorkflowEventCreateSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    pagination_class = None
    filter_backends: list[Any] = []

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="semester_id",
                type=OpenApiTypes.STR,
                required=False,
                description="ID семестра, 'actual' или 'next'.",
            ),
            OpenApiParameter(
                name="institute_code",
                type=OpenApiTypes.STR,
                required=False,
                description="Код института (для admin/cpds или проверки скоупа validator).",
            ),
            OpenApiParameter(
                name="study_group_id",
                type=OpenApiTypes.INT,
                required=False,
                description="Фильтр по ID учебной группы.",
            ),
            OpenApiParameter(
                name="team_semester_id",
                type=OpenApiTypes.INT,
                required=False,
                description="Фильтр по ID команды в семестре.",
            ),
            OpenApiParameter(
                name="event_type_id",
                type=OpenApiTypes.INT,
                required=False,
                description="Фильтр по ID типа мероприятия.",
            ),
            OpenApiParameter(
                name="status",
                type=OpenApiTypes.STR,
                enum=WorkflowEvent.Status.values,
                required=False,
                description="Фильтр по вычисленному статусу: planned, cancelled, completed.",
            ),
            OpenApiParameter(
                name="date_from",
                type=OpenApiTypes.DATE,
                required=False,
                description="Нижняя граница периода выборки (YYYY-MM-DD).",
            ),
            OpenApiParameter(
                name="date_to",
                type=OpenApiTypes.DATE,
                required=False,
                description="Верхняя граница периода выборки (YYYY-MM-DD).",
            ),
        ],
        responses={200: type(_WORKFLOW_EVENT_LIST_ITEM_SCHEMA)(many=True)},
    )
    def get(self, request):
        with _map_domain_errors():
            events = WorkflowEventService().list_manageable_events(
                actor=request.user,
                semester_id_raw=request.query_params.get("semester_id"),
                institute_code=request.query_params.get("institute_code"),
                study_group_id=request.query_params.get("study_group_id"),
                team_semester_id=request.query_params.get("team_semester_id"),
                event_type_id=request.query_params.get("event_type_id"),
                status=request.query_params.get("status"),
                date_from=request.query_params.get("date_from"),
                date_to=request.query_params.get("date_to"),
            )
        return Response([item.to_dict() for item in events], status=status.HTTP_200_OK)

    @extend_schema(
        request={
            "application/json": WorkflowEventCreateSerializer,
            "multipart/form-data": WorkflowEventCreateSerializer,
        },
        responses={201: _WORKFLOW_EVENT_DETAIL_SCHEMA},
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dto = CreateWorkflowEventInputDTO.from_validated_data(
            serializer.validated_data
        )

        with _map_domain_errors():
            event_dto = WorkflowEventService().create_event(
                actor=request.user,
                data=dto,
            )
        return Response(event_dto.to_dict(), status=status.HTTP_201_CREATED)


class WorkflowEventDetailUpdateView(GenericAPIView):
    serializer_class = WorkflowEventUpdateSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    filter_backends: list[Any] = []

    @extend_schema(responses={200: _WORKFLOW_EVENT_DETAIL_SCHEMA})
    def get(self, request, event_id):
        with _map_domain_errors():
            event_dto = WorkflowEventService().get_event_detail(
                actor=request.user,
                event_id=event_id,
            )
        return Response(event_dto.to_dict(), status=status.HTTP_200_OK)

    @extend_schema(
        request={
            "application/json": WorkflowEventUpdateSerializer,
            "multipart/form-data": WorkflowEventUpdateSerializer,
        },
        responses={200: _WORKFLOW_EVENT_DETAIL_SCHEMA},
    )
    def patch(self, request, event_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dto = UpdateWorkflowEventInputDTO.from_validated_data(
            serializer.validated_data
        )

        with _map_domain_errors():
            event_dto = WorkflowEventService().update_event(
                actor=request.user,
                event_id=event_id,
                data=dto,
            )
        return Response(event_dto.to_dict(), status=status.HTTP_200_OK)


class WorkflowEventFileDownloadView(GenericAPIView):
    serializer_class = type(_WORKFLOW_EVENT_DETAIL_SCHEMA)
    filter_backends: list[Any] = []

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="inline",
                type=OpenApiTypes.BOOL,
                required=False,
                description=(
                    "Если передано 1 или true — отдавать безопасные PDF и растровые "
                    "изображения с Content-Disposition: inline."
                ),
            )
        ],
        responses={200: OpenApiTypes.BINARY},
    )
    def get(self, request, event_id):
        inline_raw = (request.query_params.get("inline") or "").strip().lower()
        inline = inline_raw in {"1", "true"}

        with _map_domain_errors():
            download = WorkflowEventService().open_event_file(
                actor=request.user,
                event_id=event_id,
                inline=inline,
            )

        response = FileResponse(
            download.file_handle,
            as_attachment=download.as_attachment,
            filename=download.filename,
            content_type=download.content_type,
        )
        response["X-Content-Type-Options"] = "nosniff"
        return response
