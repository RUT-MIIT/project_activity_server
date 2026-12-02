from django.urls import path

from workflow.views import (
    ActivityAreaListView,
    ProjectTaskCreateView,
    ProjectTaskHistoryView,
    TaskStatusListView,
)

app_name = "workflow"

urlpatterns = [
    path("task-statuses/", TaskStatusListView.as_view(), name="task-statuses"),
    path("activity-areas/", ActivityAreaListView.as_view(), name="activity-areas"),
    path("team-semesters/<int:team_semester_id>/tasks/", ProjectTaskCreateView.as_view(), name="task-create"),
    path(
        "team-semesters/<int:team_semester_id>/tasks/<int:task_id>/history/",
        ProjectTaskHistoryView.as_view(),
        name="task-history",
    ),
]
