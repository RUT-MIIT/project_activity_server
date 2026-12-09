from datetime import date

import pytest
from django.contrib import admin as django_admin
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import Role, Semester, User
from showcase.models import ProjectApplication
from teams.models import Team, TeamSemester
from workflow.admin import ProjectTaskAdmin, ProjectTaskSubtaskAdmin
from workflow.models import (
    ActivityArea,
    ProjectStage,
    ProjectTask,
    ProjectTaskArtifact,
    ProjectTaskEvent,
    ProjectTaskSubtask,
    TaskStatus,
)


@pytest.fixture
def task_admin_env(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path
    call_command("import_workflow_task_statuses")
    call_command("import_workflow_activity_areas")

    admin_role, _ = Role.objects.get_or_create(
        code="admin", defaults={"name": "Администратор"}
    )
    superuser = User.objects.create_superuser(
        "task-admin@example.com",
        first_name="Админ",
        last_name="Админов",
        role=admin_role,
    )
    captain = User.objects.create(
        email="task-admin-captain@example.com",
        first_name="Анна",
        last_name="Капитанова",
    )
    assignee = User.objects.create(
        email="task-admin-assignee@example.com",
        first_name="Борис",
        last_name="Исполнителей",
    )

    sem1 = Semester.objects.create(code="adm-sem-1", name="Осень", position=1)
    sem2 = Semester.objects.create(code="adm-sem-2", name="Весна", position=2)
    stage1 = ProjectStage.objects.create(title="Анализ", description="Описание 1")
    stage2 = ProjectStage.objects.create(title="Реализация", description="Описание 2")

    ts1 = TeamSemester.objects.create(
        team=Team.objects.create(name="Альфа-Команда"),
        semester=sem1,
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Проект Альфа"),
    )
    ts2 = TeamSemester.objects.create(
        team=Team.objects.create(name="Бета-Команда"),
        semester=sem2,
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Проект Бета"),
    )

    return {
        "superuser": superuser,
        "captain": captain,
        "assignee": assignee,
        "sem1": sem1,
        "sem2": sem2,
        "stage1": stage1,
        "stage2": stage2,
        "ts1": ts1,
        "ts2": ts2,
        "planned": TaskStatus.objects.get(pk=1),
        "in_progress": TaskStatus.objects.get(pk=2),
        "area1": ActivityArea.objects.get(pk=1),
        "area2": ActivityArea.objects.get(pk=2),
    }


def _subtasks_formset_payload(rows=None, initial=0):
    rows = rows or []
    data = {
        "subtasks-TOTAL_FORMS": str(len(rows)),
        "subtasks-INITIAL_FORMS": str(initial),
        "subtasks-MIN_NUM_FORMS": "0",
        "subtasks-MAX_NUM_FORMS": "1000",
    }
    for index, row in enumerate(rows):
        for key, value in row.items():
            data[f"subtasks-{index}-{key}"] = value
    return data


def test_admin_registration_and_model_str(task_admin_env):
    assert ProjectTask in django_admin.site._registry
    assert isinstance(django_admin.site._registry[ProjectTask], ProjectTaskAdmin)
    subtask_admin = django_admin.site._registry[ProjectTaskSubtask]
    assert isinstance(subtask_admin, ProjectTaskSubtaskAdmin)
    assert subtask_admin.autocomplete_fields == ("task",)

    assert str(task_admin_env["planned"]) == "Запланирована"
    assert str(task_admin_env["area1"]) == "Программирование и разработка"

    task = ProjectTask.objects.create(
        team_semester=task_admin_env["ts1"],
        stage=task_admin_env["stage1"],
        status=task_admin_env["planned"],
        title="Подготовить презентацию",
        description="Описание",
    )
    assert str(task) == "Подготовить презентацию"


def test_project_task_changelist_no_n_plus_one_search_and_filters(
    client, task_admin_env
):
    client.force_login(task_admin_env["superuser"])
    changelist_url = reverse("admin:workflow_projecttask_changelist")

    ProjectTask.objects.create(
        team_semester=task_admin_env["ts1"],
        stage=task_admin_env["stage1"],
        status=task_admin_env["planned"],
        created_by=task_admin_env["captain"],
        title="Первая задача",
        description="Уникальное описание",
        is_required=False,
    )

    with CaptureQueriesContext(connection) as single_queries:
        resp_one = client.get(changelist_url)
    assert resp_one.status_code == 200
    assert len(resp_one.context["cl"].result_list) == 1

    for idx in range(2, 6):
        ProjectTask.objects.create(
            team_semester=task_admin_env["ts2"],
            stage=task_admin_env["stage2"],
            status=task_admin_env["in_progress"],
            created_by=task_admin_env["assignee"],
            title=f"Задача {idx}",
            description="Общее описание",
            is_required=(idx % 2 == 0),
        )

    with CaptureQueriesContext(connection) as five_queries:
        resp_five = client.get(changelist_url)
    assert resp_five.status_code == 200
    assert len(resp_five.context["cl"].result_list) == 5
    assert len(five_queries) == len(single_queries)

    # Поиск по названию, названию команды и email создателя
    for query, expected_title in (
        ("Первая задача", "Первая задача"),
        ("Альфа-Команда", "Первая задача"),
        ("task-admin-captain@example.com", "Первая задача"),
    ):
        resp = client.get(changelist_url, {"q": query})
        assert resp.status_code == 200
        titles = [obj.title for obj in resp.context["cl"].result_list]
        assert titles == [expected_title]

    # Фильтрация по семестру, этапу, статусу и признаку обязательности
    resp_sem = client.get(
        changelist_url, {"team_semester__semester__id__exact": task_admin_env["sem1"].pk}
    )
    assert [obj.title for obj in resp_sem.context["cl"].result_list] == ["Первая задача"]

    resp_stage = client.get(
        changelist_url, {"stage__id__exact": task_admin_env["stage1"].pk}
    )
    assert [obj.title for obj in resp_stage.context["cl"].result_list] == [
        "Первая задача"
    ]

    resp_status = client.get(
        changelist_url, {"status__id__exact": task_admin_env["planned"].pk}
    )
    assert [obj.title for obj in resp_status.context["cl"].result_list] == [
        "Первая задача"
    ]

    resp_req = client.get(changelist_url, {"is_required__exact": "1"})
    assert {obj.title for obj in resp_req.context["cl"].result_list} == {
        "Задача 2",
        "Задача 4",
    }


def test_admin_create_task_with_inline_subtask_sets_author_and_skips_history(
    client, task_admin_env
):
    client.force_login(task_admin_env["superuser"])
    add_url = reverse("admin:workflow_projecttask_add")

    payload = {
        "team_semester": str(task_admin_env["ts1"].pk),
        "stage": str(task_admin_env["stage1"].pk),
        "status": str(task_admin_env["in_progress"].pk),
        "created_by": str(task_admin_env["captain"].pk),
        "title": "Задача из админки",
        "description": "Подробное описание",
        "start_date": "2026-12-01",
        "due_date": "2026-12-10",
        "assignees": [str(task_admin_env["assignee"].pk)],
        "activity_areas": [str(task_admin_env["area1"].pk)],
        **_subtasks_formset_payload(
            rows=[{"text": "Подзадача из инлайна", "is_required": "", "is_completed": ""}]
        ),
    }

    resp = client.post(add_url, payload)
    assert resp.status_code == 302

    task = ProjectTask.objects.get(title="Задача из админки")
    assert task.team_semester_id == task_admin_env["ts1"].pk
    assert list(task.assignees.values_list("pk", flat=True)) == [
        task_admin_env["assignee"].pk
    ]
    assert list(task.activity_areas.values_list("pk", flat=True)) == [
        task_admin_env["area1"].pk
    ]

    subtask = task.subtasks.get()
    assert subtask.text == "Подзадача из инлайна"
    assert subtask.author_id == task_admin_env["superuser"].pk
    assert ProjectTaskEvent.objects.filter(task=task).count() == 0


def test_admin_edit_required_task_without_activity_areas_and_inline_subtasks(
    client, task_admin_env
):
    client.force_login(task_admin_env["superuser"])
    task = ProjectTask.objects.create(
        team_semester=task_admin_env["ts1"],
        stage=task_admin_env["stage1"],
        status=task_admin_env["planned"],
        title="Обязательная без сфер",
        description="Описание",
        is_required=True,
    )
    sub_keep = ProjectTaskSubtask.objects.create(
        task=task,
        author=task_admin_env["captain"],
        text="Оставить и отметить",
        is_required=True,
        is_completed=False,
    )
    sub_delete = ProjectTaskSubtask.objects.create(
        task=task,
        author=task_admin_env["captain"],
        text="Удалить из инлайна",
        is_required=False,
        is_completed=False,
    )

    change_url = reverse("admin:workflow_projecttask_change", args=[task.pk])
    payload = {
        "team_semester": str(task_admin_env["ts1"].pk),
        "stage": str(task_admin_env["stage2"].pk),
        "status": str(task_admin_env["in_progress"].pk),
        "title": "Обязательная обновлена",
        "description": "Новое описание",
        "is_required": "on",
        **_subtasks_formset_payload(
            initial=2,
            rows=[
                {
                    "id": str(sub_keep.pk),
                    "task": str(task.pk),
                    "text": "Оставить и отметить",
                    "is_required": "on",
                    "is_completed": "on",
                },
                {
                    "id": str(sub_delete.pk),
                    "task": str(task.pk),
                    "text": "Удалить из инлайна",
                    "DELETE": "on",
                },
                {
                    "id": "",
                    "task": str(task.pk),
                    "text": "Новая подзадача при правке",
                },
            ],
        ),
    }

    resp = client.post(change_url, payload)
    assert resp.status_code == 302

    task.refresh_from_db()
    assert task.title == "Обязательная обновлена"
    assert task.stage_id == task_admin_env["stage2"].pk
    assert task.status_id == task_admin_env["in_progress"].pk
    assert task.activity_areas.count() == 0

    sub_keep.refresh_from_db()
    assert sub_keep.is_completed is True
    assert sub_keep.author_id == task_admin_env["captain"].pk
    assert not ProjectTaskSubtask.objects.filter(pk=sub_delete.pk).exists()
    added_sub = ProjectTaskSubtask.objects.get(
        task=task, text="Новая подзадача при правке"
    )
    assert added_sub.author_id == task_admin_env["superuser"].pk


def test_admin_validates_due_date_not_before_start_date(client, task_admin_env):
    client.force_login(task_admin_env["superuser"])
    task = ProjectTask.objects.create(
        team_semester=task_admin_env["ts1"],
        stage=task_admin_env["stage1"],
        status=task_admin_env["planned"],
        title="Задача с датами",
        description="Описание",
        start_date=date(2026, 12, 10),
        due_date=date(2026, 12, 15),
    )

    change_url = reverse("admin:workflow_projecttask_change", args=[task.pk])
    payload = {
        "team_semester": str(task_admin_env["ts1"].pk),
        "stage": str(task_admin_env["stage1"].pk),
        "status": str(task_admin_env["planned"].pk),
        "title": "Задача с датами",
        "description": "Описание",
        "start_date": "2026-12-10",
        "due_date": "2026-12-05",
        **_subtasks_formset_payload(),
    }

    resp = client.post(change_url, payload)
    assert resp.status_code == 200
    assert "due_date" in resp.context["adminform"].form.errors

    task.refresh_from_db()
    assert task.due_date == date(2026, 12, 15)


def test_admin_single_and_bulk_delete_clean_artifact_files(
    client, task_admin_env, django_capture_on_commit_callbacks
):
    client.force_login(task_admin_env["superuser"])

    req_task = ProjectTask.objects.create(
        team_semester=task_admin_env["ts1"],
        stage=task_admin_env["stage1"],
        status=task_admin_env["planned"],
        title="Обязательная к удалению",
        description="Описание",
        is_required=True,
    )
    req_file = ProjectTaskArtifact.objects.create(
        task=req_task,
        author=task_admin_env["captain"],
        type=ProjectTaskArtifact.Type.FILE,
        title="Файл 1",
        file=SimpleUploadedFile("req.txt", b"req-bytes", content_type="text/plain"),
        original_name="req.txt",
        mime_type="text/plain",
        file_size=9,
    )
    req_storage = req_file.file.storage
    req_file_name = req_file.file.name
    assert req_storage.exists(req_file_name)

    with django_capture_on_commit_callbacks(execute=True):
        resp_single = client.post(
            reverse("admin:workflow_projecttask_delete", args=[req_task.pk]),
            {"post": "yes"},
        )
    assert resp_single.status_code == 302
    assert not ProjectTask.objects.filter(pk=req_task.pk).exists()
    assert not req_storage.exists(req_file_name)

    # Массовое удаление через action delete_selected
    bulk_t1 = ProjectTask.objects.create(
        team_semester=task_admin_env["ts1"],
        stage=task_admin_env["stage1"],
        status=task_admin_env["planned"],
        title="Массовая 1",
        description="Описание",
    )
    bulk_t2 = ProjectTask.objects.create(
        team_semester=task_admin_env["ts2"],
        stage=task_admin_env["stage2"],
        status=task_admin_env["in_progress"],
        title="Массовая 2",
        description="Описание",
        is_required=True,
    )
    f1 = ProjectTaskArtifact.objects.create(
        task=bulk_t1,
        author=task_admin_env["captain"],
        type=ProjectTaskArtifact.Type.FILE,
        title="Файл B1",
        file=SimpleUploadedFile("b1.txt", b"b1", content_type="text/plain"),
    )
    f2 = ProjectTaskArtifact.objects.create(
        task=bulk_t2,
        author=task_admin_env["captain"],
        type=ProjectTaskArtifact.Type.FILE,
        title="Файл B2",
        file=SimpleUploadedFile("b2.txt", b"b2", content_type="text/plain"),
    )
    f1_name, f1_storage = f1.file.name, f1.file.storage
    f2_name, f2_storage = f2.file.name, f2.file.storage
    assert f1_storage.exists(f1_name)
    assert f2_storage.exists(f2_name)

    with django_capture_on_commit_callbacks(execute=True):
        resp_bulk = client.post(
            reverse("admin:workflow_projecttask_changelist"),
            {
                "action": "delete_selected",
                "_selected_action": [str(bulk_t1.pk), str(bulk_t2.pk)],
                "post": "yes",
            },
        )
    assert resp_bulk.status_code == 302
    assert not ProjectTask.objects.filter(pk__in=[bulk_t1.pk, bulk_t2.pk]).exists()
    assert not f1_storage.exists(f1_name)
    assert not f2_storage.exists(f2_name)


def test_admin_permissions_and_subtask_task_autocomplete(client, task_admin_env):
    urls = [
        reverse("admin:workflow_projecttask_changelist"),
        reverse("admin:workflow_projecttask_add"),
    ]
    for url in urls:
        assert client.get(url).status_code == 302

    staff = User.objects.create(email="task-admin-staff@example.com", is_staff=True)
    client.force_login(staff)
    for url in urls:
        assert client.get(url).status_code == 403

    task = ProjectTask.objects.create(
        team_semester=task_admin_env["ts1"],
        stage=task_admin_env["stage1"],
        status=task_admin_env["planned"],
        title="Задача для автокомплита",
        description="Описание",
    )
    client.force_login(task_admin_env["superuser"])
    autocomplete_url = reverse("admin:autocomplete")
    resp = client.get(
        autocomplete_url,
        {
            "app_label": "workflow",
            "model_name": "projecttasksubtask",
            "field_name": "task",
            "term": "автокомплита",
        },
    )
    assert resp.status_code == 200
    results = resp.json()["results"]
    assert any(item["id"] == str(task.pk) for item in results)
