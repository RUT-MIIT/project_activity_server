from datetime import date

import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import (
    ACTIVE_SEMESTER_SETTING_CODE,
    NEXT_SEMESTER_SETTING_CODE,
    Department,
    Role,
    Semester,
    Settings,
    User,
)
from showcase.models import Institute, ProjectApplication
from teams.models import (
    Direction,
    StudyGroup,
    Team,
    TeamSemester,
    TeamSemesterMember,
)
from workflow.models import (
    ActivityArea,
    ProjectStage,
    ProjectStageSet,
    ProjectStageSetItem,
    ProjectTask,
    ProjectTaskArtifact,
    ProjectTaskComment,
    ProjectTaskSubtask,
    RequiredProjectTaskTemplate,
)


def _client_for(user: User | None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def _summary_url() -> str:
    return reverse("workflow:student-summary")


@pytest.fixture
def student_summary_env():
    call_command("import_workflow_task_statuses")

    student_role, _ = Role.objects.get_or_create(
        code="student", defaults={"name": "Student"}
    )
    mentor_role, _ = Role.objects.get_or_create(
        code="mentor", defaults={"name": "Mentor"}
    )
    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})

    department = Department.objects.create(name="Институт СС", short_name="ИСС")
    institute = Institute.objects.create(
        code="iss", name="Институт СС", position=1, department=department
    )
    direction = Direction.objects.create(
        code="iss-dir", name="Направление СС", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="СС-101", direction=direction, institute=institute
    )

    stage1 = ProjectStage.objects.create(title="Этап 1", description="")
    stage2 = ProjectStage.objects.create(title="Этап 2", description="")
    outside_stage = ProjectStage.objects.create(title="Вненаборный", description="")
    stage_set = ProjectStageSet.objects.create(title="Набор СС")
    ProjectStageSetItem.objects.create(stage_set=stage_set, stage=stage1, position=1)
    ProjectStageSetItem.objects.create(stage_set=stage_set, stage=stage2, position=2)

    sem_actual = Semester.objects.create(
        code="ss-actual",
        name="Актуальный",
        position=1,
        default_project_stage_set=stage_set,
    )
    sem_next = Semester.objects.create(
        code="ss-next",
        name="Следующий",
        position=2,
        default_project_stage_set=stage_set,
    )
    Settings.objects.update_or_create(
        code=ACTIVE_SEMESTER_SETTING_CODE, defaults={"value": sem_actual.code}
    )
    Settings.objects.update_or_create(
        code=NEXT_SEMESTER_SETTING_CODE, defaults={"value": sem_next.code}
    )

    student = User.objects.create(
        email="ss-student@example.com",
        first_name="Студент",
        last_name="Тестовый",
        role=student_role,
        study_group=study_group,
    )
    captain = User.objects.create(
        email="ss-captain@example.com",
        first_name="Капитан",
        last_name="Команды",
        role=student_role,
        study_group=study_group,
    )
    mentor = User.objects.create(
        email="ss-mentor@example.com",
        first_name="Наставник",
        role=mentor_role,
    )
    admin_user = User.objects.create(
        email="ss-admin@example.com",
        first_name="Админ",
        role=admin_role,
        is_staff=True,
    )
    area = ActivityArea.objects.create(id=1, title="Аналитика", description="")

    return {
        "student": student,
        "captain": captain,
        "mentor": mentor,
        "admin": admin_user,
        "sem_actual": sem_actual,
        "sem_next": sem_next,
        "stage1": stage1,
        "stage2": stage2,
        "outside_stage": outside_stage,
        "stage_set": stage_set,
        "study_group": study_group,
        "area": area,
    }


def test_student_summary_access_and_semester_validation(student_summary_env):
    url = _summary_url()
    assert _client_for(None).get(url).status_code == 401
    assert _client_for(student_summary_env["mentor"]).get(url).status_code == 403
    assert _client_for(student_summary_env["admin"]).get(url).status_code == 403
    assert (
        _client_for(student_summary_env["student"])
        .get(url, {"semester_id": "invalid"})
        .status_code
        == 400
    )


def test_student_summary_without_team_and_without_project(student_summary_env):
    student = student_summary_env["student"]
    captain = student_summary_env["captain"]
    sem_actual = student_summary_env["sem_actual"]
    client = _client_for(student)
    url = _summary_url()

    # Без команды в семестре -> 200 OK с team: null
    no_team_resp = client.get(url)
    assert no_team_resp.status_code == 200
    assert no_team_resp.data == {
        "semester": {
            "id": sem_actual.pk,
            "code": sem_actual.code,
            "name": sem_actual.name,
        },
        "team": None,
        "team_progress": {
            "total_tasks": 0,
            "completed_tasks": 0,
            "progress_percent": 0,
        },
        "my_progress": {
            "total_tasks": 0,
            "completed_tasks": 0,
            "progress_percent": 0,
        },
        "my_tasks": [],
    }

    # В команде без проекта -> 200 OK с team, has_project=False, нулевым прогрессом
    ts = TeamSemester.objects.create(
        team=Team.objects.create(
            name="Команда без проекта",
            home_study_group=student_summary_env["study_group"],
        ),
        semester=sem_actual,
        captain=captain,
        status=TeamSemester.Status.FORMING,
    )
    ts.members.create(
        user=captain, semester=sem_actual, role=TeamSemesterMember.Role.LEADER
    )
    ts.members.create(
        user=student, semester=sem_actual, role=TeamSemesterMember.Role.MEMBER
    )

    no_project_resp = client.get(url)
    assert no_project_resp.status_code == 200
    assert no_project_resp.data["team"]["id"] == ts.pk
    assert no_project_resp.data["team"]["is_captain"] is False
    assert no_project_resp.data["team"]["has_project"] is False
    assert no_project_resp.data["team"]["project"] is None
    assert [m["id"] for m in no_project_resp.data["team"]["members"]] == [
        captain.pk,
        student.pk,
    ]
    assert no_project_resp.data["team_progress"] == {
        "total_tasks": 0,
        "completed_tasks": 0,
        "progress_percent": 0,
    }
    assert no_project_resp.data["my_progress"] == {
        "total_tasks": 0,
        "completed_tasks": 0,
        "progress_percent": 0,
    }
    assert no_project_resp.data["my_tasks"] == []


def test_student_summary_progress_and_tasks_readonly(student_summary_env):
    student = student_summary_env["student"]
    captain = student_summary_env["captain"]
    sem_actual = student_summary_env["sem_actual"]
    sem_next = student_summary_env["sem_next"]
    stage1 = student_summary_env["stage1"]
    stage2 = student_summary_env["stage2"]
    outside_stage = student_summary_env["outside_stage"]
    stage_set = student_summary_env["stage_set"]

    project = ProjectApplication.objects.create(
        title="Проект Сводки",
        application_kind="case",
        customer_type="external",
        case_description="Кейс",
    )
    ts = TeamSemester.objects.create(
        team=Team.objects.create(
            name="Команда Сводки",
            home_study_group=student_summary_env["study_group"],
        ),
        semester=sem_actual,
        captain=captain,
        status=TeamSemester.Status.ASSEMBLED,
        project_application=project,
    )
    ts.members.create(
        user=captain, semester=sem_actual, role=TeamSemesterMember.Role.LEADER
    )
    ts.members.create(
        user=student, semester=sem_actual, role=TeamSemesterMember.Role.MEMBER
    )

    # Команда в следующем семестре для проверки ?semester_id=next
    ts_next = TeamSemester.objects.create(
        team=ts.team,
        semester=sem_next,
        captain=student,
        status=TeamSemester.Status.FORMING,
    )
    ts_next.members.create(
        user=student, semester=sem_next, role=TeamSemesterMember.Role.LEADER
    )

    # Нематериализованный активный обязательный шаблон — учтётся в team_progress без INSERT
    RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage1,
        title="Обязательная нематериализованная",
        description="Секрет",
        position=1,
    )

    # Мои задачи: 1) активная с ближ. сроком; 2) активная без срока; 3) выполненная
    my_done = ProjectTask.objects.create(
        team_semester=ts,
        stage=stage1,
        status_id=4,
        created_by=captain,
        title="Моя выполненная",
        description="Не отдавать",
        due_date=date(2026, 4, 1),
    )
    my_done.assignees.add(student)

    my_active_due = ProjectTask.objects.create(
        team_semester=ts,
        stage=stage1,
        status_id=2,
        created_by=captain,
        title="Моя активная со сроком",
        description="Не отдавать",
        due_date=date(2026, 5, 1),
    )
    my_active_due.assignees.add(student)
    my_active_due.activity_areas.add(student_summary_env["area"])
    ProjectTaskSubtask.objects.create(
        task=my_active_due,
        author=student,
        text="Подзадача студента",
        is_completed=False,
    )

    my_active_outside = ProjectTask.objects.create(
        team_semester=ts,
        stage=outside_stage,
        status_id=3,
        created_by=captain,
        title="Моя вненаборная",
        description="Не отдавать",
        is_required=True,
    )
    my_active_outside.assignees.add(student)

    # Автор student, но НЕ исполнитель -> не попадает в my_tasks и my_progress
    ProjectTask.objects.create(
        team_semester=ts,
        stage=stage2,
        status_id=2,
        created_by=student,
        title="Чужая задача",
        description="Не отдавать",
    )

    # Архивная задача с назначенным student -> не попадает никуда
    archived = ProjectTask.objects.create(
        team_semester=ts,
        stage=stage2,
        status_id=5,
        created_by=captain,
        title="Архивная",
        description="Не отдавать",
    )
    archived.assignees.add(student)

    client = _client_for(student)
    with CaptureQueriesContext(connection) as ctx:
        resp = client.get(_summary_url())

    assert resp.status_code == 200
    assert resp.data["team"]["is_captain"] is False
    assert resp.data["team"]["project"]["id"] == project.pk

    # team_progress (в рамках stage_set): my_done(4) + my_active_due(2) + чужая(2) + шаблон(1) = 4, done=1 -> 25%
    assert resp.data["team_progress"] == {
        "total_tasks": 4,
        "completed_tasks": 1,
        "progress_percent": 25,
    }
    # my_progress (неархивные задачи со student в assignees): 3, выполнено: 1 -> 33%
    assert resp.data["my_progress"] == {
        "total_tasks": 3,
        "completed_tasks": 1,
        "progress_percent": 33,
    }
    assert [t["title"] for t in resp.data["my_tasks"]] == [
        "Моя активная со сроком",
        "Моя вненаборная",
        "Моя выполненная",
    ]
    assert all("description" not in t for t in resp.data["my_tasks"])
    assert resp.data["my_tasks"][0]["subtasks"][0]["can_toggle_completed"] is True

    # Строго read-only, ничего не материализует и не читает description
    assert ProjectTask.objects.filter(team_semester=ts).count() == 5
    for query in ctx.captured_queries:
        sql_upper = query["sql"].upper()
        assert not sql_upper.startswith(("INSERT", "UPDATE", "DELETE"))
        if "WORKFLOW_PROJECTTASK" in sql_upper:
            assert "DESCRIPTION" not in sql_upper

    # Проверка ?semester_id=next (где студент — капитан)
    next_resp = client.get(_summary_url(), {"semester_id": "next"})
    assert next_resp.status_code == 200
    assert next_resp.data["team"]["id"] == ts_next.pk
    assert next_resp.data["team"]["is_captain"] is True


def test_student_summary_query_count_is_constant(student_summary_env):
    student = student_summary_env["student"]
    captain = student_summary_env["captain"]
    sem_actual = student_summary_env["sem_actual"]
    stage1 = student_summary_env["stage1"]
    project = ProjectApplication.objects.create(title="Проект NQ")
    ts = TeamSemester.objects.create(
        team=Team.objects.create(
            name="Команда NQ",
            home_study_group=student_summary_env["study_group"],
        ),
        semester=sem_actual,
        captain=captain,
        project_application=project,
    )
    ts.members.create(
        user=captain, semester=sem_actual, role=TeamSemesterMember.Role.LEADER
    )
    ts.members.create(
        user=student, semester=sem_actual, role=TeamSemesterMember.Role.MEMBER
    )

    t0 = ProjectTask.objects.create(
        team_semester=ts,
        stage=stage1,
        status_id=2,
        created_by=captain,
        title="Задача 0",
        description="Описание",
    )
    t0.assignees.add(student)
    ProjectTaskSubtask.objects.create(task=t0, author=student, text="Пункт 0")

    client = _client_for(student)
    with CaptureQueriesContext(connection) as small_ctx:
        small_resp = client.get(_summary_url())
    assert small_resp.status_code == 200
    assert len(small_resp.data["my_tasks"]) == 1

    for i in range(1, 10):
        task = ProjectTask.objects.create(
            team_semester=ts,
            stage=stage1,
            status_id=2,
            created_by=captain,
            title=f"Задача {i}",
            description=f"Описание {i}",
        )
        task.assignees.add(student)
        ProjectTaskComment.objects.create(task=task, author=student, text=f"Коммент {i}")
        ProjectTaskArtifact.objects.create(
            task=task,
            author=student,
            type=ProjectTaskArtifact.Type.LINK,
            title=f"Ссылка {i}",
            external_url=f"https://example.com/{i}",
        )
        ProjectTaskSubtask.objects.create(task=task, author=student, text=f"Пункт {i}")

    with CaptureQueriesContext(connection) as large_ctx:
        large_resp = client.get(_summary_url())
    assert large_resp.status_code == 200
    assert len(large_resp.data["my_tasks"]) == 10
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)


def test_student_summary_openapi_schema():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    path = "/api/workflow/student/summary/"

    assert path in schema["paths"]
    assert set(schema["paths"][path].keys()) == {"get"}

    components = schema["components"]["schemas"]
    assert "StudentWorkflowSummary" in components
    assert "StudentSummaryTeam" in components
    assert "StudentSummaryMyProgress" in components
    assert set(components["StudentWorkflowSummary"]["properties"]) == {
        "semester",
        "team",
        "team_progress",
        "my_progress",
        "my_tasks",
    }
