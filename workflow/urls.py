from django.urls import path

from workflow.views import ActivityAreaListView, TaskStatusListView

app_name = "workflow"

urlpatterns = [
    path("task-statuses/", TaskStatusListView.as_view(), name="task-statuses"),
    path("activity-areas/", ActivityAreaListView.as_view(), name="activity-areas"),
]
