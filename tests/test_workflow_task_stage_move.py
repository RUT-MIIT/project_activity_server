from datetime import date
from unittest.mock import patch

import pytest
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
from workflow.task_access import can_move_project_task


@pytest.fixture
def move_case():
    captain = User.objects.create(email="move-captain@example.com", first_name="Анна")
    author = User.objects.create(email="move-author@example.com", first_name="Борис")
    assignee = User.objects.create(email="move-assignee@example.com", first_name="Виктор")
    teammate = User.objects.create(email="move-teammate@example.com", first_name="Глеб")
    outsider = User.objects.create(email="move-outsider@example.com", first_name="Дарья")

    entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Move Team"),
        semester=Semester.objects.create(code="move-sem", name="Semester", position=1),
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Move Project"),
    )
    entry.members.create(user=author)
    entry.members.create(user=assignee)
    entry.members.create(user=teammate)

    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})
    mentor = User.objects.create(email="move-mentor@example.com", first_name="Елена", role=mentor_role)
    entry.mentors.add(mentor)

    stage_from = ProjectStage.objects.create(title="Анализ")
    stage_to = ProjectStage.objects.create(title="Разработка")
    foreign_stage = ProjectStage.objects.create(title="Чужой этап")
    stage_set = ProjectStageSet.objects.create(title="Основной набор")
    stage_set.items.create(stage=stage_from, position=1)
    stage_set.items.create(stage=stage_to, position=2)
    entry.project_stage_set = stage_set
    entry.save(update_fields=["project_stage_set"])

    status = TaskStatus.objects.create(id=1, code="Запланировано")
    area = ActivityArea.objects.create(id=1, title="Аналитика")
    task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage_from,
        status=status,
        created_by=author,
        title="Задача для переноса",
        description="Описание задачи",
        due_date=date(2026, 12, 15),
        is_required=False,
    )
    task.assignees.add(assignee)
    task.activity_areas.add(area)

    return {
        "entry": entry,
        "captain": captain,
        "author": author,
        "assignee": assignee,
        "teammate": teammate,
        "mentor": mentor,
        "outsider": outsider,
        "stage_from": stage_from,
        "stage_to": stage_to,
        "foreign_stage": foreign_stage,
        "task": task,
    }


def test_can_move_project_task_permissions(move_case):
    task = move_case["task"]
    author = move_case["author"]
    assignee = move_case["assignee"]
    teammate = move_case["teammate"]
    captain = move_case["captain"]
    mentor = move_case["mentor"]
    outsider = move_case["outsider"]

    assert can_move_project_task(captain, task) is True
    assert can_move_project_task(mentor, task) is True
    assert can_move_project_task(author, task) is False
    assert can_move_project_task(assignee, task) is False
    assert can_move_project_task(teammate, task) is False
    assert can_move_project_task(outsider, task) is False

    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})
    admin_user = User.objects.create(email="move-admin@example.com", role=admin_role)
    assert can_move_project_task(admin_user, task) is True

    cpds_role, _ = Role.objects.get_or_create(code="cpds", defaults={"name": "CPDS"})
    cpds_user = User.objects.create(email="move-cpds@example.com", role=cpds_role)
    assert can_move_project_task(cpds_user, task) is True

    other_mentor = User.objects.create(email="move-other-mentor@example.com", role=mentor.role)
    assert can_move_project_task(other_mentor, task) is False


def test_api_moves_task_stage_and_records_history(move_case):
    entry = move_case["entry"]
    task = move_case["task"]
    captain = move_case["captain"]
    assignee = move_case["assignee"]
    stage_from = move_case["stage_from"]
    stage_to = move_case["stage_to"]

    client = APIClient()
    client.force_authenticate(captain)
    url = reverse("workflow:task-stage-move", args=[entry.pk, task.pk])

    response = client.patch(url, {"stage_id": stage_to.pk}, format="json")
    assert response.status_code == 200, response.data
    assert response.data == {
        "id": task.pk,
        "team_semester_id": entry.pk,
        "stage_id": stage_to.pk,
        "status_id": task.status_id,
        "created_by_id": task.created_by_id,
        "title": task.title,
        "description": task.description,
        "assignee_ids": [assignee.pk],
        "activity_area_ids": [1],
        "start_date": None,
        "due_date": "2026-12-15",
        "isRequired": False,
    }

    task.refresh_from_db()
    assert task.stage_id == stage_to.pk

    event = task.events.get()
    assert event.kind == "updated"
    assert event.actor == {"id": captain.pk, "name": "Анна"}
    assert event.changes == {
        "stage": {
            "before": {"id": stage_from.pk, "name": "Анализ"},
            "after": {"id": stage_to.pk, "name": "Разработка"},
        }
    }


def test_api_move_same_stage_is_idempotent(move_case):
    entry = move_case["entry"]
    task = move_case["task"]
    mentor = move_case["mentor"]
    stage_from = move_case["stage_from"]

    client = APIClient()
    client.force_authenticate(mentor)
    url = reverse("workflow:task-stage-move", args=[entry.pk, task.pk])

    response = client.patch(url, {"stage_id": stage_from.pk}, format="json")
    assert response.status_code == 200
    assert response.data["stage_id"] == stage_from.pk
    assert not task.events.exists()


def test_api_move_rejects_unauthorized_forbidden_and_not_found(move_case):
    entry = move_case["entry"]
    task = move_case["task"]
    author = move_case["author"]
    assignee = move_case["assignee"]
    teammate = move_case["teammate"]
    outsider = move_case["outsider"]
    stage_to = move_case["stage_to"]

    url = reverse("workflow:task-stage-move", args=[entry.pk, task.pk])
    client = APIClient()

    assert client.patch(url, {"stage_id": stage_to.pk}, format="json").status_code == 401

    for forbidden_user in (author, assignee, teammate, outsider):
        client.force_authenticate(forbidden_user)
        assert client.patch(url, {"stage_id": stage_to.pk}, format="json").status_code == 403

    client.force_authenticate(move_case["captain"])
    wrong_team_url = reverse("workflow:task-stage-move", args=[entry.pk + 99, task.pk])
    assert client.patch(wrong_team_url, {"stage_id": stage_to.pk}, format="json").status_code == 404

    wrong_task_url = reverse("workflow:task-stage-move", args=[entry.pk, task.pk + 99])
    assert client.patch(wrong_task_url, {"stage_id": stage_to.pk}, format="json").status_code == 404


def test_api_move_rejects_required_task_and_invalid_stage(move_case):
    entry = move_case["entry"]
    task = move_case["task"]
    captain = move_case["captain"]
    teammate = move_case["teammate"]
    stage_from = move_case["stage_from"]
    stage_to = move_case["stage_to"]
    foreign_stage = move_case["foreign_stage"]

    url = reverse("workflow:task-stage-move", args=[entry.pk, task.pk])
    client = APIClient()

    client.force_authenticate(captain)
    assert client.patch(url, {"stage_id": foreign_stage.pk}, format="json").status_code == 400
    assert client.patch(url, {"stage_id": 999999}, format="json").status_code == 400
    assert client.patch(url, {}, format="json").status_code == 400

    task.is_required = True
    task.save(update_fields=["is_required"])

    # Посторонний для карточки должен получить 403 до проверки is_required
    client.force_authenticate(teammate)
    assert client.patch(url, {"stage_id": stage_to.pk}, format="json").status_code == 403

    # Капитан/наставник обязательной карточки получает 400
    client.force_authenticate(captain)
    response = client.patch(url, {"stage_id": stage_to.pk}, format="json")
    assert response.status_code == 400
    assert "isRequired" in response.data

    task.refresh_from_db()
    assert task.stage_id == stage_from.pk
    assert not task.events.exists()


def test_api_move_rolls_back_on_history_failure(move_case):
    entry = move_case["entry"]
    task = move_case["task"]
    captain = move_case["captain"]
    stage_from = move_case["stage_from"]
    stage_to = move_case["stage_to"]

    client = APIClient()
    client.force_authenticate(captain)
    url = reverse("workflow:task-stage-move", args=[entry.pk, task.pk])

    with (
        patch("workflow.task_history.ProjectTaskEvent.objects.create", side_effect=RuntimeError),
        pytest.raises(RuntimeError),
    ):
        client.patch(url, {"stage_id": stage_to.pk}, format="json")

    task.refresh_from_db()
    assert task.stage_id == stage_from.pk
    assert not task.events.exists()


def test_task_stage_move_openapi():
    schema = SchemaGenerator().get_schema(public=True)
    path_item = schema["paths"][
        "/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/stage/"
    ]
    operation = path_item["patch"]
    request_ref = operation["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    response_ref = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    components = schema["components"]["schemas"]
    assert set(components[request_ref.rsplit("/", 1)[-1]]["properties"]) == {"stage_id"}
    assert "stage_id" in components[response_ref.rsplit("/", 1)[-1]]["properties"]


def test_api_moves_task_stage_for_group_mentor_and_non_mentor_role(move_case):
    entry = move_case["entry"]
    task = move_case["task"]
    stage_from = move_case["stage_from"]
    stage_to = move_case["stage_to"]

    department = Department.objects.create(name="Институт переноса", short_name="ИП")
    institute = Institute.objects.create(
        code="mv", name="Институт переноса", position=1, department=department
    )
    direction = Direction.objects.create(
        code="mv", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="МВ-101", direction=direction, institute=institute
    )
    entry.team.home_study_group = study_group
    entry.team.save(update_fields=["home_study_group"])
    entry.mentors.clear()

    customer_role, _ = Role.objects.get_or_create(
        code="customer", defaults={"name": "Customer"}
    )
    student_role, _ = Role.objects.get_or_create(code="student", defaults={"name": "Student"})
    customer_mentor = User.objects.create(
        email="move-customer-mentor@example.com", role=customer_role
    )
    student_in_mentors = User.objects.create(
        email="move-student-mentor@example.com", role=student_role
    )

    sgs = StudyGroupSemester.objects.create(
        study_group=study_group, semester=entry.semester
    )
    sgs.mentors.add(customer_mentor, student_in_mentors)

    url = reverse("workflow:task-stage-move", args=[entry.pk, task.pk])
    client = APIClient()

    client.force_authenticate(customer_mentor)
    res = client.patch(url, {"stage_id": stage_to.pk}, format="json")
    assert res.status_code == 200
    assert res.data["stage_id"] == stage_to.pk

    client.force_authenticate(student_in_mentors)
    assert client.patch(url, {"stage_id": stage_from.pk}, format="json").status_code == 403
