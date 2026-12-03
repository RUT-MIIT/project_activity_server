from datetime import date
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import Department, Role, Semester, User
from showcase.models import Institute, ProjectApplication
from teams.models import Direction, StudyGroup, Team, TeamSemester
from workflow.constants import COMMENT_MAX_LENGTH
from workflow.domain.exceptions import WorkflowValidationError
from workflow.dto.comment import ProjectTaskCommentDTO
from workflow.models import (
    ActivityArea,
    ProjectStage,
    ProjectStageSet,
    ProjectTask,
    ProjectTaskComment,
    ProjectTaskEvent,
    TaskStatus,
)
from workflow.services.task_comment_service import ProjectTaskCommentService
from workflow.task_access import (
    can_comment_project_task,
    can_delete_project_task_comment,
    can_edit_project_task_comment,
    can_view_project_task_comments,
)
from workflow.task_history import record_task_comment_creation


@pytest.fixture
def comments_case():
    call_command("import_workflow_task_statuses")
    captain = User.objects.create(
        email="comments-captain@example.com",
        first_name="Анна",
        last_name="Смирнова",
    )
    author = User.objects.create(
        email="comments-author@example.com",
        first_name="Борис",
        last_name="Иванов",
        middle_name="Сергеевич",
    )
    teammate = User.objects.create(
        email="comments-teammate@example.com",
        first_name="Глеб",
        last_name="Петров",
    )
    outsider = User.objects.create(
        email="comments-outsider@example.com",
        first_name="Дарья",
        last_name="Сидорова",
    )

    department = Department.objects.create(name="Институт", short_name="ИНСТ")
    other_department = Department.objects.create(
        name="Другой институт", short_name="ДРИН"
    )
    institute = Institute.objects.create(
        code="comm", name="Институт комментариев", position=1, department=department
    )
    direction = Direction.objects.create(
        code="comm", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="Группа", direction=direction, institute=institute
    )

    semester = Semester.objects.create(code="comm-sem", name="Semester", position=1)
    entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Comments Team", home_study_group=study_group),
        semester=semester,
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Comments Project"),
    )
    entry.members.create(user=author)
    entry.members.create(user=teammate)

    other_entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Other Team"),
        semester=semester,
        captain=outsider,
        project_application=ProjectApplication.objects.create(title="Other Project"),
    )

    mentor_role, _ = Role.objects.get_or_create(
        code="mentor", defaults={"name": "Mentor"}
    )
    mentor = User.objects.create(
        email="comments-mentor@example.com",
        first_name="Елена",
        last_name="Волкова",
        role=mentor_role,
    )
    entry.mentors.add(mentor)
    other_mentor = User.objects.create(
        email="comments-other-mentor@example.com",
        first_name="Игорь",
        last_name="Орлов",
        role=mentor_role,
    )

    validator_role, _ = Role.objects.get_or_create(
        code="institute_validator", defaults={"name": "Validator"}
    )
    validator = User.objects.create(
        email="comments-validator@example.com",
        first_name="Жанна",
        last_name="Соколова",
        role=validator_role,
        department=department,
    )
    other_validator = User.objects.create(
        email="comments-other-validator@example.com",
        first_name="Олег",
        last_name="Морозов",
        role=validator_role,
        department=other_department,
    )

    dept_validator_role, _ = Role.objects.get_or_create(
        code="department_validator", defaults={"name": "Department Validator"}
    )
    dept_validator = User.objects.create(
        email="comments-dept-validator@example.com",
        first_name="Нина",
        last_name="Белова",
        role=dept_validator_role,
        department=department,
    )

    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})
    admin_user = User.objects.create(
        email="comments-admin@example.com",
        first_name="Админ",
        last_name="Порталов",
        role=admin_role,
    )

    cpds_role, _ = Role.objects.get_or_create(code="cpds", defaults={"name": "CPDS"})
    cpds_user = User.objects.create(
        email="comments-cpds@example.com",
        first_name="ЦПДС",
        last_name="Сотрудников",
        role=cpds_role,
    )

    stage = ProjectStage.objects.create(title="Анализ")
    stage_set = ProjectStageSet.objects.create(title="План")
    stage_set.items.create(stage=stage, position=1)
    entry.project_stage_set = stage_set
    entry.save(update_fields=["project_stage_set"])
    other_entry.project_stage_set = stage_set
    other_entry.save(update_fields=["project_stage_set"])

    area = ActivityArea.objects.create(id=1, title="Аналитика")
    planned_status = TaskStatus.objects.get(pk=1)

    task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status=planned_status,
        created_by=author,
        title="Задача с комментариями",
        description="Описание задачи",
        due_date=date(2026, 12, 15),
        is_required=False,
    )
    task.activity_areas.add(area)

    required_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status=planned_status,
        created_by=admin_user,
        title="Обязательная задача",
        description="Описание обязательной задачи",
        due_date=date(2026, 12, 20),
        is_required=True,
    )
    required_task.activity_areas.add(area)

    other_task = ProjectTask.objects.create(
        team_semester=other_entry,
        stage=stage,
        status=planned_status,
        created_by=outsider,
        title="Чужая задача",
        description="Чужое описание",
        due_date=date(2026, 12, 22),
        is_required=False,
    )
    other_task.activity_areas.add(area)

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
        "task": task,
        "required_task": required_task,
        "other_task": other_task,
    }


def test_comment_domain_access_rules(comments_case):
    task = comments_case["task"]
    required_task = comments_case["required_task"]
    author = comments_case["author"]

    for allowed_user in (
        comments_case["captain"],
        author,
        comments_case["teammate"],
        comments_case["mentor"],
        comments_case["validator"],
        comments_case["admin"],
        comments_case["cpds"],
    ):
        assert can_view_project_task_comments(allowed_user, task) is True
        assert can_comment_project_task(allowed_user, task) is True
        assert can_view_project_task_comments(allowed_user, required_task) is True
        assert can_comment_project_task(allowed_user, required_task) is True

    for denied_user in (
        comments_case["outsider"],
        comments_case["other_mentor"],
        comments_case["other_validator"],
        comments_case["dept_validator"],
    ):
        assert can_view_project_task_comments(denied_user, task) is False
        assert can_comment_project_task(denied_user, task) is False

    comment = ProjectTaskComment.objects.create(
        task=task, author=author, text="Комментарий автора"
    )
    assert can_edit_project_task_comment(author, comment) is True
    assert can_delete_project_task_comment(author, comment) is True

    for non_author in (
        comments_case["captain"],
        comments_case["teammate"],
        comments_case["mentor"],
        comments_case["validator"],
        comments_case["admin"],
        comments_case["cpds"],
        comments_case["outsider"],
    ):
        assert can_edit_project_task_comment(non_author, comment) is False
        assert can_delete_project_task_comment(non_author, comment) is False

    # Исключённый из команды автор теряет права на чтение, добавление, редактирование и удаление
    comments_case["entry"].members.filter(user=author).delete()
    assert can_view_project_task_comments(author, task) is False
    assert can_comment_project_task(author, task) is False
    assert can_edit_project_task_comment(author, comment) is False
    assert can_delete_project_task_comment(author, comment) is False


def test_comment_dto_and_history_snapshot(comments_case):
    task = comments_case["task"]
    author = comments_case["author"]
    teammate = comments_case["teammate"]

    comment = ProjectTaskComment.objects.create(
        task=task, author=author, text="Проверка формата"
    )
    author_dto = ProjectTaskCommentDTO(comment, actor=author).to_dict()
    assert author_dto == {
        "id": comment.pk,
        "task_id": task.pk,
        "text": "Проверка формата",
        "author": {
            "id": author.pk,
            "first_name": "Борис",
            "last_name": "Иванов",
            "full_name": "Иванов Борис Сергеевич",
        },
        "created_at": author_dto["created_at"],
        "updated_at": None,
        "is_edited": False,
        "can_edit": True,
        "can_delete": True,
    }

    teammate_dto = ProjectTaskCommentDTO(comment, actor=teammate).to_dict()
    assert teammate_dto["can_edit"] is False
    assert teammate_dto["can_delete"] is False

    nameless = User.objects.create(email="nameless-comment@example.com")
    nameless_comment = ProjectTaskComment.objects.create(
        task=task, author=nameless, text="Без имени"
    )
    nameless_dto = ProjectTaskCommentDTO(nameless_comment, actor=nameless).to_dict()
    assert nameless_dto["author"] == {
        "id": nameless.pk,
        "first_name": "",
        "last_name": "",
        "full_name": f"Пользователь №{nameless.pk}",
    }

    event = record_task_comment_creation(comment, actor=author)
    assert event.kind == ProjectTaskEvent.Kind.COMMENT_ADDED
    assert event.actor == {"id": author.pk, "name": "Иванов Борис Сергеевич"}
    assert event.changes == {
        "comment": {
            "before": None,
            "after": {"id": comment.pk, "text": "Проверка формата"},
        }
    }


def test_comment_service_rejects_non_string_and_invalid_text(comments_case):
    service = ProjectTaskCommentService()
    entry = comments_case["entry"]
    task = comments_case["task"]
    author = comments_case["author"]

    for bad_text in (None, 123, "", "   ", "x" * (COMMENT_MAX_LENGTH + 1)):
        with pytest.raises(WorkflowValidationError):
            service.add_comment(
                actor=author,
                team_semester_id=entry.pk,
                task_id=task.pk,
                text=bad_text,
            )


def test_api_list_comments_empty_chronological_and_unpaginated(comments_case):
    entry = comments_case["entry"]
    task = comments_case["task"]
    url = reverse("workflow:task-comments", args=[entry.pk, task.pk])

    client = APIClient()
    assert client.get(url).status_code == 401

    for forbidden in (
        comments_case["outsider"],
        comments_case["other_mentor"],
        comments_case["other_validator"],
        comments_case["dept_validator"],
    ):
        client.force_authenticate(forbidden)
        assert client.get(url).status_code == 403

    client.force_authenticate(comments_case["teammate"])
    wrong_team_url = reverse("workflow:task-comments", args=[entry.pk + 99, task.pk])
    assert client.get(wrong_team_url).status_code == 404
    wrong_task_url = reverse("workflow:task-comments", args=[entry.pk, task.pk + 99])
    assert client.get(wrong_task_url).status_code == 404

    empty_res = client.get(url)
    assert empty_res.status_code == 200
    assert empty_res.json() == []

    # Создаём 25 комментариев (больше стандартного PAGE_SIZE = 20) для проверки отсутствия пагинации
    for idx in range(1, 26):
        speaker = comments_case["author"] if idx % 2 else comments_case["teammate"]
        ProjectTaskComment.objects.create(
            task=task, author=speaker, text=f"Комментарий {idx}"
        )

    res = client.get(url)
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)
    assert [item["text"] for item in data] == [f"Комментарий {idx}" for idx in range(1, 26)]
    assert data[0]["can_edit"] is False
    assert data[0]["can_delete"] is False
    assert data[1]["can_edit"] is True
    assert data[1]["can_delete"] is True


def test_api_create_comment_allowed_roles_validation_and_history_rollback(comments_case):
    entry = comments_case["entry"]
    task = comments_case["task"]
    required_task = comments_case["required_task"]
    url = reverse("workflow:task-comments", args=[entry.pk, task.pk])
    required_url = reverse("workflow:task-comments", args=[entry.pk, required_task.pk])

    client = APIClient()
    assert client.post(url, {"text": "Аноним"}, format="json").status_code == 401

    client.force_authenticate(comments_case["outsider"])
    assert client.post(url, {"text": "Чужой"}, format="json").status_code == 403

    client.force_authenticate(comments_case["author"])
    assert (
        client.post(
            reverse("workflow:task-comments", args=[entry.pk + 99, task.pk]),
            {"text": "Нет команды"},
            format="json",
        ).status_code
        == 404
    )

    # Успешное добавление с обрезкой пробелов и записью в историю
    res = client.post(url, {"text": "  Нужно проверить макет  "}, format="json")
    assert res.status_code == 201, res.data
    assert res.data["task_id"] == task.pk
    assert res.data["text"] == "Нужно проверить макет"
    assert res.data["author"] == {
        "id": comments_case["author"].pk,
        "first_name": "Борис",
        "last_name": "Иванов",
        "full_name": "Иванов Борис Сергеевич",
    }
    assert res.data["updated_at"] is None
    assert res.data["is_edited"] is False
    assert res.data["can_edit"] is True
    assert res.data["can_delete"] is True

    # История карточки содержит comment_added
    history_url = reverse("workflow:task-history", args=[entry.pk, task.pk])
    history_res = client.get(history_url)
    assert history_res.status_code == 200
    events = history_res.json()["results"]
    assert len(events) == 1
    assert events[0]["kind"] == "comment_added"
    assert events[0]["actor"] == {
        "id": comments_case["author"].pk,
        "name": "Иванов Борис Сергеевич",
    }
    assert events[0]["changes"] == {
        "comment": {
            "before": None,
            "after": {"id": res.data["id"], "text": "Нужно проверить макет"},
        }
    }

    # Допустимы 2000 символов после обрезки пробелов и комментарии от наставника/валидатора/admin/ЦПДС к обязательной задаче
    max_text = "  " + ("а" * COMMENT_MAX_LENGTH) + "  "
    for role_key in ("mentor", "validator", "admin", "cpds"):
        client.force_authenticate(comments_case[role_key])
        role_res = client.post(required_url, {"text": max_text}, format="json")
        assert role_res.status_code == 201
        assert len(role_res.data["text"]) == COMMENT_MAX_LENGTH

    # Отклонение невалидных текстов
    client.force_authenticate(comments_case["author"])
    for invalid_payload in (
        {},
        {"text": None},
        {"text": ""},
        {"text": "   \n\t  "},
        {"text": "x" * (COMMENT_MAX_LENGTH + 1)},
    ):
        bad_res = client.post(url, invalid_payload, format="json")
        assert bad_res.status_code == 400
        assert "text" in bad_res.data
    assert task.comments.count() == 1
    assert task.events.count() == 1

    # Откат создания комментария при сбое записи истории
    with (
        patch(
            "workflow.task_history.ProjectTaskEvent.objects.create",
            side_effect=RuntimeError,
        ),
        pytest.raises(RuntimeError),
    ):
        client.post(url, {"text": "Откатится"}, format="json")
    assert task.comments.count() == 1


def test_api_edit_comment_permissions_idempotency_and_history(comments_case):
    entry = comments_case["entry"]
    task = comments_case["task"]
    author = comments_case["author"]
    list_url = reverse("workflow:task-comments", args=[entry.pk, task.pk])

    client = APIClient()
    client.force_authenticate(author)
    created = client.post(list_url, {"text": "Первая версия"}, format="json").data
    detail_url = reverse(
        "workflow:task-comment-detail", args=[entry.pk, task.pk, created["id"]]
    )

    # Неавторизованный доступ и чужой контекст
    anon_client = APIClient()
    assert (
        anon_client.patch(detail_url, {"text": "Правка"}, format="json").status_code
        == 401
    )

    wrong_task_url = reverse(
        "workflow:task-comment-detail",
        args=[entry.pk, comments_case["required_task"].pk, created["id"]],
    )
    assert client.patch(wrong_task_url, {"text": "Правка"}, format="json").status_code == 404

    wrong_team_url = reverse(
        "workflow:task-comment-detail",
        args=[comments_case["other_entry"].pk, task.pk, created["id"]],
    )
    assert client.patch(wrong_team_url, {"text": "Правка"}, format="json").status_code == 404

    # Запрещено всем, кроме автора (включая admin, ЦПДС, капитана, наставника, участника)
    for other_key in ("admin", "cpds", "captain", "mentor", "validator", "teammate", "outsider"):
        client.force_authenticate(comments_case[other_key])
        assert client.patch(detail_url, {"text": "Чужая правка"}, format="json").status_code == 403

    # Редактирование автором + идемпотентность
    client.force_authenticate(author)
    for bad_payload in ({}, {"text": None}, {"text": "   "}, {"text": "x" * (COMMENT_MAX_LENGTH + 1)}):
        assert client.patch(detail_url, bad_payload, format="json").status_code == 400

    edited = client.patch(detail_url, {"text": "  Вторая версия  "}, format="json")
    assert edited.status_code == 200
    assert edited.data["text"] == "Вторая версия"
    assert edited.data["updated_at"] is not None
    assert edited.data["is_edited"] is True
    first_updated_at = edited.data["updated_at"]

    same = client.patch(detail_url, {"text": " Вторая версия "}, format="json")
    assert same.status_code == 200
    assert same.data["updated_at"] == first_updated_at
    assert same.data["is_edited"] is True

    # Редактирование не создаёт новое событие в истории, а снимок comment_added сохраняет исходный текст
    events = list(task.events.all())
    assert len(events) == 1
    assert events[0].kind == "comment_added"
    assert events[0].changes["comment"]["after"]["text"] == "Первая версия"

    # Исключённый из команды автор теряет право редактировать собственный комментарий
    entry.members.filter(user=author).delete()
    assert client.patch(detail_url, {"text": "После исключения"}, format="json").status_code == 403


def test_api_delete_comment_permissions_hard_delete_and_history(comments_case):
    entry = comments_case["entry"]
    task = comments_case["task"]
    author = comments_case["author"]
    list_url = reverse("workflow:task-comments", args=[entry.pk, task.pk])

    client = APIClient()
    client.force_authenticate(author)
    created = client.post(list_url, {"text": "Удаляемый комментарий"}, format="json").data
    detail_url = reverse(
        "workflow:task-comment-detail", args=[entry.pk, task.pk, created["id"]]
    )

    assert client.put(detail_url, {"text": "PUT"}, format="json").status_code == 405

    anon_client = APIClient()
    assert anon_client.delete(detail_url).status_code == 401

    wrong_task_url = reverse(
        "workflow:task-comment-detail",
        args=[entry.pk, comments_case["required_task"].pk, created["id"]],
    )
    assert client.delete(wrong_task_url).status_code == 404

    for other_key in ("admin", "cpds", "captain", "mentor", "validator", "teammate", "outsider"):
        client.force_authenticate(comments_case[other_key])
        assert client.delete(detail_url).status_code == 403

    # Исключённый автор не может удалить свой комментарий
    entry.members.filter(user=author).delete()
    client.force_authenticate(author)
    assert client.delete(detail_url).status_code == 403

    # Восстанавливаем членство и физически удаляем комментарий
    entry.members.create(user=author)
    delete_res = client.delete(detail_url)
    assert delete_res.status_code == 204
    assert not ProjectTaskComment.objects.filter(pk=created["id"]).exists()
    assert client.get(list_url).json() == []
    assert client.delete(detail_url).status_code == 404

    # Удаление не создаёт событий в истории
    events = list(task.events.all())
    assert len(events) == 1
    assert events[0].kind == "comment_added"
    assert events[0].changes["comment"]["after"]["text"] == "Удаляемый комментарий"


def test_comments_and_history_openapi_schema():
    schema = SchemaGenerator().get_schema(public=True)
    components = schema["components"]["schemas"]

    comments_path = schema["paths"][
        "/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/comments/"
    ]
    assert set(comments_path.keys()) == {"get", "post"}
    get_schema = comments_path["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert get_schema["type"] == "array"
    assert get_schema["items"]["$ref"].endswith("/ProjectTaskComment")

    post_ref = comments_path["post"]["responses"]["201"]["content"]["application/json"]["schema"]["$ref"]
    assert post_ref.endswith("/ProjectTaskComment")

    detail_path = schema["paths"][
        "/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/comments/{comment_id}/"
    ]
    assert set(detail_path.keys()) == {"patch", "delete"}
    assert "200" in detail_path["patch"]["responses"]
    assert "204" in detail_path["delete"]["responses"]

    comment_props = components["ProjectTaskComment"]["properties"]
    assert set(comment_props) == {
        "id",
        "task_id",
        "text",
        "author",
        "created_at",
        "updated_at",
        "is_edited",
        "can_edit",
        "can_delete",
    }
    author_props = components["ProjectTaskCommentAuthor"]["properties"]
    assert set(author_props) == {"id", "first_name", "last_name", "full_name"}

    kind_schema = components["ProjectTaskEvent"]["properties"]["kind"]
    if "$ref" in kind_schema:
        kind_schema = components[kind_schema["$ref"].rsplit("/", 1)[-1]]
    assert {"created", "updated", "comment_added"} <= set(kind_schema["enum"])
