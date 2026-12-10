from datetime import date
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import Department, Role, Semester, User
from showcase.models import Institute, ProjectApplication
from teams.models import Direction, StudyGroup, StudyGroupSemester, Team, TeamSemester
from workflow.models import (
    ActivityArea,
    ProjectStage,
    ProjectStageSet,
    ProjectTask,
    TaskStatus,
)
from workflow.task_access import can_edit_project_task


@pytest.fixture
def edit_case():
    call_command("import_workflow_task_statuses")
    captain = User.objects.create(email="edit-captain@example.com", first_name="Анна")
    author = User.objects.create(email="edit-author@example.com", first_name="Борис")
    assignee = User.objects.create(email="edit-assignee@example.com", first_name="Виктор")
    teammate = User.objects.create(email="edit-teammate@example.com", first_name="Глеб")
    outsider = User.objects.create(email="edit-outsider@example.com", first_name="Дарья")

    department = Department.objects.create(name="Институт", short_name="ИНСТ")
    institute = Institute.objects.create(
        code="edit", name="Институт редактирования", position=1, department=department
    )
    direction = Direction.objects.create(
        code="edit", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="Группа", direction=direction, institute=institute
    )

    entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Edit Team", home_study_group=study_group),
        semester=Semester.objects.create(code="edit-sem", name="Semester", position=1),
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Edit Project"),
    )
    entry.members.create(user=author)
    entry.members.create(user=assignee)
    entry.members.create(user=teammate)

    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})
    mentor = User.objects.create(
        email="edit-mentor@example.com", first_name="Елена", role=mentor_role
    )
    entry.mentors.add(mentor)

    validator_role, _ = Role.objects.get_or_create(
        code="institute_validator", defaults={"name": "Validator"}
    )
    validator = User.objects.create(
        email="edit-validator@example.com",
        first_name="Жанна",
        role=validator_role,
        department=department,
    )

    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})
    admin_user = User.objects.create(
        email="edit-admin@example.com", first_name="Админ", role=admin_role
    )

    cpds_role, _ = Role.objects.get_or_create(code="cpds", defaults={"name": "CPDS"})
    cpds_user = User.objects.create(
        email="edit-cpds@example.com", first_name="ЦПДС", role=cpds_role
    )

    stage = ProjectStage.objects.create(title="Анализ")
    other_stage = ProjectStage.objects.create(title="Разработка")
    stage_set = ProjectStageSet.objects.create(title="План")
    stage_set.items.create(stage=stage, position=1)
    stage_set.items.create(stage=other_stage, position=2)
    entry.project_stage_set = stage_set
    entry.save(update_fields=["project_stage_set"])

    area1 = ActivityArea.objects.create(id=1, title="Аналитика")
    area2 = ActivityArea.objects.create(id=2, title="Разработка")
    planned_status = TaskStatus.objects.get(pk=1)

    task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status=planned_status,
        created_by=author,
        title="Исходная задача",
        description="Исходное описание",
        start_date=date(2026, 12, 1),
        due_date=date(2026, 12, 15),
        is_required=False,
    )
    task.assignees.add(assignee)
    task.activity_areas.add(area1)

    required_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status=planned_status,
        created_by=admin_user,
        title="Обязательная задача",
        description="Описание обязательной задачи",
        start_date=None,
        due_date=date(2026, 12, 20),
        is_required=True,
    )
    required_task.activity_areas.add(area1)

    return {
        "entry": entry,
        "captain": captain,
        "author": author,
        "assignee": assignee,
        "teammate": teammate,
        "outsider": outsider,
        "mentor": mentor,
        "validator": validator,
        "admin": admin_user,
        "cpds": cpds_user,
        "stage": stage,
        "other_stage": other_stage,
        "area1": area1,
        "area2": area2,
        "task": task,
        "required_task": required_task,
    }


def test_can_edit_project_task_permissions(edit_case):
    entry = edit_case["entry"]
    task = edit_case["task"]
    required_task = edit_case["required_task"]

    assert can_edit_project_task(edit_case["captain"], task) is True
    assert can_edit_project_task(edit_case["mentor"], task) is True
    assert can_edit_project_task(edit_case["admin"], task) is True
    assert can_edit_project_task(edit_case["cpds"], task) is True
    assert can_edit_project_task(edit_case["author"], task) is False
    assert can_edit_project_task(edit_case["assignee"], task) is False
    assert can_edit_project_task(edit_case["teammate"], task) is False
    assert can_edit_project_task(edit_case["validator"], task) is False
    assert can_edit_project_task(edit_case["outsider"], task) is False

    # Валидатор института не получает прав даже при добавлении в исполнители
    task.assignees.add(edit_case["validator"])
    assert can_edit_project_task(edit_case["validator"], task) is False

    # Для обязательной карточки права есть у капитана, закреплённого наставника, admin и ЦПДС
    assert can_edit_project_task(edit_case["captain"], required_task) is True
    assert can_edit_project_task(edit_case["mentor"], required_task) is True
    assert can_edit_project_task(edit_case["admin"], required_task) is True
    assert can_edit_project_task(edit_case["cpds"], required_task) is True
    assert can_edit_project_task(edit_case["teammate"], required_task) is False
    assert can_edit_project_task(edit_case["author"], required_task) is False
    assert can_edit_project_task(edit_case["validator"], required_task) is False
    assert can_edit_project_task(edit_case["outsider"], required_task) is False

    # Незакреплённый наставник не имеет доступа
    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})
    other_mentor = User.objects.create(email="edit-other-mentor@example.com", role=mentor_role)
    assert can_edit_project_task(other_mentor, task) is False

    # Смена капитана лишает прежнего капитана прав
    entry.captain = edit_case["teammate"]
    entry.save(update_fields=["captain"])
    assert can_edit_project_task(edit_case["captain"], task) is False
    assert can_edit_project_task(edit_case["captain"], required_task) is False


def test_api_updates_all_regular_card_fields_and_records_history(edit_case):
    entry = edit_case["entry"]
    task = edit_case["task"]
    captain = edit_case["captain"]
    author = edit_case["author"]
    assignee = edit_case["assignee"]
    teammate = edit_case["teammate"]

    client = APIClient()
    client.force_authenticate(captain)
    url = reverse("workflow:task-update", args=[entry.pk, task.pk])

    payload = {
        "title": "Обновлённая задача",
        "description": "Новое подробное описание",
        "status_id": 2,
        "assignee_ids": [author.pk, teammate.pk],
        "activity_area_ids": [1, 2],
        "start_date": "2026-12-03",
        "due_date": "2026-12-25",
        "stage_id": edit_case["other_stage"].pk,
        "isRequired": True,
    }
    response = client.patch(url, payload, format="json")
    assert response.status_code == 200, response.data
    assert response.data == {
        "id": task.pk,
        "team_semester_id": entry.pk,
        "stage_id": edit_case["stage"].pk,
        "status_id": 2,
        "created_by_id": author.pk,
        "title": "Обновлённая задача",
        "description": "Новое подробное описание",
        "assignee_ids": sorted([author.pk, teammate.pk]),
        "activity_area_ids": [1, 2],
        "start_date": "2026-12-03",
        "due_date": "2026-12-25",
        "isRequired": False,
    }

    task.refresh_from_db()
    assert task.stage_id == edit_case["stage"].pk
    assert task.is_required is False
    assert set(task.assignees.values_list("pk", flat=True)) == {author.pk, teammate.pk}
    assert assignee.pk not in set(task.assignees.values_list("pk", flat=True))
    assert list(task.activity_areas.values_list("pk", flat=True)) == [1, 2]

    event = task.events.get()
    assert event.kind == "updated"
    assert event.actor == {"id": captain.pk, "name": "Анна"}
    assert event.changes == {
        "title": {"before": "Исходная задача", "after": "Обновлённая задача"},
        "description": {
            "before": "Исходное описание",
            "after": "Новое подробное описание",
        },
        "status": {
            "before": {"id": 1, "name": "Запланирована"},
            "after": {"id": 2, "name": "В работе"},
        },
        "assignees": {
            "before": [{"id": assignee.pk, "name": "Виктор"}],
            "after": [
                {"id": author.pk, "name": "Борис"},
                {"id": teammate.pk, "name": "Глеб"},
            ],
        },
        "activity_areas": {
            "before": [{"id": 1, "name": "Аналитика"}],
            "after": [
                {"id": 1, "name": "Аналитика"},
                {"id": 2, "name": "Разработка"},
            ],
        },
        "start_date": {"before": "2026-12-01", "after": "2026-12-03"},
        "due_date": {"before": "2026-12-15", "after": "2026-12-25"},
    }


def test_api_partial_update_clear_dates_and_idempotency(edit_case):
    entry = edit_case["entry"]
    task = edit_case["task"]
    captain = edit_case["captain"]
    assignee = edit_case["assignee"]

    client = APIClient()
    client.force_authenticate(captain)
    url = reverse("workflow:task-update", args=[entry.pk, task.pk])

    response = client.patch(
        url, {"start_date": None, "due_date": None, "title": "Только имя"}, format="json"
    )
    assert response.status_code == 200
    assert response.data["start_date"] is None
    assert response.data["due_date"] is None
    assert response.data["title"] == "Только имя"
    assert response.data["description"] == "Исходное описание"
    assert response.data["assignee_ids"] == [assignee.pk]

    event = task.events.get()
    assert set(event.changes.keys()) == {"title", "start_date", "due_date"}

    # Повторное сохранение тех же значений и перестановка списков не создают новое событие
    response_same = client.patch(
        url,
        {
            "title": "Только имя",
            "start_date": None,
            "due_date": None,
            "assignee_ids": [assignee.pk],
            "activity_area_ids": [1],
        },
        format="json",
    )
    assert response_same.status_code == 200
    assert task.events.count() == 1

    response_empty = client.patch(url, {}, format="json")
    assert response_empty.status_code == 200
    assert task.events.count() == 1


def test_api_status_transitions_by_role_and_forbids_delete(edit_case):
    entry = edit_case["entry"]
    task = edit_case["task"]
    url = reverse("workflow:task-update", args=[entry.pk, task.pk])

    client = APIClient()

    # Капитан переводит между 1, 2, 3 и 5 («В архиве»), но не может поставить 4 («Выполнено»)
    client.force_authenticate(edit_case["captain"])
    assert client.patch(url, {"status_id": 2}, format="json").status_code == 200
    assert client.patch(url, {"status_id": 3}, format="json").status_code == 200
    assert client.patch(url, {"status_id": 5}, format="json").status_code == 200
    assert client.patch(url, {"title": "Уточнение в архиве"}, format="json").status_code == 200
    assert client.patch(url, {"status_id": 4}, format="json").status_code == 403
    assert client.patch(url, {"status_id": 1}, format="json").status_code == 200
    assert client.patch(url, {"status_id": 5}, format="json").status_code == 200
    assert client.patch(url, {"status_id": 2}, format="json").status_code == 200
    assert client.patch(url, {"status_id": 5}, format="json").status_code == 200
    assert client.patch(url, {"status_id": 3}, format="json").status_code == 200
    assert client.patch(url, {"status_id": 4}, format="json").status_code == 403
    task.refresh_from_db()
    assert task.status_id == 3

    # Наставник переводит 3 -> 4 («Выполнено»)
    client.force_authenticate(edit_case["mentor"])
    assert client.patch(url, {"status_id": 4}, format="json").status_code == 200

    # Капитан не может снять статус 4 («Выполнено») или перевести 4 -> 5, но может редактировать другие поля
    client.force_authenticate(edit_case["captain"])
    assert client.patch(url, {"status_id": 2}, format="json").status_code == 403
    assert client.patch(url, {"status_id": 5}, format="json").status_code == 403
    assert client.patch(url, {"title": "Уточнение", "status_id": 4}, format="json").status_code == 200

    # Наставник, admin и cpds могут возвращать задачу с 4 на доработку и переводить 4 <-> 5
    for role_user in (edit_case["mentor"], edit_case["admin"], edit_case["cpds"]):
        client.force_authenticate(role_user)
        assert client.patch(url, {"status_id": 2}, format="json").status_code == 200
        assert client.patch(url, {"status_id": 4}, format="json").status_code == 200
        assert client.patch(url, {"status_id": 5}, format="json").status_code == 200
        assert client.patch(url, {"status_id": 4}, format="json").status_code == 200

    # Метод PUT не предусмотрен
    client.force_authenticate(edit_case["admin"])
    assert client.put(url, {"title": "PUT"}, format="json").status_code == 405
    assert ProjectTask.objects.filter(pk=task.pk).exists()


def test_api_rejects_unauthenticated_forbidden_and_not_found(edit_case):
    entry = edit_case["entry"]
    task = edit_case["task"]
    url = reverse("workflow:task-update", args=[entry.pk, task.pk])

    client = APIClient()
    assert client.patch(url, {"title": "Новое"}, format="json").status_code == 401

    for forbidden in (
        edit_case["author"],
        edit_case["assignee"],
        edit_case["teammate"],
        edit_case["outsider"],
        edit_case["validator"],
    ):
        client.force_authenticate(forbidden)
        assert client.patch(url, {"title": "Новое"}, format="json").status_code == 403

    client.force_authenticate(edit_case["captain"])
    wrong_team_url = reverse("workflow:task-update", args=[entry.pk + 99, task.pk])
    assert client.patch(wrong_team_url, {"title": "Новое"}, format="json").status_code == 404

    wrong_task_url = reverse("workflow:task-update", args=[entry.pk, task.pk + 99])
    assert client.patch(wrong_task_url, {"title": "Новое"}, format="json").status_code == 404


@pytest.mark.parametrize("status_id", [2, 3, 4])
def test_api_forbids_non_planned_status_without_assignees(edit_case, status_id):
    entry = edit_case["entry"]
    task = edit_case["task"]
    mentor = edit_case["mentor"]
    url = reverse("workflow:task-update", args=[entry.pk, task.pk])

    client = APIClient()
    client.force_authenticate(mentor)

    # Сначала переводим в «Запланирована» без исполнителей
    assert (
        client.patch(url, {"status_id": 1, "assignee_ids": []}, format="json").status_code
        == 200
    )

    # Без исполнителей нельзя перевести в статус «В работе», «На проверке» или «Выполнено»
    response = client.patch(url, {"status_id": status_id}, format="json")
    assert response.status_code == 400
    assert "assignee_ids" in response.data

    # С назначением исполнителя можно
    ok_response = client.patch(
        url,
        {"status_id": status_id, "assignee_ids": [edit_case["captain"].pk]},
        format="json",
    )
    assert ok_response.status_code == 200

    # Нельзя удалить всех исполнителей, оставив статус отличным от «Запланирована»
    clear_response = client.patch(url, {"assignee_ids": []}, format="json")
    assert clear_response.status_code == 400
    assert "assignee_ids" in clear_response.data

    task.refresh_from_db()
    assert task.status_id == status_id
    assert list(task.assignees.values_list("pk", flat=True)) == [edit_case["captain"].pk]


def test_api_allows_archived_status_without_assignees(edit_case):
    entry = edit_case["entry"]
    task = edit_case["task"]
    url = reverse("workflow:task-update", args=[entry.pk, task.pk])

    client = APIClient()
    client.force_authenticate(edit_case["captain"])

    # Задача без исполнителей может переводиться между «Запланирована» (1) и «В архиве» (5)
    assert (
        client.patch(url, {"status_id": 1, "assignee_ids": []}, format="json").status_code
        == 200
    )
    archive_res = client.patch(url, {"status_id": 5}, format="json")
    assert archive_res.status_code == 200
    assert archive_res.data["status_id"] == 5
    assert archive_res.data["assignee_ids"] == []

    # Из архива без исполнителей нельзя перейти в 2/3/4, но можно вернуть в 1
    client.force_authenticate(edit_case["mentor"])
    for status_id in (2, 3, 4):
        err_res = client.patch(url, {"status_id": status_id}, format="json")
        assert err_res.status_code == 400
        assert "assignee_ids" in err_res.data

    client.force_authenticate(edit_case["captain"])
    assert client.patch(url, {"status_id": 1}, format="json").status_code == 200

    # Для задачи в архиве можно полностью очистить список исполнителей
    assert (
        client.patch(
            url,
            {"status_id": 5, "assignee_ids": [edit_case["captain"].pk]},
            format="json",
        ).status_code
        == 200
    )
    clear_res = client.patch(url, {"assignee_ids": []}, format="json")
    assert clear_res.status_code == 200
    assert clear_res.data["status_id"] == 5
    assert clear_res.data["assignee_ids"] == []


@pytest.mark.parametrize(
    "changes,field",
    [
        ({"title": ""}, "title"),
        ({"title": "   "}, "title"),
        ({"title": "x" * 256}, "title"),
        ({"description": None}, "description"),
        ({"description": "  "}, "description"),
        ({"due_date": "2026-12-1"}, "due_date"),
        ({"due_date": "2026-02-30"}, "due_date"),
        ({"due_date": "2026-11-30"}, "due_date"),
        ({"start_date": "2026-12-20"}, "due_date"),
        ({"start_date": "2026-1-01"}, "start_date"),
        ({"activity_area_ids": []}, "activity_area_ids"),
        ({"activity_area_ids": [999999]}, "activity_area_ids"),
        ({"status_id": 6}, "status_id"),
        ({"assignee_ids": [999999]}, "assignee_ids"),
    ],
)
def test_api_rejects_invalid_updates_without_saving(edit_case, changes, field):
    entry = edit_case["entry"]
    task = edit_case["task"]
    url = reverse("workflow:task-update", args=[entry.pk, task.pk])

    client = APIClient()
    client.force_authenticate(edit_case["captain"])

    # Используем также постороннего пользователя как неверного исполнителя
    if changes == {"assignee_ids": [999999]}:
        outsider_res = client.patch(
            url, {"assignee_ids": [edit_case["outsider"].pk]}, format="json"
        )
        assert outsider_res.status_code == 400
        assert "assignee_ids" in outsider_res.data

    response = client.patch(url, changes, format="json")
    assert response.status_code == 400
    assert field in response.data
    assert not task.events.exists()

    task.refresh_from_db()
    assert task.title == "Исходная задача"


def test_api_handles_removed_assignee_when_assignee_ids_omitted_or_cleaned(edit_case):
    entry = edit_case["entry"]
    task = edit_case["task"]
    assignee = edit_case["assignee"]
    teammate = edit_case["teammate"]
    url = reverse("workflow:task-update", args=[entry.pk, task.pk])

    entry.members.filter(user=assignee).delete()

    client = APIClient()
    client.force_authenticate(edit_case["captain"])

    # Редактирование других полей не падает из-за ранее назначенного и исключённого участника
    res_title = client.patch(url, {"title": "Новое имя"}, format="json")
    assert res_title.status_code == 200
    assert res_title.data["assignee_ids"] == [assignee.pk]

    # Сохранить исключённого участника при явном передавании assignee_ids нельзя
    res_keep = client.patch(
        url, {"assignee_ids": [assignee.pk, teammate.pk]}, format="json"
    )
    assert res_keep.status_code == 400
    assert "assignee_ids" in res_keep.data

    # Но можно заменить его на актуального участника команды
    res_clean = client.patch(url, {"assignee_ids": [teammate.pk]}, format="json")
    assert res_clean.status_code == 200
    assert res_clean.data["assignee_ids"] == [teammate.pk]


def test_api_required_task_allows_only_assignees_and_status_updates(edit_case):
    entry = edit_case["entry"]
    required_task = edit_case["required_task"]
    teammate = edit_case["teammate"]
    url = reverse("workflow:task-update", args=[entry.pk, required_task.pk])

    client = APIClient()

    # Проверка прав: рядовой участник или валидатор получает 403 до проверки isRequired
    client.force_authenticate(teammate)
    assert client.patch(url, {"assignee_ids": [teammate.pk]}, format="json").status_code == 403
    client.force_authenticate(edit_case["validator"])
    assert client.patch(url, {"title": "Взлом"}, format="json").status_code == 403

    client.force_authenticate(edit_case["captain"])

    # Попытка изменить без исполнителей статус на «В работе» запрещена
    assert client.patch(url, {"status_id": 2}, format="json").status_code == 400

    # Передача ТОЛЬКО запрещённых полей отклоняется с 400
    for forbidden_only in (
        {"title": "Другое имя"},
        {"description": "Другое описание"},
        {"start_date": "2026-12-05"},
        {"due_date": "2026-12-30"},
        {"activity_area_ids": [2]},
    ):
        res_forbidden = client.patch(url, forbidden_only, format="json")
        assert res_forbidden.status_code == 400
        assert "isRequired" in res_forbidden.data

    # Если переданы исполнители и/или статус (даже вместе со всей формой),
    # обновляются только assignee_ids и status_id, а остальные поля игнорируются
    res_allowed = client.patch(
        url,
        {
            "title": "Игнорируемое название",
            "description": "Игнорируемое описание",
            "start_date": "2026-12-05",
            "due_date": "2026-12-30",
            "activity_area_ids": [2],
            "assignee_ids": [teammate.pk],
            "status_id": 2,
        },
        format="json",
    )
    assert res_allowed.status_code == 200, res_allowed.data
    assert res_allowed.data == {
        "id": required_task.pk,
        "team_semester_id": entry.pk,
        "stage_id": edit_case["stage"].pk,
        "status_id": 2,
        "created_by_id": edit_case["admin"].pk,
        "title": "Обязательная задача",
        "description": "Описание обязательной задачи",
        "assignee_ids": [teammate.pk],
        "activity_area_ids": [1],
        "start_date": None,
        "due_date": "2026-12-20",
        "isRequired": True,
    }

    required_task.refresh_from_db()
    assert required_task.title == "Обязательная задача"
    assert required_task.description == "Описание обязательной задачи"
    assert required_task.start_date is None
    assert required_task.due_date == date(2026, 12, 20)
    assert list(required_task.activity_areas.values_list("pk", flat=True)) == [1]

    event = required_task.events.get()
    assert set(event.changes.keys()) == {"status", "assignees"}


def test_api_forbids_archiving_required_task(edit_case):
    entry = edit_case["entry"]
    required_task = edit_case["required_task"]
    teammate = edit_case["teammate"]
    url = reverse("workflow:task-update", args=[entry.pk, required_task.pk])

    client = APIClient()

    # Капитан не может перевести обязательную задачу из 1/2/3 в «В архиве» (5) -> 400
    client.force_authenticate(edit_case["captain"])
    res_cap = client.patch(url, {"status_id": 5}, format="json")
    assert res_cap.status_code == 400
    assert "status_id" in res_cap.data
    assert not required_task.events.exists()

    # Наставник, admin и ЦПДС также не могут перевести обязательную задачу в «В архиве» (5) -> 400
    for role_user in (edit_case["mentor"], edit_case["admin"], edit_case["cpds"]):
        client.force_authenticate(role_user)
        res_staff = client.patch(url, {"status_id": 5}, format="json")
        assert res_staff.status_code == 400
        assert "status_id" in res_staff.data

    # Переводим обязательную задачу в «Выполнено» (4):
    # капитан при попытке 4 -> 5 получает 403, а наставник/admin/ЦПДС — 400
    client.force_authenticate(edit_case["mentor"])
    assert (
        client.patch(
            url, {"status_id": 4, "assignee_ids": [teammate.pk]}, format="json"
        ).status_code
        == 200
    )

    client.force_authenticate(edit_case["captain"])
    assert client.patch(url, {"status_id": 5}, format="json").status_code == 403

    for role_user in (edit_case["mentor"], edit_case["admin"], edit_case["cpds"]):
        client.force_authenticate(role_user)
        res_done_archive = client.patch(url, {"status_id": 5}, format="json")
        assert res_done_archive.status_code == 400
        assert "status_id" in res_done_archive.data

    required_task.refresh_from_db()
    assert required_task.status_id == 4


def test_api_update_rolls_back_on_history_failure(edit_case):
    entry = edit_case["entry"]
    task = edit_case["task"]
    assignee = edit_case["assignee"]
    teammate = edit_case["teammate"]
    url = reverse("workflow:task-update", args=[entry.pk, task.pk])

    client = APIClient()
    client.force_authenticate(edit_case["captain"])

    with (
        patch("workflow.task_history.ProjectTaskEvent.objects.create", side_effect=RuntimeError),
        pytest.raises(RuntimeError),
    ):
        client.patch(
            url,
            {
                "title": "Не должно сохраниться",
                "assignee_ids": [teammate.pk],
                "activity_area_ids": [2],
            },
            format="json",
        )

    task.refresh_from_db()
    assert task.title == "Исходная задача"
    assert list(task.assignees.values_list("pk", flat=True)) == [assignee.pk]
    assert list(task.activity_areas.values_list("pk", flat=True)) == [1]
    assert not task.events.exists()


def test_task_edit_openapi():
    schema = SchemaGenerator().get_schema(public=True)
    path_item = schema["paths"][
        "/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/"
    ]
    assert set(path_item.keys()) == {"get", "patch", "delete"}
    operation = path_item["patch"]
    request_ref = operation["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    response_ref = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    components = schema["components"]["schemas"]
    request_schema = components[request_ref.rsplit("/", 1)[-1]]
    assert set(request_schema["properties"]) == {
        "title",
        "description",
        "status_id",
        "assignee_ids",
        "activity_area_ids",
        "start_date",
        "due_date",
    }
    assert not request_schema.get("required")
    status_schema = request_schema["properties"]["status_id"]
    if "$ref" in status_schema:
        status_schema = components[status_schema["$ref"].rsplit("/", 1)[-1]]
    assert status_schema["enum"] == [1, 2, 3, 4, 5]
    response_schema = components[response_ref.rsplit("/", 1)[-1]]
    assert response_schema["properties"]["isRequired"]["type"] == "boolean"


def test_group_mentor_and_non_mentor_roles_can_edit_tasks_and_done_status(edit_case):
    entry = edit_case["entry"]
    task = edit_case["task"]
    required_task = edit_case["required_task"]
    assignee = edit_case["assignee"]
    direct_mentor = edit_case["mentor"]
    validator = edit_case["validator"]
    study_group = entry.team.home_study_group
    semester = entry.semester

    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})
    dept_val_role, _ = Role.objects.get_or_create(
        code="department_validator", defaults={"name": "Department Validator"}
    )
    customer_role, _ = Role.objects.get_or_create(
        code="customer", defaults={"name": "Customer"}
    )
    student_role, _ = Role.objects.get_or_create(code="student", defaults={"name": "Student"})

    group_mentor = User.objects.create(
        email="edit-group-mentor@example.com", first_name="Групповой", role=mentor_role
    )
    dept_validator_mentor = User.objects.create(
        email="edit-dept-mentor@example.com", first_name="Кафедра", role=dept_val_role
    )
    customer_mentor = User.objects.create(
        email="edit-cust-mentor@example.com", first_name="Заказчик", role=customer_role
    )
    legacy_group_mentor = User.objects.create(
        email="edit-legacy-group-mentor@example.com", first_name="Легаси", role=mentor_role
    )
    student_in_mentors = User.objects.create(
        email="edit-student-mentor@example.com", first_name="Студент", role=student_role
    )
    unassigned_validator = User.objects.create(
        email="edit-other-validator@example.com",
        first_name="Неназначенный",
        role=validator.role,
        department=validator.department,
    )

    study_group.mentor = legacy_group_mentor
    study_group.save(update_fields=["mentor"])
    sgs = StudyGroupSemester.objects.create(study_group=study_group, semester=semester)
    sgs.mentors.add(group_mentor, validator, dept_validator_mentor, customer_mentor, student_in_mentors)

    task_url = reverse("workflow:task-update", args=[entry.pk, task.pk])
    req_url = reverse("workflow:task-update", args=[entry.pk, required_task.pk])
    client = APIClient()

    # Объединение (OR): при наличии direct_mentor и group_mentor оба могут редактировать и ставить статус 4
    for actor_user, new_title in (
        (direct_mentor, "Правка прямого наставника"),
        (group_mentor, "Правка группового наставника"),
        (validator, "Правка валидатора-наставника"),
        (dept_validator_mentor, "Правка от кафедры-наставника"),
        (customer_mentor, "Правка заказчика-наставника"),
    ):
        client.force_authenticate(actor_user)
        res = client.patch(task_url, {"title": new_title, "status_id": 4}, format="json")
        assert res.status_code == 200, actor_user.email
        assert res.data["title"] == new_title
        assert res.data["status_id"] == 4
        res_back = client.patch(task_url, {"status_id": 2}, format="json")
        assert res_back.status_code == 200, actor_user.email

    # Очищаем прямых наставников команды — наставники группы сохраняют права на обычные и обязательные задачи
    entry.mentors.clear()
    entry.mentor = None
    entry.save(update_fields=["mentor"])

    client.force_authenticate(group_mentor)
    assert client.patch(task_url, {"status_id": 4}, format="json").status_code == 200
    assert (
        client.patch(
            req_url, {"assignee_ids": [assignee.pk], "status_id": 4}, format="json"
        ).status_code
        == 200
    )

    # Неназначенный institute_validator того же института по-прежнему получает 403
    client.force_authenticate(unassigned_validator)
    assert client.patch(task_url, {"status_id": 2}, format="json").status_code == 403

    # Студент в StudyGroupSemester.mentors не получает прав наставника
    client.force_authenticate(student_in_mentors)
    assert client.patch(task_url, {"status_id": 2}, format="json").status_code == 403

    # При наличии StudyGroupSemester legacy StudyGroup.mentor не получает прав (403)
    client.force_authenticate(legacy_group_mentor)
    assert client.patch(task_url, {"status_id": 2}, format="json").status_code == 403

    # После удаления StudyGroupSemester срабатывает fallback на legacy StudyGroup.mentor
    sgs.delete()
    client.force_authenticate(group_mentor)
    assert client.patch(task_url, {"status_id": 2}, format="json").status_code == 403
    client.force_authenticate(legacy_group_mentor)
    assert client.patch(task_url, {"status_id": 2}, format="json").status_code == 200
