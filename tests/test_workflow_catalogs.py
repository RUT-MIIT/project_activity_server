import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import Role
from workflow.models import ActivityArea, TaskStatus

CATALOGS = [
    (TaskStatus, "task-statuses", ("id", "code"), {"code": "Новая запись"}),
    (
        ActivityArea,
        "activity-areas",
        ("id", "title", "description"),
        {"title": "Новая сфера", "description": "Описание"},
    ),
]


def test_catalogs_after_initial_import(django_user_model):
    client = APIClient()
    statuses_url = reverse("workflow:task-statuses")
    areas_url = reverse("workflow:activity-areas")
    for url in (statuses_url, areas_url):
        assert client.get(url).status_code == 401

    client.force_authenticate(django_user_model())
    for url in (statuses_url, areas_url):
        assert client.get(url).json() == []

    for _ in range(2):
        call_command("import_workflow_task_statuses")
        call_command("import_workflow_activity_areas")

    response = client.get(statuses_url)
    assert response.status_code == 200
    assert response.json() == [
        {"id": 1, "code": "Запланирована"},
        {"id": 2, "code": "В работе"},
        {"id": 3, "code": "На проверке"},
        {"id": 4, "code": "Выполнено"},
        {"id": 5, "code": "В архиве"},
    ]
    response = client.get(areas_url)
    assert response.status_code == 200
    areas = response.json()
    assert [area["title"] for area in areas] == [
        "Программирование и разработка",
        "Дизайн и UX/UI",
        "Аналитика и исследования",
        "Управление проектами",
        "Маркетинг и продвижение",
        "Контент и коммуникации",
        "Бизнес и экономика",
        "Тестирование и качество",
    ]
    assert [area["id"] for area in areas] == list(range(1, 9))
    assert all(set(area) == {"id", "title", "description"} and area["description"] for area in areas)


@pytest.mark.parametrize("model,route,fields,values", CATALOGS)
def test_catalog_list_queries_and_admin_edit(client, django_user_model, model, route, fields, values):
    role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Администратор"})
    user = django_user_model.objects.create_superuser("workflow-admin@example.com", role=role)
    client.force_login(user)
    model.objects.create(pk=1, **values)
    api_client = APIClient()
    api_client.force_authenticate(user)
    api_url = reverse(f"workflow:{route}")
    admin_url = reverse(f"admin:workflow_{model._meta.model_name}_changelist")

    for count in (1, 6):
        with CaptureQueriesContext(connection) as api_queries:
            response = api_client.get(api_url)
        assert response.status_code == 200
        assert len(response.json()) == count
        assert set(response.json()[0]) == set(fields)
        assert len(api_queries) == 1

        with CaptureQueriesContext(connection) as admin_queries:
            response = client.get(admin_url)
        assert response.status_code == 200
        assert len(response.context["cl"].result_list) == count
        assert set(fields) <= set(response.context["cl"].list_display)
        if count == 1:
            single_row_queries = len(admin_queries)
            model.objects.bulk_create([model(pk=pk, **values) for pk in range(2, 7)])
        else:
            assert len(admin_queries) == single_row_queries

    edit_url = reverse(f"admin:workflow_{model._meta.model_name}_change", args=[1])
    label_field = fields[1]
    changed = {**values, label_field: "Уточнённое название"}
    assert client.post(edit_url, {"id": 100, **changed}).status_code == 302
    assert getattr(model.objects.get(pk=1), label_field) == changed[label_field]
    assert not model.objects.filter(pk=100).exists()


def test_catalog_openapi_responses_are_arrays():
    schema = SchemaGenerator().get_schema(public=True)
    for _, route, fields, _ in CATALOGS:
        response = schema["paths"][f"/api/workflow/{route}/"]["get"]["responses"]["200"]
        response_schema = response["content"]["application/json"]["schema"]
        assert response_schema["type"] == "array"
        component = response_schema["items"]["$ref"].rsplit("/", 1)[-1]
        assert set(schema["components"]["schemas"][component]["properties"]) == set(fields)


def test_import_statuses_updates_existing_and_pd47_migration_remaps():
    from importlib import import_module

    from django.apps import apps

    from accounts.models import Semester, User
    from showcase.models import ProjectApplication
    from teams.models import Team, TeamSemester
    from workflow.models import ProjectStage, ProjectTask

    migration_mod = import_module("workflow.migrations.0010_update_task_statuses_pd47")

    # 1. На пустой БД data-миграция ничего не создаёт
    migration_mod.update_task_statuses_pd47(apps, None)
    assert TaskStatus.objects.count() == 0

    # 2. На БД со старыми статусами переносит задачи 4->1 и 3->4 и обновляет названия
    s1 = TaskStatus.objects.create(id=1, code="Запланировано")
    s2 = TaskStatus.objects.create(id=2, code="В работе")
    s3 = TaskStatus.objects.create(id=3, code="Выполнено")
    s4 = TaskStatus.objects.create(id=4, code="В архиве")
    entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Migration Team"),
        semester=Semester.objects.create(code="mig-sem", name="Sem", position=1),
        captain=User.objects.create(email="mig-cap@example.com"),
        project_application=ProjectApplication.objects.create(title="Mig Project"),
    )
    stage = ProjectStage.objects.create(title="Stage")
    t_done = ProjectTask.objects.create(
        team_semester=entry, stage=stage, status=s3, title="Done", description="Desc"
    )
    t_arch = ProjectTask.objects.create(
        team_semester=entry, stage=stage, status=s4, title="Arch", description="Desc"
    )
    t_work = ProjectTask.objects.create(
        team_semester=entry, stage=stage, status=s2, title="Work", description="Desc"
    )
    t_plan = ProjectTask.objects.create(
        team_semester=entry, stage=stage, status=s1, title="Plan", description="Desc"
    )

    migration_mod.update_task_statuses_pd47(apps, None)
    assert list(TaskStatus.objects.order_by("id").values_list("id", "code")) == [
        (1, "Запланирована"),
        (2, "В работе"),
        (3, "На проверке"),
        (4, "Выполнено"),
    ]
    t_done.refresh_from_db()
    t_arch.refresh_from_db()
    t_work.refresh_from_db()
    t_plan.refresh_from_db()
    assert t_done.status_id == 4
    assert t_arch.status_id == 1
    assert t_work.status_id == 2
    assert t_plan.status_id == 1

    # Повторный вызов не ломает 4 статуса, а import_workflow_task_statuses добавляет 5 («В архиве»)
    migration_mod.update_task_statuses_pd47(apps, None)
    assert list(TaskStatus.objects.order_by("id").values_list("id", "code")) == [
        (1, "Запланирована"),
        (2, "В работе"),
        (3, "На проверке"),
        (4, "Выполнено"),
    ]
    call_command("import_workflow_task_statuses")
    assert list(TaskStatus.objects.order_by("id").values_list("id", "code")) == [
        (1, "Запланирована"),
        (2, "В работе"),
        (3, "На проверке"),
        (4, "Выполнено"),
        (5, "В архиве"),
    ]
    t_done.refresh_from_db()
    assert t_done.status_id == 4
