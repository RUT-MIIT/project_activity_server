from django.urls import path

from workflow.views import (
    ActivityAreaListView,
    EventTypeListView,
    MentorTeamListView,
    ProjectTaskArtifactDownloadView,
    ProjectTaskArtifactListCreateView,
    ProjectTaskBoardView,
    ProjectTaskCommentDetailView,
    ProjectTaskCommentListCreateView,
    ProjectTaskCreateView,
    ProjectTaskDashboardView,
    ProjectTaskHistoryView,
    ProjectTaskMoveStageView,
    ProjectTaskSubtaskDetailView,
    ProjectTaskSubtaskListCreateView,
    ProjectTaskUpdateView,
    ProjectTeamArtifactListView,
    ProjectTeamRecentArtifactListView,
    StudentWorkflowSummaryView,
    TaskStatusListView,
    TeamActivityView,
    TeamSemesterEventListView,
    WorkflowEventDetailUpdateView,
    WorkflowEventFileDownloadView,
    WorkflowEventListCreateView,
    WorkflowMemberInfoView,
    WorkflowTeamInfoView,
)

app_name = "workflow"

urlpatterns = [
    path("mentor/teams/", MentorTeamListView.as_view(), name="mentor-teams"),
    path("student/summary/", StudentWorkflowSummaryView.as_view(), name="student-summary"),
    path("task-statuses/", TaskStatusListView.as_view(), name="task-statuses"),
    path("activity-areas/", ActivityAreaListView.as_view(), name="activity-areas"),
    path("event-types/", EventTypeListView.as_view(), name="event-types"),
    path("events/", WorkflowEventListCreateView.as_view(), name="events"),
    path("events/<int:event_id>/", WorkflowEventDetailUpdateView.as_view(), name="event-detail"),
    path(
        "events/<int:event_id>/file/download/",
        WorkflowEventFileDownloadView.as_view(),
        name="event-file-download",
    ),
    path(
        "team-semesters/<int:team_semester_id>/",
        WorkflowTeamInfoView.as_view(),
        name="team-detail",
    ),
    path(
        "team-semesters/<int:team_semester_id>/members/<int:user_id>/",
        WorkflowMemberInfoView.as_view(),
        name="member-detail",
    ),
    path(
        "team-semesters/<int:team_semester_id>/events/",
        TeamSemesterEventListView.as_view(),
        name="team-events",
    ),
    path(
        "team-semesters/<int:team_semester_id>/board/",
        ProjectTaskBoardView.as_view(),
        name="task-board",
    ),
    path(
        "team-semesters/<int:team_semester_id>/dashboard/",
        ProjectTaskDashboardView.as_view(),
        name="task-dashboard",
    ),
    path(
        "team-semesters/<int:team_semester_id>/activity/",
        TeamActivityView.as_view(),
        name="team-activity",
    ),
    path("team-semesters/<int:team_semester_id>/tasks/", ProjectTaskCreateView.as_view(), name="task-create"),
    path(
        "team-semesters/<int:team_semester_id>/tasks/<int:task_id>/",
        ProjectTaskUpdateView.as_view(),
        name="task-update",
    ),
    path(
        "team-semesters/<int:team_semester_id>/tasks/<int:task_id>/stage/",
        ProjectTaskMoveStageView.as_view(),
        name="task-stage-move",
    ),
    path(
        "team-semesters/<int:team_semester_id>/tasks/<int:task_id>/history/",
        ProjectTaskHistoryView.as_view(),
        name="task-history",
    ),
    path(
        "team-semesters/<int:team_semester_id>/tasks/<int:task_id>/comments/",
        ProjectTaskCommentListCreateView.as_view(),
        name="task-comments",
    ),
    path(
        "team-semesters/<int:team_semester_id>/tasks/<int:task_id>/comments/<int:comment_id>/",
        ProjectTaskCommentDetailView.as_view(),
        name="task-comment-detail",
    ),
    path(
        "team-semesters/<int:team_semester_id>/artifacts/",
        ProjectTeamArtifactListView.as_view(),
        name="team-artifacts",
    ),
    path(
        "team-semesters/<int:team_semester_id>/artifacts/recent/",
        ProjectTeamRecentArtifactListView.as_view(),
        name="team-artifacts-recent",
    ),
    path(
        "team-semesters/<int:team_semester_id>/tasks/<int:task_id>/artifacts/",
        ProjectTaskArtifactListCreateView.as_view(),
        name="task-artifacts",
    ),
    path(
        "team-semesters/<int:team_semester_id>/tasks/<int:task_id>/artifacts/<int:artifact_id>/download/",
        ProjectTaskArtifactDownloadView.as_view(),
        name="task-artifact-download",
    ),
    path(
        "team-semesters/<int:team_semester_id>/tasks/<int:task_id>/subtasks/",
        ProjectTaskSubtaskListCreateView.as_view(),
        name="task-subtasks",
    ),
    path(
        "team-semesters/<int:team_semester_id>/tasks/<int:task_id>/subtasks/<int:subtask_id>/",
        ProjectTaskSubtaskDetailView.as_view(),
        name="task-subtask-detail",
    ),
]
