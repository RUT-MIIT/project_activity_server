from datetime import date

import pytest
from django.core.management import call_command
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import Department, Role, Semester, User
from showcase.models import Institute, ProjectApplication
from teams.models import Direction, StudyGroup, StudyGroupSemester, Team, TeamSemester
from workflow.models import ActivityArea, ProjectStage, ProjectStageSet, ProjectTask, TaskStatus
from workflow.task_access import can_create_project_task


@pytest.fixture
def participation():
    return TeamSemester.objects.create(
        team=Team.objects.create(name="Team"),
        semester=Semester.objects.create(code="task", name="Semester", position=1),
        captain=User.objects.create(email="task-captain@example.com"),
        project_application=ProjectApplication.objects.create(title="Project"),
    )


def test_task_relations_survive_project_and_set_changes(participation):
    user = participation.captain
    stage = ProjectStage.objects.create(title="Stage")
    status = TaskStatus.objects.create(pk=1, code="Запланировано")
    area = ActivityArea.objects.create(pk=1, title="Area")
    task = ProjectTask.objects.create(
        team_semester=participation, stage=stage, status=status, created_by=user,
        title="Task", description="Description", due_date=date(2025, 1, 1),
    )
    task.assignees.add(user)
    task.activity_areas.add(area)

    participation.project_application = ProjectApplication.objects.create(title="New project")
    participation.project_stage_set = ProjectStageSet.objects.create(title="Different set")
    participation.save()
    task.refresh_from_db()

    assert (task.team_semester, task.stage, task.status, task.created_by) == (
        participation, stage, status, user,
    )
    assert list(task.assignees.all()) == [user]
    assert list(task.activity_areas.all()) == [area]
    assert task.is_required is False


@pytest.mark.parametrize(
    "role_code,allowed",
    [("admin", True), ("cpds", True), ("student", False), ("mentor", False),
     ("institute_validator", False), ("department_validator", False)],
)
def test_unassigned_roles(participation, role_code, allowed):
    role, _ = Role.objects.get_or_create(code=role_code, defaults={"name": role_code})
    user = User.objects.create(email="outside@example.com", role=role)
    assert can_create_project_task(user, participation) is allowed


def test_task_access_within_team_scope(participation):
    assert can_create_project_task(participation.captain, participation) is True
    member = User.objects.create(email="member@example.com")
    participation.members.create(user=member)
    assert can_create_project_task(member, participation) is False

    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})
    mentor = User.objects.create(email="mentor@example.com", role=mentor_role)
    assert can_create_project_task(mentor, participation) is False
    participation.mentors.add(mentor)
    assert can_create_project_task(mentor, participation) is True

    department = Department.objects.create(name="Institute", short_name="Institute")
    institute = Institute.objects.create(code="task", name="Task Institute", position=1, department=department)
    direction = Direction.objects.create(code="task", name="Direction", level=Direction.Level.BAKALAVRIAT)
    participation.team.home_study_group = StudyGroup.objects.create(
        name="Group", direction=direction, institute=institute,
    )
    participation.team.save(update_fields=["home_study_group"])
    role, _ = Role.objects.get_or_create(code="institute_validator", defaults={"name": "Validator"})
    validator = User.objects.create(email="validator@example.com", role=role, department=department)
    assert can_create_project_task(validator, participation) is False


@pytest.fixture
def api_case(participation):
    call_command("import_workflow_task_statuses")
    stage = ProjectStage.objects.create(title="Stage")
    stage_set = ProjectStageSet.objects.create(title="Set")
    stage_set.items.create(stage=stage, position=1)
    participation.project_stage_set = stage_set
    participation.save(update_fields=["project_stage_set"])
    ActivityArea.objects.create(pk=1, title="Area")
    client = APIClient()
    client.force_authenticate(participation.captain)
    url = reverse("workflow:task-create", args=[participation.pk])
    return client, url, {
        "title": "Task", "description": "Description", "stage_id": stage.pk,
        "status_id": 1, "activity_area_ids": [1], "due_date": "2025-01-01",
    }


@pytest.mark.parametrize("status_id", [1, 2])
def test_api_creates_task(api_case, participation, status_id):
    client, url, payload = api_case
    payload["status_id"] = status_id
    if status_id != 1:
        payload["assignee_ids"] = [participation.captain_id]
    response = client.post(url, {**payload, "isRequired": True}, format="json")
    assert response.status_code == 201, response.data
    task = ProjectTask.objects.get(pk=response.data["id"])
    assert task.created_by_id == participation.captain_id
    assert response.data == {
        **payload, "id": task.pk, "team_semester_id": participation.pk,
        "created_by_id": participation.captain_id, "assignee_ids": payload.get("assignee_ids", []),
        "start_date": None, "isRequired": False,
    }


def test_api_creates_task_without_dates_and_allows_mentor(api_case, participation):
    client, url, payload = api_case
    payload_no_dates = {k: v for k, v in payload.items() if k != "due_date"}

    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})
    mentor = User.objects.create(email="create-mentor@example.com", role=mentor_role)
    participation.mentors.add(mentor)
    client.force_authenticate(mentor)

    resp_omitted = client.post(url, payload_no_dates, format="json")
    assert resp_omitted.status_code == 201, resp_omitted.data
    assert resp_omitted.data["start_date"] is None
    assert resp_omitted.data["due_date"] is None

    resp_null = client.post(url, {**payload_no_dates, "due_date": None}, format="json")
    assert resp_null.status_code == 201, resp_null.data
    assert resp_null.data["due_date"] is None

    # Рядовой участник не может создавать карточки
    member = User.objects.create(email="create-member@example.com")
    participation.members.create(user=member)
    client.force_authenticate(member)
    assert client.post(url, payload_no_dates, format="json").status_code == 403


@pytest.mark.parametrize(
    "changes,field",
    [
        ({"title": " "}, "title"),
        ({"description": None}, "description"),
        ({"description": " "}, "description"),
        ({"due_date": "2025-1-01"}, "due_date"),
        ({"due_date": "2025-02-30"}, "due_date"),
        ({"start_date": "2025-01-02"}, "due_date"),
        ({"stage_id": 999999}, "stage_id"),
        ({"activity_area_ids": []}, "activity_area_ids"),
        ({"activity_area_ids": [999999]}, "activity_area_ids"),
        ({"status_id": 3}, "status_id"),
        ({"status_id": 4}, "status_id"),
        ({"status_id": 5}, "status_id"),
        ({"status_id": 6}, "status_id"),
        ({"status_id": 2}, "assignee_ids"),
        ({"assignee_ids": [999999]}, "assignee_ids"),
    ],
)
def test_api_rejects_invalid_card_without_saving(api_case, participation, changes, field):
    client, url, payload = api_case
    if changes.get("status_id") in (3, 4, 5):
        changes = {**changes, "assignee_ids": [participation.captain_id]}
    response = client.post(url, {**payload, **changes}, format="json")
    assert response.status_code == 400
    assert field in response.data
    assert not ProjectTask.objects.exists()


def test_api_checks_access_and_enrollment(api_case, participation):
    client, url, payload = api_case
    outsider = User.objects.create(email="other@example.com")
    client.force_authenticate(outsider)
    assert client.post(url, payload, format="json").status_code == 403
    client.force_authenticate(participation.captain)
    participation.project_application = None
    participation.save(update_fields=["project_application"])
    assert client.post(url, payload, format="json").status_code == 400
    assert not ProjectTask.objects.exists()


def test_task_creation_openapi():
    schema = SchemaGenerator().get_schema(public=True)
    operation = schema["paths"]["/api/workflow/team-semesters/{team_semester_id}/tasks/"]["post"]
    components = schema["components"]["schemas"]
    request_ref = operation["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    request = components[request_ref.rsplit("/", 1)[-1]]
    assert set(request["required"]) == {
        "title", "description", "stage_id", "status_id", "activity_area_ids",
    }
    assert request["properties"]["due_date"]["format"] == "date"
    assert request["properties"]["start_date"]["format"] == "date"
    response_ref = operation["responses"]["201"]["content"]["application/json"]["schema"]["$ref"]
    response = components[response_ref.rsplit("/", 1)[-1]]
    assert response["properties"]["isRequired"]["type"] == "boolean"


def test_api_creates_task_for_group_mentor_and_non_mentor_role(api_case, participation):
    client, url, payload = api_case
    department = Department.objects.create(name="Институт создания", short_name="ИС")
    institute = Institute.objects.create(
        code="crt", name="Институт создания", position=1, department=department
    )
    direction = Direction.objects.create(
        code="crt", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="СРТ-101", direction=direction, institute=institute
    )
    participation.team.home_study_group = study_group
    participation.team.save(update_fields=["home_study_group"])

    dept_role, _ = Role.objects.get_or_create(
        code="department_validator", defaults={"name": "Department Validator"}
    )
    student_role, _ = Role.objects.get_or_create(code="student", defaults={"name": "Student"})
    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})

    dept_mentor = User.objects.create(
        email="create-dept-mentor@example.com", role=dept_role
    )
    student_in_mentors = User.objects.create(
        email="create-stud-mentor@example.com", role=student_role
    )
    legacy_mentor = User.objects.create(
        email="create-leg-mentor@example.com", role=mentor_role
    )

    study_group.mentor = legacy_mentor
    study_group.save(update_fields=["mentor"])
    sgs = StudyGroupSemester.objects.create(
        study_group=study_group, semester=participation.semester
    )
    sgs.mentors.add(dept_mentor, student_in_mentors)

    client.force_authenticate(dept_mentor)
    assert client.post(url, payload, format="json").status_code == 201

    client.force_authenticate(student_in_mentors)
    assert client.post(url, payload, format="json").status_code == 403

    client.force_authenticate(legacy_mentor)
    assert client.post(url, payload, format="json").status_code == 403

    sgs.delete()
    client.force_authenticate(legacy_mentor)
    assert client.post(url, payload, format="json").status_code == 201
