from datetime import date
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import connection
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
from teams.models import (
    Direction,
    StudyGroup,
    StudyGroupSemester,
    Team,
    TeamSemester,
)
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
def dashboard_case():
    call_command("import_workflow_task_statuses")

    captain = User.objects.create(
        email="dash-captain@example.com", first_name="Анна", last_name="Капитанова"
    )
    member = User.objects.create(
        email="dash-member@example.com", first_name="Борис", last_name="Участников"
    )
    member2 = User.objects.create(
        email="dash-member2@example.com", first_name="Виктор", last_name="Второй"
    )
    outsider = User.objects.create(
        email="dash-outsider@example.com", first_name="Глеб", last_name="Посторонний"
    )

    department = Department.objects.create(name="Институт дашборда", short_name="ИНДШ")
    other_department = Department.objects.create(
        name="Чужой институт дашборда", short_name="ЧИД"
    )
    institute = Institute.objects.create(
        code="dsh", name="Институт дашборда", position=1, department=department
    )
    Institute.objects.create(
        code="odsh",
        name="Чужой институт дашборда",
        position=2,
        department=other_department,
    )
    direction = Direction.objects.create(
        code="dsh", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="ДШ-101", direction=direction, institute=institute
    )

    semester = Semester.objects.create(code="dsh-sem", name="Семестр", position=1)
    team = Team.objects.create(name="Dashboard Team", home_study_group=study_group)
    entry = TeamSemester.objects.create(
        team=team,
        semester=semester,
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Dashboard Project"),
    )
    entry.members.create(user=member)
    entry.members.create(user=member2)

    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})
    mentor = User.objects.create(
        email="dash-mentor@example.com", first_name="Елена", role=mentor_role
    )
    other_mentor = User.objects.create(
        email="dash-other-mentor@example.com", first_name="Зоя", role=mentor_role
    )
    entry.mentors.add(mentor)

    validator_role, _ = Role.objects.get_or_create(
        code="institute_validator", defaults={"name": "Validator"}
    )
    validator = User.objects.create(
        email="dash-validator@example.com",
        first_name="Жанна",
        role=validator_role,
        department=department,
    )
    other_validator = User.objects.create(
        email="dash-other-validator@example.com",
        first_name="Игорь",
        role=validator_role,
        department=other_department,
    )

    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})
    admin_user = User.objects.create(
        email="dash-admin@example.com",
        first_name="Админ",
        role=admin_role,
        is_staff=True,
        is_superuser=True,
    )

    cpds_role, _ = Role.objects.get_or_create(code="cpds", defaults={"name": "CPDS"})
    cpds_user = User.objects.create(
        email="dash-cpds@example.com", first_name="ЦПДС", role=cpds_role
    )

    stage1 = ProjectStage.objects.create(
        title="Этап 1. Анализ", description="Описание анализа"
    )
    stage2 = ProjectStage.objects.create(
        title="Этап 2. Реализация", description="Описание реализации"
    )
    stage3 = ProjectStage.objects.create(
        title="Этап 3. Защита", description="Описание защиты"
    )
    outside_stage = ProjectStage.objects.create(
        title="Вне набора", description="Старый этап"
    )

    stage_set = ProjectStageSet.objects.create(title="Основной план")
    stage_set.items.create(stage=stage3, position=30)
    stage_set.items.create(stage=stage1, position=10)
    stage_set.items.create(stage=stage2, position=20)
    entry.project_stage_set = stage_set
    entry.save(update_fields=["project_stage_set"])

    area1 = ActivityArea.objects.create(id=1, title="Аналитика", description="Анализ")
    area2 = ActivityArea.objects.create(id=2, title="Разработка", description="Код")

    return {
        "entry": entry,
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
        "stage3": stage3,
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


def _dashboard_url(team_semester_id: int) -> str:
    return reverse(
        "workflow:task-dashboard", kwargs={"team_semester_id": team_semester_id}
    )


def test_dashboard_access_control(dashboard_case):
    entry = dashboard_case["entry"]
    url = _dashboard_url(entry.pk)

    assert _client_for(None).get(url).status_code == 401
    assert _client_for(dashboard_case["outsider"]).get(url).status_code == 403
    assert _client_for(dashboard_case["other_mentor"]).get(url).status_code == 403
    assert _client_for(dashboard_case["other_validator"]).get(url).status_code == 403
    assert _client_for(dashboard_case["captain"]).get(_dashboard_url(999999)).status_code == 404

    for role_key in ("captain", "member", "mentor", "validator", "admin", "cpds"):
        resp = _client_for(dashboard_case[role_key]).get(url)
        assert resp.status_code == 200, role_key


def test_dashboard_without_project_returns_400_and_does_not_materialize(dashboard_case):
    entry = dashboard_case["entry"]
    entry.project_application = None
    entry.save(update_fields=["project_application"])

    RequiredProjectTaskTemplate.objects.create(
        stage_set=dashboard_case["stage_set"],
        stage=dashboard_case["stage1"],
        title="Обязательная",
        description="Описание",
    )

    resp = _client_for(dashboard_case["captain"]).get(_dashboard_url(entry.pk))
    assert resp.status_code == 400
    assert ProjectTask.objects.filter(team_semester=entry).count() == 0


def test_dashboard_without_stage_set_returns_empty_progress_and_my_tasks(
    dashboard_case,
):
    entry = dashboard_case["entry"]
    member = dashboard_case["member"]
    entry.project_stage_set = None
    entry.save(update_fields=["project_stage_set"])
    Settings.objects.filter(code=DEFAULT_PROJECT_STAGE_SET_SETTING_CODE).delete()

    assigned_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=dashboard_case["stage1"],
        status_id=2,
        created_by=dashboard_case["captain"],
        title="Назначенная без набора",
        description="Скрытое описание",
        due_date=date(2026, 12, 20),
    )
    assigned_task.assignees.add(member)

    archived_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=dashboard_case["stage1"],
        status_id=5,
        created_by=dashboard_case["captain"],
        title="Архивная без набора",
        description="Архив",
    )
    archived_task.assignees.add(member)

    resp = _client_for(member).get(_dashboard_url(entry.pk))
    assert resp.status_code == 200
    assert resp.data == {
        "team_semester_id": entry.pk,
        "stage_set": None,
        "my_tasks": [
            {
                "id": assigned_task.pk,
                "stage_id": dashboard_case["stage1"].pk,
                "stage_title": dashboard_case["stage1"].title,
                "status_id": 2,
                "created_by_id": dashboard_case["captain"].pk,
                "title": "Назначенная без набора",
                "start_date": None,
                "due_date": "2026-12-20",
                "isRequired": False,
                "assignee_ids": [member.pk],
                "activity_area_ids": [],
                "comments_count": 0,
                "artifacts_count": 0,
                "subtasks_count": 0,
                "completed_subtasks_count": 0,
                "subtasks": [],
            }
        ],
        "team_progress": {
            "total_tasks": 0,
            "completed_tasks": 0,
            "progress_percent": 0,
        },
        "stages_progress": [],
    }


def test_dashboard_materializes_required_templates_idempotently_and_counts_in_progress(
    dashboard_case,
):
    entry = dashboard_case["entry"]
    stage_set = dashboard_case["stage_set"]
    stage1 = dashboard_case["stage1"]
    stage2 = dashboard_case["stage2"]
    stage3 = dashboard_case["stage3"]

    RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage1,
        title="Обязательная 1",
        description="Описание 1",
        position=1,
        is_active=True,
    )
    RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage2,
        title="Обязательная 2",
        description="Описание 2",
        position=1,
        is_active=True,
    )
    RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage3,
        title="Неактивная",
        description="Не должна создаться",
        position=1,
        is_active=False,
    )

    resp1 = _client_for(dashboard_case["member"]).get(_dashboard_url(entry.pk))
    assert resp1.status_code == 200
    assert resp1.data["stage_set"] == {"id": stage_set.pk, "title": stage_set.title}
    assert ProjectTask.objects.filter(team_semester=entry).count() == 2
    assert ProjectTaskEvent.objects.filter(task__team_semester=entry).count() == 0
    assert resp1.data["team_progress"] == {
        "total_tasks": 2,
        "completed_tasks": 0,
        "progress_percent": 0,
    }
    assert resp1.data["stages_progress"] == [
        {
            "id": stage1.pk,
            "title": stage1.title,
            "position": 10,
            "total_tasks": 1,
            "completed_tasks": 0,
            "progress_percent": 0,
        },
        {
            "id": stage2.pk,
            "title": stage2.title,
            "position": 20,
            "total_tasks": 1,
            "completed_tasks": 0,
            "progress_percent": 0,
        },
        {
            "id": stage3.pk,
            "title": stage3.title,
            "position": 30,
            "total_tasks": 0,
            "completed_tasks": 0,
            "progress_percent": 0,
        },
    ]

    # Повторный вызов не создаёт дублей
    resp2 = _client_for(dashboard_case["captain"]).get(_dashboard_url(entry.pk))
    assert resp2.status_code == 200
    assert ProjectTask.objects.filter(team_semester=entry).count() == 2

    # Имитация гонки материализации не ломает ответ
    RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage3,
        title="Гонка",
        description="Описание",
        position=2,
        is_active=True,
    )
    from django.db import IntegrityError

    with patch.object(
        ProjectTask.objects, "bulk_create", side_effect=IntegrityError("duplicate")
    ):
        resp_race = _client_for(dashboard_case["captain"]).get(_dashboard_url(entry.pk))
    assert resp_race.status_code == 200


def test_dashboard_my_tasks_filtering_sorting_and_subtasks(dashboard_case):
    entry = dashboard_case["entry"]
    member = dashboard_case["member"]
    member2 = dashboard_case["member2"]
    captain = dashboard_case["captain"]
    stage1 = dashboard_case["stage1"]
    stage2 = dashboard_case["stage2"]
    outside_stage = dashboard_case["outside_stage"]

    # Автор (created_by=member), но НЕ исполнитель — не должна попасть в my_tasks
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=2,
        created_by=member,
        title="Только автор без назначения",
        description="Не моя задача",
    ).assignees.add(member2)

    # Архивная задача с назначенным member — не должна попасть в my_tasks
    archived = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=5,
        created_by=captain,
        title="Архивная моя",
        description="В архиве",
        due_date=date(2026, 12, 1),
    )
    archived.assignees.add(member)

    # Выполненная задача с ранним сроком (должна быть ПОСЛЕ всех активных)
    done_early = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=4,
        created_by=captain,
        title="Выполненная ранняя",
        description="Готово",
        due_date=date(2026, 12, 2),
    )
    done_early.assignees.add(member)

    # Активная обычная с более поздним сроком (на этапе вне набора — всё равно попадает!)
    active_later = ProjectTask.objects.create(
        team_semester=entry,
        stage=outside_stage,
        status_id=3,
        created_by=captain,
        title="Активная поздняя вне набора",
        description="На проверке",
        due_date=date(2026, 12, 20),
    )
    active_later.assignees.add(member)

    # Активная обычная без срока (должна быть после задач со сроком, но до выполненных)
    active_no_due = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage2,
        status_id=1,
        created_by=captain,
        title="Активная без срока",
        description="Запланирована",
        due_date=None,
    )
    active_no_due.assignees.add(member)

    # Активная обычная со сроком 2026-12-10
    active_regular_same_due = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=2,
        created_by=captain,
        title="Обычная со сроком 10",
        description="В работе",
        start_date=date(2026, 12, 1),
        due_date=date(2026, 12, 10),
    )
    active_regular_same_due.assignees.add(member, captain)
    active_regular_same_due.activity_areas.add(dashboard_case["area2"])
    ProjectTaskComment.objects.create(
        task=active_regular_same_due, author=captain, text="Комментарий"
    )
    ProjectTaskArtifact.objects.create(
        task=active_regular_same_due,
        author=member,
        type=ProjectTaskArtifact.Type.LINK,
        title="Ссылка",
        external_url="https://example.com",
    )
    sub1 = ProjectTaskSubtask.objects.create(
        task=active_regular_same_due,
        author=captain,
        text="Подзадача 1",
        is_completed=False,
    )
    from django.utils import timezone

    completed_time = timezone.now()
    sub2 = ProjectTaskSubtask.objects.create(
        task=active_regular_same_due,
        author=captain,
        text="Подзадача 2",
        is_completed=True,
        completed_by=member,
        completed_at=completed_time,
    )

    # Активная обязательная со сроком 2026-12-10 (должна быть выше обычной с тем же сроком)
    active_required_same_due = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage2,
        status_id=2,
        created_by=None,
        title="Обязательная со сроком 10",
        description="Обязательная",
        due_date=date(2026, 12, 10),
        is_required=True,
    )
    active_required_same_due.assignees.add(member)

    resp = _client_for(member).get(_dashboard_url(entry.pk))
    assert resp.status_code == 200
    my_tasks = resp.data["my_tasks"]
    assert [t["title"] for t in my_tasks] == [
        "Обязательная со сроком 10",
        "Обычная со сроком 10",
        "Активная поздняя вне набора",
        "Активная без срока",
        "Выполненная ранняя",
    ]
    assert all("description" not in t for t in my_tasks)

    # Проверяем детали карточки с подзадачами, счётчиками и stage_title
    regular_card = my_tasks[1]
    assert regular_card == {
        "id": active_regular_same_due.pk,
        "stage_id": stage1.pk,
        "stage_title": stage1.title,
        "status_id": 2,
        "created_by_id": captain.pk,
        "title": "Обычная со сроком 10",
        "start_date": "2026-12-01",
        "due_date": "2026-12-10",
        "isRequired": False,
        "assignee_ids": sorted([captain.pk, member.pk]),
        "activity_area_ids": [dashboard_case["area2"].pk],
        "comments_count": 1,
        "artifacts_count": 1,
        "subtasks_count": 2,
        "completed_subtasks_count": 1,
        "subtasks": [
            {
                "id": sub1.pk,
                "text": "Подзадача 1",
                "isCompleted": False,
                "isRequired": False,
                "completed_by": None,
                "completed_at": None,
                "can_toggle_completed": True,
            },
            {
                "id": sub2.pk,
                "text": "Подзадача 2",
                "isCompleted": True,
                "isRequired": False,
                "completed_by": {
                    "id": member.pk,
                    "first_name": "Борис",
                    "last_name": "Участников",
                    "full_name": "Участников Борис",
                },
                "completed_at": timezone.localtime(completed_time).isoformat(),
                "can_toggle_completed": True,
            },
        ],
    }
    assert my_tasks[2]["stage_title"] == outside_stage.title


def test_dashboard_stage_and_team_progress_calculation(dashboard_case):
    entry = dashboard_case["entry"]
    captain = dashboard_case["captain"]
    stage1 = dashboard_case["stage1"]
    stage2 = dashboard_case["stage2"]
    stage3 = dashboard_case["stage3"]
    outside_stage = dashboard_case["outside_stage"]

    # Этап 1: 1 из 3 выполнена (1 обычная выполнена, 1 обязательная в работе, 1 обычная запланирована, +1 в архиве игнорируется) -> 33%
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=4,
        created_by=captain,
        title="S1 Выполнена",
        description="Desc",
    )
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=2,
        created_by=None,
        title="S1 Обязательная в работе",
        description="Desc",
        is_required=True,
    )
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=1,
        created_by=captain,
        title="S1 Запланирована",
        description="Desc",
    )
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=5,
        created_by=captain,
        title="S1 В архиве",
        description="Desc",
    )

    # Этап 2: 2 из 3 выполнены (1 обычная + 1 обязательная выполнены, 1 на проверке) -> 67%
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage2,
        status_id=4,
        created_by=captain,
        title="S2 Выполнена обычная",
        description="Desc",
    )
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage2,
        status_id=4,
        created_by=None,
        title="S2 Выполнена обязательная",
        description="Desc",
        is_required=True,
    )
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage2,
        status_id=3,
        created_by=captain,
        title="S2 На проверке",
        description="Desc",
    )

    # Этап 3: только архивная задача -> 0/0 -> 0%
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage3,
        status_id=5,
        created_by=captain,
        title="S3 В архиве",
        description="Desc",
    )

    # Вненаборная выполненная задача — не влияет на прогресс этапов и общий прогресс набора
    ProjectTask.objects.create(
        team_semester=entry,
        stage=outside_stage,
        status_id=4,
        created_by=captain,
        title="Вненаборная выполненная",
        description="Desc",
    )

    resp = _client_for(captain).get(_dashboard_url(entry.pk))
    assert resp.status_code == 200
    assert resp.data["stages_progress"] == [
        {
            "id": stage1.pk,
            "title": stage1.title,
            "position": 10,
            "total_tasks": 3,
            "completed_tasks": 1,
            "progress_percent": 33,
        },
        {
            "id": stage2.pk,
            "title": stage2.title,
            "position": 20,
            "total_tasks": 3,
            "completed_tasks": 2,
            "progress_percent": 67,
        },
        {
            "id": stage3.pk,
            "title": stage3.title,
            "position": 30,
            "total_tasks": 0,
            "completed_tasks": 0,
            "progress_percent": 0,
        },
    ]
    # Общий: 3 из 6 -> 50%
    assert resp.data["team_progress"] == {
        "total_tasks": 6,
        "completed_tasks": 3,
        "progress_percent": 50,
    }


def test_dashboard_reflects_mutations_in_real_time(dashboard_case):
    entry = dashboard_case["entry"]
    captain = dashboard_case["captain"]
    mentor = dashboard_case["mentor"]
    member = dashboard_case["member"]
    stage1 = dashboard_case["stage1"]
    stage2 = dashboard_case["stage2"]

    task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=2,
        created_by=captain,
        title="Динамическая задача",
        description="Описание",
    )
    task.assignees.add(member)
    subtask = ProjectTaskSubtask.objects.create(
        task=task, author=captain, text="Проверить чеклист", is_completed=False
    )

    dash_url = _dashboard_url(entry.pk)
    edit_url = reverse(
        "workflow:task-update", kwargs={"team_semester_id": entry.pk, "task_id": task.pk}
    )
    move_url = reverse(
        "workflow:task-stage-move",
        kwargs={"team_semester_id": entry.pk, "task_id": task.pk},
    )
    subtask_url = reverse(
        "workflow:task-subtask-detail",
        kwargs={
            "team_semester_id": entry.pk,
            "task_id": task.pk,
            "subtask_id": subtask.pk,
        },
    )

    member_client = _client_for(member)
    mentor_client = _client_for(mentor)

    # 1. Наставник переводит задачу в «Выполнено» (4)
    assert mentor_client.patch(edit_url, {"status_id": 4}, format="json").status_code == 200
    resp = member_client.get(dash_url)
    assert resp.data["team_progress"] == {
        "total_tasks": 1,
        "completed_tasks": 1,
        "progress_percent": 100,
    }
    assert resp.data["my_tasks"][0]["status_id"] == 4

    # 2. Капитан переносит задачу на stage2 и отмечает подзадачу выполненной
    captain_client = _client_for(captain)
    assert captain_client.patch(move_url, {"stage_id": stage2.pk}, format="json").status_code == 200
    assert (
        member_client.patch(subtask_url, {"isCompleted": True}, format="json").status_code
        == 200
    )
    resp = member_client.get(dash_url)
    assert resp.data["stages_progress"][0]["total_tasks"] == 0
    assert resp.data["stages_progress"][1] == {
        "id": stage2.pk,
        "title": stage2.title,
        "position": 20,
        "total_tasks": 1,
        "completed_tasks": 1,
        "progress_percent": 100,
    }
    assert resp.data["my_tasks"][0]["stage_id"] == stage2.pk
    assert resp.data["my_tasks"][0]["stage_title"] == stage2.title
    assert resp.data["my_tasks"][0]["completed_subtasks_count"] == 1
    assert resp.data["my_tasks"][0]["subtasks"][0]["isCompleted"] is True

    # 3. Наставник архивирует задачу (5) -> исчезает из прогресса и my_tasks
    assert mentor_client.patch(edit_url, {"status_id": 5}, format="json").status_code == 200
    resp = member_client.get(dash_url)
    assert resp.data["my_tasks"] == []
    assert resp.data["team_progress"] == {
        "total_tasks": 0,
        "completed_tasks": 0,
        "progress_percent": 0,
    }

    # 4. Наставник возвращает задачу в «В работе» (2) и снимает исполнителя member -> прогресс есть, my_tasks пуст
    assert (
        mentor_client.patch(
            edit_url,
            {"status_id": 2, "assignee_ids": [dashboard_case["member2"].pk]},
            format="json",
        ).status_code
        == 200
    )
    resp = member_client.get(dash_url)
    assert resp.data["my_tasks"] == []
    assert resp.data["team_progress"] == {
        "total_tasks": 1,
        "completed_tasks": 0,
        "progress_percent": 0,
    }


def test_dashboard_has_no_n_plus_one_and_does_not_fetch_description(dashboard_case):
    entry = dashboard_case["entry"]
    stage_set = dashboard_case["stage_set"]
    stage1 = dashboard_case["stage1"]
    stage2 = dashboard_case["stage2"]
    member = dashboard_case["member"]
    client = _client_for(member)
    url = _dashboard_url(entry.pk)

    # Малый набор: обязательный шаблон + 1 задача пользователя с комментарием, артефактом и выполненной подзадачей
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
        created_by=member,
        title="Обычная 1",
        description="Тяжёлое описание задачи " * 50,
        due_date=date(2026, 12, 20),
    )
    t1.assignees.add(member)
    t1.activity_areas.add(dashboard_case["area1"])
    ProjectTaskComment.objects.create(task=t1, author=member, text="Комментарий")
    ProjectTaskArtifact.objects.create(
        task=t1,
        author=member,
        type=ProjectTaskArtifact.Type.LINK,
        title="Ссылка",
        external_url="https://example.com/1",
    )
    ProjectTaskSubtask.objects.create(
        task=t1,
        author=member,
        text="Подзадача малой доски",
        is_completed=True,
        completed_by=member,
    )

    # Прогреваем обязательные задачи
    assert client.get(url).status_code == 200

    with CaptureQueriesContext(connection) as small_ctx:
        small_resp = client.get(url)
    assert small_resp.status_code == 200
    small_sql = [q["sql"] for q in small_ctx.captured_queries]
    assert not any(
        sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
        for sql in small_sql
    )
    task_selects = [
        sql
        for sql in small_sql
        if "workflow_projecttask" in sql and "SELECT" in sql.upper()
    ]
    assert task_selects
    assert all('"workflow_projecttask"."description"' not in sql for sql in task_selects)

    # Масштабируем доску: дополнительные этапы, шаблоны, 15 задач с комментариями, артефактами и подзадачами
    extra_stages = [
        ProjectStage.objects.create(title=f"Этап {i}", description=f"Описание {i}")
        for i in range(4, 7)
    ]
    for idx, st in enumerate(extra_stages, start=40):
        stage_set.items.create(stage=st, position=idx)

    all_stages = [stage1, stage2, dashboard_case["stage3"], *extra_stages]
    for i in range(5):
        tpl = RequiredProjectTaskTemplate.objects.create(
            stage_set=stage_set,
            stage=all_stages[i % len(all_stages)],
            title=f"Доп. обязательная {i}",
            description="Большой текст " * 50,
            position=i + 2,
        )
        tpl.activity_areas.add(dashboard_case["area1"], dashboard_case["area2"])

    for i in range(15):
        task = ProjectTask.objects.create(
            team_semester=entry,
            stage=all_stages[i % len(all_stages)],
            status_id=(i % 5) + 1,
            created_by=dashboard_case["captain"],
            title=f"Доп. обычная {i}",
            description="Очень длинное описание " * 50,
            due_date=date(2026, 12, 25),
        )
        task.assignees.add(member, dashboard_case["member2"])
        task.activity_areas.add(dashboard_case["area1"], dashboard_case["area2"])
        for c in range(3):
            ProjectTaskComment.objects.create(
                task=task, author=member, text=f"Коммент {i}-{c}"
            )
        for a in range(2):
            ProjectTaskArtifact.objects.create(
                task=task,
                author=dashboard_case["captain"],
                type=ProjectTaskArtifact.Type.LINK,
                title=f"Ссылка {i}-{a}",
                external_url=f"https://example.com/{i}/{a}",
            )
        for s in range(3):
            ProjectTaskSubtask.objects.create(
                task=task,
                author=dashboard_case["captain"],
                text=f"Подзадача {i}-{s}",
                is_completed=(s % 2 == 0),
                completed_by=dashboard_case["captain"] if s % 2 == 0 else None,
            )

    # Холодное досоздание обязательных задач
    assert client.get(url).status_code == 200

    # Тёплый запрос большой доски должен выполнить РОВНО столько же SQL-запросов, сколько малой
    with CaptureQueriesContext(connection) as large_ctx:
        large_resp = client.get(url)
    assert large_resp.status_code == 200
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)
    assert len(large_resp.data["my_tasks"]) == 13


def test_dashboard_openapi_schema():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    dashboard_path = "/api/workflow/team-semesters/{team_semester_id}/dashboard/"

    assert dashboard_path in schema["paths"]
    assert set(schema["paths"][dashboard_path].keys()) == {"get"}

    components = schema["components"]["schemas"]
    assert "ProjectDashboard" in components
    assert "ProjectDashboardTask" in components
    assert "ProjectDashboardSubtask" in components
    assert "ProjectDashboardTeamProgress" in components
    assert "ProjectDashboardStageProgress" in components

    dashboard_props = components["ProjectDashboard"]["properties"]
    assert set(dashboard_props) == {
        "team_semester_id",
        "stage_set",
        "my_tasks",
        "team_progress",
        "stages_progress",
    }

    task_props = components["ProjectDashboardTask"]["properties"]
    assert "description" not in task_props
    assert {
        "id",
        "stage_id",
        "stage_title",
        "status_id",
        "created_by_id",
        "title",
        "start_date",
        "due_date",
        "isRequired",
        "assignee_ids",
        "activity_area_ids",
        "comments_count",
        "artifacts_count",
        "subtasks_count",
        "completed_subtasks_count",
        "subtasks",
    } <= set(task_props)

    subtask_props = components["ProjectDashboardSubtask"]["properties"]
    assert set(subtask_props) == {
        "id",
        "text",
        "isCompleted",
        "isRequired",
        "completed_by",
        "completed_at",
        "can_toggle_completed",
    }


def test_dashboard_materializes_and_sorts_required_subtasks(dashboard_case):
    entry = dashboard_case["entry"]
    stage1 = dashboard_case["stage1"]
    stage_set = dashboard_case["stage_set"]
    captain = dashboard_case["captain"]
    admin_user = dashboard_case["admin"]

    tpl = RequiredProjectTaskTemplate.objects.create(
        stage_set=stage_set,
        stage=stage1,
        title="Обязательная на дашборде",
        description="Описание",
        position=1,
    )
    RequiredProjectTaskSubtaskTemplate.objects.create(
        task_template=tpl,
        text="Вторая обязательная",
        position=2,
        created_by=admin_user,
    )
    RequiredProjectTaskSubtaskTemplate.objects.create(
        task_template=tpl,
        text="Первая обязательная",
        position=1,
        created_by=admin_user,
    )

    task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=2,
        created_by=None,
        required_template=tpl,
        title=tpl.title,
        description=tpl.description,
        is_required=True,
    )
    task.assignees.add(captain)
    ProjectTaskSubtask.objects.create(
        task=task,
        author=captain,
        text="Обычная подзадача",
        is_required=False,
    )

    resp = _client_for(captain).get(_dashboard_url(entry.pk))
    assert resp.status_code == 200
    card = next(item for item in resp.data["my_tasks"] if item["id"] == task.pk)
    assert [s["text"] for s in card["subtasks"]] == [
        "Первая обязательная",
        "Вторая обязательная",
        "Обычная подзадача",
    ]
    assert [s["isRequired"] for s in card["subtasks"]] == [True, True, False]
    assert card["subtasks_count"] == 3
    assert card["completed_subtasks_count"] == 0
    assert ProjectTaskEvent.objects.filter(task=task).count() == 0


def test_dashboard_reviewer_roles_receive_in_review_tasks_in_my_tasks(dashboard_case):
    entry = dashboard_case["entry"]
    stage1 = dashboard_case["stage1"]
    outside_stage = dashboard_case["outside_stage"]
    captain = dashboard_case["captain"]
    member = dashboard_case["member"]
    mentor_role, _ = Role.objects.get_or_create(
        code="mentor", defaults={"name": "Mentor"}
    )
    group_mentor = User.objects.create(
        email="dash-group-mentor@example.com",
        first_name="Групповой",
        role=mentor_role,
    )
    sgs = StudyGroupSemester.objects.create(
        study_group=entry.team.home_study_group,
        semester=entry.semester,
    )
    sgs.mentors.add(group_mentor)

    # Задачи в других статусах не должны попадать в my_tasks проверяющих
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=1,
        created_by=captain,
        title="Запланированная",
        description="Не показывать",
    )
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=2,
        created_by=captain,
        title="В работе",
        description="Не показывать",
    )
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=4,
        created_by=captain,
        title="Выполнена",
        description="Не показывать",
    )
    ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=5,
        created_by=captain,
        title="Архивная",
        description="Не показывать",
    )

    # Задачи на проверке (status_id=3)
    review_later = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=3,
        created_by=captain,
        title="На проверке поздняя",
        description="Скрытое описание",
        due_date=date(2026, 6, 15),
    )
    review_later.assignees.add(member)

    review_no_due_required = ProjectTask.objects.create(
        team_semester=entry,
        stage=outside_stage,
        status_id=3,
        created_by=captain,
        title="На проверке обязательная без срока",
        description="Скрытое описание",
        is_required=True,
    )
    review_no_due_required.assignees.add(captain)

    review_soon = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=3,
        created_by=captain,
        title="На проверке ближайшая",
        description="Скрытое описание",
        due_date=date(2026, 6, 1),
    )
    review_soon.assignees.add(member)
    ProjectTaskSubtask.objects.create(
        task=review_soon,
        author=member,
        text="Проверить артефакт",
        is_completed=True,
        completed_by=member,
    )

    url = _dashboard_url(entry.pk)
    expected_titles = [
        "На проверке ближайшая",
        "На проверке поздняя",
        "На проверке обязательная без срока",
    ]
    for role_user in (
        dashboard_case["mentor"],
        group_mentor,
        dashboard_case["admin"],
        dashboard_case["cpds"],
    ):
        resp = _client_for(role_user).get(url)
        assert resp.status_code == 200
        my_tasks = resp.data["my_tasks"]
        assert [t["title"] for t in my_tasks] == expected_titles
        assert all("description" not in t for t in my_tasks)
        assert my_tasks[0]["subtasks"][0]["can_toggle_completed"] is True

    # institute_validator без назначения наставником не получает задачи в my_tasks
    validator_resp = _client_for(dashboard_case["validator"]).get(url)
    assert validator_resp.status_code == 200
    assert validator_resp.data["my_tasks"] == []

    # Капитан по-прежнему видит только назначенные себе задачи (а не чужую review_soon)
    captain_resp = _client_for(captain).get(url)
    assert captain_resp.status_code == 200
    assert [t["id"] for t in captain_resp.data["my_tasks"]] == [
        review_no_due_required.pk
    ]


def test_dashboard_warm_load_query_count_is_constant_for_mentor(dashboard_case):
    entry = dashboard_case["entry"]
    stage1 = dashboard_case["stage1"]
    member = dashboard_case["member"]
    mentor_client = _client_for(dashboard_case["mentor"])
    url = _dashboard_url(entry.pk)

    t1 = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage1,
        status_id=3,
        created_by=member,
        title="На проверке 1",
        description="Описание",
    )
    t1.assignees.add(member)
    ProjectTaskSubtask.objects.create(task=t1, author=member, text="Пункт 1")

    assert mentor_client.get(url).status_code == 200
    with CaptureQueriesContext(connection) as small_ctx:
        small_resp = mentor_client.get(url)
    assert small_resp.status_code == 200
    assert len(small_resp.data["my_tasks"]) == 1

    for i in range(10):
        task = ProjectTask.objects.create(
            team_semester=entry,
            stage=stage1,
            status_id=3,
            created_by=member,
            title=f"На проверке доп {i}",
            description=f"Описание {i}",
        )
        task.assignees.add(member)
        ProjectTaskComment.objects.create(task=task, author=member, text="Комментарий")
        ProjectTaskSubtask.objects.create(task=task, author=member, text="Подзадача")

    assert mentor_client.get(url).status_code == 200
    with CaptureQueriesContext(connection) as large_ctx:
        large_resp = mentor_client.get(url)
    assert large_resp.status_code == 200
    assert len(large_resp.data["my_tasks"]) == 11
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)
