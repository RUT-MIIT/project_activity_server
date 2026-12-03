from datetime import date
import io
from unittest.mock import patch

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import Department, Role, Semester, User
from showcase.models import Institute, ProjectApplication
from teams.models import Direction, StudyGroup, Team, TeamSemester
from workflow.constants import ARTIFACT_MAX_FILE_SIZE_BYTES
from workflow.dto.artifact import ProjectTaskArtifactDTO, build_artifact_url
from workflow.models import (
    ActivityArea,
    ProjectStage,
    ProjectStageSet,
    ProjectTask,
    ProjectTaskArtifact,
    ProjectTaskEvent,
    TaskStatus,
)
from workflow.task_access import (
    can_add_project_task_artifact,
    can_view_project_task_artifacts,
)
from workflow.task_history import record_task_artifact_creation


class InMemoryS3LikeStorage(Storage):
    """Имитация S3-хранилища (django-storages): без локального .path."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.deleted_keys: list[str] = []

    def _open(self, name: str, mode: str = "rb"):
        if name not in self.objects:
            raise FileNotFoundError(name)
        return ContentFile(self.objects[name], name=name)

    def _save(self, name: str, content) -> str:
        data = content.read()
        self.objects[name] = data if isinstance(data, bytes) else data.encode("utf-8")
        return name

    def exists(self, name: str) -> bool:
        return name in self.objects

    def delete(self, name: str) -> None:
        self.deleted_keys.append(name)
        self.objects.pop(name, None)

    def size(self, name: str) -> int:
        return len(self.objects[name])

    def path(self, name: str) -> str:
        raise NotImplementedError("S3 storage does not support local filesystem paths.")


@pytest.fixture
def artifacts_case(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    call_command("import_workflow_task_statuses")

    captain = User.objects.create(
        email="art-captain@example.com",
        first_name="Анна",
        last_name="Смирнова",
    )
    author = User.objects.create(
        email="art-author@example.com",
        first_name="Борис",
        last_name="Иванов",
        middle_name="Сергеевич",
    )
    teammate = User.objects.create(
        email="art-teammate@example.com",
        first_name="Глеб",
        last_name="Петров",
    )
    outsider = User.objects.create(
        email="art-outsider@example.com",
        first_name="Дарья",
        last_name="Сидорова",
    )

    department = Department.objects.create(name="Институт", short_name="ИНСТ")
    other_department = Department.objects.create(
        name="Другой институт", short_name="ДРИН"
    )
    institute = Institute.objects.create(
        code="art", name="Институт артефактов", position=1, department=department
    )
    direction = Direction.objects.create(
        code="art", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    study_group = StudyGroup.objects.create(
        name="Группа", direction=direction, institute=institute
    )

    semester = Semester.objects.create(code="art-sem", name="Semester", position=1)
    entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Artifacts Team", home_study_group=study_group),
        semester=semester,
        captain=captain,
        project_application=ProjectApplication.objects.create(
            title="Artifacts Project"
        ),
    )
    entry.members.create(user=author)
    entry.members.create(user=teammate)

    other_entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Other Art Team"),
        semester=semester,
        captain=outsider,
        project_application=ProjectApplication.objects.create(title="Other Project"),
    )

    mentor_role, _ = Role.objects.get_or_create(
        code="mentor", defaults={"name": "Mentor"}
    )
    mentor = User.objects.create(
        email="art-mentor@example.com",
        first_name="Елена",
        last_name="Волкова",
        role=mentor_role,
    )
    entry.mentors.add(mentor)
    other_mentor = User.objects.create(
        email="art-other-mentor@example.com",
        first_name="Игорь",
        last_name="Орлов",
        role=mentor_role,
    )

    validator_role, _ = Role.objects.get_or_create(
        code="institute_validator", defaults={"name": "Validator"}
    )
    validator = User.objects.create(
        email="art-validator@example.com",
        first_name="Жанна",
        last_name="Соколова",
        role=validator_role,
        department=department,
    )
    other_validator = User.objects.create(
        email="art-other-validator@example.com",
        first_name="Олег",
        last_name="Морозов",
        role=validator_role,
        department=other_department,
    )

    dept_validator_role, _ = Role.objects.get_or_create(
        code="department_validator", defaults={"name": "Department Validator"}
    )
    dept_validator = User.objects.create(
        email="art-dept-validator@example.com",
        first_name="Нина",
        last_name="Белова",
        role=dept_validator_role,
        department=department,
    )

    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})
    admin_user = User.objects.create(
        email="art-admin@example.com",
        first_name="Админ",
        last_name="Порталов",
        role=admin_role,
    )

    cpds_role, _ = Role.objects.get_or_create(code="cpds", defaults={"name": "CPDS"})
    cpds_user = User.objects.create(
        email="art-cpds@example.com",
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
        title="Задача с артефактами",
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
        "media_root": tmp_path / "media",
    }


def test_artifact_domain_access_rules(artifacts_case):
    task = artifacts_case["task"]
    required_task = artifacts_case["required_task"]

    for allowed_user in (
        artifacts_case["captain"],
        artifacts_case["author"],
        artifacts_case["teammate"],
        artifacts_case["mentor"],
        artifacts_case["validator"],
        artifacts_case["admin"],
        artifacts_case["cpds"],
    ):
        assert can_view_project_task_artifacts(allowed_user, task) is True
        assert can_add_project_task_artifact(allowed_user, task) is True
        assert can_view_project_task_artifacts(allowed_user, required_task) is True
        assert can_add_project_task_artifact(allowed_user, required_task) is True

    for denied_user in (
        artifacts_case["outsider"],
        artifacts_case["other_mentor"],
        artifacts_case["other_validator"],
        artifacts_case["dept_validator"],
    ):
        assert can_view_project_task_artifacts(denied_user, task) is False
        assert can_add_project_task_artifact(denied_user, task) is False

    artifacts_case["entry"].members.filter(user=artifacts_case["author"]).delete()
    assert can_view_project_task_artifacts(artifacts_case["author"], task) is False
    assert can_add_project_task_artifact(artifacts_case["author"], task) is False


def test_artifact_dto_and_history_snapshot(artifacts_case):
    entry = artifacts_case["entry"]
    task = artifacts_case["task"]
    author = artifacts_case["author"]

    link_artifact = ProjectTaskArtifact.objects.create(
        task=task,
        author=author,
        type=ProjectTaskArtifact.Type.LINK,
        title="Макет",
        external_url="https://example.com/figma",
    )
    dto = ProjectTaskArtifactDTO(link_artifact).to_dict()
    assert dto == {
        "id": link_artifact.pk,
        "task_id": task.pk,
        "title": "Макет",
        "type": "link",
        "url": "https://example.com/figma",
        "original_name": None,
        "mime_type": None,
        "size": None,
        "author": {
            "id": author.pk,
            "first_name": "Борис",
            "last_name": "Иванов",
            "full_name": "Иванов Борис Сергеевич",
        },
        "created_at": dto["created_at"],
    }

    file_artifact = ProjectTaskArtifact.objects.create(
        task=task,
        author=author,
        type=ProjectTaskArtifact.Type.FILE,
        title="Отчёт",
        file=ContentFile(b"%PDF-1.4 test", name="report.pdf"),
        original_name="report.pdf",
        mime_type="application/pdf",
        file_size=13,
    )
    expected_download_url = reverse(
        "workflow:task-artifact-download",
        args=[entry.pk, task.pk, file_artifact.pk],
    )
    assert build_artifact_url(file_artifact) == expected_download_url
    file_dto = ProjectTaskArtifactDTO(file_artifact).to_dict()
    assert file_dto["url"] == expected_download_url
    assert file_dto["original_name"] == "report.pdf"
    assert file_dto["mime_type"] == "application/pdf"
    assert file_dto["size"] == 13

    event = record_task_artifact_creation(
        file_artifact, actor=author, url=expected_download_url
    )
    assert event.kind == ProjectTaskEvent.Kind.ARTIFACT_ADDED
    assert event.actor == {"id": author.pk, "name": "Иванов Борис Сергеевич"}
    assert event.changes == {
        "artifact": {
            "before": None,
            "after": {
                "id": file_artifact.pk,
                "title": "Отчёт",
                "type": "file",
                "url": expected_download_url,
                "original_name": "report.pdf",
            },
        }
    }


def test_api_list_artifacts_newest_first_unpaginated_and_immutable(artifacts_case):
    entry = artifacts_case["entry"]
    task = artifacts_case["task"]
    url = reverse("workflow:task-artifacts", args=[entry.pk, task.pk])

    client = APIClient()
    assert client.get(url).status_code == 401

    for forbidden in (
        artifacts_case["outsider"],
        artifacts_case["other_mentor"],
        artifacts_case["other_validator"],
        artifacts_case["dept_validator"],
    ):
        client.force_authenticate(forbidden)
        assert client.get(url).status_code == 403

    client.force_authenticate(artifacts_case["teammate"])
    assert (
        client.get(
            reverse("workflow:task-artifacts", args=[entry.pk + 99, task.pk])
        ).status_code
        == 404
    )
    assert (
        client.get(
            reverse("workflow:task-artifacts", args=[entry.pk, task.pk + 99])
        ).status_code
        == 404
    )

    assert client.get(url).json() == []

    # 25 артефактов (> стандартного PAGE_SIZE = 20), порядок от новых к старым
    for idx in range(1, 26):
        ProjectTaskArtifact.objects.create(
            task=task,
            author=artifacts_case["author"],
            type=ProjectTaskArtifact.Type.LINK,
            title=f"Артефакт {idx}",
            external_url=f"https://example.com/{idx}",
        )

    res = client.get(url)
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)
    assert [item["title"] for item in data] == [
        f"Артефакт {idx}" for idx in range(25, 0, -1)
    ]

    # Удаление и редактирование запрещены (405)
    assert client.delete(url).status_code == 405
    assert client.patch(url, {"title": "Новое"}, format="json").status_code == 405
    assert client.put(url, {"title": "Новое"}, format="json").status_code == 405


def test_api_add_link_artifact_validation_and_history(artifacts_case):
    entry = artifacts_case["entry"]
    task = artifacts_case["task"]
    required_task = artifacts_case["required_task"]
    url = reverse("workflow:task-artifacts", args=[entry.pk, task.pk])
    required_url = reverse("workflow:task-artifacts", args=[entry.pk, required_task.pk])

    client = APIClient()
    assert (
        client.post(
            url,
            {"type": "link", "title": "Аноним", "url": "https://example.com"},
            format="json",
        ).status_code
        == 401
    )

    client.force_authenticate(artifacts_case["outsider"])
    assert (
        client.post(
            url,
            {"type": "link", "title": "Чужой", "url": "https://example.com"},
            format="json",
        ).status_code
        == 403
    )

    # Добавление через JSON с обрезкой пробелов и записью в историю
    client.force_authenticate(artifacts_case["author"])
    res = client.post(
        url,
        {
            "type": "link",
            "title": "  Макет Figma  ",
            "url": "  https://example.com/design?tab=1  ",
        },
        format="json",
    )
    assert res.status_code == 201, res.data
    assert res.data["title"] == "Макет Figma"
    assert res.data["type"] == "link"
    assert res.data["url"] == "https://example.com/design?tab=1"
    assert res.data["original_name"] is None
    assert res.data["mime_type"] is None
    assert res.data["size"] is None
    assert res.data["author"]["id"] == artifacts_case["author"].pk

    history_url = reverse("workflow:task-history", args=[entry.pk, task.pk])
    history_events = client.get(history_url).json()["results"]
    assert len(history_events) == 1
    assert history_events[0]["kind"] == "artifact_added"
    assert history_events[0]["changes"] == {
        "artifact": {
            "before": None,
            "after": {
                "id": res.data["id"],
                "title": "Макет Figma",
                "type": "link",
                "url": "https://example.com/design?tab=1",
                "original_name": None,
            },
        }
    }

    # Добавление link через multipart и всеми уполномоченными ролями к обязательной карточке
    for role_key in ("mentor", "validator", "admin", "cpds"):
        client.force_authenticate(artifacts_case[role_key])
        role_res = client.post(
            required_url,
            {
                "type": "link",
                "title": f"Ссылка от {role_key}",
                "url": "http://example.org/docs",
            },
            format="multipart",
        )
        assert role_res.status_code == 201

    # Невалидные запросы для link
    client.force_authenticate(artifacts_case["author"])
    for invalid_payload in (
        {"type": "invalid", "title": "Тест", "url": "https://example.com"},
        {"type": "link", "title": "   ", "url": "https://example.com"},
        {"type": "link", "title": "x" * 256, "url": "https://example.com"},
        {"type": "link", "title": "Без URL"},
        {"type": "link", "title": "Пустой URL", "url": "   "},
        {"type": "link", "title": "XSS", "url": "javascript:alert(1)"},
        {"type": "link", "title": "FTP", "url": "ftp://example.com/file"},
        {"type": "link", "title": "File", "url": "file:///etc/passwd"},
        {
            "type": "link",
            "title": "Длинный URL",
            "url": "https://example.com/" + ("a" * 2050),
        },
    ):
        assert client.post(url, invalid_payload, format="json").status_code == 400

    # Конфликт: link + file
    conflict_res = client.post(
        url,
        {
            "type": "link",
            "title": "Конфликт",
            "url": "https://example.com",
            "file": SimpleUploadedFile("doc.pdf", b"%PDF-1.4"),
        },
        format="multipart",
    )
    assert conflict_res.status_code == 400
    assert "file" in conflict_res.data
    assert task.artifacts.count() == 1
    assert task.events.count() == 1


def test_api_add_file_artifact_validation_and_rollback(artifacts_case):
    entry = artifacts_case["entry"]
    task = artifacts_case["task"]
    url = reverse("workflow:task-artifacts", args=[entry.pk, task.pk])
    media_root = artifacts_case["media_root"]

    client = APIClient()
    client.force_authenticate(artifacts_case["author"])

    # Успешная загрузка файла с кириллическим именем и проверка безопасного ключа
    uploaded = SimpleUploadedFile(
        "Отчёт по этапу.pdf",
        b"%PDF-1.4 sample content",
        content_type="text/html",  # Попытка подмены Content-Type игнорируется в пользу mimetypes
    )
    res = client.post(
        url,
        {"type": "file", "title": "  Итоговый отчёт  ", "file": uploaded},
        format="multipart",
    )
    assert res.status_code == 201, res.data
    artifact = ProjectTaskArtifact.objects.get(pk=res.data["id"])
    assert artifact.file.name.startswith(
        f"workflow/task_artifacts/ts_{entry.pk}/task_{task.pk}/"
    )
    assert artifact.file.name.endswith(".pdf")
    assert "Отчёт" not in artifact.file.name

    expected_download_url = reverse(
        "workflow:task-artifact-download", args=[entry.pk, task.pk, artifact.pk]
    )
    assert res.data["title"] == "Итоговый отчёт"
    assert res.data["type"] == "file"
    assert res.data["url"] == expected_download_url
    assert res.data["original_name"] == "Отчёт по этапу.pdf"
    assert res.data["mime_type"] == "application/pdf"
    assert res.data["size"] == len(b"%PDF-1.4 sample content")

    # Проверка истории
    event = task.events.get()
    assert event.kind == "artifact_added"
    assert event.changes["artifact"]["after"] == {
        "id": artifact.pk,
        "title": "Итоговый отчёт",
        "type": "file",
        "url": expected_download_url,
        "original_name": "Отчёт по этапу.pdf",
    }

    # Невалидные загрузки не должны сохранять файлы в хранилище
    files_before = list(media_root.rglob("*")) if media_root.exists() else []
    for bad_data in (
        {"type": "file", "title": "Без файла"},
        {
            "type": "file",
            "title": "SVG запрещён",
            "file": SimpleUploadedFile("xss.svg", b"<svg/>"),
        },
        {
            "type": "file",
            "title": "HTML запрещён",
            "file": SimpleUploadedFile("index.html", b"<html></html>"),
        },
        {
            "type": "file",
            "title": "EXE запрещён",
            "file": SimpleUploadedFile("run.exe", b"MZ"),
        },
        {
            "type": "file",
            "title": "Без расширения",
            "file": SimpleUploadedFile("README", b"hello"),
        },
        {
            "type": "file",
            "title": "Пустой файл",
            "file": SimpleUploadedFile("empty.pdf", b""),
        },
        {
            "type": "file",
            "title": "Слишком большой",
            "file": SimpleUploadedFile(
                "huge.pdf", b"0" * (ARTIFACT_MAX_FILE_SIZE_BYTES + 1)
            ),
        },
        {
            "type": "file",
            "title": "Конфликт с URL",
            "url": "https://example.com",
            "file": SimpleUploadedFile("ok.pdf", b"%PDF"),
        },
    ):
        bad_res = client.post(url, bad_data, format="multipart")
        assert bad_res.status_code == 400, (bad_data["title"], bad_res.data)

    files_after_bad = list(media_root.rglob("*")) if media_root.exists() else []
    assert files_after_bad == files_before
    assert task.artifacts.count() == 1

    # Откат БД и удаление файла из storage при сбое записи истории
    with (
        patch(
            "workflow.task_history.ProjectTaskEvent.objects.create",
            side_effect=RuntimeError,
        ),
        pytest.raises(RuntimeError),
    ):
        client.post(
            url,
            {
                "type": "file",
                "title": "Откатится",
                "file": SimpleUploadedFile("rollback.txt", b"rollback data"),
            },
            format="multipart",
        )

    assert task.artifacts.count() == 1
    files_after_rollback = [p for p in media_root.rglob("*") if p.is_file()]
    assert len(files_after_rollback) == 1


def test_api_download_file_and_s3_compatible_storage(artifacts_case, monkeypatch):
    s3_storage = InMemoryS3LikeStorage()
    monkeypatch.setattr(ProjectTaskArtifact._meta.get_field("file"), "storage", s3_storage)

    entry = artifacts_case["entry"]
    task = artifacts_case["task"]
    list_url = reverse("workflow:task-artifacts", args=[entry.pk, task.pk])

    client = APIClient()
    client.force_authenticate(artifacts_case["author"])

    # Загружаем PDF, ZIP и ссылку в S3-подобный storage (без .path)
    pdf_bytes = b"%PDF-1.4 s3-content"
    pdf_res = client.post(
        list_url,
        {
            "type": "file",
            "title": "PDF документ",
            "file": SimpleUploadedFile("specs.pdf", pdf_bytes),
        },
        format="multipart",
    )
    assert pdf_res.status_code == 201, pdf_res.data
    pdf_download_url = pdf_res.data["url"]

    zip_bytes = b"PK\x03\x04zipdata"
    zip_res = client.post(
        list_url,
        {
            "type": "file",
            "title": "Архив исходников",
            "file": SimpleUploadedFile("bundle.zip", zip_bytes),
        },
        format="multipart",
    )
    assert zip_res.status_code == 201
    zip_download_url = zip_res.data["url"]

    link_res = client.post(
        list_url,
        {"type": "link", "title": "Внешняя", "url": "https://example.com"},
        format="json",
    )
    assert link_res.status_code == 201
    link_download_url = reverse(
        "workflow:task-artifact-download", args=[entry.pk, task.pk, link_res.data["id"]]
    )

    assert len(s3_storage.objects) == 2

    # Права на скачивание: 401 без токена, 403 постороннему/исключённому, 404 для link и чужой команды
    anon_client = APIClient()
    assert anon_client.get(pdf_download_url).status_code == 401

    client.force_authenticate(artifacts_case["outsider"])
    assert client.get(pdf_download_url).status_code == 403

    client.force_authenticate(artifacts_case["teammate"])
    assert client.get(link_download_url).status_code == 404
    assert (
        client.get(
            reverse(
                "workflow:task-artifact-download",
                args=[artifacts_case["other_entry"].pk, task.pk, pdf_res.data["id"]],
            )
        ).status_code
        == 404
    )
    assert client.delete(pdf_download_url).status_code == 405

    # Скачивание PDF по умолчанию -> attachment + nosniff
    dl_pdf = client.get(pdf_download_url)
    assert dl_pdf.status_code == 200
    assert b"".join(dl_pdf.streaming_content) == pdf_bytes
    assert dl_pdf["X-Content-Type-Options"] == "nosniff"
    assert dl_pdf["Content-Disposition"].startswith("attachment;")
    assert "specs.pdf" in dl_pdf["Content-Disposition"]

    # Безопасный inline-предпросмотр PDF при ?inline=1
    inline_pdf = client.get(f"{pdf_download_url}?inline=1")
    assert inline_pdf.status_code == 200
    assert b"".join(inline_pdf.streaming_content) == pdf_bytes
    assert inline_pdf["X-Content-Type-Options"] == "nosniff"
    assert inline_pdf["Content-Disposition"].startswith("inline;")

    # Для ZIP даже с ?inline=1 отдаётся attachment
    inline_zip = client.get(f"{zip_download_url}?inline=1")
    assert inline_zip.status_code == 200
    assert b"".join(inline_zip.streaming_content) == zip_bytes
    assert inline_zip["X-Content-Type-Options"] == "nosniff"
    assert inline_zip["Content-Disposition"].startswith("attachment;")

    # Исключённый из команды участник теряет доступ к скачиванию
    entry.members.filter(user=artifacts_case["teammate"]).delete()
    assert client.get(pdf_download_url).status_code == 403

    # Если объект удалён в S3 вне приложения -> 404
    client.force_authenticate(artifacts_case["captain"])
    pdf_obj = ProjectTaskArtifact.objects.get(pk=pdf_res.data["id"])
    s3_storage.delete(pdf_obj.file.name)
    assert client.get(pdf_download_url).status_code == 404

    # Откат при сбое истории вызывает s3_storage.delete(...)
    before_count = len(s3_storage.objects)
    with (
        patch(
            "workflow.task_history.ProjectTaskEvent.objects.create",
            side_effect=RuntimeError,
        ),
        pytest.raises(RuntimeError),
    ):
        client.post(
            list_url,
            {
                "type": "file",
                "title": "S3 откат",
                "file": SimpleUploadedFile("s3fail.png", b"\x89PNG\r\n\x1a\n"),
            },
            format="multipart",
        )
    assert len(s3_storage.objects) == before_count
    assert any(key.endswith(".png") for key in s3_storage.deleted_keys)

    # Попытка загрузки посторонним не записывает файл в S3
    client.force_authenticate(artifacts_case["outsider"])
    assert (
        client.post(
            list_url,
            {
                "type": "file",
                "title": "Чужой файл",
                "file": SimpleUploadedFile("hack.pdf", io.BytesIO(b"%PDF").read()),
            },
            format="multipart",
        ).status_code
        == 403
    )
    assert len(s3_storage.objects) == before_count


def test_artifacts_and_history_openapi_schema():
    schema = SchemaGenerator().get_schema(public=True)
    components = schema["components"]["schemas"]

    artifacts_path = schema["paths"][
        "/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/artifacts/"
    ]
    assert set(artifacts_path.keys()) == {"get", "post"}
    get_schema = artifacts_path["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert get_schema["type"] == "array"
    assert get_schema["items"]["$ref"].endswith("/ProjectTaskArtifact")

    post_content = artifacts_path["post"]["requestBody"]["content"]
    assert "application/json" in post_content
    assert "multipart/form-data" in post_content
    post_ref = artifacts_path["post"]["responses"]["201"]["content"][
        "application/json"
    ]["schema"]["$ref"]
    assert post_ref.endswith("/ProjectTaskArtifact")

    download_path = schema["paths"][
        "/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/artifacts/{artifact_id}/download/"
    ]
    assert set(download_path.keys()) == {"get"}
    assert any(
        param["name"] == "inline" for param in download_path["get"]["parameters"]
    )
    assert "200" in download_path["get"]["responses"]

    artifact_props = components["ProjectTaskArtifact"]["properties"]
    assert set(artifact_props) == {
        "id",
        "task_id",
        "title",
        "type",
        "url",
        "original_name",
        "mime_type",
        "size",
        "author",
        "created_at",
    }
    author_props = components["ProjectTaskArtifactAuthor"]["properties"]
    assert set(author_props) == {"id", "first_name", "last_name", "full_name"}

    kind_schema = components["ProjectTaskEvent"]["properties"]["kind"]
    if "$ref" in kind_schema:
        kind_schema = components[kind_schema["$ref"].rsplit("/", 1)[-1]]
    assert {"created", "updated", "comment_added", "artifact_added"} <= set(
        kind_schema["enum"]
    )
