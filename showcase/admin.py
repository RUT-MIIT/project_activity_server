from django import forms
from django.contrib import admin, messages
from django.http import HttpResponse, HttpResponseRedirect
from django.urls import reverse

from showcase.domain.application import validate_application_description
from showcase.domain.track_composer_comment_excel import (
    build_track_composer_comment_xlsx,
)

from .models import (
    ApplicationInvolvedDepartment,
    ApplicationInvolvedUser,
    ApplicationStatus,
    DepartmentPlan,
    Institute,
    InstituteSemesterSettings,
    ProjectApplication,
    ProjectApplicationComment,
    ProjectApplicationStatusLog,
    ProjectTrack,
    ProjectTrackApplication,
    ProjectTrackGroup,
    Tag,
    TeamProjectFavorite,
)

_XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@admin.register(ApplicationStatus)
class ApplicationStatusAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "position", "is_active")
    search_fields = ("code", "name")
    list_filter = ("is_active",)
    ordering = ("position",)
    verbose_name = "Статус заявки"
    verbose_name_plural = "Статусы заявок"


@admin.register(ProjectApplicationStatusLog)
class ProjectApplicationStatusLogAdmin(admin.ModelAdmin):
    list_display = (
        "application",
        "changed_at",
        "actor",
        "from_status",
        "to_status",
        "action_type",
    )
    search_fields = ("application__title", "actor__username")
    list_filter = ("to_status", "from_status", "action_type")
    verbose_name = "Лог изменения статуса заявки"
    verbose_name_plural = "Логи изменения статусов заявок"


@admin.register(ProjectApplicationComment)
class ProjectApplicationCommentAdmin(admin.ModelAdmin):
    list_display = ("application", "author", "created_at", "field", "text")
    search_fields = ("text", "author__username", "field")
    list_filter = ("created_at",)
    verbose_name = "Комментарий к заявке"
    verbose_name_plural = "Комментарии к заявкам"


@admin.register(Institute)
class InstituteAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "position", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name")
    ordering = ("position",)


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "category", "is_base")
    list_filter = ("category", "is_base", "departments")
    search_fields = ("name", "category", "departments__name")
    filter_horizontal = ("departments",)
    ordering = ("category", "name")


class ProjectApplicationAdminForm(forms.ModelForm):
    class Meta:
        model = ProjectApplication
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get("application_kind")
        if kind:
            result = validate_application_description(
                kind, cleaned, require_project_fields=True
            )
            for field, message in result.errors.items():
                self.add_error(field, message)
        return cleaned


@admin.register(ProjectApplication)
class ProjectApplicationAdmin(admin.ModelAdmin):
    form = ProjectApplicationAdminForm

    class ApplicationInvolvedUserInline(admin.TabularInline):
        model = ApplicationInvolvedUser
        extra = 0
        raw_id_fields = ("user", "added_by")
        readonly_fields = ("added_at",)
        verbose_name = "Причастный пользователь"
        verbose_name_plural = "Причастные пользователи"

    class ApplicationInvolvedDepartmentInline(admin.TabularInline):
        model = ApplicationInvolvedDepartment
        extra = 0
        raw_id_fields = ("department", "added_by")
        readonly_fields = ("added_at",)
        verbose_name = "Причастное подразделение"
        verbose_name_plural = "Причастные подразделения"

    actions = ("export_track_composer_comments",)

    list_display = (
        "title",
        "print_number",
        "has_unseen_changes",
        "author_lastname",
        "author_firstname",
        "semester",
        "company",
        "status",
        "creation_date",
    )
    list_filter = (
        "status",
        "creation_date",
        "project_level",
        "needs_consultation",
        "customer_type",
        "is_continuing",
        "is_competitive_selection",
        "semester",
        "application_year",
    )
    search_fields = (
        "title",
        "print_number",
        "author_lastname",
        "author_firstname",
        "author_email",
        "company",
        "problem_holder",
    )
    readonly_fields = ("creation_date",)
    filter_horizontal = ("target_institutes", "tags")
    inlines = [ApplicationInvolvedUserInline, ApplicationInvolvedDepartmentInline]

    @admin.action(description="Выгрузить комментарии составителю трека (Excel)")
    def export_track_composer_comments(self, request, queryset):
        """Выгружает выбранные заявки в xlsx с двумя листами по заполненности комментария."""
        changelist_url = reverse("admin:showcase_projectapplication_changelist")
        if not queryset.exists():
            self.message_user(
                request,
                "Не выбрано ни одной заявки для выгрузки.",
                level=messages.ERROR,
            )
            return HttpResponseRedirect(changelist_url)

        semester_ids = set(queryset.values_list("semester_id", flat=True))
        if len(semester_ids) != 1:
            self.message_user(
                request,
                "Выберите заявки одного семестра. Смешанные семестры выгружать нельзя.",
                level=messages.ERROR,
            )
            return HttpResponseRedirect(changelist_url)

        applications = list(
            queryset.select_related(
                "author",
                "author__department",
                "author__department__parent",
                "semester",
            )
        )
        payload = build_track_composer_comment_xlsx(applications)
        semester = applications[0].semester
        semester_part = semester.code if semester is not None else "no-semester"
        filename = f"track_composer_comments_{semester_part}.xlsx"

        response = HttpResponse(payload, content_type=_XLSX_CONTENT_TYPE)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response

    fieldsets = (
        (
            "Основная информация",
            {
                "fields": (
                    "title",
                    "author",
                    "status",
                    "creation_date",
                    "needs_consultation",
                    "semester",
                    "application_year",
                    "year_sequence_number",
                    "print_number",
                )
            },
        ),
        (
            "Контактные данные",
            {
                "fields": (
                    "author_lastname",
                    "author_firstname",
                    "author_middlename",
                    "author_email",
                    "author_phone",
                    "author_role",
                    "author_division",
                )
            },
        ),
        (
            "О проекте",
            {
                "fields": (
                    "company",
                    "customer_type",
                    "is_continuing",
                    "is_competitive_selection",
                    "track_composer_comment",
                    "recommended_teams_count",
                    "min_team_members",
                    "max_team_members",
                    "company_contacts",
                    "target_institutes",
                    "tags",
                    "project_level",
                )
            },
        ),
        (
            "Проблема",
            {
                "fields": (
                    "application_kind",
                    "case_description",
                    "problem_holder",
                    "goal",
                    "barrier",
                    "existing_solutions",
                )
            },
        ),
        (
            "Контекст",
            {
                "fields": (
                    "context",
                    "stakeholders",
                    "recommended_tools",
                    "experts",
                    "additional_materials",
                )
            },
        ),
    )


@admin.register(DepartmentPlan)
class DepartmentPlanAdmin(admin.ModelAdmin):
    list_display = ("department", "semester", "plan")
    list_filter = ("semester", "department")
    search_fields = ("department__name", "semester__name")
    ordering = ("semester", "department")
    verbose_name = "План подразделения"
    verbose_name_plural = "Планы подразделений"


@admin.register(InstituteSemesterSettings)
class InstituteSemesterSettingsAdmin(admin.ModelAdmin):
    list_display = (
        "institute",
        "semester",
        "registration_opens_at",
        "closed_by_decision",
    )
    list_filter = ("semester", "closed_by_decision", "institute")
    search_fields = ("institute__code", "institute__name", "semester__name")
    ordering = ("semester", "institute")
    verbose_name = "Настройки института в семестре"
    verbose_name_plural = "Настройки институтов в семестрах"


class ProjectTrackGroupInline(admin.TabularInline):
    """Инлайн учебных групп в проектном треке."""

    model = ProjectTrackGroup
    extra = 0
    raw_id_fields = ("study_group",)
    verbose_name = "Учебная группа"
    verbose_name_plural = "Учебные группы"


class ProjectTrackApplicationInline(admin.TabularInline):
    """Инлайн проектных заявок в проектном треке."""

    model = ProjectTrackApplication
    extra = 0
    raw_id_fields = ("project_application",)
    verbose_name = "Проектная заявка"
    verbose_name_plural = "Проектные заявки"


@admin.register(ProjectTrack)
class ProjectTrackAdmin(admin.ModelAdmin):
    """Админка проектных треков."""

    list_display = (
        "name",
        "semester",
        "department",
        "author",
        "recommended_teams_count",
        "groups_count",
        "applications_count",
    )
    list_filter = ("semester", "department")
    search_fields = (
        "name",
        "description",
        "department__name",
        "author__email",
        "author__last_name",
    )
    autocomplete_fields = ("semester", "department", "author")
    ordering = ("semester", "name")
    readonly_fields = ("recommended_teams_count",)
    inlines = [ProjectTrackGroupInline, ProjectTrackApplicationInline]

    fieldsets = (
        (
            "Основная информация",
            {
                "fields": (
                    "name",
                    "description",
                    "department",
                    "semester",
                    "author",
                    "min_team_members",
                    "max_team_members",
                    "recommended_teams_count",
                )
            },
        ),
    )

    @admin.display(description="Групп")
    def groups_count(self, obj: ProjectTrack) -> int:
        """Количество групп в треке."""
        if (
            hasattr(obj, "_prefetched_objects_cache")
            and "group_links" in obj._prefetched_objects_cache
        ):
            return len(obj.group_links.all())
        return obj.group_links.count()

    @admin.display(description="Заявок")
    def applications_count(self, obj: ProjectTrack) -> int:
        """Количество заявок в треке."""
        if (
            hasattr(obj, "_prefetched_objects_cache")
            and "application_links" in obj._prefetched_objects_cache
        ):
            return len(obj.application_links.all())
        return obj.application_links.count()

    def get_queryset(self, request):
        """Оптимизирует список треков."""
        return (
            super()
            .get_queryset(request)
            .select_related("semester", "department", "author")
            .prefetch_related("group_links", "application_links")
        )


@admin.register(TeamProjectFavorite)
class TeamProjectFavoriteAdmin(admin.ModelAdmin):
    list_display = ("project_application", "team_semester", "created_by", "created_at")
    list_filter = ("team_semester__semester",)
    search_fields = (
        "project_application__title",
        "team_semester__team__name",
        "created_by__email",
    )
    raw_id_fields = ("team_semester", "project_application", "created_by")
    readonly_fields = ("created_at",)
