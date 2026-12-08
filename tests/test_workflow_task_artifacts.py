from datetime import date, timedelta
import io
from unittest.mock import patch

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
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


def test_team_artifacts_access_and_project_requirement(artifacts_case):
    entry = artifacts_case["entry"]
    url = reverse("workflow:team-artifacts", args=[entry.pk])

    client = APIClient()
    assert client.get(url).status_code == 401

    for denied_key in (
        "outsider",
        "other_mentor",
        "other_validator",
        "dept_validator",
    ):
        client.force_authenticate(artifacts_case[denied_key])
        assert client.get(url).status_code == 403, denied_key

    client.force_authenticate(artifacts_case["captain"])
    assert (
        client.get(reverse("workflow:team-artifacts", args=[999999])).status_code == 404
    )
    assert client.post(url, {}, format="json").status_code == 405
    assert client.delete(url).status_code == 405

    for allowed_key in (
        "captain",
        "author",
        "teammate",
        "mentor",
        "validator",
        "admin",
        "cpds",
    ):
        client.force_authenticate(artifacts_case[allowed_key])
        resp = client.get(url)
        assert resp.status_code == 200, allowed_key
        assert resp.data == []

    # Команда без проекта -> 400
    entry.project_application = None
    entry.save(update_fields=["project_application"])
    client.force_authenticate(artifacts_case["captain"])
    no_proj_resp = client.get(url)
    assert no_proj_resp.status_code == 400
    assert "team_semester_id" in no_proj_resp.data


def test_team_artifacts_lists_all_types_authors_archived_filters_and_sorting(
    artifacts_case,
):
    entry = artifacts_case["entry"]
    other_entry = artifacts_case["other_entry"]
    task = artifacts_case["task"]
    required_task = artifacts_case["required_task"]
    stage = task.stage

    archived_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status_id=5,
        created_by=artifacts_case["captain"],
        title="Архивная задача с артефактом",
        description="Секретное описание архивной задачи",
    )
    other_task = ProjectTask.objects.create(
        team_semester=other_entry,
        stage=stage,
        status_id=1,
        created_by=artifacts_case["outsider"],
        title="Чужая задача",
        description="Не должна попасть",
    )

    client = APIClient()

    # Создаём артефакты разных авторов, типов и задач
    client.force_authenticate(artifacts_case["author"])
    task_art_url = reverse("workflow:task-artifacts", args=[entry.pk, task.pk])
    res1 = client.post(
        task_art_url,
        {"type": "link", "title": "Репозиторий", "url": "https://example.com/repo"},
        format="json",
    )
    assert res1.status_code == 201

    client.force_authenticate(artifacts_case["teammate"])
    req_art_url = reverse("workflow:task-artifacts", args=[entry.pk, required_task.pk])
    res2 = client.post(
        req_art_url,
        {
            "type": "file",
            "title": "Пояснительная записка",
            "file": SimpleUploadedFile("note.pdf", b"%PDF-1.4\ntest", "application/pdf"),
        },
        format="multipart",
    )
    assert res2.status_code == 201

    client.force_authenticate(artifacts_case["captain"])
    arch_art_url = reverse("workflow:task-artifacts", args=[entry.pk, archived_task.pk])
    res3 = client.post(
        arch_art_url,
        {"type": "link", "title": "Архивная ссылка", "url": "https://example.com/arch"},
        format="json",
    )
    assert res3.status_code == 201

    client.force_authenticate(artifacts_case["outsider"])
    other_art_url = reverse("workflow:task-artifacts", args=[other_entry.pk, other_task.pk])
    assert (
        client.post(
            other_art_url,
            {"type": "link", "title": "Чужой артефакт", "url": "https://example.com/x"},
            format="json",
        ).status_code
        == 201
    )

    # Проверяем явную сортировку по (-created_at, -id):
    # выставляем res1 самую свежую created_at, а res2 и res3 — одинаковую более раннюю (tie-breaker по -id: res3 > res2)
    t_old = timezone.now() - timedelta(minutes=10)
    t_new = timezone.now()
    ProjectTaskArtifact.objects.filter(pk=res1.data["id"]).update(created_at=t_new)
    ProjectTaskArtifact.objects.filter(pk__in=[res2.data["id"], res3.data["id"]]).update(
        created_at=t_old
    )

    client.force_authenticate(artifacts_case["teammate"])
    team_url = reverse("workflow:team-artifacts", args=[entry.pk])
    all_resp = client.get(team_url)
    assert all_resp.status_code == 200
    assert [item["id"] for item in all_resp.data] == [
        res1.data["id"],
        res3.data["id"],
        res2.data["id"],
    ]

    # Проверка структуры элементов
    first_link = all_resp.data[0]
    assert first_link == {
        "id": res1.data["id"],
        "title": "Репозиторий",
        "type": "link",
        "url": "https://example.com/repo",
        "original_name": None,
        "mime_type": None,
        "size": None,
        "author": {
            "id": artifacts_case["author"].pk,
            "first_name": "Борис",
            "last_name": "Иванов",
            "full_name": "Иванов Борис Сергеевич",
        },
        "task": {"id": task.pk, "title": task.title},
        "created_at": timezone.localtime(t_new).isoformat(),
    }

    archived_link = all_resp.data[1]
    assert archived_link["task"] == {"id": archived_task.pk, "title": archived_task.title}

    file_item = all_resp.data[2]
    assert file_item == {
        "id": res2.data["id"],
        "title": "Пояснительная записка",
        "type": "file",
        "url": reverse(
            "workflow:task-artifact-download",
            args=[entry.pk, required_task.pk, res2.data["id"]],
        ),
        "original_name": "note.pdf",
        "mime_type": "application/pdf",
        "size": len(b"%PDF-1.4\ntest"),
        "author": {
            "id": artifacts_case["teammate"].pk,
            "first_name": "Глеб",
            "last_name": "Петров",
            "full_name": "Петров Глеб",
        },
        "task": {"id": required_task.pk, "title": required_task.title},
        "created_at": timezone.localtime(t_old).isoformat(),
    }
    # Файловый URL из ответа реально скачивается
    dl_resp = client.get(file_item["url"])
    assert dl_resp.status_code == 200
    assert b"".join(dl_resp.streaming_content) == b"%PDF-1.4\ntest"

    # Фильтрация ?type=file / ?type=link / ?type= / невалидный type
    file_only = client.get(team_url, {"type": "file"})
    assert file_only.status_code == 200
    assert [item["id"] for item in file_only.data] == [res2.data["id"]]

    link_only = client.get(team_url, {"type": "link"})
    assert link_only.status_code == 200
    assert [item["id"] for item in link_only.data] == [
        res1.data["id"],
        res3.data["id"],
    ]

    empty_type = client.get(team_url, {"type": ""})
    assert empty_type.status_code == 200
    assert len(empty_type.data) == 3

    invalid_type = client.get(team_url, {"type": "invalid"})
    assert invalid_type.status_code == 400
    assert "type" in invalid_type.data


def test_team_artifacts_has_no_n_plus_one_and_defers_task_description(artifacts_case):
    entry = artifacts_case["entry"]
    stage = artifacts_case["task"].stage
    team_url = reverse("workflow:team-artifacts", args=[entry.pk])

    ProjectTaskArtifact.objects.create(
        task=artifacts_case["task"],
        author=artifacts_case["author"],
        type=ProjectTaskArtifact.Type.LINK,
        title="Начальный артефакт",
        external_url="https://example.com/0",
    )

    client = APIClient()
    client.force_authenticate(artifacts_case["teammate"])

    with CaptureQueriesContext(connection) as small_ctx:
        small_resp = client.get(team_url)
    assert small_resp.status_code == 200
    assert len(small_resp.data) == 1
    small_sql = [q["sql"] for q in small_ctx.captured_queries]
    task_selects = [
        sql
        for sql in small_sql
        if "workflow_projecttask" in sql and "SELECT" in sql.upper()
    ]
    assert task_selects
    assert all('"workflow_projecttask"."description"' not in sql for sql in task_selects)

    authors = [
        artifacts_case["captain"],
        artifacts_case["author"],
        artifacts_case["teammate"],
        artifacts_case["mentor"],
    ]
    for i in range(1, 10):
        extra_task = ProjectTask.objects.create(
            team_semester=entry,
            stage=stage,
            status_id=(i % 5) + 1,
            created_by=authors[i % len(authors)],
            title=f"Доп. задача {i}",
            description="Очень длинное описание задачи " * 50,
        )
        ProjectTaskArtifact.objects.create(
            task=extra_task,
            author=authors[i % len(authors)],
            type=ProjectTaskArtifact.Type.LINK,
            title=f"Артефакт {i}",
            external_url=f"https://example.com/{i}",
        )

    with CaptureQueriesContext(connection) as large_ctx:
        large_resp = client.get(team_url)
    assert large_resp.status_code == 200
    assert len(large_resp.data) == 10
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)


def test_team_artifacts_openapi_schema():
    schema = SchemaGenerator().get_schema(public=True)
    components = schema["components"]["schemas"]

    team_artifacts_path = schema["paths"][
        "/api/workflow/team-semesters/{team_semester_id}/artifacts/"
    ]
    assert set(team_artifacts_path.keys()) == {"get"}
    assert any(
        param["name"] == "type" for param in team_artifacts_path["get"]["parameters"]
    )
    get_schema = team_artifacts_path["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert get_schema["type"] == "array"
    assert get_schema["items"]["$ref"].endswith("/ProjectTeamArtifact")

    props = components["ProjectTeamArtifact"]["properties"]
    assert set(props) == {
        "id",
        "title",
        "type",
        "url",
        "original_name",
        "mime_type",
        "size",
        "author",
        "task",
        "created_at",
    }
    assert set(components["ProjectTeamArtifactAuthor"]["properties"]) == {
        "id",
        "first_name",
        "last_name",
        "full_name",
    }
    assert set(components["ProjectTeamArtifactTask"]["properties"]) == {
        "id",
        "title",
    }


def test_team_recent_artifacts_access_validation_and_limits(artifacts_case):
    entry = artifacts_case["entry"]
    other_entry = artifacts_case["other_entry"]
    task = artifacts_case["task"]
    required_task = artifacts_case["required_task"]
    stage = task.stage
    recent_url = reverse("workflow:team-artifacts-recent", args=[entry.pk])

    client = APIClient()
    assert client.get(recent_url).status_code == 401

    for denied_key in (
        "outsider",
        "other_mentor",
        "other_validator",
        "dept_validator",
    ):
        client.force_authenticate(artifacts_case[denied_key])
        assert client.get(recent_url).status_code == 403, denied_key

    client.force_authenticate(artifacts_case["captain"])
    assert (
        client.get(reverse("workflow:team-artifacts-recent", args=[999999])).status_code
        == 404
    )
    assert client.post(recent_url, {}, format="json").status_code == 405
    assert client.delete(recent_url).status_code == 405

    for allowed_key in (
        "captain",
        "author",
        "teammate",
        "mentor",
        "validator",
        "admin",
        "cpds",
    ):
        client.force_authenticate(artifacts_case[allowed_key])
        resp = client.get(recent_url)
        assert resp.status_code == 200, allowed_key
        assert resp.data == []

    archived_task = ProjectTask.objects.create(
        team_semester=entry,
        stage=stage,
        status_id=5,
        created_by=artifacts_case["captain"],
        title="Архивная задача",
        description="Описание",
    )
    other_task = ProjectTask.objects.create(
        team_semester=other_entry,
        stage=stage,
        status_id=1,
        created_by=artifacts_case["outsider"],
        title="Чужая задача",
        description="Описание",
    )

    # Чужой артефакт не должен попадать в выборку
    client.force_authenticate(artifacts_case["outsider"])
    assert (
        client.post(
            reverse("workflow:task-artifacts", args=[other_entry.pk, other_task.pk]),
            {"type": "link", "title": "Чужой", "url": "https://example.com/other"},
            format="json",
        ).status_code
        == 201
    )

    # Создаём 8 артефактов команды (обычные, обязательные, архивные, file и link)
    created_ids: list[int] = []
    authors = [
        artifacts_case["author"],
        artifacts_case["teammate"],
        artifacts_case["captain"],
    ]
    tasks = [task, required_task, archived_task]
    base_time = timezone.now() - timedelta(minutes=30)

    for idx in range(8):
        actor = authors[idx % len(authors)]
        target_task = tasks[idx % len(tasks)]
        client.force_authenticate(actor)
        add_url = reverse("workflow:task-artifacts", args=[entry.pk, target_task.pk])
        if idx % 2 == 0:
            res = client.post(
                add_url,
                {
                    "type": "link",
                    "title": f"Ссылка {idx}",
                    "url": f"https://example.com/item-{idx}",
                },
                format="json",
            )
        else:
            res = client.post(
                add_url,
                {
                    "type": "file",
                    "title": f"Файл {idx}",
                    "file": SimpleUploadedFile(
                        f"file-{idx}.pdf", b"%PDF-1.4\npayload", "application/pdf"
                    ),
                },
                format="multipart",
            )
        assert res.status_code == 201
        art_id = res.data["id"]
        created_ids.append(art_id)
        ProjectTaskArtifact.objects.filter(pk=art_id).update(
            created_at=base_time + timedelta(minutes=idx)
        )

    client.force_authenticate(artifacts_case["teammate"])

    # По умолчанию возвращается 5 последних в порядке от новых к старым
    default_resp = client.get(recent_url)
    assert default_resp.status_code == 200
    assert [item["id"] for item in default_resp.data] == list(reversed(created_ids[-5:]))

    # Проверка полного формата TeamArtifactDTO и скачивания файлового URL (idx=7 -> file)
    newest_file = default_resp.data[0]
    assert newest_file["type"] == "file"
    assert newest_file["title"] == "Файл 7"
    assert newest_file["original_name"] == "file-7.pdf"
    assert newest_file["mime_type"] == "application/pdf"
    assert newest_file["size"] == len(b"%PDF-1.4\npayload")
    assert set(newest_file["author"]) == {"id", "first_name", "last_name", "full_name"}
    assert newest_file["task"] == {"id": tasks[7 % len(tasks)].pk, "title": tasks[7 % len(tasks)].title}
    dl_resp = client.get(newest_file["url"])
    assert dl_resp.status_code == 200
    assert b"".join(dl_resp.streaming_content) == b"%PDF-1.4\npayload"

    # Проверка ?limit=3, ?limit=20, ?limit=
    assert [item["id"] for item in client.get(recent_url, {"limit": 3}).data] == list(
        reversed(created_ids[-3:])
    )
    assert [item["id"] for item in client.get(recent_url, {"limit": 20}).data] == list(
        reversed(created_ids)
    )
    assert len(client.get(recent_url, {"limit": ""}).data) == 5

    # Проверка фильтра ?type=... до применения LIMIT
    file_limited = client.get(recent_url, {"type": "file", "limit": 2})
    assert file_limited.status_code == 200
    assert [item["id"] for item in file_limited.data] == [created_ids[7], created_ids[5]]

    link_limited = client.get(recent_url, {"type": "link", "limit": 2})
    assert link_limited.status_code == 200
    assert [item["id"] for item in link_limited.data] == [created_ids[6], created_ids[4]]

    # Невалидные limit и type -> 400
    for bad_limit in ("0", "-1", "21", "abc", "1.5"):
        bad_res = client.get(recent_url, {"limit": bad_limit})
        assert bad_res.status_code == 400, bad_limit
        assert "limit" in bad_res.data

    bad_type_res = client.get(recent_url, {"type": "invalid"})
    assert bad_type_res.status_code == 400
    assert "type" in bad_type_res.data

    # Команда без проекта -> 400
    entry.project_application = None
    entry.save(update_fields=["project_application"])
    no_proj_res = client.get(recent_url)
    assert no_proj_res.status_code == 400
    assert "team_semester_id" in no_proj_res.data


def test_team_recent_artifacts_uses_sql_limit_no_n_plus_one_and_defers_description(
    artifacts_case,
):
    entry = artifacts_case["entry"]
    stage = artifacts_case["task"].stage
    recent_url = reverse("workflow:team-artifacts-recent", args=[entry.pk])

    for i in range(5):
        ProjectTaskArtifact.objects.create(
            task=artifacts_case["task"],
            author=artifacts_case["author"],
            type=ProjectTaskArtifact.Type.LINK,
            title=f"Начальный {i}",
            external_url=f"https://example.com/init-{i}",
        )

    client = APIClient()
    client.force_authenticate(artifacts_case["teammate"])

    with CaptureQueriesContext(connection) as small_ctx:
        small_resp = client.get(recent_url)
    assert small_resp.status_code == 200
    assert len(small_resp.data) == 5

    small_sql = [q["sql"] for q in small_ctx.captured_queries]
    artifact_selects = [
        sql
        for sql in small_sql
        if "workflow_projecttaskartifact" in sql and "SELECT" in sql.upper()
    ]
    assert len(artifact_selects) == 1
    assert "LIMIT 5" in artifact_selects[0].upper()
    assert '"workflow_projecttask"."description"' not in artifact_selects[0]

    authors = [
        artifacts_case["captain"],
        artifacts_case["author"],
        artifacts_case["teammate"],
        artifacts_case["mentor"],
    ]
    for i in range(10):
        extra_task = ProjectTask.objects.create(
            team_semester=entry,
            stage=stage,
            status_id=(i % 5) + 1,
            created_by=authors[i % len(authors)],
            title=f"Доп. задача recent {i}",
            description="Очень длинное описание " * 50,
        )
        ProjectTaskArtifact.objects.create(
            task=extra_task,
            author=authors[i % len(authors)],
            type=ProjectTaskArtifact.Type.LINK,
            title=f"Доп. артефакт {i}",
            external_url=f"https://example.com/extra-{i}",
        )

    with CaptureQueriesContext(connection) as large_ctx:
        large_resp = client.get(recent_url)
    assert large_resp.status_code == 200
    assert len(large_resp.data) == 5
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)


def test_team_recent_artifacts_openapi_schema():
    schema = SchemaGenerator().get_schema(public=True)
    recent_path = schema["paths"][
        "/api/workflow/team-semesters/{team_semester_id}/artifacts/recent/"
    ]
    assert set(recent_path.keys()) == {"get"}
    param_names = {param["name"] for param in recent_path["get"]["parameters"]}
    assert {"limit", "type"} <= param_names
    get_schema = recent_path["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert get_schema["type"] == "array"
    assert get_schema["items"]["$ref"].endswith("/ProjectTeamArtifact")
