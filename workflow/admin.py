from django.contrib import admin

from workflow.models import ActivityArea, TaskStatus


@admin.register(TaskStatus)
class TaskStatusAdmin(admin.ModelAdmin):
    list_display = ("id", "code")

    def get_readonly_fields(self, request, obj=None):
        return ("id",) if obj is not None else ()


@admin.register(ActivityArea)
class ActivityAreaAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "description")

    def get_readonly_fields(self, request, obj=None):
        return ("id",) if obj is not None else ()
