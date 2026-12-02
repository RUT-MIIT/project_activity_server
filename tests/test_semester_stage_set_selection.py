import pytest
from django.forms import model_to_dict
from django.urls import reverse

from accounts.models import DEFAULT_PROJECT_STAGE_SET_SETTING_CODE, Role, Semester, Settings, User
from showcase.models import ProjectApplication
from showcase.repositories.student_showcase import StudentShowcaseRepository
from teams.models import Team, TeamSemester
from workflow.models import ProjectStageSet
from workflow.stage_sets import resolve_project_stage_set


@pytest.fixture
def participation():
    team = Team.objects.create(name="Команда")
    captain = User.objects.create(email="stage-captain@example.com")
    return [
        TeamSemester.objects.create(
            team=team,
            captain=captain,
            semester=Semester.objects.create(code=f"s{index}", name=f"Семестр {index}", position=index),
        )
        for index in (1, 2)
    ]


def test_admin_selects_and_clears_stage_sets(client, participation):
    role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Администратор"})
    client.force_login(User.objects.create_superuser("stage-admin@example.com", role=role))
    stage_sets = [ProjectStageSet.objects.create(title=title) for title in ("Осень", "Весна")]
    first, second = participation
    semester = first.semester
    semester_url = reverse("admin:accounts_semester_change", args=[semester.pk])
    semester_data = model_to_dict(semester, fields=["code", "name", "position"])

    def save_participation(entry, stage_set_id):
        url = reverse("admin:teams_teamsemester_change", args=[entry.pk])
        prefix = client.get(url).context["inline_admin_formsets"][0].formset.prefix
        data = model_to_dict(entry, fields=["team", "semester", "captain", "status"])
        response = client.post(url, {
            **data,
            "project_stage_set": stage_set_id,
            f"{prefix}-TOTAL_FORMS": 0,
            f"{prefix}-INITIAL_FORMS": 0,
        })
        assert response.status_code == 302
        entry.refresh_from_db()

    for entry, stage_set in zip(participation, stage_sets, strict=True):
        save_participation(entry, stage_set.pk)
    assert [entry.project_stage_set_id for entry in participation] == [item.pk for item in stage_sets]

    for value, expected in ((stage_sets[1].pk, stage_sets[1].pk), ("", None)):
        response = client.post(semester_url, {**semester_data, "default_project_stage_set": value})
        assert response.status_code == 302
        semester.refresh_from_db()
        assert semester.default_project_stage_set_id == expected

    save_participation(first, "")
    second.refresh_from_db()
    assert first.project_stage_set_id is None
    assert second.project_stage_set_id == stage_sets[1].pk


def test_stage_set_selection_priority(participation, django_assert_num_queries):
    entry, _ = participation
    individual, semester_default, global_default = [
        ProjectStageSet.objects.create(title=title)
        for title in ("Индивидуальный", "Семестровый", "Общий")
    ]
    Settings.objects.create(code=DEFAULT_PROJECT_STAGE_SET_SETTING_CODE, value=f" {global_default.pk} ")
    entry.project_stage_set = individual
    entry.semester.default_project_stage_set = semester_default

    with django_assert_num_queries(0):
        assert resolve_project_stage_set(entry) == individual
        entry.project_stage_set = None
        assert resolve_project_stage_set(entry) == semester_default
    entry.semester.default_project_stage_set = None
    assert resolve_project_stage_set(entry) == global_default


@pytest.mark.parametrize("value", [None, "", "wrong", "1_0", "-1", "0", "999999", "9" * 25])
def test_unavailable_global_default(participation, value):
    if value is not None:
        Settings.objects.create(code=DEFAULT_PROJECT_STAGE_SET_SETTING_CODE, value=value)
    assert resolve_project_stage_set(participation[0]) is None


def test_enrollment_preserves_assignments_and_uses_current_semester_default(participation):
    inherited, other_semester = participation
    semester = inherited.semester
    original, replacement, override = [
        ProjectStageSet.objects.create(title=title)
        for title in ("Исходный", "Новый", "Индивидуальный")
    ]
    semester.default_project_stage_set = original
    semester.save(update_fields=["default_project_stage_set"])
    explicit = TeamSemester.objects.create(
        team=Team.objects.create(name="Вторая команда"),
        semester=semester,
        captain=inherited.captain,
        project_stage_set=override,
    )
    application = ProjectApplication.objects.create(title="Проект")
    repository = StudentShowcaseRepository()
    for entry, expected in ((inherited, None), (explicit, override.pk)):
        repository.enroll_team(
            team_semester=entry, application=application, actor_id=entry.captain_id
        )
        entry.refresh_from_db()
        assert entry.project_application_id == application.pk
        assert entry.project_stage_set_id == expected

    semester.refresh_from_db()
    assert semester.default_project_stage_set_id == original.pk
    assert resolve_project_stage_set(inherited) == original
    semester.default_project_stage_set = replacement
    semester.save(update_fields=["default_project_stage_set"])
    assert resolve_project_stage_set(TeamSemester.objects.get(pk=inherited.pk)) == replacement
    assert resolve_project_stage_set(TeamSemester.objects.get(pk=explicit.pk)) == override
    assert resolve_project_stage_set(other_semester) is None
