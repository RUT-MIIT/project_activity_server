from django.urls import path

from workflow.views import (
    ActivityAreaListView,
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
    TaskStatusListView,
)

app_name = "workflow"

urlpatterns = [
    path("task-statuses/", TaskStatusListView.as_view(), name="task-statuses"),
    path("activity-areas/", ActivityAreaListView.as_view(), name="activity-areas"),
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
