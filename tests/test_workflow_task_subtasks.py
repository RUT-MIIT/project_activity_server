from datetime import date
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import connection, transaction
from django.db.models.query import QuerySet
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import Department, Role, Semester, User
from showcase.models import Institute, ProjectApplication
from teams.models import Direction, StudyGroup, StudyGroupSemester, Team, TeamSemester
from workflow.constants import SUBTASK_TEXT_MAX_LENGTH
from workflow.domain.exceptions import WorkflowValidationError
from workflow.dto.subtask import ProjectTaskSubtaskDTO
from workflow.models import (
    ActivityArea,
    ProjectStage,
    ProjectStageSet,
    ProjectTask,
    ProjectTaskComment,
    ProjectTaskEvent,
    ProjectTaskSubtask,
    RequiredProjectTaskSubtaskTemplate,
    RequiredProjectTaskTemplate,
    TaskStatus,
)
from workflow.repositories.comment_repository import WorkflowTaskCommentRepository
from workflow.repositories.subtask_repository import WorkflowTaskSubtaskRepository
from workflow.repositories.task_repository import WorkflowTaskRepository
from workflow.services.task_subtask_service import ProjectTaskSubtaskService
from workflow.task_access import (
    can_create_project_task_subtask,
    can_delete_project_task_subtask,
    can_edit_project_task_subtask,
    can_manage_project_task_subtasks,
    can_toggle_project_task_subtask,
    can_view_project_task_subtasks,
)
from workflow.task_history import (
    build_subtask_snapshot,
    record_task_subtask_creation,
    record_task_subtask_deletion,
    record_task_subtask_update,
)


@pytest.fixture
def subtasks_case():
    call_command("import_workflow_task_statuses")
    captain = User.objects.create(
        email="subtasks-captain@example.com",
        first_name="Анна",
        last_name="Смирнова",
    )
    author = User.objects.create(
        email="subtasks-author@example.com",
        first_name="Борис",
        last_name="Иванов",
    )
    assignee = User.objects.create(
        email="subtasks-assignee@example.com",
        first_name="Виктор",
        last_name="Кузнецов",
    )
    teammate = User.objects.create(
        email="subtasks-teammate@example.com",
        first_name="Глеб",
        last_name="Петров",
    )
    outsider = User.objects.create(
        email="subtasks-outsider@example.com",
        first_name="Дарья",
        last_name="Сидорова",
    )

    department = Department.objects.create(name="Институт подзадач", short_name="ИНП")
    other_department = Department.objects.create(
        name="Другой институт", short_name="ДРИ"
    )
    institute = Institute.objects.create(
        code="subt", name="Институт подзадач", position=1, department=department
    )
    direction = Direction.objects.create(
        code="subt", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="СУБ-101", direction=direction, institute=institute
    )

    semester = Semester.objects.create(code="subt-sem", name="Семестр", position=1)
    entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Subtasks Team", home_study_group=study_group),
        semester=semester,
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Subtasks Project"),
    )
    entry.members.create(user=author)
    entry.members.create(user=assignee)
    entry.members.create(user=teammate)

    other_entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Other Subtasks Team"),
        semester=semester,
        captain=outsider,
        project_application=ProjectApplication.objects.create(title="Other Project"),
    )

    mentor_role, _ = Role.objects.get_or_create(
        code="mentor", defaults={"name": "Mentor"}
    )
    mentor = User.objects.create(
        email="subtasks-mentor@example.com",
        first_name="Елена",
        last_name="Волкова",
        role=mentor_role,
    )
    entry.mentors.add(mentor)
    other_mentor = User.objects.create(
        email="subtasks-other-mentor@example.com",
        first_name="Игорь",
        last_name="Орлов",
        role=mentor_role,
    )

    validator_role, _ = Role.objects.get_or_create(
        code="institute_validator", defaults={"name": "Validator"}
    )
    validator = User.objects.create(
        email="subtasks-validator@example.com",
        first_name="Жанна",
        last_name="Соколова",
        role=validator_role,
        department=department,
    )
    other_validator = User.objects.create(
        email="subtasks-other-validator@example.com",
        first_name="Олег",
        last_name="Морозов",
        role=validator_role,
        department=other_department,
    )

    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})
    admin_user = User.objects.create(
        email="subtasks-admin@example.com",
        first_name="Админ",
        last_name="Порталов",
        role=admin_role,
    )

    cpds_role, _ = Role.objects.get_or_create(code="cpds", defaults={"name": "CPDS"})
    cpds_user = User.objects.create(
        email="subtasks-cpds@example.com",
        first_name="ЦПДС",
        last_name="Сотрудников",
        role=cpds_role,
    )

    stage = ProjectStage.objects.create(title="Этап 1", description="Описание")
    stage_set = ProjectStageSet.objects.create(title="Набор")
    stage_set.items.create(stage=stage, position=1)
    entry.project_stage_set = stage_set
    entry.save(update_fields=["project_stage_set"])

    area1 = ActivityArea.objects.create(id=1, title="Аналитика", description="Анализ")
    area2 = ActivityArea.objects.create(id=2, title="Разработка", description="Код")
    status_planned = TaskStatus.objects.get(id=1)

    regular_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status=status_planned,
        created_by=author,
        title="Основная задача",
        description="Описание",
        due_date=date(2026, 12, 20),
    )
    regular_task.assignees.add(assignee)
    regular_task.activity_areas.add(area1)

    required_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status=status_planned,
        created_by=None,
        title="Обязательная задача",
        description="Описание обязательной",
        due_date=date(2026, 12, 25),
        is_required=True,
    )
    required_task.activity_areas.add(area1)

    other_task = ProjectTask.objects.create(
        team_semester=other_entry,
        stage=stage,
        status=status_planned,
        created_by=outsider,
        title="Чужая задача",
        description="Описание чужой",
        due_date=date(2026, 12, 25),
    )

    return {
        "entry": entry,
        "other_entry": other_entry,
        "captain": captain,
        "author": author,
        "assignee": assignee,
        "teammate": teammate,
        "outsider": outsider,
        "mentor": mentor,
        "other_mentor": other_mentor,
        "validator": validator,
        "other_validator": other_validator,
        "admin": admin_user,
        "cpds": cpds_user,
        "stage": stage,
        "area1": area1,
        "area2": area2,
        "regular_task": regular_task,
        "required_task": required_task,
        "other_task": other_task,
    }


def _client_for(user: User | None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def _subtasks_url(team_semester_id: int, task_id: int) -> str:
    return reverse(
        "workflow:task-subtasks",
        kwargs={"team_semester_id": team_semester_id, "task_id": task_id},
    )


def _subtask_detail_url(team_semester_id: int, task_id: int, subtask_id: int) -> str:
    return reverse(
        "workflow:task-subtask-detail",
        kwargs={
            "team_semester_id": team_semester_id,
            "task_id": task_id,
            "subtask_id": subtask_id,
        },
    )


def _history_url(team_semester_id: int, task_id: int) -> str:
    return reverse(
        "workflow:task-history",
        kwargs={"team_semester_id": team_semester_id, "task_id": task_id},
    )


def _board_url(team_semester_id: int) -> str:
    return reverse("workflow:task-board", kwargs={"team_semester_id": team_semester_id})


def test_subtasks_view_access_control_and_404_context(subtasks_case):
    entry = subtasks_case["entry"]
    task = subtasks_case["regular_task"]
    url = _subtasks_url(entry.pk, task.pk)

    assert _client_for(None).get(url).status_code == 401
    for denied in ("outsider", "other_mentor", "other_validator"):
        assert _client_for(subtasks_case[denied]).get(url).status_code == 403, denied

    # Несовпадение команды и задачи, а также несуществующие ID -> 404
    assert (
        _client_for(subtasks_case["captain"])
        .get(_subtasks_url(subtasks_case["other_entry"].pk, task.pk))
        .status_code
        == 404
    )
    assert (
        _client_for(subtasks_case["captain"])
        .get(_subtasks_url(999999, task.pk))
        .status_code
        == 404
    )
    assert (
        _client_for(subtasks_case["captain"])
        .get(_subtasks_url(entry.pk, 999999))
        .status_code
        == 404
    )

    for allowed in ("captain", "author", "assignee", "teammate", "mentor", "validator", "admin", "cpds"):
        resp = _client_for(subtasks_case[allowed]).get(url)
        assert resp.status_code == 200, allowed
        assert resp.data == []

    # Исключённый из команды участник теряет доступ к просмотру
    entry.members.filter(user=subtasks_case["teammate"]).delete()
    assert _client_for(subtasks_case["teammate"]).get(url).status_code == 403
    assert can_view_project_task_subtasks(subtasks_case["teammate"], task) is False


def test_subtasks_write_permissions_regular_vs_required_and_subtask_assignee(subtasks_case):
    entry = subtasks_case["entry"]
    regular_task = subtasks_case["regular_task"]
    required_task = subtasks_case["required_task"]

    regular_url = _subtasks_url(entry.pk, regular_task.pk)
    required_url = _subtasks_url(entry.pk, required_task.pk)

    # Обычная задача: капитан, наставник, admin, cpds и исполнитель основной задачи (assignee) могут создавать/редактировать/удалять
    for role_key in ("captain", "mentor", "admin", "cpds", "assignee"):
        user = subtasks_case[role_key]
        assert can_manage_project_task_subtasks(user, regular_task) is True
        assert can_create_project_task_subtask(user, regular_task) is True
        assert can_edit_project_task_subtask(user, regular_task) is True
        assert can_delete_project_task_subtask(user, regular_task) is True

        create_resp = _client_for(user).post(
            regular_url, data={"text": f"Пункт от {role_key}"}, format="json"
        )
        assert create_resp.status_code == 201, role_key
        subtask_id = create_resp.data["id"]

        patch_resp = _client_for(user).patch(
            _subtask_detail_url(entry.pk, regular_task.pk, subtask_id),
            data={"isCompleted": True},
            format="json",
        )
        assert patch_resp.status_code == 200, role_key

        del_resp = _client_for(user).delete(
            _subtask_detail_url(entry.pk, regular_task.pk, subtask_id)
        )
        assert del_resp.status_code == 204, role_key

    # Обычная задача: автор основной задачи (не исполнитель), другой участник, валидатор и посторонний — 403
    seed = _client_for(subtasks_case["captain"]).post(
        regular_url,
        data={"text": "Базовая", "assignee_ids": [subtasks_case["teammate"].pk]},
        format="json",
    ).data
    seed_detail = _subtask_detail_url(entry.pk, regular_task.pk, seed["id"])
    seed_obj = ProjectTaskSubtask.objects.get(pk=seed["id"])

    for denied_key in ("author", "validator", "outsider"):
        user = subtasks_case[denied_key]
        assert can_manage_project_task_subtasks(user, regular_task) is False
        assert can_toggle_project_task_subtask(user, seed_obj) is False
        assert (
            _client_for(user)
            .post(regular_url, data={"text": "Нельзя"}, format="json")
            .status_code
            == 403
        )
        assert (
            _client_for(user)
            .patch(seed_detail, data={"isCompleted": True}, format="json")
            .status_code
            == 403
        )
        assert _client_for(user).delete(seed_detail).status_code == 403

    # Исполнитель только подзадачи (teammate) может переключать isCompleted, но не может менять другие поля, создавать или удалять
    assert can_manage_project_task_subtasks(subtasks_case["teammate"], regular_task) is False
    assert can_toggle_project_task_subtask(subtasks_case["teammate"], seed_obj) is True
    assert (
        _client_for(subtasks_case["teammate"])
        .post(regular_url, data={"text": "Нельзя"}, format="json")
        .status_code
        == 403
    )
    assert (
        _client_for(subtasks_case["teammate"])
        .patch(seed_detail, data={"text": "Переименование"}, format="json")
        .status_code
        == 403
    )
    assert (
        _client_for(subtasks_case["teammate"])
        .patch(
            seed_detail,
            data={"isCompleted": True, "text": "И текст"},
            format="json",
        )
        .status_code
        == 403
    )
    assert _client_for(subtasks_case["teammate"]).delete(seed_detail).status_code == 403
    toggle_ok = _client_for(subtasks_case["teammate"]).patch(
        seed_detail, data={"isCompleted": True}, format="json"
    )
    assert toggle_ok.status_code == 200
    assert toggle_ok.data["isCompleted"] is True
    assert toggle_ok.data["can_edit"] is False
    assert toggle_ok.data["can_delete"] is False
    assert toggle_ok.data["can_toggle_completed"] is True

    # Проверяем флаги can_edit/can_delete/can_toggle_completed в GET для разных ролей
    validator_list = _client_for(subtasks_case["validator"]).get(regular_url).data
    assert validator_list[0]["can_edit"] is False
    assert validator_list[0]["can_delete"] is False
    assert validator_list[0]["can_toggle_completed"] is False

    teammate_list = _client_for(subtasks_case["teammate"]).get(regular_url).data
    assert teammate_list[0]["can_edit"] is False
    assert teammate_list[0]["can_delete"] is False
    assert teammate_list[0]["can_toggle_completed"] is True

    mentor_list = _client_for(subtasks_case["mentor"]).get(regular_url).data
    assert mentor_list[0]["can_edit"] is True
    assert mentor_list[0]["can_delete"] is True
    assert mentor_list[0]["can_toggle_completed"] is True

    # Обязательная задача: рядовой участник без назначения (teammate) получает 403, капитан и наставник могут управлять
    assert (
        _client_for(subtasks_case["teammate"])
        .post(required_url, data={"text": "Нельзя"}, format="json")
        .status_code
        == 403
    )
    req_create = _client_for(subtasks_case["captain"]).post(
        required_url, data={"text": "Подзадача обязательной"}, format="json"
    )
    assert req_create.status_code == 201
    req_detail = _subtask_detail_url(entry.pk, required_task.pk, req_create.data["id"])
    assert (
        _client_for(subtasks_case["mentor"])
        .patch(req_detail, data={"isCompleted": True}, format="json")
        .status_code
        == 200
    )
    assert _client_for(subtasks_case["teammate"]).patch(req_detail, data={"isCompleted": False}, format="json").status_code == 403
    assert _client_for(subtasks_case["validator"]).delete(req_detail).status_code == 403
    assert _client_for(subtasks_case["mentor"]).delete(req_detail).status_code == 204

    # Исключённый из команды исполнитель основной задачи и исполнитель подзадачи теряют права
    entry.members.filter(
        user__in=[subtasks_case["assignee"], subtasks_case["teammate"]]
    ).delete()
    assert _client_for(subtasks_case["assignee"]).post(regular_url, data={"text": "После исключения"}, format="json").status_code == 403
    assert _client_for(subtasks_case["assignee"]).patch(seed_detail, data={"isCompleted": False}, format="json").status_code == 403
    assert _client_for(subtasks_case["assignee"]).delete(seed_detail).status_code == 403
    assert _client_for(subtasks_case["teammate"]).patch(seed_detail, data={"isCompleted": False}, format="json").status_code == 403

    # Неавторизованные запросы и чужая команда -> 401/404
    assert _client_for(None).post(regular_url, data={"text": "x"}, format="json").status_code == 401
    assert _client_for(None).patch(seed_detail, data={"isCompleted": True}, format="json").status_code == 401
    assert _client_for(None).delete(seed_detail).status_code == 401
    assert (
        _client_for(subtasks_case["captain"])
        .patch(
            _subtask_detail_url(entry.pk, required_task.pk, seed["id"]),
            data={"isCompleted": True},
            format="json",
        )
        .status_code
        == 404
    )
    assert (
        _client_for(subtasks_case["captain"])
        .delete(_subtask_detail_url(subtasks_case["other_entry"].pk, regular_task.pk, seed["id"]))
        .status_code
        == 404
    )


def test_subtask_creation_defaults_validation_and_author_snapshot(subtasks_case):
    entry = subtasks_case["entry"]
    task = subtasks_case["regular_task"]
    url = _subtasks_url(entry.pk, task.pk)
    client = _client_for(subtasks_case["assignee"])

    # Только текст (с пробелами по краям и попыткой передать isCompleted=True)
    resp1 = client.post(
        url,
        data={"text": "  Подготовить схему БД  ", "isCompleted": True},
        format="json",
    )
    assert resp1.status_code == 201
    assert resp1.data["task_id"] == task.pk
    assert resp1.data["text"] == "Подготовить схему БД"
    assert resp1.data["isCompleted"] is False
    assert resp1.data["completed_by"] is None
    assert resp1.data["completed_at"] is None
    assert resp1.data["assignee_ids"] == []
    assert resp1.data["activity_area_ids"] == []
    assert resp1.data["author"] == {
        "id": subtasks_case["assignee"].pk,
        "first_name": "Виктор",
        "last_name": "Кузнецов",
        "full_name": "Кузнецов Виктор",
    }
    assert resp1.data["created_at"]
    assert resp1.data["updated_at"] is None
    assert resp1.data["can_edit"] is True
    assert resp1.data["can_delete"] is True
    assert resp1.data["can_toggle_completed"] is True

    # Полный набор: капитан + участник в assignee_ids и несколько сфер деятельности
    resp2 = client.post(
        url,
        data={
            "text": "Проверить API",
            "assignee_ids": [subtasks_case["teammate"].pk, subtasks_case["captain"].pk],
            "activity_area_ids": [subtasks_case["area2"].pk, subtasks_case["area1"].pk],
        },
        format="json",
    )
    assert resp2.status_code == 201
    assert resp2.data["isCompleted"] is False
    assert resp2.data["assignee_ids"] == sorted(
        [subtasks_case["captain"].pk, subtasks_case["teammate"].pk]
    )
    assert resp2.data["activity_area_ids"] == [
        subtasks_case["area1"].pk,
        subtasks_case["area2"].pk,
    ]

    # Невалидные запросы -> 400 без создания подзадачи и событий истории
    events_before = ProjectTaskEvent.objects.filter(task=task).count()
    subtasks_before = ProjectTaskSubtask.objects.filter(task=task).count()

    invalid_payloads = [
        {},
        {"text": ""},
        {"text": "   "},
        {"text": None},
        {"text": "a" * (SUBTASK_TEXT_MAX_LENGTH + 1)},
        {"text": "Ок", "assignee_ids": [subtasks_case["outsider"].pk]},
        {"text": "Ок", "assignee_ids": [999999]},
        {"text": "Ок", "activity_area_ids": [999999]},
    ]
    for payload in invalid_payloads:
        bad = client.post(url, data=payload, format="json")
        assert bad.status_code == 400, payload

    assert ProjectTaskSubtask.objects.filter(task=task).count() == subtasks_before
    assert ProjectTaskEvent.objects.filter(task=task).count() == events_before

    # Прямой вызов сервиса на нестроковом text
    with pytest.raises(WorkflowValidationError):
        ProjectTaskSubtaskService()._normalize_text(123)


def test_subtasks_list_ordering_and_no_n_plus_one(subtasks_case):
    entry = subtasks_case["entry"]
    task = subtasks_case["regular_task"]
    url = _subtasks_url(entry.pk, task.pk)
    client = _client_for(subtasks_case["author"])

    for i in range(2):
        sub = ProjectTaskSubtask.objects.create(
            task=task,
            author=subtasks_case["author"],
            text=f"Малая {i}",
        )
        sub.assignees.add(subtasks_case["assignee"])
        sub.activity_areas.add(subtasks_case["area1"])

    with CaptureQueriesContext(connection) as small_ctx:
        small_resp = client.get(url)
    assert small_resp.status_code == 200
    assert [item["text"] for item in small_resp.data] == ["Малая 0", "Малая 1"]

    for i in range(20):
        sub = ProjectTaskSubtask.objects.create(
            task=task,
            author=subtasks_case["captain"],
            text=f"Большая {i}",
            is_completed=(i % 2 == 0),
        )
        sub.assignees.add(subtasks_case["captain"], subtasks_case["teammate"])
        sub.activity_areas.add(subtasks_case["area1"], subtasks_case["area2"])

    with CaptureQueriesContext(connection) as large_ctx:
        large_resp = client.get(url)
    assert large_resp.status_code == 200
    assert len(large_resp.data) == 22
    assert [item["id"] for item in large_resp.data] == sorted(
        item["id"] for item in large_resp.data
    )
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)


def test_subtask_partial_update_checkbox_idempotency_and_excluded_assignee(subtasks_case):
    entry = subtasks_case["entry"]
    task = subtasks_case["regular_task"]
    client = _client_for(subtasks_case["captain"])

    created = client.post(
        _subtasks_url(entry.pk, task.pk),
        data={
            "text": "Черновик",
            "assignee_ids": [subtasks_case["teammate"].pk],
            "activity_area_ids": [subtasks_case["area1"].pk],
        },
        format="json",
    ).data
    detail_url = _subtask_detail_url(entry.pk, task.pk, created["id"])

    # 1. Только чекбокс False -> True (заполняет completed_by и completed_at)
    r1 = client.patch(detail_url, data={"isCompleted": True}, format="json")
    assert r1.status_code == 200
    assert r1.data["isCompleted"] is True
    assert r1.data["completed_by"] == {
        "id": subtasks_case["captain"].pk,
        "first_name": "Анна",
        "last_name": "Смирнова",
        "full_name": "Смирнова Анна",
    }
    assert r1.data["completed_at"] is not None
    assert r1.data["text"] == "Черновик"
    assert r1.data["updated_at"] is not None
    first_updated_at = r1.data["updated_at"]
    first_completed_at = r1.data["completed_at"]

    # 2. Идемпотентные PATCH ({}, те же значения, другой порядок списков) -> без обновления updated_at/completed_at и истории
    events_count = ProjectTaskEvent.objects.filter(task=task).count()
    for idem_payload in (
        {},
        {"isCompleted": True},
        {"text": "  Черновик  "},
        {
            "assignee_ids": [subtasks_case["teammate"].pk],
            "activity_area_ids": [subtasks_case["area1"].pk],
        },
    ):
        idem_resp = client.patch(detail_url, data=idem_payload, format="json")
        assert idem_resp.status_code == 200, idem_payload
        assert idem_resp.data["updated_at"] == first_updated_at
        assert idem_resp.data["completed_at"] == first_completed_at
    assert ProjectTaskEvent.objects.filter(task=task).count() == events_count

    # 3. Раздельные обновления text, assignee_ids (сохраняют completed_by/completed_at) и обратный чекбокс True -> False (обнуляет)
    r2 = client.patch(detail_url, data={"text": "  Финальный текст  "}, format="json")
    assert r2.status_code == 200
    assert r2.data["text"] == "Финальный текст"
    assert r2.data["completed_by"]["id"] == subtasks_case["captain"].pk
    assert r2.data["completed_at"] == first_completed_at

    r3 = client.patch(
        detail_url,
        data={"assignee_ids": [subtasks_case["captain"].pk, subtasks_case["assignee"].pk]},
        format="json",
    )
    assert r3.status_code == 200
    assert r3.data["assignee_ids"] == sorted(
        [subtasks_case["captain"].pk, subtasks_case["assignee"].pk]
    )

    # Идемпотентный PATCH с другим порядком ID
    r3_idem = client.patch(
        detail_url,
        data={"assignee_ids": [subtasks_case["assignee"].pk, subtasks_case["captain"].pk]},
        format="json",
    )
    assert r3_idem.status_code == 200
    assert r3_idem.data["updated_at"] == r3.data["updated_at"]

    r4 = client.patch(
        detail_url,
        data={"activity_area_ids": [subtasks_case["area2"].pk], "isCompleted": False},
        format="json",
    )
    assert r4.status_code == 200
    assert r4.data["activity_area_ids"] == [subtasks_case["area2"].pk]
    assert r4.data["isCompleted"] is False
    assert r4.data["completed_by"] is None
    assert r4.data["completed_at"] is None

    # 4. Исключённый ранее исполнитель не мешает обновлению других полей без передачи assignee_ids
    entry.members.filter(user=subtasks_case["assignee"]).delete()
    r5 = client.patch(detail_url, data={"isCompleted": True}, format="json")
    assert r5.status_code == 200
    assert r5.data["isCompleted"] is True

    # Но попытка заново передать исключённого исполнителя отклоняется с 400
    bad_excluded = client.patch(
        detail_url,
        data={"assignee_ids": [subtasks_case["assignee"].pk]},
        format="json",
    )
    assert bad_excluded.status_code == 400

    # 5. Очистка assignee_ids=[] и activity_area_ids=[]
    r6 = client.patch(
        detail_url,
        data={"assignee_ids": [], "activity_area_ids": []},
        format="json",
    )
    assert r6.status_code == 200
    assert r6.data["assignee_ids"] == []
    assert r6.data["activity_area_ids"] == []

    # 6. Ошибки валидации при PATCH -> 400 без изменения БД
    for bad_payload in (
        {"text": ""},
        {"text": "   "},
        {"text": None},
        {"text": "b" * (SUBTASK_TEXT_MAX_LENGTH + 1)},
        {"isCompleted": None},
        {"assignee_ids": [subtasks_case["outsider"].pk]},
        {"activity_area_ids": [999999]},
    ):
        assert client.patch(detail_url, data=bad_payload, format="json").status_code == 400


def test_subtask_delete_history_atomicity_and_board_sync(subtasks_case):
    entry = subtasks_case["entry"]
    task = subtasks_case["regular_task"]
    client = _client_for(subtasks_case["captain"])
    list_url = _subtasks_url(entry.pk, task.pk)

    # Создаём две подзадачи
    sub1 = client.post(
        list_url,
        data={
            "text": "Первая подзадача",
            "assignee_ids": [subtasks_case["assignee"].pk],
            "activity_area_ids": [subtasks_case["area1"].pk],
        },
        format="json",
    ).data
    sub2 = client.post(
        list_url,
        data={"text": "Вторая подзадача"},
        format="json",
    ).data

    # Проверяем счётчики на доске после создания
    board1 = next(
        t
        for t in client.get(_board_url(entry.pk)).data["stages"][0]["tasks"]
        if t["id"] == task.pk
    )
    assert board1["subtasks_count"] == 2
    assert board1["completed_subtasks_count"] == 0

    # Переименовываем пользователя после создания, чтобы проверить сохранение снимка в старом событии
    subtasks_case["assignee"].first_name = "Виктор-Обновлённый"
    subtasks_case["assignee"].save(update_fields=["first_name"])

    # Редактируем первую подзадачу (отмечаем выполненной от имени исполнителя)
    detail1 = _subtask_detail_url(entry.pk, task.pk, sub1["id"])
    patch1 = _client_for(subtasks_case["assignee"]).patch(
        detail1,
        data={"text": "Первая обновлённая", "isCompleted": True},
        format="json",
    )
    assert patch1.status_code == 200
    assert patch1.data["completed_by"]["id"] == subtasks_case["assignee"].pk
    assert patch1.data["completed_at"] is not None

    # Проверяем счётчики на доске после выполнения одной из двух
    board2 = next(
        t
        for t in client.get(_board_url(entry.pk)).data["stages"][0]["tasks"]
        if t["id"] == task.pk
    )
    assert board2["subtasks_count"] == 2
    assert board2["completed_subtasks_count"] == 1

    # Удаляем первую подзадачу
    assert client.delete(detail1).status_code == 204
    assert client.delete(detail1).status_code == 404
    assert [item["id"] for item in client.get(list_url).data] == [sub2["id"]]

    # Счётчики на доске после удаления выполненной подзадачи
    board3 = next(
        t
        for t in client.get(_board_url(entry.pk)).data["stages"][0]["tasks"]
        if t["id"] == task.pk
    )
    assert board3["subtasks_count"] == 1
    assert board3["completed_subtasks_count"] == 0

    # Проверяем историю изменений основной задачи
    history = client.get(_history_url(entry.pk, task.pk)).json()["results"]
    kinds = [event["kind"] for event in history]
    assert kinds == [
        "subtask_deleted",
        "subtask_updated",
        "subtask_created",
        "subtask_created",
    ]

    created_sub1_event = history[3]
    assert created_sub1_event["changes"] == {
        "subtask": {
            "before": None,
            "after": {
                "id": sub1["id"],
                "text": "Первая подзадача",
                "isCompleted": False,
                "completed_by": None,
                "completed_at": None,
                "assignees": [{"id": subtasks_case["assignee"].pk, "name": "Кузнецов Виктор"}],
                "activity_areas": [{"id": subtasks_case["area1"].pk, "name": "Аналитика"}],
            },
        }
    }

    updated_sub1_event = history[1]
    assert updated_sub1_event["changes"]["subtask"]["before"]["text"] == "Первая подзадача"
    assert updated_sub1_event["changes"]["subtask"]["before"]["isCompleted"] is False
    assert updated_sub1_event["changes"]["subtask"]["before"]["completed_by"] is None
    assert updated_sub1_event["changes"]["subtask"]["before"]["completed_at"] is None
    assert updated_sub1_event["changes"]["subtask"]["after"]["text"] == "Первая обновлённая"
    assert updated_sub1_event["changes"]["subtask"]["after"]["isCompleted"] is True
    assert updated_sub1_event["changes"]["subtask"]["after"]["completed_by"] == {
        "id": subtasks_case["assignee"].pk,
        "name": "Кузнецов Виктор-Обновлённый",
    }
    assert updated_sub1_event["changes"]["subtask"]["after"]["completed_at"] == patch1.data["completed_at"]
    assert updated_sub1_event["changes"]["subtask"]["after"]["assignees"] == [
        {"id": subtasks_case["assignee"].pk, "name": "Кузнецов Виктор-Обновлённый"}
    ]

    deleted_sub1_event = history[0]
    assert deleted_sub1_event["changes"] == {
        "subtask": {
            "before": updated_sub1_event["changes"]["subtask"]["after"],
            "after": None,
        }
    }

    # Проверка атомарности при сбое записи истории для create / update / delete
    detail2 = _subtask_detail_url(entry.pk, task.pk, sub2["id"])
    with patch(
        "workflow.repositories.task_repository.ProjectTaskEvent.objects.create",
        side_effect=RuntimeError("boom"),
    ):
        with pytest.raises(RuntimeError):
            client.post(list_url, data={"text": "Откат создания"}, format="json")
        with pytest.raises(RuntimeError):
            client.patch(detail2, data={"text": "Откат правки", "isCompleted": True}, format="json")
        with pytest.raises(RuntimeError):
            client.delete(detail2)

    remaining = client.get(list_url).data
    assert len(remaining) == 1
    assert remaining[0]["id"] == sub2["id"]
    assert remaining[0]["text"] == "Вторая подзадача"
    assert remaining[0]["isCompleted"] is False
    assert remaining[0]["updated_at"] is None


def test_subtask_helpers_and_reexports(subtasks_case):
    task = subtasks_case["regular_task"]
    author = subtasks_case["author"]
    subtask = ProjectTaskSubtask.objects.create(
        task=task, author=author, text="Прямой тест"
    )
    dto = ProjectTaskSubtaskDTO(subtask, actor=author)
    assert dto.to_dict()["isCompleted"] is False

    before = build_subtask_snapshot(subtask)
    ev1 = record_task_subtask_creation(subtask, actor=author)
    ev2 = record_task_subtask_update(task, before=before, after=before, actor=author)
    ev3 = record_task_subtask_deletion(task, before=before, actor=author)
    assert [ev1.kind, ev2.kind, ev3.kind] == [
        "subtask_created",
        "subtask_updated",
        "subtask_deleted",
    ]


def test_subtasks_openapi_schema():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    list_path = "/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/subtasks/"
    detail_path = (
        "/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/subtasks/{subtask_id}/"
    )

    assert list_path in schema["paths"]
    assert set(schema["paths"][list_path]) >= {"get", "post"}
    assert detail_path in schema["paths"]
    assert set(schema["paths"][detail_path]) >= {"patch", "delete"}

    components = schema["components"]["schemas"]
    assert "ProjectTaskSubtask" in components
    subtask_props = components["ProjectTaskSubtask"]["properties"]
    assert set(subtask_props) == {
        "id",
        "task_id",
        "text",
        "isCompleted",
        "isRequired",
        "completed_by",
        "completed_at",
        "assignee_ids",
        "activity_area_ids",
        "author",
        "created_at",
        "updated_at",
        "can_edit",
        "can_delete",
        "can_toggle_completed",
    }

    board_props = components["ProjectBoardTask"]["properties"]
    assert "subtasks_count" in board_props
    assert "completed_subtasks_count" in board_props

    kind_schema = components["ProjectTaskEvent"]["properties"]["kind"]
    if "$ref" in kind_schema:
        kind_schema = components[kind_schema["$ref"].rsplit("/", 1)[-1]]
    event_kind_enum = set(kind_schema["enum"])
    assert {"subtask_created", "subtask_updated", "subtask_deleted"} <= event_kind_enum


def test_required_subtasks_materialization_permissions_sorting_and_status_independence(
    subtasks_case,
):
    entry = subtasks_case["entry"]
    stage = subtasks_case["stage"]
    stage_set = entry.project_stage_set
    admin_user = subtasks_case["admin"]

    tpl = RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage,
        title="Обязательная задача из шаблона",
        description="Описание",
        position=1,
    )
    sub_tpl2 = RequiredProjectTaskSubtaskTemplate.objects.create(
        task_template=tpl,
        text="Вторая по позиции",
        position=2,
        is_active=True,
        created_by=admin_user,
    )
    sub_tpl1 = RequiredProjectTaskSubtaskTemplate.objects.create(
        task_template=tpl,
        text="Первая по позиции",
        position=1,
        is_active=True,
        created_by=admin_user,
    )
    sub_tpl1.activity_areas.add(subtasks_case["area1"], subtasks_case["area2"])
    RequiredProjectTaskSubtaskTemplate.objects.create(
        task_template=tpl,
        text="Неактивная подзадача",
        position=3,
        is_active=False,
        created_by=admin_user,
    )

    task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status_id=1,
        created_by=None,
        required_template=tpl,
        title=tpl.title,
        description=tpl.description,
        is_required=True,
    )
    task.assignees.add(subtasks_case["assignee"])

    list_url = _subtasks_url(entry.pk, task.pk)

    # Создаём пользовательскую подзадачу заранее — она должна идти после обязательных
    user_sub = _client_for(subtasks_case["captain"]).post(
        list_url, data={"text": "Пользовательский пункт"}, format="json"
    )
    assert user_sub.status_code == 201
    assert user_sub.data["isRequired"] is False
    assert user_sub.data["can_edit"] is True
    assert user_sub.data["can_delete"] is True

    # Также добавляем обязательную подзадачу с удалённым шаблоном (уходит в конец обязательных по id)
    orphan_req_sub = ProjectTaskSubtask.objects.create(
        task=task,
        author=admin_user,
        text="Обязательная без шаблона",
        is_required=True,
        required_template=None,
    )

    # Первый GET .../subtasks/ материализует шаблоны без записи subtask_created в историю
    events_before = ProjectTaskEvent.objects.filter(
        task=task, kind=ProjectTaskEvent.Kind.SUBTASK_CREATED
    ).count()
    resp = _client_for(subtasks_case["captain"]).get(list_url)
    assert resp.status_code == 200
    assert (
        ProjectTaskEvent.objects.filter(
            task=task, kind=ProjectTaskEvent.Kind.SUBTASK_CREATED
        ).count()
        == events_before
    )

    assert [item["text"] for item in resp.data] == [
        "Первая по позиции",
        "Вторая по позиции",
        "Обязательная без шаблона",
        "Пользовательский пункт",
    ]
    req_first = resp.data[0]
    assert req_first["isRequired"] is True
    assert req_first["isCompleted"] is False
    assert req_first["author"]["id"] == admin_user.pk
    assert req_first["activity_area_ids"] == sorted(
        [subtasks_case["area1"].pk, subtasks_case["area2"].pk]
    )
    assert req_first["assignee_ids"] == []

    # Проверка прав и флагов на обязательной подзадаче для всех ролей
    for role_key in ("admin", "cpds", "mentor", "captain", "assignee"):
        role_list = _client_for(subtasks_case[role_key]).get(list_url).data
        assert role_list[0]["can_edit"] is False, role_key
        assert role_list[0]["can_delete"] is False, role_key
        assert role_list[0]["can_toggle_completed"] is True, role_key
        assert role_list[-1]["can_edit"] is True, role_key
        assert role_list[-1]["can_delete"] is True, role_key

    for denied_role in ("author", "teammate", "validator"):
        role_list = _client_for(subtasks_case[denied_role]).get(list_url).data
        assert role_list[0]["can_edit"] is False, denied_role
        assert role_list[0]["can_delete"] is False, denied_role
        assert role_list[0]["can_toggle_completed"] is False, denied_role

    req_detail = _subtask_detail_url(entry.pk, task.pk, req_first["id"])

    # Запрещено менять text, assignee_ids, activity_area_ids и удалять обязательную подзадачу даже admin/cpds/mentor/captain
    for role_key in ("admin", "cpds", "mentor", "captain", "assignee"):
        client = _client_for(subtasks_case[role_key])
        for forbidden_payload in (
            {"text": "Новый текст"},
            {"assignee_ids": [subtasks_case["assignee"].pk]},
            {"activity_area_ids": [subtasks_case["area1"].pk]},
            {"isCompleted": True, "text": "Вместе с текстом"},
        ):
            r = client.patch(req_detail, data=forbidden_payload, format="json")
            assert r.status_code == 403, (role_key, forbidden_payload)
        assert client.delete(req_detail).status_code == 403, role_key

    # Рядовой участник без назначения и валидатор не могут переключать чекбокс обязательной подзадачи
    for denied_role in ("author", "teammate", "validator", "outsider"):
        assert (
            _client_for(subtasks_case[denied_role])
            .patch(req_detail, data={"isCompleted": True}, format="json")
            .status_code
            == 403
        )

    # Уполномоченные роли могут переключать isCompleted, фиксируется история, и {} идемпотентен
    toggle_on = _client_for(subtasks_case["assignee"]).patch(
        req_detail, data={"isCompleted": True}, format="json"
    )
    assert toggle_on.status_code == 200
    assert toggle_on.data["isCompleted"] is True
    assert toggle_on.data["isRequired"] is True
    assert toggle_on.data["can_edit"] is False
    assert toggle_on.data["can_delete"] is False
    assert toggle_on.data["completed_by"]["id"] == subtasks_case["assignee"].pk

    idem = _client_for(subtasks_case["captain"]).patch(req_detail, data={}, format="json")
    assert idem.status_code == 200
    assert idem.data["updated_at"] == toggle_on.data["updated_at"]

    toggle_off = _client_for(subtasks_case["captain"]).patch(
        req_detail, data={"isCompleted": False}, format="json"
    )
    assert toggle_off.status_code == 200
    assert toggle_off.data["isCompleted"] is False
    assert toggle_off.data["completed_by"] is None

    assert (
        ProjectTaskEvent.objects.filter(
            task=task, kind=ProjectTaskEvent.Kind.SUBTASK_UPDATED
        ).count()
        == 2
    )

    # Обычную подзадачу в этой же обязательной задаче можно редактировать и удалять
    user_detail = _subtask_detail_url(entry.pk, task.pk, user_sub.data["id"])
    assert (
        _client_for(subtasks_case["captain"])
        .patch(user_detail, data={"text": "Обновлённый пункт"}, format="json")
        .status_code
        == 200
    )
    assert _client_for(subtasks_case["captain"]).delete(user_detail).status_code == 204

    # Невыполненные обязательные подзадачи не блокируют смену статуса основной задачи (в 3 и 4)
    task_url = reverse(
        "workflow:task-update",
        kwargs={"team_semester_id": entry.pk, "task_id": task.pk},
    )
    assert (
        _client_for(subtasks_case["captain"])
        .patch(task_url, data={"status_id": 3}, format="json")
        .status_code
        == 200
    )
    assert (
        _client_for(subtasks_case["mentor"])
        .patch(task_url, data={"status_id": 4}, format="json")
        .status_code
        == 200
    )

    # Проверка отсутствия N+1 при GET .../subtasks/ для задачи с обязательными подзадачами
    assert sub_tpl2.pk != orphan_req_sub.pk
    with CaptureQueriesContext(connection) as small_ctx:
        assert _client_for(subtasks_case["captain"]).get(list_url).status_code == 200
    for i in range(10):
        extra = RequiredProjectTaskSubtaskTemplate.objects.create(
            task_template=tpl,
            text=f"Доп {i}",
            position=10 + i,
            created_by=admin_user,
        )
        extra.activity_areas.add(subtasks_case["area1"])
    assert _client_for(subtasks_case["captain"]).get(list_url).status_code == 200
    with CaptureQueriesContext(connection) as large_ctx:
        assert _client_for(subtasks_case["captain"]).get(list_url).status_code == 200
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)


@pytest.mark.django_db
def test_workflow_select_for_update_with_select_related_uses_of_self(
    subtasks_case, monkeypatch
):
    entry = subtasks_case["entry"]
    task = subtasks_case["regular_task"]
    captain = subtasks_case["captain"]

    subtask = ProjectTaskSubtask.objects.create(
        task=task,
        author=captain,
        text="Проверить блокировку строки",
    )
    comment = ProjectTaskComment.objects.create(
        task=task,
        author=captain,
        text="Комментарий для проверки",
    )

    recorded_calls: list[tuple[type, object]] = []
    original_select_for_update = QuerySet.select_for_update

    def spy_select_for_update(self, *args, **kwargs):
        recorded_calls.append((self.model, kwargs.get("of")))
        return original_select_for_update(self, *args, **kwargs)

    monkeypatch.setattr(QuerySet, "select_for_update", spy_select_for_update)

    detail_url = _subtask_detail_url(entry.pk, task.pk, subtask.pk)
    resp = _client_for(captain).patch(
        detail_url,
        data={"isCompleted": True},
        format="json",
    )
    assert resp.status_code == 200
    assert resp.data["isCompleted"] is True

    # Проверяем, что queryset с nullable LEFT OUTER JOIN на required_template использует of=("self",)
    subtask_qs = (
        ProjectTaskSubtask.objects.select_for_update(of=("self",))
        .select_related("task", "task__team_semester", "author", "required_template")
        .filter(pk=subtask.pk, task_id=task.pk, task__team_semester_id=entry.pk)
    )
    assert subtask_qs.query.select_for_update is True
    assert subtask_qs.query.select_for_update_of == ("self",)

    with transaction.atomic():
        locked_subtask = WorkflowTaskSubtaskRepository().get_subtask_for_update(
            subtask_id=subtask.pk,
            task_id=task.pk,
            team_semester_id=entry.pk,
        )
        assert locked_subtask is not None
        assert locked_subtask.pk == subtask.pk

        locked_comment = WorkflowTaskCommentRepository().get_comment_for_update(
            comment_id=comment.pk,
            task_id=task.pk,
            team_semester_id=entry.pk,
        )
        assert locked_comment is not None
        assert locked_comment.pk == comment.pk

        locked_task = WorkflowTaskRepository().get_task_with_team_semester_for_update(
            task.pk, entry.pk
        )
        assert locked_task is not None
        assert locked_task.pk == task.pk

    target_models = {ProjectTaskSubtask, ProjectTaskComment, ProjectTask}
    model_calls = [
        (model, of_arg)
        for model, of_arg in recorded_calls
        if model in target_models
    ]
    assert {model for model, _ in model_calls} == target_models
    assert all(of_arg == ("self",) for _, of_arg in model_calls)


def test_subtasks_access_for_group_mentor_and_non_mentor_role(subtasks_case):
    entry = subtasks_case["entry"]
    task = subtasks_case["regular_task"]
    required_task = subtasks_case["required_task"]
    study_group = entry.team.home_study_group
    entry.mentors.clear()

    dept_role, _ = Role.objects.get_or_create(
        code="department_validator", defaults={"name": "Department Validator"}
    )
    student_role, _ = Role.objects.get_or_create(code="student", defaults={"name": "Student"})
    dept_mentor = User.objects.create(
        email="subtasks-dept-mentor@example.com", first_name="Кафедра", role=dept_role
    )
    student_in_mentors = User.objects.create(
        email="subtasks-stud-mentor@example.com", first_name="Студент", role=student_role
    )
    sgs = StudyGroupSemester.objects.create(
        study_group=study_group, semester=entry.semester
    )
    sgs.mentors.add(dept_mentor, student_in_mentors)

    list_url = _subtasks_url(entry.pk, task.pk)
    mentor_client = _client_for(dept_mentor)
    assert mentor_client.get(list_url).status_code == 200
    created = mentor_client.post(list_url, {"text": "Пункт наставника группы"}, format="json")
    assert created.status_code == 201
    sub_id = created.data["id"]

    detail_url = _subtask_detail_url(entry.pk, task.pk, sub_id)
    assert mentor_client.patch(detail_url, {"isCompleted": True}, format="json").status_code == 200
    assert mentor_client.delete(detail_url).status_code == 204

    req_sub = ProjectTaskSubtask.objects.create(
        task=required_task,
        author=subtasks_case["admin"],
        text="Обязательный пункт",
        is_required=True,
    )
    req_detail_url = _subtask_detail_url(entry.pk, required_task.pk, req_sub.pk)
    assert mentor_client.patch(req_detail_url, {"isCompleted": True}, format="json").status_code == 200

    # Студент в StudyGroupSemester.mentors без доступа к задаче получает 403
    student_client = _client_for(student_in_mentors)
    assert student_client.get(list_url).status_code == 403
    assert student_client.post(list_url, {"text": "Нельзя"}, format="json").status_code == 403
