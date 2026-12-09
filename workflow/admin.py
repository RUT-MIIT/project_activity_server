from contextlib import suppress

from django.contrib import admin
from django.db import transaction
from django.forms import BaseInlineFormSet, ModelForm

from workflow.domain.event_rules import compute_event_status
from workflow.models import (
    ActivityArea,
    EventType,
    ProjectStage,
    ProjectStageSet,
    ProjectStageSetItem,
    ProjectTask,
    ProjectTaskArtifact,
    ProjectTaskSubtask,
    RequiredProjectTaskSubtaskTemplate,
    RequiredProjectTaskTemplate,
    TaskStatus,
    WorkflowEvent,
)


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


@admin.register(ProjectStage)
class ProjectStageAdmin(admin.ModelAdmin):
    list_display = ("title",)
    search_fields = ("title",)


class ProjectStageSetItemForm(ModelForm):
    def validate_constraints(self):
        # The inline formset checks uniqueness across the submitted rows.
        # Checking each row against the old database values prevents swaps.
        pass


class ProjectStageSetItemFormSet(BaseInlineFormSet):
    def save(self, commit=True):
        if commit and not self.instance._state.adding:
            self.release_occupied_slots()
        return super().save(commit=commit)

    def release_occupied_slots(self):
        # Django Admin saves the parent and its inlines in one transaction.
        deleted_forms = set(self.deleted_forms)
        remove_ids = []
        move_ids = []
        final_positions = set()
        for form in self.forms:
            if form in deleted_forms:
                if form.instance.pk:
                    remove_ids.append(form.instance.pk)
                continue
            if not form.cleaned_data:
                continue
            final_positions.add(form.cleaned_data["position"])
            if not form.instance.pk:
                continue
            if "stage" in form.changed_data:
                # The form saves this membership again with the same primary key.
                remove_ids.append(form.instance.pk)
            elif "position" in form.changed_data:
                move_ids.append(form.instance.pk)

        items = self.instance.items.using(self.instance._state.db)
        if remove_ids:
            items.filter(pk__in=remove_ids).delete()
        if move_ids:
            occupied = final_positions | set(items.values_list("position", flat=True))
            temporary_position = 1
            for item_id in move_ids:
                while temporary_position in occupied:
                    temporary_position += 1
                items.filter(pk=item_id).update(position=temporary_position)
                temporary_position += 1


class ProjectStageSetItemInline(admin.TabularInline):
    model = ProjectStageSetItem
    form = ProjectStageSetItemForm
    formset = ProjectStageSetItemFormSet
    fields = ("stage", "position")
    extra = 1


@admin.register(ProjectStageSet)
class ProjectStageSetAdmin(admin.ModelAdmin):
    list_display = ("title",)
    search_fields = ("title",)
    inlines = (ProjectStageSetItemInline,)


class RequiredProjectTaskSubtaskTemplateInline(admin.TabularInline):
    model = RequiredProjectTaskSubtaskTemplate
    fields = ("text", "activity_areas", "position", "is_active", "created_by")
    readonly_fields = ("created_by",)
    extra = 1
    ordering = ("position", "id")


@admin.register(RequiredProjectTaskTemplate)
class RequiredProjectTaskTemplateAdmin(admin.ModelAdmin):
    list_display = ("title", "stage_set", "stage", "position", "is_active", "due_date")
    list_filter = ("stage_set", "stage", "is_active")
    search_fields = ("title", "description")
    filter_horizontal = ("activity_areas",)
    autocomplete_fields = ("stage_set", "stage")
    inlines = (RequiredProjectTaskSubtaskTemplateInline,)
    ordering = ("stage_set", "stage", "position", "id")

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for obj in formset.deleted_objects:
            obj.delete()
        for obj in instances:
            if isinstance(obj, RequiredProjectTaskSubtaskTemplate) and not obj.created_by_id:
                obj.created_by = request.user
            obj.save()
        formset.save_m2m()


def _collect_artifact_files(task_ids: list[int]) -> list[tuple[object, str]]:
    if not task_ids:
        return []
    artifacts = (
        ProjectTaskArtifact.objects.filter(
            task_id__in=task_ids,
            type=ProjectTaskArtifact.Type.FILE,
        )
        .exclude(file="")
        .exclude(file__isnull=True)
        .only("id", "file")
    )
    return [
        (artifact.file.storage, artifact.file.name)
        for artifact in artifacts
        if artifact.file and artifact.file.name
    ]


def _schedule_artifact_files_cleanup(
    artifact_files: list[tuple[object, str]],
) -> None:
    if not artifact_files:
        return

    def _cleanup_files() -> None:
        for storage, file_name in artifact_files:
            with suppress(Exception):
                storage.delete(file_name)

    transaction.on_commit(_cleanup_files)


class ProjectTaskSubtaskInline(admin.TabularInline):
    model = ProjectTaskSubtask
    fields = ("text", "is_required", "is_completed", "author")
    readonly_fields = ("author",)
    extra = 0
    show_change_link = True
    ordering = ("id",)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("author")


@admin.register(ProjectTask)
class ProjectTaskAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "team_semester",
        "stage",
        "status",
        "is_required",
        "due_date",
        "created_by",
    )
    list_select_related = (
        "team_semester__team",
        "team_semester__semester",
        "stage",
        "status",
        "created_by",
    )
    list_filter = ("team_semester__semester", "stage", "status", "is_required")
    search_fields = (
        "title",
        "description",
        "team_semester__team__name",
        "created_by__email",
        "created_by__last_name",
    )
    autocomplete_fields = (
        "team_semester",
        "stage",
        "created_by",
        "required_template",
        "assignees",
    )
    filter_horizontal = ("activity_areas",)
    inlines = (ProjectTaskSubtaskInline,)
    ordering = ("-id",)

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for obj in formset.deleted_objects:
            obj.delete()
        for obj in instances:
            if isinstance(obj, ProjectTaskSubtask) and not obj.author_id:
                obj.author = request.user
            obj.save()
        formset.save_m2m()

    def delete_model(self, request, obj):
        artifact_files = _collect_artifact_files([obj.pk])
        super().delete_model(request, obj)
        _schedule_artifact_files_cleanup(artifact_files)

    def delete_queryset(self, request, queryset):
        task_ids = list(queryset.values_list("pk", flat=True))
        artifact_files = _collect_artifact_files(task_ids)
        super().delete_queryset(request, queryset)
        _schedule_artifact_files_cleanup(artifact_files)


@admin.register(ProjectTaskSubtask)
class ProjectTaskSubtaskAdmin(admin.ModelAdmin):
    list_display = ("text", "task", "is_required", "is_completed", "author", "created_at")
    list_select_related = ("task", "author")
    list_filter = ("is_required", "is_completed")
    search_fields = ("text", "task__title", "author__email", "author__last_name")
    filter_horizontal = ("assignees", "activity_areas")
    autocomplete_fields = ("task",)
    raw_id_fields = ("author", "completed_by", "required_template")
    ordering = ("-id",)


@admin.register(EventType)
class EventTypeAdmin(admin.ModelAdmin):
    list_display = ("title", "code", "is_active")
    list_filter = ("is_active",)
    search_fields = ("title", "code", "description")
    filter_horizontal = ("allowed_creator_roles",)
    ordering = ("title", "id")


@admin.register(WorkflowEvent)
class WorkflowEventAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "event_type",
        "semester",
        "date_type",
        "computed_status",
        "format",
        "created_by",
    )
    list_filter = ("event_type", "semester", "format", "date_type", "is_cancelled")
    search_fields = ("title", "location", "description")
    filter_horizontal = ("study_groups", "team_semesters")
    readonly_fields = (
        "file_original_name",
        "file_mime_type",
        "file_size",
        "created_at",
        "updated_at",
    )
    ordering = ("-id",)

    @admin.display(description="Статус")
    def computed_status(self, obj: WorkflowEvent) -> str:
        return WorkflowEvent.Status(compute_event_status(obj)).label
