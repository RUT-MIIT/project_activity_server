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
    DEFAULT_PROJECT_STAGE_SET_SETTING_CODE,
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
    StudyGroupSemester,
    Team,
    TeamSemester,
    TeamSemesterMember,
)
from workflow.models import (
    ProjectStage,
    ProjectStageSet,
    ProjectStageSetItem,
    ProjectTask,
    RequiredProjectTaskTemplate,
)


def _client_for(user: User | None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def _mentor_teams_url() -> str:
    return reverse("workflow:mentor-teams")


@pytest.fixture
def mentor_teams_env():
    call_command("import_workflow_task_statuses")

    student_role, _ = Role.objects.get_or_create(
        code="student", defaults={"name": "Student"}
    )
    mentor_role, _ = Role.objects.get_or_create(
        code="mentor", defaults={"name": "Mentor"}
    )

    department = Department.objects.create(name="Институт МТ", short_name="ИМТ")
    institute = Institute.objects.create(
        code="imt", name="Институт МТ", position=1, department=department
    )
    direction = Direction.objects.create(
        code="imt-dir", name="Направление МТ", level=Direction.Level.BAKALAVRIAT
    )

    stage1 = ProjectStage.objects.create(title="Этап 1", description="")
    stage2 = ProjectStage.objects.create(title="Этап 2", description="")
    outside_stage = ProjectStage.objects.create(title="Вненаборный этап", description="")
    stage_set = ProjectStageSet.objects.create(title="Базовый набор")
    ProjectStageSetItem.objects.create(stage_set=stage_set, stage=stage1, position=1)
    ProjectStageSetItem.objects.create(stage_set=stage_set, stage=stage2, position=2)

    sem_actual = Semester.objects.create(
        code="mt-actual",
        name="Актуальный семестр",
        position=1,
        default_project_stage_set=stage_set,
    )
    sem_next = Semester.objects.create(
        code="mt-next",
        name="Следующий семестр",
        position=2,
        default_project_stage_set=stage_set,
    )
    Settings.objects.update_or_create(
        code=ACTIVE_SEMESTER_SETTING_CODE, defaults={"value": sem_actual.code}
    )
    Settings.objects.update_or_create(
        code=NEXT_SEMESTER_SETTING_CODE, defaults={"value": sem_next.code}
    )

    mentor = User.objects.create(
        email="mt-mentor@example.com",
        first_name="Иван",
        last_name="Наставников",
        role=mentor_role,
    )
    other_mentor = User.objects.create(
        email="mt-other@example.com",
        first_name="Пётр",
        last_name="Чужой",
        role=mentor_role,
    )

    group_sgs = StudyGroup.objects.create(
        name="МТ-101", direction=direction, institute=institute, mentor=other_mentor
    )
    group_sgs_empty = StudyGroup.objects.create(
        name="МТ-102", direction=direction, institute=institute, mentor=mentor
    )
    group_legacy = StudyGroup.objects.create(
        name="МТ-103", direction=direction, institute=institute, mentor=mentor
    )
    group_captain = StudyGroup.objects.create(
        name="МТ-104", direction=direction, institute=institute
    )

    sgs = StudyGroupSemester.objects.create(study_group=group_sgs, semester=sem_actual)
    sgs.mentors.add(mentor)
    # Пустая запись StudyGroupSemester должна отключать fallback на StudyGroup.mentor
    StudyGroupSemester.objects.create(study_group=group_sgs_empty, semester=sem_actual)

    return {
        "student_role": student_role,
        "mentor_role": mentor_role,
        "mentor": mentor,
        "other_mentor": other_mentor,
        "sem_actual": sem_actual,
        "sem_next": sem_next,
        "stage1": stage1,
        "stage2": stage2,
        "outside_stage": outside_stage,
        "stage_set": stage_set,
        "group_sgs": group_sgs,
        "group_sgs_empty": group_sgs_empty,
        "group_legacy": group_legacy,
        "group_captain": group_captain,
    }


def test_mentor_teams_access_and_semester_validation(mentor_teams_env):
    url = _mentor_teams_url()
    student = User.objects.create(
        email="mt-student@example.com",
        first_name="Студент",
        role=mentor_teams_env["student_role"],
    )

    assert _client_for(None).get(url).status_code == 401
    assert _client_for(student).get(url).status_code == 403
    assert (
        _client_for(mentor_teams_env["mentor"])
        .get(url, {"semester_id": "bad"})
        .status_code
        == 400
    )

    empty_resp = _client_for(mentor_teams_env["other_mentor"]).get(url)
    assert empty_resp.status_code == 200
    assert empty_resp.data == []


def test_mentor_teams_mentorship_rules_study_group_and_semesters(mentor_teams_env):
    mentor = mentor_teams_env["mentor"]
    other_mentor = mentor_teams_env["other_mentor"]
    student_role = mentor_teams_env["student_role"]
    sem_actual = mentor_teams_env["sem_actual"]
    sem_next = mentor_teams_env["sem_next"]

    cap1 = User.objects.create(
        email="cap1@example.com",
        first_name="Капитан",
        last_name="Первый",
        role=student_role,
        study_group=mentor_teams_env["group_captain"],
    )
    mem1 = User.objects.create(
        email="mem1@example.com",
        first_name="Участник",
        last_name="Первый",
        role=student_role,
        study_group=mentor_teams_env["group_sgs"],
    )
    cap2 = User.objects.create(
        email="cap2@example.com",
        first_name="Капитан",
        last_name="Второй",
        role=student_role,
        study_group=None,
    )
    cap3 = User.objects.create(
        email="cap3@example.com",
        first_name="Капитан",
        last_name="Третий",
        role=student_role,
        study_group=mentor_teams_env["group_legacy"],
    )
    cap4 = User.objects.create(
        email="cap4@example.com",
        first_name="Капитан",
        last_name="Четвёртый",
        role=student_role,
        study_group=mentor_teams_env["group_sgs_empty"],
    )
    cap5 = User.objects.create(
        email="cap5@example.com",
        first_name="Капитан",
        last_name="Пятый",
        role=student_role,
        study_group=mentor_teams_env["group_captain"],
    )

    project1 = ProjectApplication.objects.create(
        title="Проект Альфа",
        application_kind="case",
        customer_type="external",
        case_description="Описание кейса",
    )

    # 1. Прямой M2M + групповой (проверяем отсутствие дублей и приоритет captain.study_group)
    ts_m2m_and_sgs = TeamSemester.objects.create(
        team=Team.objects.create(
            name="Команда Альфа", home_study_group=mentor_teams_env["group_sgs"]
        ),
        semester=sem_actual,
        captain=cap1,
        status=TeamSemester.Status.ASSEMBLED,
        project_application=project1,
    )
    ts_m2m_and_sgs.mentors.add(mentor)
    ts_m2m_and_sgs.members.create(
        user=cap1, semester=sem_actual, role=TeamSemesterMember.Role.LEADER
    )
    ts_m2m_and_sgs.members.create(
        user=mem1, semester=sem_actual, role=TeamSemesterMember.Role.MEMBER
    )

    # 2. Прямой FK mentor, без проекта, группа через фолбэк на home_study_group
    ts_fk_no_project = TeamSemester.objects.create(
        team=Team.objects.create(
            name="Команда Бета", home_study_group=mentor_teams_env["group_sgs"]
        ),
        semester=sem_actual,
        captain=cap2,
        mentor=mentor,
        status=TeamSemester.Status.FORMING,
    )
    ts_fk_no_project.members.create(
        user=cap2, semester=sem_actual, role=TeamSemesterMember.Role.LEADER
    )

    # 3. Legacy StudyGroup.mentor (когда StudyGroupSemester нет)
    ts_legacy = TeamSemester.objects.create(
        team=Team.objects.create(
            name="Команда Гамма", home_study_group=mentor_teams_env["group_legacy"]
        ),
        semester=sem_actual,
        captain=cap3,
    )
    ts_legacy.members.create(
        user=cap3, semester=sem_actual, role=TeamSemesterMember.Role.LEADER
    )

    # 4. Пустая StudyGroupSemester отключает legacy StudyGroup.mentor -> НЕ должна попасть
    TeamSemester.objects.create(
        team=Team.objects.create(
            name="Команда Дельта",
            home_study_group=mentor_teams_env["group_sgs_empty"],
        ),
        semester=sem_actual,
        captain=cap4,
    )

    # 5. Чужая команда другого наставника -> НЕ должна попасть
    TeamSemester.objects.create(
        team=Team.objects.create(name="Команда Чужая"),
        semester=sem_actual,
        captain=cap5,
        mentor=other_mentor,
    )

    # 6. Команда наставника в следующем семестре
    ts_next = TeamSemester.objects.create(
        team=Team.objects.create(name="Команда Следующая"),
        semester=sem_next,
        captain=cap1,
        mentor=mentor,
    )
    ts_next.members.create(
        user=cap1, semester=sem_next, role=TeamSemesterMember.Role.LEADER
    )

    client = _client_for(mentor)
    url = _mentor_teams_url()

    # По умолчанию semester_id=actual
    resp = client.get(url)
    assert resp.status_code == 200
    assert [item["id"] for item in resp.data] == [
        ts_m2m_and_sgs.pk,
        ts_fk_no_project.pk,
        ts_legacy.pk,
    ]

    first = resp.data[0]
    assert first["team_id"] == ts_m2m_and_sgs.team_id
    assert first["name"] == "Команда Альфа"
    assert first["status"] == TeamSemester.Status.ASSEMBLED
    assert first["has_project"] is True
    assert first["study_group"] == {
        "id": mentor_teams_env["group_captain"].pk,
        "name": mentor_teams_env["group_captain"].name,
    }
    assert first["project"] == {
        "id": project1.pk,
        "title": "Проект Альфа",
        "applicationKind": "case",
        "customerType": "external",
        "caseDescription": "Описание кейса",
    }
    assert [m["id"] for m in first["members"]] == [cap1.pk, mem1.pk]

    second = resp.data[1]
    assert second["has_project"] is False
    assert second["project"] is None
    assert second["study_group"] == {
        "id": mentor_teams_env["group_sgs"].pk,
        "name": mentor_teams_env["group_sgs"].name,
    }
    assert second["tasks_stats"] == {
        "total_tasks": 0,
        "completed_tasks": 0,
        "in_review_tasks": 0,
        "progress_percent": 0,
    }

    # Проверка фильтрации по next и числовому semester_id
    next_resp = client.get(url, {"semester_id": "next"})
    assert next_resp.status_code == 200
    assert [item["id"] for item in next_resp.data] == [ts_next.pk]
    assert next_resp.data[0]["study_group"] == {
        "id": mentor_teams_env["group_captain"].pk,
        "name": mentor_teams_env["group_captain"].name,
    }

    by_id_resp = client.get(url, {"semester_id": str(sem_next.pk)})
    assert by_id_resp.status_code == 200
    assert [item["id"] for item in by_id_resp.data] == [ts_next.pk]


def test_mentor_teams_stats_readonly_with_templates_and_review_counts(mentor_teams_env):
    mentor = mentor_teams_env["mentor"]
    student_role = mentor_teams_env["student_role"]
    sem_actual = mentor_teams_env["sem_actual"]
    stage1 = mentor_teams_env["stage1"]
    stage2 = mentor_teams_env["stage2"]
    outside_stage = mentor_teams_env["outside_stage"]
    stage_set = mentor_teams_env["stage_set"]

    # Сбросим default у семестра и проверим глобальный fallback через Settings
    sem_actual.default_project_stage_set = None
    sem_actual.save(update_fields=["default_project_stage_set"])
    Settings.objects.update_or_create(
        code=DEFAULT_PROJECT_STAGE_SET_SETTING_CODE,
        defaults={"value": str(stage_set.pk)},
    )

    captain = User.objects.create(
        email="mt-stats-cap@example.com",
        first_name="Капитан",
        role=student_role,
    )
    project = ProjectApplication.objects.create(title="Проект Статистики")
    ts = TeamSemester.objects.create(
        team=Team.objects.create(name="Команда Статистики"),
        semester=sem_actual,
        captain=captain,
        mentor=mentor,
        project_application=project,
    )

    tpl_materialized_done = RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage1,
        title="Обязательная выполненная",
        description="Опис",
        position=1,
    )
    tpl_materialized_archived = RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage1,
        title="Обязательная архивированная",
        description="Опис",
        position=2,
    )
    # Ещё НЕ материализованный активный шаблон — должен учтись в total_tasks без INSERT
    RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage2,
        title="Обязательная нематериализованная",
        description="Опис",
        position=3,
    )
    # Неактивный шаблон — не должен учитываться
    RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage2,
        title="Неактивный шаблон",
        description="Опис",
        position=4,
        is_active=False,
    )

    ProjectTask.objects.create(
        team_semester=ts,
        stage=stage1,
        status_id=4,
        required_template=tpl_materialized_done,
        is_required=True,
        title=tpl_materialized_done.title,
        description="Опис",
    )
    ProjectTask.objects.create(
        team_semester=ts,
        stage=stage1,
        status_id=5,
        required_template=tpl_materialized_archived,
        is_required=True,
        title=tpl_materialized_archived.title,
        description="Опис",
    )
    ProjectTask.objects.create(
        team_semester=ts,
        stage=stage1,
        status_id=3,
        title="На проверке в наборе",
        description="Опис",
        due_date=date(2026, 5, 1),
    )
    ProjectTask.objects.create(
        team_semester=ts,
        stage=outside_stage,
        status_id=3,
        title="На проверке вне набора",
        description="Опис",
    )
    ProjectTask.objects.create(
        team_semester=ts,
        stage=stage2,
        status_id=2,
        title="В работе",
        description="Опис",
    )

    client = _client_for(mentor)
    with CaptureQueriesContext(connection) as ctx:
        resp = client.get(_mentor_teams_url())

    assert resp.status_code == 200
    assert len(resp.data) == 1
    # total_tasks: done(1) + review_in_set(1) + in_progress(1) + unmaterialized(1) = 4
    # completed_tasks: 1
    # in_review_tasks: 2 (включая вненаборную в статусе 3)
    assert resp.data[0]["tasks_stats"] == {
        "total_tasks": 4,
        "completed_tasks": 1,
        "in_review_tasks": 2,
        "progress_percent": 25,
    }
    # Строго read-only и без выборки description
    for query in ctx.captured_queries:
        sql_upper = query["sql"].upper()
        assert not sql_upper.startswith(("INSERT", "UPDATE", "DELETE"))
        if "WORKFLOW_PROJECTTASK" in sql_upper:
            assert "DESCRIPTION" not in sql_upper


def test_mentor_teams_query_count_is_constant_without_n_plus_one(mentor_teams_env):
    mentor = mentor_teams_env["mentor"]
    student_role = mentor_teams_env["student_role"]
    sem_actual = mentor_teams_env["sem_actual"]
    stage1 = mentor_teams_env["stage1"]
    client = _client_for(mentor)

    def _create_team(idx: int, members_count: int, tasks_count: int) -> None:
        captain = User.objects.create(
            email=f"nq-cap-{idx}@example.com",
            first_name=f"Капитан{idx}",
            role=student_role,
            study_group=mentor_teams_env["group_captain"],
        )
        ts = TeamSemester.objects.create(
            team=Team.objects.create(name=f"Команда NQ {idx}"),
            semester=sem_actual,
            captain=captain,
            mentor=mentor,
            project_application=ProjectApplication.objects.create(
                title=f"Проект {idx}"
            ),
        )
        ts.members.create(
            user=captain, semester=sem_actual, role=TeamSemesterMember.Role.LEADER
        )
        for m in range(members_count):
            u = User.objects.create(
                email=f"nq-mem-{idx}-{m}@example.com",
                first_name=f"Участник{m}",
                role=student_role,
            )
            ts.members.create(
                user=u, semester=sem_actual, role=TeamSemesterMember.Role.MEMBER
            )
        for t in range(tasks_count):
            ProjectTask.objects.create(
                team_semester=ts,
                stage=stage1,
                status_id=3 if t % 2 == 0 else 4,
                title=f"Задача {idx}-{t}",
                description="Тяжёлое описание",
            )

    _create_team(0, members_count=1, tasks_count=1)
    with CaptureQueriesContext(connection) as small_ctx:
        small_resp = client.get(_mentor_teams_url())
    assert small_resp.status_code == 200
    assert len(small_resp.data) == 1

    for idx in range(1, 5):
        _create_team(idx, members_count=4, tasks_count=5)

    with CaptureQueriesContext(connection) as large_ctx:
        large_resp = client.get(_mentor_teams_url())
    assert large_resp.status_code == 200
    assert len(large_resp.data) == 5
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)


def test_mentor_teams_openapi_schema():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    path = "/api/workflow/mentor/teams/"

    assert path in schema["paths"]
    assert set(schema["paths"][path].keys()) == {"get"}

    components = schema["components"]["schemas"]
    assert "MentorTeamSummary" in components
    assert "MentorTeamTasksStats" in components
    assert set(components["MentorTeamSummary"]["properties"]) == {
        "id",
        "team_id",
        "name",
        "status",
        "has_project",
        "study_group",
        "project",
        "members",
        "tasks_stats",
    }
    assert set(components["MentorTeamTasksStats"]["properties"]) == {
        "total_tasks",
        "completed_tasks",
        "in_review_tasks",
        "progress_percent",
    }
