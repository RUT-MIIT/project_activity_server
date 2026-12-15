from django import forms
from django.contrib import admin, messages
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.urls import reverse

from teams.domain.team_semester_mentors import sync_team_semester_primary_mentor
from teams.forms.admin_mixed_team_form import AdminMixedTeamCreateForm
from teams.models import (
    AdminMixedTeamCreate,
    Direction,
    StudyGroup,
    StudyGroupProjectTeacher,
    StudyGroupSemester,
    Team,
    TeamEventLog,
    TeamInvitation,
    TeamJoinRequest,
    TeamSemester,
    TeamSemesterMember,
)
from teams.services.admin_mixed_team_service import (
    AdminMixedTeamCreateResult,
    AdminMixedTeamService,
)


@admin.register(Direction)
class DirectionAdmin(admin.ModelAdmin):
    list_display = ("code", "level", "name")
    list_filter = ("level",)
    search_fields = ("code", "name")


class StudyGroupSemesterInline(admin.StackedInline):
    model = StudyGroupSemester
    extra = 0
    autocomplete_fields = ("semester",)
    filter_horizontal = ("mentors",)
    verbose_name = "Группа в семестре"
    verbose_name_plural = "Группы в семестрах"


@admin.register(StudyGroup)
class StudyGroupAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "name",
        "code",
        "course_number",
        "enrollment_year",
        "profile",
        "form",
        "is_end",
        "direction",
        "institute",
        "mentor",
    )
    list_filter = ("institute", "direction__level", "is_end", "course_number")
    search_fields = (
        "name",
        "code",
        "direction__code",
        "direction__name",
        "institute__code",
        "institute__name",
    )
    autocomplete_fields = ("direction", "institute", "mentor")
    inlines = [StudyGroupSemesterInline]


@admin.register(StudyGroupSemester)
class StudyGroupSemesterAdmin(admin.ModelAdmin):
    list_display = ("id", "study_group", "semester", "mentors_display")
    list_filter = ("semester", "study_group__institute")
    search_fields = (
        "study_group__name",
        "study_group__code",
        "mentors__email",
        "mentors__last_name",
    )
    autocomplete_fields = ("study_group", "semester")
    filter_horizontal = ("mentors",)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("mentors")

    @admin.display(description="Наставники")
    def mentors_display(self, obj: StudyGroupSemester) -> str:
        emails = [user.email for user in obj.mentors.all()]
        return ", ".join(emails) if emails else "—"


@admin.register(StudyGroupProjectTeacher)
class StudyGroupProjectTeacherAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "semester",
        "study_group",
        "mentor_full_name",
        "tutor",
        "external_teacher_id",
        "import_status",
        "updated_at",
    )
    list_filter = ("semester", "import_status")
    search_fields = (
        "mentor_full_name",
        "mentor_short_name",
        "study_group__name",
        "study_group__code",
        "external_teacher_id",
        "tutor__email",
        "tutor__last_name",
    )
    autocomplete_fields = ("semester", "study_group", "tutor")
    readonly_fields = ("created_at", "updated_at")


class TeamSemesterInline(admin.TabularInline):
    model = TeamSemester
    extra = 0
    autocomplete_fields = (
        "semester",
        "captain",
        "project_application",
        "project_track",
    )
    readonly_fields = ("mentor",)
    fields = (
        "semester",
        "project_track",
        "project_application",
        "status",
        "captain",
        "mentor",
    )
    show_change_link = True


class TeamSemesterMemberInline(admin.TabularInline):
    model = TeamSemesterMember
    extra = 0
    autocomplete_fields = ("user",)
    exclude = ("semester",)


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "home_study_group", "created_at")
    search_fields = ("name",)
    list_filter = ("created_at",)
    autocomplete_fields = ("home_study_group",)
    inlines = [TeamSemesterInline]


@admin.register(AdminMixedTeamCreate)
class AdminMixedTeamCreateAdmin(admin.ModelAdmin):
    """Единый интерфейс: команда из студентов разных групп/институтов."""

    form = AdminMixedTeamCreateForm
    _create_result: AdminMixedTeamCreateResult | None = None

    fieldsets = (
        (
            None,
            {
                "description": (
                    "Создаёт команду в семестре с участниками из любых учебных групп "
                    "и институтов. Проверка «группы должны быть в одном треке» "
                    "намеренно отключена — для смешанных команд. "
                    "Во всех полях выбора доступен поиск (начните вводить текст)."
                ),
                "fields": (
                    "name",
                    "semester",
                    "home_study_group",
                    "project_track",
                    "project_application",
                    "status",
                    "mentors",
                    "captain",
                    "members",
                ),
            },
        ),
    )

    def get_form(self, request, obj=None, change=False, **kwargs):
        """Прокидывает admin_site в форму для AutocompleteSelect."""
        form_class = super().get_form(request, obj, change=change, **kwargs)
        admin_site = self.admin_site

        class FormWithAutocomplete(form_class):
            def __init__(self, *args, **form_kwargs):
                form_kwargs.setdefault("admin_site", admin_site)
                super().__init__(*args, **form_kwargs)

        return FormWithAutocomplete

    def get_queryset(self, request):
        return Team.objects.none()

    def has_module_permission(self, request):
        return request.user.is_staff and (
            request.user.is_superuser or request.user.has_perm("teams.add_team")
        )

    def has_add_permission(self, request):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def changelist_view(self, request, extra_context=None):
        return HttpResponseRedirect(reverse("admin:teams_adminmixedteamcreate_add"))

    def save_model(self, request, obj, form, change):
        if change:
            return
        self._create_result = AdminMixedTeamService().create_mixed_team(
            name=form.cleaned_data["name"],
            semester=form.cleaned_data["semester"],
            captain=form.cleaned_data["captain"],
            members=list(form.cleaned_data.get("members") or []),
            actor_id=request.user.id,
            home_study_group=form.cleaned_data.get("home_study_group"),
            project_track=form.cleaned_data.get("project_track"),
            project_application=form.cleaned_data.get("project_application"),
            mentors=list(form.cleaned_data.get("mentors") or []),
            status=form.cleaned_data["status"],
        )
        # ModelAdmin ожидает сохранённый obj с pk для response_add.
        obj.pk = self._create_result.team.pk
        obj.id = self._create_result.team.id
        obj.name = self._create_result.team.name

    def response_add(self, request, obj, post_url_continue=None):
        result = self._create_result
        self._create_result = None
        if result is None:
            return super().response_add(request, obj, post_url_continue)

        self.message_user(
            request,
            (
                f"Команда «{result.team.name}» создана "
                f"({result.members_count} участников). "
                f"TeamSemester id={result.team_semester.id}."
            ),
            level=messages.SUCCESS,
        )
        return HttpResponseRedirect(
            reverse(
                "admin:teams_teamsemester_change",
                args=[result.team_semester.pk],
            )
        )


class TeamSemesterAdminForm(forms.ModelForm):
    """Форма редактирования команды в семестре с проверкой конфликтов участников."""

    class Meta:
        model = TeamSemester
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester")
        captain = cleaned.get("captain")
        if semester is None:
            return cleaned

        exclude_ts_id = self.instance.pk
        if captain is not None:
            captain_conflict = (
                TeamSemesterMember.objects.filter(user_id=captain.pk)
                .filter(
                    Q(semester_id=semester.pk)
                    | Q(team_semester__semester_id=semester.pk)
                )
                .exclude(team_semester_id=exclude_ts_id)
                .exists()
            )
            if captain_conflict:
                self.add_error(
                    "captain",
                    "Капитан уже состоит в другой команде в выбранном семестре.",
                )

        if self.instance.pk and semester.pk != self.instance.semester_id:
            member_user_ids = list(
                self.instance.members.values_list("user_id", flat=True)
            )
            if member_user_ids:
                conflicting_members = list(
                    TeamSemesterMember.objects.filter(user_id__in=member_user_ids)
                    .filter(
                        Q(semester_id=semester.pk)
                        | Q(team_semester__semester_id=semester.pk)
                    )
                    .exclude(team_semester_id=self.instance.pk)
                    .select_related("user")
                )
                if conflicting_members:
                    names = ", ".join(
                        item.user.get_full_name() or item.user.email
                        for item in conflicting_members
                    )
                    raise forms.ValidationError(
                        "Нельзя сменить семестр: следующие участники уже состоят "
                        f"в другой команде в выбранном семестре: {names}."
                    )
        return cleaned


@admin.register(TeamSemester)
class TeamSemesterAdmin(admin.ModelAdmin):
    form = TeamSemesterAdminForm
    list_display = (
        "id",
        "team",
        "semester",
        "project_track",
        "status",
        "captain",
        "mentors_display",
        "project_application",
    )
    list_filter = ("semester", "status", "project_track")
    search_fields = (
        "team__name",
        "captain__email",
        "captain__last_name",
        "mentor__email",
        "mentors__email",
        "mentors__last_name",
    )
    autocomplete_fields = (
        "team",
        "semester",
        "captain",
        "mentors",
        "project_application",
        "project_track",
        "project_stage_set",
    )
    fields = (
        "team",
        "semester",
        "project_track",
        "project_application",
        "project_stage_set",
        "status",
        "captain",
        "mentors",
        "mentor",
        "created_at",
        "updated_at",
    )
    readonly_fields = ("mentor", "created_at", "updated_at")
    inlines = [TeamSemesterMemberInline]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("mentors")

    @admin.display(description="Наставники")
    def mentors_display(self, obj: TeamSemester) -> str:
        emails = [user.email for user in obj.mentors.all()]
        return ", ".join(emails) if emails else "—"

    def save_related(self, request, form, formsets, change):
        """Синхронизирует основного наставника и гарантирует членство капитана."""
        super().save_related(request, form, formsets, change)
        team_semester = form.instance
        sync_team_semester_primary_mentor(team_semester)

        if team_semester.captain_id:
            if change and "captain" in form.changed_data:
                TeamSemesterMember.objects.filter(
                    team_semester=team_semester,
                    role=TeamSemesterMember.Role.LEADER,
                ).exclude(user_id=team_semester.captain_id).update(
                    role=TeamSemesterMember.Role.MEMBER
                )
            captain_member, created = TeamSemesterMember.objects.get_or_create(
                team_semester=team_semester,
                user_id=team_semester.captain_id,
                defaults={
                    "semester_id": team_semester.semester_id,
                    "role": TeamSemesterMember.Role.LEADER,
                },
            )
            if not created and (
                captain_member.role != TeamSemesterMember.Role.LEADER
                or captain_member.semester_id != team_semester.semester_id
            ):
                captain_member.role = TeamSemesterMember.Role.LEADER
                captain_member.semester_id = team_semester.semester_id
                captain_member.save(update_fields=["role", "semester"])


@admin.register(TeamSemesterMember)
class TeamSemesterMemberAdmin(admin.ModelAdmin):
    list_display = ("id", "team_semester", "user", "role", "semester", "joined_at")
    list_filter = ("role", "semester")
    search_fields = (
        "team_semester__team__name",
        "user__email",
        "user__last_name",
    )
    autocomplete_fields = ("team_semester", "user")
    readonly_fields = ("semester", "joined_at")
    fields = ("team_semester", "user", "role", "semester", "joined_at")


@admin.register(TeamJoinRequest)
class TeamJoinRequestAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "team_semester",
        "user",
        "status",
        "reviewed_by",
        "created_at",
    )
    list_filter = ("status",)
    search_fields = (
        "team_semester__team__name",
        "user__email",
        "user__last_name",
    )
    autocomplete_fields = ("team_semester", "user", "reviewed_by")


@admin.register(TeamInvitation)
class TeamInvitationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "team_semester",
        "user",
        "invited_by",
        "role",
        "status",
        "created_at",
    )
    list_filter = ("status", "role")
    search_fields = (
        "team_semester__team__name",
        "user__email",
        "invited_by__email",
    )
    autocomplete_fields = ("team_semester", "user", "invited_by")


@admin.register(TeamEventLog)
class TeamEventLogAdmin(admin.ModelAdmin):
    list_display = ("id", "team", "team_semester", "user", "text", "created_at")
    list_filter = ("created_at",)
    search_fields = ("team__name", "text", "user__email")
    autocomplete_fields = ("team", "team_semester", "user")
    readonly_fields = ("created_at",)
