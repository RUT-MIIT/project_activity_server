from django.urls import path

from workflow.views import (
    ActivityAreaListView,
    ProjectTaskCreateView,
    ProjectTaskHistoryView,
    ProjectTaskMoveStageView,
    TaskStatusListView,
)

app_name = "workflow"

urlpatterns = [
    path("task-statuses/", TaskStatusListView.as_view(), name="task-statuses"),
    path("activity-areas/", ActivityAreaListView.as_view(), name="activity-areas"),
    path("team-semesters/<int:team_semester_id>/tasks/", ProjectTaskCreateView.as_view(), name="task-create"),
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
]
