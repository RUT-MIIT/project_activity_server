from datetime import date
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import Department, Role, Semester, User
from showcase.models import Institute, ProjectApplication
from teams.models import Direction, StudyGroup, Team, TeamSemester
from workflow.constants import (
    TEAM_ACTIVITY_DEFAULT_PAGE_SIZE,
    TEAM_ACTIVITY_MAX_PAGE_SIZE,
)
from workflow.models import (
    ActivityArea,
    ProjectStage,
    ProjectStageSet,
    ProjectTask,
    ProjectTaskEvent,
    TaskStatus,
)
from workflow.task_history import capture_task_update, record_task_creation
from workflow.views import TeamActivityPagination


@pytest.fixture
def activity_case(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    call_command("import_workflow_task_statuses")

    captain = User.objects.create(
        email="act-captain@example.com",
        first_name="Анна",
        last_name="Смирнова",
    )
    author = User.objects.create(
        email="act-author@example.com",
        first_name="Борис",
        last_name="Иванов",
        middle_name="Сергеевич",
    )
    teammate = User.objects.create(
        email="act-teammate@example.com",
        first_name="Глеб",
        last_name="Петров",
    )
    outsider = User.objects.create(
        email="act-outsider@example.com",
        first_name="Дарья",
        last_name="Сидорова",
    )

    department = Department.objects.create(name="Институт", short_name="ИНСТ")
    other_department = Department.objects.create(
        name="Другой институт", short_name="ДРИН"
    )
    institute = Institute.objects.create(
        code="act", name="Институт активности", position=1, department=department
    )
    direction = Direction.objects.create(
        code="act", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="Группа-А", direction=direction, institute=institute
    )

    semester = Semester.objects.create(code="act-sem", name="Semester", position=1)
    entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Activity Team", home_study_group=study_group),
        semester=semester,
        captain=captain,
        project_application=ProjectApplication.objects.create(
            title="Activity Project"
        ),
    )
    entry.members.create(user=author)
    entry.members.create(user=teammate)

    other_entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Other Activity Team"),
        semester=semester,
        captain=outsider,
        project_application=ProjectApplication.objects.create(title="Other Project"),
    )

    mentor_role, _ = Role.objects.get_or_create(
        code="mentor", defaults={"name": "Mentor"}
    )
    mentor = User.objects.create(
        email="act-mentor@example.com",
        first_name="Елена",
        last_name="Волкова",
        role=mentor_role,
    )
    entry.mentors.add(mentor)
    other_mentor = User.objects.create(
        email="act-other-mentor@example.com",
        first_name="Игорь",
        last_name="Орлов",
        role=mentor_role,
    )

    validator_role, _ = Role.objects.get_or_create(
        code="institute_validator", defaults={"name": "Validator"}
    )
    validator = User.objects.create(
        email="act-validator@example.com",
        first_name="Жанна",
        last_name="Соколова",
        role=validator_role,
        department=department,
    )
    other_validator = User.objects.create(
        email="act-other-validator@example.com",
        first_name="Олег",
        last_name="Морозов",
        role=validator_role,
        department=other_department,
    )

    dept_validator_role, _ = Role.objects.get_or_create(
        code="department_validator", defaults={"name": "Department Validator"}
    )
    dept_validator = User.objects.create(
        email="act-dept-validator@example.com",
        first_name="Нина",
        last_name="Белова",
        role=dept_validator_role,
        department=department,
    )

    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})
    admin_user = User.objects.create(
        email="act-admin@example.com",
        first_name="Админ",
        last_name="Порталов",
        role=admin_role,
    )

    cpds_role, _ = Role.objects.get_or_create(code="cpds", defaults={"name": "CPDS"})
    cpds_user = User.objects.create(
        email="act-cpds@example.com",
        first_name="ЦПДС",
        last_name="Сотрудников",
        role=cpds_role,
    )

    stage = ProjectStage.objects.create(title="Анализ")
    out_of_set_stage = ProjectStage.objects.create(title="Внешний этап")
    stage_set = ProjectStageSet.objects.create(title="План")
    stage_set.items.create(stage=stage, position=1)
    entry.project_stage_set = stage_set
    entry.save(update_fields=["project_stage_set"])
    other_entry.project_stage_set = stage_set
    other_entry.save(update_fields=["project_stage_set"])

    area = ActivityArea.objects.create(id=1, title="Аналитика")
    planned_status = TaskStatus.objects.get(pk=1)

    return {
        "entry": entry,
        "other_entry": other_entry,
        "captain": captain,
        "author": author,
        "teammate": teammate,
        "outsider": outsider,
        "mentor": mentor,
        "other_mentor": other_mentor,
        "validator": validator,
        "other_validator": other_validator,
        "dept_validator": dept_validator,
        "admin": admin_user,
        "cpds": cpds_user,
        "stage": stage,
        "out_of_set_stage": out_of_set_stage,
        "area": area,
        "planned_status": planned_status,
    }


def test_team_activity_access_project_requirement_and_methods(activity_case):
    entry = activity_case["entry"]
    url = reverse("workflow:team-activity", args=[entry.pk])

    client = APIClient()
    assert client.get(url).status_code == 401

    for denied_key in (
        "outsider",
        "other_mentor",
        "other_validator",
        "dept_validator",
    ):
        client.force_authenticate(activity_case[denied_key])
        assert client.get(url).status_code == 403, denied_key
        # Проверка порядка: 403 до валидации query-параметров
        assert (
            client.get(url, {"kind": "invalid", "page_size": "0", "actor_id": "abc"}).status_code
            == 403
        ), denied_key

    # Исключённый участник теряет доступ
    removed_member = activity_case["teammate"]
    entry.members.filter(user=removed_member).delete()
    client.force_authenticate(removed_member)
    assert client.get(url).status_code == 403
    entry.members.create(user=removed_member)

    client.force_authenticate(activity_case["captain"])
    assert (
        client.get(reverse("workflow:team-activity", args=[999999])).status_code == 404
    )
    assert client.post(url, {}, format="json").status_code == 405
    assert client.patch(url, {}, format="json").status_code == 405
    assert client.put(url, {}, format="json").status_code == 405
    assert client.delete(url).status_code == 405

    for allowed_key in (
        "captain",
        "author",
        "teammate",
        "mentor",
        "validator",
        "admin",
        "cpds",
    ):
        client.force_authenticate(activity_case[allowed_key])
        resp = client.get(url)
        assert resp.status_code == 200, allowed_key
        assert resp.json() == {"next": None, "previous": None, "results": []}

    # Команда без проекта -> 400 (даже при невалидных query-параметрах)
    entry.project_application = None
    entry.save(update_fields=["project_application"])
    client.force_authenticate(activity_case["captain"])
    no_proj_resp = client.get(url, {"kind": "bad"})
    assert no_proj_resp.status_code == 400
    assert "team_semester_id" in no_proj_resp.data


def test_team_activity_collects_all_event_kinds_tasks_and_actors(activity_case):
    entry = activity_case["entry"]
    other_entry = activity_case["other_entry"]
    stage = activity_case["stage"]
    out_of_set_stage = activity_case["out_of_set_stage"]
    area = activity_case["area"]
    captain = activity_case["captain"]
    author = activity_case["author"]
    teammate = activity_case["teammate"]
    mentor = activity_case["mentor"]
    admin_user = activity_case["admin"]
    outsider = activity_case["outsider"]

    client = APIClient()

    # 1. Обычная задача: создание через API (created)
    client.force_authenticate(captain)
    create_resp = client.post(
        reverse("workflow:task-create", args=[entry.pk]),
        {
            "title": "Основная задача",
            "description": "Подробное описание",
            "stage_id": stage.pk,
            "status_id": 1,
            "assignee_ids": [author.pk],
            "activity_area_ids": [area.pk],
            "due_date": "2026-12-20",
        },
        format="json",
    )
    assert create_resp.status_code == 201
    main_task_id = create_resp.data["id"]

    # 2. Наставник обновляет статус (updated)
    client.force_authenticate(mentor)
    patch_resp = client.patch(
        reverse("workflow:task-update", args=[entry.pk, main_task_id]),
        {"status_id": 2},
        format="json",
    )
    assert patch_resp.status_code == 200

    # 3. Участник добавляет комментарий (comment_added)
    client.force_authenticate(author)
    comment_resp = client.post(
        reverse("workflow:task-comments", args=[entry.pk, main_task_id]),
        {"text": "Готово к ревью"},
        format="json",
    )
    assert comment_resp.status_code == 201

    # 4. Обязательная задача: другой участник добавляет артефакт (artifact_added)
    required_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status_id=1,
        created_by=admin_user,
        title="Обязательная задача",
        description="Описание обязательной",
        is_required=True,
    )
    required_task.activity_areas.add(area)

    client.force_authenticate(teammate)
    art_resp = client.post(
        reverse("workflow:task-artifacts", args=[entry.pk, required_task.pk]),
        {
            "type": "file",
            "title": "Отчёт",
            "file": SimpleUploadedFile("report.pdf", b"%PDF-1.4\nok", "application/pdf"),
        },
        format="multipart",
    )
    assert art_resp.status_code == 201

    # 5. Архивная задача вне текущего набора этапов: подзадача create / update / delete
    archived_out_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=out_of_set_stage,
        status_id=5,
        created_by=captain,
        title="Архивная вне набора",
        description="Скрытое описание",
    )
    archived_out_task.activity_areas.add(area)

    client.force_authenticate(admin_user)
    sub_create = client.post(
        reverse("workflow:task-subtasks", args=[entry.pk, archived_out_task.pk]),
        {"text": "Проверить архив"},
        format="json",
    )
    assert sub_create.status_code == 201
    subtask_id = sub_create.data["id"]

    sub_patch = client.patch(
        reverse(
            "workflow:task-subtask-detail",
            args=[entry.pk, archived_out_task.pk, subtask_id],
        ),
        {"isCompleted": True},
        format="json",
    )
    assert sub_patch.status_code == 200

    sub_del = client.delete(
        reverse(
            "workflow:task-subtask-detail",
            args=[entry.pk, archived_out_task.pk, subtask_id],
        )
    )
    assert sub_del.status_code == 204

    # 6. Событие чужой команды не должно попасть в выдачу
    other_task = ProjectTask.objects.create(
        team_semester=other_entry,
        stage=stage,
        status_id=1,
        created_by=outsider,
        title="Чужая задача",
        description="Не видна",
    )
    record_task_creation(other_task, actor=outsider)

    client.force_authenticate(teammate)
    resp = client.get(reverse("workflow:team-activity", args=[entry.pk]))
    assert resp.status_code == 200
    body = resp.json()
    assert body["next"] is None
    assert body["previous"] is None

    results = body["results"]
    expected_kinds = [
        "subtask_deleted",
        "subtask_updated",
        "subtask_created",
        "artifact_added",
        "comment_added",
        "updated",
        "created",
    ]
    assert [item["kind"] for item in results] == expected_kinds
    assert [item["id"] for item in results] == sorted(
        [item["id"] for item in results], reverse=True
    )

    # Проверка точного формата элемента
    created_item = results[-1]
    created_event = ProjectTaskEvent.objects.get(pk=created_item["id"])
    assert created_item == {
        "id": created_event.pk,
        "kind": "created",
        "created_at": timezone.localtime(created_event.created_at).isoformat(),
        "actor": {"id": captain.pk, "name": captain.get_full_name()},
        "task": {"id": main_task_id, "title": "Основная задача"},
        "changes": created_event.changes,
    }

    # Проверяем, что в выдачу попали и обязательная, и архивная вненаборная задачи
    task_ids_in_feed = {item["task"]["id"] for item in results}
    assert task_ids_in_feed == {main_task_id, required_task.pk, archived_out_task.pk}
    assert other_task.pk not in task_ids_in_feed


def test_team_activity_pagination_cursor_stability_and_page_size_validation(
    activity_case,
):
    entry = activity_case["entry"]
    captain = activity_case["captain"]
    author = activity_case["author"]
    stage = activity_case["stage"]

    task_a = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status_id=1,
        created_by=captain,
        title="Задача А",
        description="Описание А",
    )
    task_b = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status_id=1,
        created_by=author,
        title="Задача Б",
        description="Описание Б",
    )

    # Создаём 25 событий для проверки дефолтного page_size=20
    created_event_ids = []
    for idx in range(25):
        target_task = task_a if idx % 2 == 0 else task_b
        actor = captain if idx % 2 == 0 else author
        with capture_task_update(target_task.pk, actor=actor) as locked:
            locked.title = f"{target_task.title.split(' #')[0]} #{idx}"
            locked.save(update_fields=["title"])
        created_event_ids.append(
            ProjectTaskEvent.objects.order_by("-id").values_list("id", flat=True).first()
        )

    client = APIClient()
    client.force_authenticate(captain)
    url = reverse("workflow:team-activity", args=[entry.pk])

    # По умолчанию возвращается ровно 20 самых свежих событий
    default_page = client.get(url).json()
    assert len(default_page["results"]) == TEAM_ACTIVITY_DEFAULT_PAGE_SIZE
    assert default_page["results"][0]["id"] == created_event_ids[-1]
    assert default_page["next"] is not None
    assert default_page["previous"] is None

    second_default = client.get(default_page["next"]).json()
    assert len(second_default["results"]) == 5
    assert second_default["next"] is None

    # Пустой ?page_size= использует значение по умолчанию (20)
    empty_ps = client.get(url, {"page_size": ""}).json()
    assert len(empty_ps["results"]) == TEAM_ACTIVITY_DEFAULT_PAGE_SIZE

    # Кастомный ?page_size=2 и стабильность курсора при добавлении нового события
    page1 = client.get(url, {"page_size": 2}).json()
    assert [item["id"] for item in page1["results"]] == [
        created_event_ids[-1],
        created_event_ids[-2],
    ]
    assert "page_size=2" in page1["next"]

    # Добавляем новое событие между запросами страниц
    with capture_task_update(task_a.pk, actor=captain) as locked:
        locked.title = "Задача А #new"
        locked.save(update_fields=["title"])
    newest_id = ProjectTaskEvent.objects.order_by("-id").values_list("id", flat=True).first()
    assert newest_id > created_event_ids[-1]

    page2 = client.get(page1["next"]).json()
    assert [item["id"] for item in page2["results"]] == [
        created_event_ids[-3],
        created_event_ids[-4],
    ]

    # Граничное максимальное значение page_size=50
    max_ps_resp = client.get(url, {"page_size": TEAM_ACTIVITY_MAX_PAGE_SIZE})
    assert max_ps_resp.status_code == 200
    assert len(max_ps_resp.json()["results"]) == 26

    # Невалидные значения page_size -> 400
    for bad_page_size in ("0", "-1", str(TEAM_ACTIVITY_MAX_PAGE_SIZE + 1), "abc", "1.5"):
        bad_resp = client.get(url, {"page_size": bad_page_size})
        assert bad_resp.status_code == 400, bad_page_size
        assert "page_size" in bad_resp.data


def test_team_activity_filters_and_validation(activity_case):
    entry = activity_case["entry"]
    captain = activity_case["captain"]
    author = activity_case["author"]
    stage = activity_case["stage"]

    task1 = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status_id=1,
        created_by=captain,
        title="Задача 1",
        description="Описание",
    )
    task2 = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status_id=1,
        created_by=author,
        title="Задача 2",
        description="Описание",
    )

    e1 = record_task_creation(task1, actor=captain)
    e2 = record_task_creation(task2, actor=author)
    with capture_task_update(task1.pk, actor=captain) as locked:
        locked.title = "Задача 1 ред."
        locked.save(update_fields=["title"])
    e3 = ProjectTaskEvent.objects.order_by("-id").first()
    with capture_task_update(task2.pk, actor=author) as locked:
        locked.title = "Задача 2 ред."
        locked.save(update_fields=["title"])
    e4 = ProjectTaskEvent.objects.order_by("-id").first()

    client = APIClient()
    client.force_authenticate(captain)
    url = reverse("workflow:team-activity", args=[entry.pk])

    # Фильтр по actor_id
    by_captain = client.get(url, {"actor_id": captain.pk}).json()
    assert [item["id"] for item in by_captain["results"]] == [e3.pk, e1.pk]

    # Фильтр по kind
    by_created = client.get(url, {"kind": "created"}).json()
    assert [item["id"] for item in by_created["results"]] == [e2.pk, e1.pk]

    # Комбинация actor_id + kind + пагинация (параметры сохраняются в next)
    combo_p1 = client.get(
        url, {"actor_id": author.pk, "kind": "updated", "page_size": 1}
    ).json()
    assert [item["id"] for item in combo_p1["results"]] == [e4.pk]
    assert combo_p1["next"] is None

    # Добавляем ещё одно updated от author, чтобы проверить сохранение фильтров в next
    with capture_task_update(task2.pk, actor=author) as locked:
        locked.title = "Задача 2 ред. 2"
        locked.save(update_fields=["title"])
    e5 = ProjectTaskEvent.objects.order_by("-id").first()

    combo_multi_p1 = client.get(
        url, {"actor_id": author.pk, "kind": "updated", "page_size": 1}
    ).json()
    assert [item["id"] for item in combo_multi_p1["results"]] == [e5.pk]
    assert f"actor_id={author.pk}" in combo_multi_p1["next"]
    assert "kind=updated" in combo_multi_p1["next"]
    combo_multi_p2 = client.get(combo_multi_p1["next"]).json()
    assert [item["id"] for item in combo_multi_p2["results"]] == [e4.pk]
    assert combo_multi_p2["next"] is None

    # Пустые фильтры игнорируются
    empty_filters = client.get(url, {"actor_id": "", "kind": "  "}).json()
    assert len(empty_filters["results"]) == 5

    # Несуществующий валидный actor_id -> пустой список (не 400/404)
    missing_actor = client.get(url, {"actor_id": 999999})
    assert missing_actor.status_code == 200
    assert missing_actor.json()["results"] == []

    # Невалидные значения actor_id -> 400
    for bad_actor in ("0", "-5", "abc", "1.5", str(2**63)):
        resp = client.get(url, {"actor_id": bad_actor})
        assert resp.status_code == 400, bad_actor
        assert "actor_id" in resp.data

    # Невалидные значения kind -> 400
    for bad_kind in ("unknown", "created,updated", "deleted"):
        resp = client.get(url, {"kind": bad_kind})
        assert resp.status_code == 400, bad_kind
        assert "kind" in resp.data


def test_team_activity_has_no_n_plus_one_and_defers_task_description(activity_case):
    entry = activity_case["entry"]
    captain = activity_case["captain"]
    author = activity_case["author"]
    stage = activity_case["stage"]
    url = reverse("workflow:team-activity", args=[entry.pk])

    t0 = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status_id=1,
        created_by=captain,
        title="Начальная задача",
        description="Большое описание " * 50,
    )
    record_task_creation(t0, actor=captain)

    client = APIClient()
    client.force_authenticate(author)

    with CaptureQueriesContext(connection) as small_ctx:
        small_resp = client.get(url)
    assert small_resp.status_code == 200
    assert len(small_resp.json()["results"]) == 1

    small_sql = [q["sql"] for q in small_ctx.captured_queries]
    task_selects = [
        sql
        for sql in small_sql
        if "workflow_projecttask" in sql and "SELECT" in sql.upper()
    ]
    assert task_selects
    assert all('"workflow_projecttask"."description"' not in sql for sql in task_selects)

    for idx in range(1, 12):
        extra_task = ProjectTask.objects.create(
            team_semester=entry,
            stage=stage,
            status_id=(idx % 5) + 1,
            created_by=author,
            title=f"Задача {idx}",
            description="Очень длинное описание " * 50,
        )
        record_task_creation(extra_task, actor=author if idx % 2 else captain)

    with CaptureQueriesContext(connection) as large_ctx:
        large_resp = client.get(url)
    assert large_resp.status_code == 200
    assert len(large_resp.json()["results"]) == 12
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)


def test_team_activity_openapi_schema():
    schema = SchemaGenerator().get_schema(public=True)
    components = schema["components"]["schemas"]

    path_item = schema["paths"][
        "/api/workflow/team-semesters/{team_semester_id}/activity/"
    ]
    assert set(path_item.keys()) == {"get"}

    params = path_item["get"]["parameters"]
    param_names = [param["name"] for param in params]
    assert len(param_names) == len(set(param_names))
    assert {"cursor", "page_size", "actor_id", "kind"} <= set(param_names)

    kind_param = next(param for param in params if param["name"] == "kind")
    assert set(kind_param["schema"]["enum"]) == set(ProjectTaskEvent.Kind.values)

    resp_ref = path_item["get"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ]["$ref"]
    paginated_schema = components[resp_ref.rsplit("/", 1)[-1]]
    assert set(paginated_schema["properties"]) == {"next", "previous", "results"}

    event_props = components["TeamActivityEvent"]["properties"]
    assert set(event_props) == {
        "id",
        "kind",
        "created_at",
        "actor",
        "task",
        "changes",
    }
    assert set(components["TeamActivityEventActor"]["properties"]) == {"id", "name"}
    assert set(components["TeamActivityEventTask"]["properties"]) == {"id", "title"}


def test_team_activity_pagination_class_monkeypatch_compatibility(
    activity_case, monkeypatch
):
    monkeypatch.setattr(TeamActivityPagination, "page_size", 2)
    entry = activity_case["entry"]
    captain = activity_case["captain"]
    stage = activity_case["stage"]

    for i in range(3):
        task = ProjectTask.objects.create(
            team_semester=entry,
            stage=stage,
            status_id=1,
            created_by=captain,
            title=f"Задача {i}",
            description="Описание",
        )
        record_task_creation(task, actor=captain)

    client = APIClient()
    client.force_authenticate(captain)
    page = client.get(reverse("workflow:team-activity", args=[entry.pk])).json()
    assert len(page["results"]) == 2
    assert page["next"] is not None
