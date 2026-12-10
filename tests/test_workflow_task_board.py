from datetime import date
from unittest.mock import patch

import pytest
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import (
    DEFAULT_PROJECT_STAGE_SET_SETTING_CODE,
    Department,
    Role,
    Semester,
    Settings,
    User,
)
from showcase.models import Institute, ProjectApplication
from teams.models import Direction, StudyGroup, StudyGroupSemester, Team, TeamSemester
from workflow.models import (
    ActivityArea,
    ProjectStage,
    ProjectStageSet,
    ProjectTask,
    ProjectTaskArtifact,
    ProjectTaskComment,
    ProjectTaskEvent,
    ProjectTaskSubtask,
    RequiredProjectTaskSubtaskTemplate,
    RequiredProjectTaskTemplate,
)


@pytest.fixture
def board_case():
    call_command("import_workflow_task_statuses")

    captain = User.objects.create(email="board-captain@example.com", first_name="Анна")
    member = User.objects.create(email="board-member@example.com", first_name="Борис")
    member2 = User.objects.create(email="board-member2@example.com", first_name="Виктор")
    outsider = User.objects.create(email="board-outsider@example.com", first_name="Глеб")

    department = Department.objects.create(name="Институт доски", short_name="ИНД")
    other_department = Department.objects.create(name="Чужой институт", short_name="ЧИН")
    institute = Institute.objects.create(
        code="brd", name="Институт доски", position=1, department=department
    )
    Institute.objects.create(
        code="obrd", name="Чужой институт", position=2, department=other_department
    )
    direction = Direction.objects.create(
        code="brd", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="БРД-111", direction=direction, institute=institute
    )

    semester = Semester.objects.create(code="brd-sem", name="Семестр", position=1)
    team = Team.objects.create(name="Board Team", home_study_group=study_group)
    entry = TeamSemester.objects.create(
        team=team,
        semester=semester,
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Board Project"),
    )
    entry.members.create(user=member)
    entry.members.create(user=member2)

    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})
    mentor = User.objects.create(
        email="board-mentor@example.com", first_name="Елена", role=mentor_role
    )
    other_mentor = User.objects.create(
        email="board-other-mentor@example.com", first_name="Зоя", role=mentor_role
    )
    entry.mentors.add(mentor)

    validator_role, _ = Role.objects.get_or_create(
        code="institute_validator", defaults={"name": "Validator"}
    )
    validator = User.objects.create(
        email="board-validator@example.com",
        first_name="Жанна",
        role=validator_role,
        department=department,
    )
    other_validator = User.objects.create(
        email="board-other-validator@example.com",
        first_name="Игорь",
        role=validator_role,
        department=other_department,
    )

    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})
    admin_user = User.objects.create(
        email="board-admin@example.com",
        first_name="Админ",
        role=admin_role,
        is_staff=True,
        is_superuser=True,
    )

    cpds_role, _ = Role.objects.get_or_create(code="cpds", defaults={"name": "CPDS"})
    cpds_user = User.objects.create(
        email="board-cpds@example.com", first_name="ЦПДС", role=cpds_role
    )

    stage1 = ProjectStage.objects.create(
        title="Этап 1. Анализ", description="Описание анализа"
    )
    stage2 = ProjectStage.objects.create(
        title="Этап 2. Реализация", description="Описание реализации"
    )
    outside_stage = ProjectStage.objects.create(
        title="Вне набора", description="Старый этап"
    )

    stage_set = ProjectStageSet.objects.create(title="Базовый план")
    stage_set.items.create(stage=stage2, position=20)
    stage_set.items.create(stage=stage1, position=10)
    entry.project_stage_set = stage_set
    entry.save(update_fields=["project_stage_set"])

    area1 = ActivityArea.objects.create(id=1, title="Аналитика", description="Анализ")
    area2 = ActivityArea.objects.create(id=2, title="Разработка", description="Код")

    return {
        "entry": entry,
        "semester": semester,
        "team": team,
        "study_group": study_group,
        "captain": captain,
        "member": member,
        "member2": member2,
        "outsider": outsider,
        "mentor": mentor,
        "other_mentor": other_mentor,
        "validator": validator,
        "other_validator": other_validator,
        "admin": admin_user,
        "cpds": cpds_user,
        "stage1": stage1,
        "stage2": stage2,
        "outside_stage": outside_stage,
        "stage_set": stage_set,
        "area1": area1,
        "area2": area2,
    }


def _client_for(user: User | None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def _board_url(team_semester_id: int) -> str:
    return reverse("workflow:task-board", kwargs={"team_semester_id": team_semester_id})


def _task_url(team_semester_id: int, task_id: int) -> str:
    return reverse(
        "workflow:task-update",
        kwargs={"team_semester_id": team_semester_id, "task_id": task_id},
    )


def test_board_access_control(board_case):
    entry = board_case["entry"]
    url = _board_url(entry.pk)

    assert _client_for(None).get(url).status_code == 401
    assert _client_for(board_case["outsider"]).get(url).status_code == 403
    assert _client_for(board_case["other_mentor"]).get(url).status_code == 403
    assert _client_for(board_case["other_validator"]).get(url).status_code == 403
    assert _client_for(board_case["captain"]).get(_board_url(999999)).status_code == 404

    for role_key in ("captain", "member", "mentor", "validator", "admin", "cpds"):
        resp = _client_for(board_case[role_key]).get(url)
        assert resp.status_code == 200, role_key


def test_board_without_project_returns_400_and_does_not_materialize(board_case):
    entry = board_case["entry"]
    entry.project_application = None
    entry.save(update_fields=["project_application"])

    RequiredProjectTaskTemplate.objects.create(
        stage_set=board_case["stage_set"],
        stage=board_case["stage1"],
        title="Обязательная",
        description="Описание",
    )

    resp = _client_for(board_case["captain"]).get(_board_url(entry.pk))
    assert resp.status_code == 400
    assert ProjectTask.objects.filter(team_semester=entry).count() == 0


def test_board_without_stage_set_returns_empty_stages_and_preserves_existing_tasks(
    board_case,
):
    entry = board_case["entry"]
    entry.project_stage_set = None
    entry.save(update_fields=["project_stage_set"])
    Settings.objects.filter(code=DEFAULT_PROJECT_STAGE_SET_SETTING_CODE).delete()

    existing = ProjectTask.objects.create(
        team_semester=entry,
        stage=board_case["stage1"],
        status_id=1,
        created_by=board_case["captain"],
        title="Старая задача",
        description="Полное описание",
        due_date=date(2026, 12, 20),
    )

    resp = _client_for(board_case["captain"]).get(_board_url(entry.pk))
    assert resp.status_code == 200
    assert resp.data == {
        "team_semester_id": entry.pk,
        "stage_set": None,
        "stages": [],
        "out_of_set_tasks": [
            {
                "id": existing.pk,
                "stage_id": board_case["stage1"].pk,
                "status_id": 1,
                "created_by_id": board_case["captain"].pk,
                "title": "Старая задача",
                "start_date": None,
                "due_date": "2026-12-20",
                "isRequired": False,
                "assignee_ids": [],
                "activity_area_ids": [],
                "comments_count": 0,
                "artifacts_count": 0,
                "subtasks_count": 0,
                "completed_subtasks_count": 0,
            }
        ],
    }


def test_board_materializes_required_templates_idempotently_and_tracks_new_ones(
    board_case,
):
    entry = board_case["entry"]
    stage_set = board_case["stage_set"]
    stage1 = board_case["stage1"]
    stage2 = board_case["stage2"]

    tpl_second = RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage1,
        title="Вторая по позиции",
        description="Подробно 2",
        start_date=date(2026, 12, 1),
        due_date=date(2026, 12, 10),
        position=2,
        is_active=True,
    )
    tpl_second.activity_areas.add(board_case["area1"], board_case["area2"])

    tpl_first = RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage1,
        title="Первая по позиции (без срока)",
        description="Подробно 1",
        due_date=None,
        position=1,
        is_active=True,
    )

    RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage2,
        title="Отключенный шаблон",
        description="Не должен создаться",
        position=1,
        is_active=False,
    )

    # Первое открытие доски создаёт только активные шаблоны без событий истории
    resp1 = _client_for(board_case["member"]).get(_board_url(entry.pk))
    assert resp1.status_code == 200
    assert resp1.data["stage_set"] == {"id": stage_set.pk, "title": stage_set.title}
    assert [s["id"] for s in resp1.data["stages"]] == [stage1.pk, stage2.pk]
    assert [s["position"] for s in resp1.data["stages"]] == [10, 20]

    stage1_tasks = resp1.data["stages"][0]["tasks"]
    assert [t["title"] for t in stage1_tasks] == [
        "Первая по позиции (без срока)",
        "Вторая по позиции",
    ]
    assert stage1_tasks[0]["isRequired"] is True
    assert stage1_tasks[0]["created_by_id"] is None
    assert stage1_tasks[0]["status_id"] == 1
    assert stage1_tasks[0]["due_date"] is None
    assert "description" not in stage1_tasks[0]
    assert stage1_tasks[1]["activity_area_ids"] == [
        board_case["area1"].pk,
        board_case["area2"].pk,
    ]
    assert resp1.data["stages"][1]["tasks"] == []
    assert ProjectTaskEvent.objects.filter(task__team_semester=entry).count() == 0

    # Админ правит старый шаблон, удаляет первый шаблон и добавляет новый активный шаблон
    tpl_second.title = "Переименованный шаблон"
    tpl_second.description = "Новое описание"
    tpl_second.save(update_fields=["title", "description"])
    tpl_first.delete()

    RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage2,
        title="Новый обязательный шаблон",
        description="Описание нового",
        position=1,
        is_active=True,
    )

    resp2 = _client_for(board_case["captain"]).get(_board_url(entry.pk))
    assert resp2.status_code == 200
    stage1_titles = [t["title"] for t in resp2.data["stages"][0]["tasks"]]
    # Обе ранее созданные задачи сохранились со старыми названиями;
    # задача от удалённого шаблона имеет required_template=None, поэтому уходит после tpl_second
    assert stage1_titles == [
        "Вторая по позиции",
        "Первая по позиции (без срока)",
    ]
    assert all(t["isRequired"] is True for t in resp2.data["stages"][0]["tasks"])
    assert [t["title"] for t in resp2.data["stages"][1]["tasks"]] == [
        "Новый обязательный шаблон"
    ]
    assert ProjectTask.objects.filter(team_semester=entry).count() == 3


def test_board_sorting_archived_badges_and_out_of_set_tasks(board_case):
    entry = board_case["entry"]
    stage1 = board_case["stage1"]
    outside_stage = board_case["outside_stage"]

    regular_1 = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=2,
        created_by=board_case["member"],
        title="Обычная 1",
        description="Длинное описание 1",
        due_date=date(2026, 12, 15),
    )
    regular_1.assignees.add(board_case["member"], board_case["captain"])
    regular_1.activity_areas.add(board_case["area2"])
    ProjectTaskComment.objects.create(
        task=regular_1, author=board_case["member"], text="Коммент 1"
    )
    ProjectTaskComment.objects.create(
        task=regular_1, author=board_case["captain"], text="Коммент 2"
    )
    ProjectTaskArtifact.objects.create(
        task=regular_1,
        author=board_case["member"],
        type=ProjectTaskArtifact.Type.LINK,
        title="Ссылка",
        external_url="https://example.com",
    )
    ProjectTaskSubtask.objects.create(
        task=regular_1,
        author=board_case["member"],
        text="Подзадача 1",
        is_completed=True,
    )
    ProjectTaskSubtask.objects.create(
        task=regular_1,
        author=board_case["captain"],
        text="Подзадача 2",
        is_completed=False,
    )
    ProjectTaskSubtask.objects.create(
        task=regular_1,
        author=board_case["captain"],
        text="Подзадача 3",
        is_completed=True,
    )

    archived_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=5,
        created_by=board_case["captain"],
        title="Архивная задача",
        description="В архиве",
        due_date=date(2026, 12, 16),
    )

    out_of_set_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=outside_stage,
        status_id=1,
        created_by=board_case["captain"],
        title="Задача вне набора",
        description="Этап убрали",
        due_date=date(2026, 12, 17),
    )

    RequiredProjectTaskTemplate.objects.create(
        stage_set=board_case["stage_set"],
        stage=stage1,
        title="Обязательная поверх обычных",
        description="Описание",
        position=1,
        is_active=True,
    )

    resp = _client_for(board_case["captain"]).get(_board_url(entry.pk))
    assert resp.status_code == 200

    stage1_tasks = resp.data["stages"][0]["tasks"]
    assert [t["title"] for t in stage1_tasks] == [
        "Обязательная поверх обычных",
        "Обычная 1",
        "Архивная задача",
    ]
    regular_payload = stage1_tasks[1]
    assert regular_payload["assignee_ids"] == sorted(
        [board_case["captain"].pk, board_case["member"].pk]
    )
    assert regular_payload["activity_area_ids"] == [board_case["area2"].pk]
    assert regular_payload["comments_count"] == 2
    assert regular_payload["artifacts_count"] == 1
    assert regular_payload["subtasks_count"] == 3
    assert regular_payload["completed_subtasks_count"] == 2
    assert "description" not in regular_payload

    assert stage1_tasks[2]["id"] == archived_task.pk
    assert stage1_tasks[2]["status_id"] == 5

    assert [t["id"] for t in resp.data["out_of_set_tasks"]] == [out_of_set_task.pk]


def test_task_detail_get_and_editing_materialized_required_task_without_due_date(
    board_case,
):
    entry = board_case["entry"]
    RequiredProjectTaskTemplate.objects.create(
        stage_set=board_case["stage_set"],
        stage=board_case["stage1"],
        title="Обязательная без срока",
        description="Полная инструкция обязательной задачи",
        due_date=None,
        position=1,
    )

    board_resp = _client_for(board_case["member"]).get(_board_url(entry.pk))
    task_id = board_resp.data["stages"][0]["tasks"][0]["id"]

    # Проверки прав на GET .../tasks/{task_id}/
    assert _client_for(None).get(_task_url(entry.pk, task_id)).status_code == 401
    assert (
        _client_for(board_case["outsider"]).get(_task_url(entry.pk, task_id)).status_code
        == 403
    )
    assert (
        _client_for(board_case["member"]).get(_task_url(entry.pk, 999999)).status_code
        == 404
    )

    detail_resp = _client_for(board_case["member"]).get(_task_url(entry.pk, task_id))
    assert detail_resp.status_code == 200
    assert detail_resp.data == {
        "id": task_id,
        "team_semester_id": entry.pk,
        "stage_id": board_case["stage1"].pk,
        "status_id": 1,
        "created_by_id": None,
        "title": "Обязательная без срока",
        "description": "Полная инструкция обязательной задачи",
        "assignee_ids": [],
        "activity_area_ids": [],
        "start_date": None,
        "due_date": None,
        "isRequired": True,
    }

    # Рядовой участник получает 403 при попытке редактировать обязательную задачу, а капитан может без падения на due_date=None
    forbidden_patch = _client_for(board_case["member"]).patch(
        _task_url(entry.pk, task_id),
        data={"assignee_ids": [board_case["member"].pk], "status_id": 2},
        format="json",
    )
    assert forbidden_patch.status_code == 403

    patch_resp = _client_for(board_case["captain"]).patch(
        _task_url(entry.pk, task_id),
        data={"assignee_ids": [board_case["member"].pk], "status_id": 2},
        format="json",
    )
    assert patch_resp.status_code == 200
    assert patch_resp.data["status_id"] == 2
    assert patch_resp.data["assignee_ids"] == [board_case["member"].pk]
    assert patch_resp.data["due_date"] is None
    assert patch_resp.data["created_by_id"] is None

    events = list(ProjectTaskEvent.objects.filter(task_id=task_id))
    assert len(events) == 1
    assert events[0].kind == ProjectTaskEvent.Kind.UPDATED


def test_required_template_unique_constraint_and_race_recovery(board_case):
    entry = board_case["entry"]
    tpl = RequiredProjectTaskTemplate.objects.create(
        stage_set=board_case["stage_set"],
        stage=board_case["stage1"],
        title="Уникальная обязательная",
        description="Описание",
    )
    ProjectTask.objects.create(
        team_semester=entry,
        stage=board_case["stage1"],
        status_id=1,
        required_template=tpl,
        title=tpl.title,
        description=tpl.description,
        is_required=True,
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectTask.objects.create(
            team_semester=entry,
            stage=board_case["stage1"],
            status_id=1,
            required_template=tpl,
            title=tpl.title,
            description=tpl.description,
            is_required=True,
        )

    # Имитация гонки: IntegrityError при bulk_create не приводит к 500
    tpl2 = RequiredProjectTaskTemplate.objects.create(
        stage_set=board_case["stage_set"],
        stage=board_case["stage1"],
        title="Вторая гонка",
        description="Описание",
        position=2,
    )
    with patch.object(
        ProjectTask.objects, "bulk_create", side_effect=IntegrityError("duplicate")
    ):
        resp = _client_for(board_case["captain"]).get(_board_url(entry.pk))
    assert resp.status_code == 200
    assert tpl2.pk is not None


def test_required_template_validation_and_admin(board_case):
    invalid_stage_tpl = RequiredProjectTaskTemplate(
        stage_set=board_case["stage_set"],
        stage=board_case["outside_stage"],
        title="Неверный этап",
        description="Описание",
    )
    with pytest.raises(ValidationError) as exc_info:
        invalid_stage_tpl.full_clean()
    assert "stage" in exc_info.value.message_dict

    invalid_dates_tpl = RequiredProjectTaskTemplate(
        stage_set=board_case["stage_set"],
        stage=board_case["stage1"],
        title="Неверные даты",
        description="Описание",
        start_date=date(2026, 12, 20),
        due_date=date(2026, 12, 10),
    )
    with pytest.raises(ValidationError) as exc_info2:
        invalid_dates_tpl.full_clean()
    assert "due_date" in exc_info2.value.message_dict

    invalid_subtask_empty = RequiredProjectTaskSubtaskTemplate(
        task_template=RequiredProjectTaskTemplate(
            stage_set=board_case["stage_set"],
            stage=board_case["stage1"],
            title="Временный",
            description="Описание",
        ),
        text="   ",
        created_by=board_case["admin"],
    )
    with pytest.raises(ValidationError) as exc_sub_empty:
        invalid_subtask_empty.clean()
    assert "text" in exc_sub_empty.value.message_dict

    invalid_subtask_pos = RequiredProjectTaskSubtaskTemplate(
        task_template=invalid_subtask_empty.task_template,
        text="Подзадача",
        position=0,
        created_by=board_case["admin"],
    )
    with pytest.raises(ValidationError) as exc_sub_pos:
        invalid_subtask_pos.clean_fields(exclude=["task_template"])
    assert "position" in exc_sub_pos.value.message_dict

    assert ProjectTaskSubtask in admin.site._registry

    admin_client = APIClient()
    admin_client.force_login(board_case["admin"])
    add_url = reverse("admin:workflow_requiredprojecttasktemplate_add")
    resp = admin_client.post(
        add_url,
        data={
            "stage_set": board_case["stage_set"].pk,
            "stage": board_case["stage1"].pk,
            "title": "Шаблон из админки",
            "description": "Описание из админки",
            "position": 1,
            "is_active": "on",
            "activity_areas": [board_case["area1"].pk],
            "subtask_templates-TOTAL_FORMS": "2",
            "subtask_templates-INITIAL_FORMS": "0",
            "subtask_templates-MIN_NUM_FORMS": "0",
            "subtask_templates-MAX_NUM_FORMS": "1000",
            "subtask_templates-0-text": "  Первая обязательная подзадача  ",
            "subtask_templates-0-activity_areas": [board_case["area2"].pk],
            "subtask_templates-0-position": "1",
            "subtask_templates-0-is_active": "on",
            "subtask_templates-1-text": "Вторая обязательная подзадача",
            "subtask_templates-1-position": "2",
            "subtask_templates-1-is_active": "on",
        },
    )
    assert resp.status_code == 302
    created = RequiredProjectTaskTemplate.objects.get(title="Шаблон из админки")
    assert list(created.activity_areas.values_list("pk", flat=True)) == [
        board_case["area1"].pk
    ]
    sub_templates = list(created.subtask_templates.order_by("position", "id"))
    assert len(sub_templates) == 2
    assert sub_templates[0].text == "Первая обязательная подзадача"
    assert sub_templates[0].created_by_id == board_case["admin"].pk
    assert list(sub_templates[0].activity_areas.values_list("pk", flat=True)) == [
        board_case["area2"].pk
    ]
    assert sub_templates[1].created_by_id == board_case["admin"].pk

    # Удаление и редактирование inline-строки в Django Admin + редактирование материализованной подзадачи в админке
    change_url = reverse(
        "admin:workflow_requiredprojecttasktemplate_change", args=[created.pk]
    )
    change_resp = admin_client.post(
        change_url,
        data={
            "stage_set": board_case["stage_set"].pk,
            "stage": board_case["stage1"].pk,
            "title": "Шаблон из админки",
            "description": "Описание из админки",
            "position": 1,
            "is_active": "on",
            "activity_areas": [board_case["area1"].pk],
            "subtask_templates-TOTAL_FORMS": "2",
            "subtask_templates-INITIAL_FORMS": "2",
            "subtask_templates-MIN_NUM_FORMS": "0",
            "subtask_templates-MAX_NUM_FORMS": "1000",
            "subtask_templates-0-id": str(sub_templates[0].pk),
            "subtask_templates-0-task_template": str(created.pk),
            "subtask_templates-0-text": "Обновлённая подзадача",
            "subtask_templates-0-activity_areas": [board_case["area2"].pk],
            "subtask_templates-0-position": "1",
            "subtask_templates-0-is_active": "on",
            "subtask_templates-1-id": str(sub_templates[1].pk),
            "subtask_templates-1-task_template": str(created.pk),
            "subtask_templates-1-text": sub_templates[1].text,
            "subtask_templates-1-position": "2",
            "subtask_templates-1-is_active": "on",
            "subtask_templates-1-DELETE": "on",
        },
    )
    assert change_resp.status_code == 302
    assert list(created.subtask_templates.values_list("text", flat=True)) == [
        "Обновлённая подзадача"
    ]

    # Материализуем и проверяем, что админ может открыть/отредактировать конкретную подзадачу команды в ProjectTaskSubtaskAdmin
    _client_for(board_case["captain"]).get(_board_url(board_case["entry"].pk))
    mat_sub = ProjectTaskSubtask.objects.get(
        task__team_semester=board_case["entry"],
        required_template=sub_templates[0],
    )
    sub_change_url = reverse("admin:workflow_projecttasksubtask_change", args=[mat_sub.pk])
    sub_admin_resp = admin_client.post(
        sub_change_url,
        data={
            "task": str(mat_sub.task_id),
            "author": str(mat_sub.author_id),
            "required_template": str(sub_templates[0].pk),
            "is_required": "on",
            "text": "Правка через админку",
            "assignees": [],
            "activity_areas": [],
        },
    )
    assert sub_admin_resp.status_code == 302
    mat_sub.refresh_from_db()
    assert mat_sub.text == "Правка через админку"


def test_board_has_no_n_plus_one_and_does_not_fetch_description(board_case):
    entry = board_case["entry"]
    stage_set = board_case["stage_set"]
    stage1 = board_case["stage1"]
    stage2 = board_case["stage2"]
    client = _client_for(board_case["member"])
    url = _board_url(entry.pk)

    # Малый набор: 2 этапа, 2 задачи (1 обязательная, 1 обычная)
    RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage1,
        title="Обязательная 1",
        description="Тяжёлое описание шаблона " * 50,
        position=1,
    )
    t1 = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=2,
        created_by=board_case["member"],
        title="Обычная 1",
        description="Тяжёлое описание задачи " * 50,
        due_date=date(2026, 12, 20),
    )
    t1.assignees.add(board_case["member"])
    t1.activity_areas.add(board_case["area1"])
    ProjectTaskComment.objects.create(
        task=t1, author=board_case["member"], text="Комментарий"
    )
    ProjectTaskArtifact.objects.create(
        task=t1,
        author=board_case["member"],
        type=ProjectTaskArtifact.Type.LINK,
        title="Ссылка",
        external_url="https://example.com/1",
    )
    ProjectTaskSubtask.objects.create(
        task=t1,
        author=board_case["member"],
        text="Подзадача малой доски",
        is_completed=True,
    )

    # Прогреваем (материализуем обязательную задачу)
    assert client.get(url).status_code == 200

    with CaptureQueriesContext(connection) as small_ctx:
        small_resp = client.get(url)
    assert small_resp.status_code == 200
    small_sql = [q["sql"] for q in small_ctx.captured_queries]
    assert not any(
        sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
        for sql in small_sql
    )
    # Проверяем, что поле description задачи не выбирается в SELECT доски
    task_selects = [sql for sql in small_sql if "workflow_projecttask" in sql and "SELECT" in sql.upper()]
    assert task_selects
    assert all('"workflow_projecttask"."description"' not in sql for sql in task_selects)

    # Масштабируем: добавляем ещё 3 этапа, 5 шаблонов и 15 обычных задач с комментариями и артефактами
    extra_stages = [
        ProjectStage.objects.create(title=f"Этап {i}", description=f"Описание {i}")
        for i in range(3, 6)
    ]
    for idx, st in enumerate(extra_stages, start=30):
        stage_set.items.create(stage=st, position=idx)

    all_stages = [stage1, stage2, *extra_stages]
    for i in range(5):
        tpl = RequiredProjectTaskTemplate.objects.create(
            stage_set=stage_set,
            stage=all_stages[i % len(all_stages)],
            title=f"Доп. обязательная {i}",
            description="Большой текст " * 50,
            position=i + 2,
        )
        tpl.activity_areas.add(board_case["area1"], board_case["area2"])

    for i in range(15):
        task = ProjectTask.objects.create(
            team_semester=entry,
            stage=all_stages[i % len(all_stages)],
            status_id=(i % 5) + 1,
            created_by=board_case["captain"],
            title=f"Доп. обычная {i}",
            description="Очень длинное описание " * 50,
            due_date=date(2026, 12, 25),
        )
        task.assignees.add(board_case["member"], board_case["member2"])
        task.activity_areas.add(board_case["area1"], board_case["area2"])
        for c in range(3):
            ProjectTaskComment.objects.create(
                task=task, author=board_case["member"], text=f"Коммент {i}-{c}"
            )
        for a in range(2):
            ProjectTaskArtifact.objects.create(
                task=task,
                author=board_case["captain"],
                type=ProjectTaskArtifact.Type.LINK,
                title=f"Ссылка {i}-{a}",
                external_url=f"https://example.com/{i}/{a}",
            )
        for s in range(3):
            subtask = ProjectTaskSubtask.objects.create(
                task=task,
                author=board_case["captain"],
                text=f"Подзадача {i}-{s}",
                is_completed=(s % 2 == 0),
            )
            subtask.assignees.add(board_case["member"])
            subtask.activity_areas.add(board_case["area1"])

    # Прогреваем новые шаблоны (холодное досоздание идёт пакетом)
    with CaptureQueriesContext(connection) as cold_ctx:
        cold_resp = client.get(url)
    assert cold_resp.status_code == 200
    insert_queries = [
        q["sql"]
        for q in cold_ctx.captured_queries
        if q["sql"].lstrip().upper().startswith("INSERT")
    ]
    # 5 новых шаблонов + M2M связей вставляются пакетно (2 INSERT, а не 10+)
    assert len(insert_queries) <= 2

    # Тёплый запрос большой доски должен выполнить РОВНО столько же SQL-запросов, сколько малой
    with CaptureQueriesContext(connection) as large_ctx:
        large_resp = client.get(url)
    assert large_resp.status_code == 200
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)
    total_cards = sum(len(s["tasks"]) for s in large_resp.data["stages"])
    assert total_cards == 22


def test_board_and_task_detail_openapi_schema():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    board_path = "/api/workflow/team-semesters/{team_semester_id}/board/"
    task_path = "/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/"

    assert board_path in schema["paths"]
    assert "get" in schema["paths"][board_path]
    assert task_path in schema["paths"]
    assert "get" in schema["paths"][task_path]
    assert "patch" in schema["paths"][task_path]

    components = schema["components"]["schemas"]
    assert "ProjectBoard" in components
    assert "ProjectBoardStage" in components
    assert "ProjectBoardTask" in components
    board_task_props = components["ProjectBoardTask"]["properties"]
    assert "description" not in board_task_props
    assert "comments_count" in board_task_props
    assert "artifacts_count" in board_task_props
    assert "subtasks_count" in board_task_props
    assert "completed_subtasks_count" in board_task_props
    assert "isRequired" in board_task_props

    task_props = components["ProjectTask"]["properties"]
    assert task_props["created_by_id"].get("nullable") is True
    assert task_props["due_date"].get("nullable") is True


def test_board_materializes_required_subtasks_idempotently_and_preserves_snapshot(
    board_case,
):
    entry = board_case["entry"]
    stage1 = board_case["stage1"]
    stage_set = board_case["stage_set"]
    admin_user = board_case["admin"]

    tpl = RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage1,
        title="Задача с подзадачами",
        description="Описание",
        position=1,
    )
    sub_tpl1 = RequiredProjectTaskSubtaskTemplate.objects.create(
        task_template=tpl,
        text="Шаг 1",
        position=1,
        is_active=True,
        created_by=admin_user,
    )
    sub_tpl1.activity_areas.add(board_case["area1"])
    RequiredProjectTaskSubtaskTemplate.objects.create(
        task_template=tpl,
        text="Неактивный шаг",
        position=2,
        is_active=False,
        created_by=admin_user,
    )

    resp1 = _client_for(board_case["member"]).get(_board_url(entry.pk))
    assert resp1.status_code == 200
    task_card = resp1.data["stages"][0]["tasks"][0]
    assert task_card["subtasks_count"] == 1
    assert task_card["completed_subtasks_count"] == 0
    assert ProjectTaskEvent.objects.filter(task_id=task_card["id"]).count() == 0

    mat_sub1 = ProjectTaskSubtask.objects.get(task_id=task_card["id"])
    assert mat_sub1.is_required is True
    assert mat_sub1.is_completed is False
    assert mat_sub1.author_id == admin_user.pk
    assert list(mat_sub1.activity_areas.values_list("pk", flat=True)) == [
        board_case["area1"].pk
    ]

    # Изменяем и удаляем старый шаблон, добавляем новый активный
    sub_tpl1.text = "Переименованный в шаблоне"
    sub_tpl1.save(update_fields=["text"])
    sub_tpl1.delete()
    sub_tpl2 = RequiredProjectTaskSubtaskTemplate.objects.create(
        task_template=tpl,
        text="Шаг 2 (новый)",
        position=2,
        is_active=True,
        created_by=admin_user,
    )

    resp2 = _client_for(board_case["captain"]).get(_board_url(entry.pk))
    assert resp2.status_code == 200
    assert resp2.data["stages"][0]["tasks"][0]["subtasks_count"] == 2
    mat_sub1.refresh_from_db()
    assert mat_sub1.text == "Шаг 1"
    assert mat_sub1.is_required is True
    assert mat_sub1.required_template_id is None
    assert ProjectTaskSubtask.objects.filter(
        task_id=task_card["id"], required_template=sub_tpl2
    ).exists()

    # Проверка O(1) SQL-запросов на тёплой доске с обязательными подзадачами
    with CaptureQueriesContext(connection) as warm1:
        assert _client_for(board_case["member"]).get(_board_url(entry.pk)).status_code == 200
    assert not any(
        q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
        for q in warm1.captured_queries
    )

    # Добавляем ещё 5 обязательных подзадач и прогреваем
    for i in range(5):
        s = RequiredProjectTaskSubtaskTemplate.objects.create(
            task_template=tpl,
            text=f"Масштаб {i}",
            position=10 + i,
            created_by=admin_user,
        )
        s.activity_areas.add(board_case["area1"], board_case["area2"])
    assert _client_for(board_case["member"]).get(_board_url(entry.pk)).status_code == 200

    with CaptureQueriesContext(connection) as warm2:
        assert _client_for(board_case["member"]).get(_board_url(entry.pk)).status_code == 200
    assert len(warm2.captured_queries) == len(warm1.captured_queries)


def test_board_access_for_group_mentor_and_non_mentor_role(board_case):
    entry = board_case["entry"]
    study_group = board_case["study_group"]
    semester = board_case["semester"]
    url = _board_url(entry.pk)

    entry.mentors.clear()
    dept_role, _ = Role.objects.get_or_create(
        code="department_validator", defaults={"name": "Department Validator"}
    )
    student_role, _ = Role.objects.get_or_create(code="student", defaults={"name": "Student"})
    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})

    dept_mentor = User.objects.create(
        email="board-dept-mentor@example.com", first_name="Кафедра", role=dept_role
    )
    student_in_mentors = User.objects.create(
        email="board-stud-mentor@example.com", first_name="Студент", role=student_role
    )
    legacy_mentor = User.objects.create(
        email="board-leg-mentor@example.com", first_name="Легаси", role=mentor_role
    )

    study_group.mentor = legacy_mentor
    study_group.save(update_fields=["mentor"])
    sgs = StudyGroupSemester.objects.create(study_group=study_group, semester=semester)
    sgs.mentors.add(dept_mentor, student_in_mentors)

    assert _client_for(dept_mentor).get(url).status_code == 200
    assert _client_for(student_in_mentors).get(url).status_code == 403
    assert _client_for(legacy_mentor).get(url).status_code == 403

    sgs.delete()
    assert _client_for(dept_mentor).get(url).status_code == 403
    assert _client_for(legacy_mentor).get(url).status_code == 200
