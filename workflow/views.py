from rest_framework.generics import ListAPIView

from workflow.models import ActivityArea, TaskStatus
from workflow.serializers import ActivityAreaSerializer, TaskStatusSerializer


class TaskStatusListView(ListAPIView):
    queryset = TaskStatus.objects.all()
    serializer_class = TaskStatusSerializer
    pagination_class = None


class ActivityAreaListView(ListAPIView):
    queryset = ActivityArea.objects.all()
    serializer_class = ActivityAreaSerializer
    pagination_class = None
