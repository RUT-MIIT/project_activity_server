from datetime import date
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import Department, Role, Semester, User
from showcase.models import Institute, ProjectApplication
from teams.models import Direction, StudyGroup, Team, TeamSemester
from workflow.models import (
    ActivityArea,
    ProjectStage,
    ProjectStageSet,
    ProjectTask,
    ProjectTaskArtifact,
    ProjectTaskComment,
    ProjectTaskEvent,
    ProjectTaskSubtask,
    TaskStatus,
)
from workflow.task_access import can_delete_project_task


@pytest.fixture
def delete_case(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path
    call_command("import_workflow_task_statuses")

    captain = User.objects.create(
        email="del-captain@example.com",
        first_name="Анна",
        last_name="Капитанова",
    )
    author = User.objects.create(
        email="del-author@example.com",
        first_name="Борис",
        last_name="Авторов",
    )
    assignee = User.objects.create(
        email="del-assignee@example.com",
        first_name="Виктор",
        last_name="Исполнителей",
    )
    teammate = User.objects.create(
        email="del-teammate@example.com",
        first_name="Глеб",
        last_name="Участников",
    )
    outsider = User.objects.create(
        email="del-outsider@example.com",
        first_name="Дарья",
        last_name="Посторонняя",
    )

    department = Department.objects.create(name="Институт удаления", short_name="ИНУ")
    child_department = Department.objects.create(
        name="Кафедра удаления", short_name="КФУ", parent=department
    )
    other_department = Department.objects.create(
        name="Чужой институт", short_name="ЧИН"
    )
    institute = Institute.objects.create(
        code="del", name="Институт удаления", position=1, department=department
    )
    Institute.objects.create(
        code="odel", name="Чужой институт", position=2, department=other_department
    )
    direction = Direction.objects.create(
        code="del", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="УДЛ-101", direction=direction, institute=institute
    )

    semester = Semester.objects.create(code="del-sem", name="Семестр", position=1)
    stage = ProjectStage.objects.create(title="Этап 1", description="Описание")
    stage_set = ProjectStageSet.objects.create(title="Набор удаления")
    stage_set.items.create(stage=stage, position=1)

    entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Delete Team", home_study_group=study_group),
        semester=semester,
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Delete Project"),
        project_stage_set=stage_set,
    )
    entry.members.create(user=author)
    entry.members.create(user=assignee)
    entry.members.create(user=teammate)

    team_without_group = TeamSemester.objects.create(
        team=Team.objects.create(name="No Group Team", home_study_group=None),
        semester=semester,
        captain=outsider,
        project_application=ProjectApplication.objects.create(title="No Group Project"),
        project_stage_set=stage_set,
    )

    mentor_role, _ = Role.objects.get_or_create(
        code="mentor", defaults={"name": "Mentor"}
    )
    mentor = User.objects.create(
        email="del-mentor@example.com",
        first_name="Елена",
        last_name="Наставникова",
        role=mentor_role,
    )
    entry.mentors.add(mentor)
    other_mentor = User.objects.create(
        email="del-other-mentor@example.com",
        first_name="Игорь",
        last_name="Чужой",
        role=mentor_role,
    )

    validator_role, _ = Role.objects.get_or_create(
        code="institute_validator", defaults={"name": "Validator"}
    )
    validator = User.objects.create(
        email="del-validator@example.com",
        first_name="Жанна",
        last_name="Ответственная",
        role=validator_role,
        department=department,
    )
    child_validator = User.objects.create(
        email="del-child-validator@example.com",
        first_name="Кирилл",
        last_name="Кафедральный",
        role=validator_role,
        department=child_department,
    )
    other_validator = User.objects.create(
        email="del-other-validator@example.com",
        first_name="Олег",
        last_name="Чужеинститутский",
        role=validator_role,
        department=other_department,
    )

    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})
    admin_user = User.objects.create(
        email="del-admin@example.com",
        first_name="Админ",
        last_name="Системный",
        role=admin_role,
    )

    cpds_role, _ = Role.objects.get_or_create(code="cpds", defaults={"name": "CPDS"})
    cpds_user = User.objects.create(
        email="del-cpds@example.com",
        first_name="ЦПДС",
        last_name="Сотрудник",
        role=cpds_role,
    )

    area = ActivityArea.objects.create(id=1, title="Аналитика", description="Анализ")
    status_planned = TaskStatus.objects.get(id=1)

    task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status=status_planned,
        created_by=author,
        title="Удаляемая задача",
        description="Описание",
        due_date=date(2026, 12, 20),
    )
    task.assignees.add(assignee)
    task.activity_areas.add(area)

    required_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status=status_planned,
        created_by=None,
        title="Обязательная задача",
        description="Нельзя удалять",
        due_date=date(2026, 12, 25),
        is_required=True,
    )
    required_task.activity_areas.add(area)

    no_group_task = ProjectTask.objects.create(
        team_semester=team_without_group,
        stage=stage,
        status=status_planned,
        created_by=outsider,
        title="Задача без группы",
        description="Описание",
        due_date=date(2026, 12, 25),
    )

    return {
        "entry": entry,
        "team_without_group": team_without_group,
        "captain": captain,
        "author": author,
        "assignee": assignee,
        "teammate": teammate,
        "outsider": outsider,
        "mentor": mentor,
        "other_mentor": other_mentor,
        "validator": validator,
        "child_validator": child_validator,
        "other_validator": other_validator,
        "admin": admin_user,
        "cpds": cpds_user,
        "stage": stage,
        "area": area,
        "task": task,
        "required_task": required_task,
        "no_group_task": no_group_task,
    }


def _client_for(user: User | None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def _task_url(team_semester_id: int, task_id: int) -> str:
    return reverse(
        "workflow:task-update",
        kwargs={"team_semester_id": team_semester_id, "task_id": task_id},
    )


def test_task_delete_permissions_and_404_priority_over_is_required(delete_case):
    entry = delete_case["entry"]
    task = delete_case["task"]
    required_task = delete_case["required_task"]
    task_url = _task_url(entry.pk, task.pk)
    required_url = _task_url(entry.pk, required_task.pk)

    # 401 без токена
    assert _client_for(None).delete(task_url).status_code == 401

    # 404 при несуществующем team_semester / task или несовпадении команды и задачи
    assert (
        _client_for(delete_case["validator"])
        .delete(_task_url(999999, task.pk))
        .status_code
        == 404
    )
    assert (
        _client_for(delete_case["validator"])
        .delete(_task_url(entry.pk, 999999))
        .status_code
        == 404
    )
    assert (
        _client_for(delete_case["admin"])
        .delete(_task_url(delete_case["team_without_group"].pk, task.pk))
        .status_code
        == 404
    )

    # 403 для всех неуполномоченных ролей (даже на обязательной задаче — права проверяются до is_required)
    for denied_key in (
        "captain",
        "author",
        "assignee",
        "teammate",
        "mentor",
        "other_mentor",
        "other_validator",
        "outsider",
    ):
        user = delete_case[denied_key]
        assert can_delete_project_task(user, task) is False
        assert _client_for(user).delete(task_url).status_code == 403, denied_key
        assert _client_for(user).delete(required_url).status_code == 403, denied_key

    # Ответственный института не может удалить задачу команды без home_study_group
    no_group_url = _task_url(
        delete_case["team_without_group"].pk, delete_case["no_group_task"].pk
    )
    assert (
        can_delete_project_task(
            delete_case["validator"], delete_case["no_group_task"]
        )
        is False
    )
    assert _client_for(delete_case["validator"]).delete(no_group_url).status_code == 403

    # Доменные права для уполномоченных ролей
    for allowed_key in ("validator", "child_validator", "admin", "cpds"):
        assert can_delete_project_task(delete_case[allowed_key], task) is True

    assert ProjectTask.objects.filter(pk=task.pk).exists()
    assert ProjectTask.objects.filter(pk=required_task.pk).exists()


def test_required_task_cannot_be_deleted_even_by_authorized_roles(delete_case):
    entry = delete_case["entry"]
    required_task = delete_case["required_task"]
    required_url = _task_url(entry.pk, required_task.pk)

    for allowed_key in ("validator", "child_validator", "admin", "cpds"):
        resp = _client_for(delete_case[allowed_key]).delete(required_url)
        assert resp.status_code == 400, allowed_key
        assert "isRequired" in resp.data

    assert ProjectTask.objects.filter(pk=required_task.pk).exists()


@pytest.mark.parametrize("role_key", ["validator", "child_validator", "admin", "cpds"])
def test_authorized_roles_can_delete_regular_task(delete_case, role_key):
    entry = delete_case["entry"]
    task = ProjectTask.objects.create(
        team_semester=entry,
        stage=delete_case["stage"],
        status_id=1,
        created_by=delete_case["captain"],
        title=f"Для удаления ({role_key})",
        description="Описание",
        due_date=date(2026, 12, 20),
    )
    url = _task_url(entry.pk, task.pk)

    resp = _client_for(delete_case[role_key]).delete(url)
    assert resp.status_code == 204
    assert not ProjectTask.objects.filter(pk=task.pk).exists()
    assert _client_for(delete_case[role_key]).delete(url).status_code == 404


def test_task_can_be_deleted_in_any_status_1_to_5(delete_case):
    entry = delete_case["entry"]
    client = _client_for(delete_case["validator"])

    for status_id in (1, 2, 3, 4, 5):
        task = ProjectTask.objects.create(
            team_semester=entry,
            stage=delete_case["stage"],
            status_id=status_id,
            created_by=delete_case["captain"],
            title=f"Статус {status_id}",
            description="Описание",
            due_date=date(2026, 12, 20),
        )
        resp = client.delete(_task_url(entry.pk, task.pk))
        assert resp.status_code == 204
        assert not ProjectTask.objects.filter(pk=task.pk).exists()


def test_task_delete_cascades_related_entities_cleans_files_and_syncs_board_dashboard(
    delete_case, django_capture_on_commit_callbacks
):
    entry = delete_case["entry"]
    task = delete_case["task"]
    task_id = task.pk

    subtask = ProjectTaskSubtask.objects.create(
        task=task,
        author=delete_case["captain"],
        text="Подзадача для каскада",
    )
    comment = ProjectTaskComment.objects.create(
        task=task,
        author=delete_case["captain"],
        text="Комментарий для каскада",
    )
    link_artifact = ProjectTaskArtifact.objects.create(
        task=task,
        author=delete_case["captain"],
        type=ProjectTaskArtifact.Type.LINK,
        title="Ссылка",
        external_url="https://example.com/doc",
    )
    file_artifact = ProjectTaskArtifact.objects.create(
        task=task,
        author=delete_case["captain"],
        type=ProjectTaskArtifact.Type.FILE,
        title="Файл",
        file=SimpleUploadedFile("report.txt", b"hello", content_type="text/plain"),
        original_name="report.txt",
        mime_type="text/plain",
        file_size=5,
    )
    file_name = file_artifact.file.name
    storage = file_artifact.file.storage
    assert storage.exists(file_name)

    event = ProjectTaskEvent.objects.create(
        task=task,
        kind=ProjectTaskEvent.Kind.CREATED,
        actor={"id": delete_case["author"].pk, "name": "Авторов Борис"},
        changes={"title": {"before": None, "after": task.title}},
    )

    client = _client_for(delete_case["validator"])
    with django_capture_on_commit_callbacks(execute=True):
        resp = client.delete(_task_url(entry.pk, task_id))
    assert resp.status_code == 204

    assert not ProjectTask.objects.filter(pk=task_id).exists()
    assert not ProjectTaskSubtask.objects.filter(pk=subtask.pk).exists()
    assert not ProjectTaskComment.objects.filter(pk=comment.pk).exists()
    assert not ProjectTaskArtifact.objects.filter(
        pk__in=[link_artifact.pk, file_artifact.pk]
    ).exists()
    assert not ProjectTaskEvent.objects.filter(pk=event.pk).exists()
    assert not storage.exists(file_name)

    # Задача исчезла с доски и дашборда
    board_resp = _client_for(delete_case["assignee"]).get(
        reverse("workflow:task-board", kwargs={"team_semester_id": entry.pk})
    )
    assert board_resp.status_code == 200
    board_task_ids = [
        item["id"] for st in board_resp.data["stages"] for item in st["tasks"]
    ]
    assert task_id not in board_task_ids

    dashboard_resp = _client_for(delete_case["assignee"]).get(
        reverse("workflow:task-dashboard", kwargs={"team_semester_id": entry.pk})
    )
    assert dashboard_resp.status_code == 200
    assert task_id not in [item["id"] for item in dashboard_resp.data["my_tasks"]]


def test_task_delete_ignores_storage_cleanup_errors(
    delete_case, django_capture_on_commit_callbacks
):
    entry = delete_case["entry"]
    task = ProjectTask.objects.create(
        team_semester=entry,
        stage=delete_case["stage"],
        status_id=1,
        created_by=delete_case["captain"],
        title="Задача со сбоем storage",
        description="Описание",
        due_date=date(2026, 12, 20),
    )
    file_artifact = ProjectTaskArtifact.objects.create(
        task=task,
        author=delete_case["captain"],
        type=ProjectTaskArtifact.Type.FILE,
        title="Файл",
        file=SimpleUploadedFile("broken.txt", b"data", content_type="text/plain"),
        original_name="broken.txt",
        mime_type="text/plain",
        file_size=4,
    )
    storage = file_artifact.file.storage

    with (
        patch.object(storage, "delete", side_effect=OSError("S3 unavailable")),
        django_capture_on_commit_callbacks(execute=True),
    ):
        resp = _client_for(delete_case["validator"]).delete(
            _task_url(entry.pk, task.pk)
        )
    assert resp.status_code == 204
    assert not ProjectTask.objects.filter(pk=task.pk).exists()


def test_task_delete_openapi_schema():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    task_path = "/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/"
    assert task_path in schema["paths"]
    path_item = schema["paths"][task_path]
    assert "delete" in path_item
    assert "204" in path_item["delete"]["responses"]
