from datetime import date, datetime, timedelta

import pytest
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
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
    StudyGroupSemester,
    Team,
    TeamSemester,
    TeamSemesterMember,
)
from workflow.admin import EventTypeAdmin, WorkflowEventAdmin
from workflow.constants import EVENT_MAX_FILE_SIZE_BYTES, STARTER_EVENT_TYPES
from workflow.models import EventType, WorkflowEvent


class InMemoryS3LikeStorage(Storage):
    """Имитация S3-хранилища без локального .path."""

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

    def url(self, name: str) -> str:
        return f"https://s3.example.test/{name}"


@pytest.fixture
def patched_event_storage():
    storage = InMemoryS3LikeStorage()
    field = WorkflowEvent._meta.get_field("file")
    original_storage = field.storage
    field.storage = storage
    try:
        yield storage
    finally:
        field.storage = original_storage


@pytest.fixture
def env():
    roles = {}
    for code, name in (
        ("admin", "Администратор"),
        ("cpds", "ЦПДС"),
        ("institute_validator", "Ответственный от института"),
        ("mentor", "Наставник"),
        ("student", "Студент"),
    ):
        role, _ = Role.objects.get_or_create(code=code, defaults={"name": name})
        roles[code] = role

    # Убеждаемся, что у стартовых типов мероприятий есть право для institute_validator
    for et in EventType.objects.all():
        et.allowed_creator_roles.add(roles["institute_validator"])

    dept_a = Department.objects.create(name="Институт А", short_name="ИА")
    dept_b = Department.objects.create(name="Институт Б", short_name="ИБ")
    inst_a = Institute.objects.create(
        code="INST-A", name="Институт А", position=1, department=dept_a, is_active=True
    )
    inst_b = Institute.objects.create(
        code="INST-B", name="Институт Б", position=2, department=dept_b, is_active=True
    )
    direction = Direction.objects.create(
        code="09.03.01",
        name="Информатика",
        level=Direction.Level.BAKALAVRIAT,
    )

    sem_actual = Semester.objects.create(code="2026-fall", name="Осень 2026", position=1)
    sem_next = Semester.objects.create(code="2027-spring", name="Весна 2027", position=2)
    Settings.objects.update_or_create(
        code=ACTIVE_SEMESTER_SETTING_CODE, defaults={"value": sem_actual.code}
    )
    Settings.objects.update_or_create(
        code=NEXT_SEMESTER_SETTING_CODE, defaults={"value": sem_next.code}
    )

    group_a1 = StudyGroup.objects.create(
        name="ИА-101", direction=direction, institute=inst_a
    )
    group_a2 = StudyGroup.objects.create(
        name="ИА-102", direction=direction, institute=inst_a
    )
    group_b1 = StudyGroup.objects.create(
        name="ИБ-101", direction=direction, institute=inst_b
    )

    admin_user = User.objects.create(
        email="admin@example.com",
        first_name="Админ",
        last_name="Системы",
        role=roles["admin"],
    )
    cpds_user = User.objects.create(
        email="cpds@example.com",
        first_name="Специалист",
        last_name="ЦПДС",
        role=roles["cpds"],
    )
    validator_a = User.objects.create(
        email="val-a@example.com",
        first_name="Анна",
        last_name="Ответственная",
        role=roles["institute_validator"],
        department=dept_a,
    )
    validator_a2 = User.objects.create(
        email="val-a2@example.com",
        first_name="Олег",
        last_name="Коллега",
        role=roles["institute_validator"],
        department=dept_a,
    )
    validator_b = User.objects.create(
        email="val-b@example.com",
        first_name="Борис",
        last_name="Чужой",
        role=roles["institute_validator"],
        department=dept_b,
    )
    mentor_a1 = User.objects.create(
        email="mentor-a1@example.com",
        first_name="Михаил",
        last_name="Наставников",
        role=roles["mentor"],
    )
    mentor_b1 = User.objects.create(
        email="mentor-b1@example.com",
        first_name="Виктор",
        last_name="Другой",
        role=roles["mentor"],
    )

    sgs_a1 = StudyGroupSemester.objects.create(study_group=group_a1, semester=sem_actual)
    sgs_a1.mentors.add(mentor_a1)
    sgs_b1 = StudyGroupSemester.objects.create(study_group=group_b1, semester=sem_actual)
    sgs_b1.mentors.add(mentor_b1)

    captain_a1 = User.objects.create(
        email="cap-a1@example.com",
        first_name="Капитан",
        last_name="Первый",
        role=roles["student"],
    )
    member_a1 = User.objects.create(
        email="mem-a1@example.com",
        first_name="Участник",
        last_name="Первый",
        role=roles["student"],
    )
    captain_a2 = User.objects.create(
        email="cap-a2@example.com",
        first_name="Капитан",
        last_name="Второй",
        role=roles["student"],
    )
    captain_b1 = User.objects.create(
        email="cap-b1@example.com",
        first_name="Капитан",
        last_name="Третий",
        role=roles["student"],
    )

    app = ProjectApplication.objects.create(title="Проект")
    team_a1 = Team.objects.create(name="Команда А1", home_study_group=group_a1)
    team_a2 = Team.objects.create(name="Команда А2", home_study_group=group_a2)
    team_b1 = Team.objects.create(name="Команда Б1", home_study_group=group_b1)

    ts_a1 = TeamSemester.objects.create(
        team=team_a1,
        semester=sem_actual,
        captain=captain_a1,
        project_application=app,
        mentor=mentor_a1,
    )
    ts_a1.mentors.add(mentor_a1)
    TeamSemesterMember.objects.create(
        team_semester=ts_a1,
        user=captain_a1,
        semester=sem_actual,
        role=TeamSemesterMember.Role.LEADER,
    )
    TeamSemesterMember.objects.create(
        team_semester=ts_a1,
        user=member_a1,
        semester=sem_actual,
        role=TeamSemesterMember.Role.MEMBER,
    )

    ts_a2 = TeamSemester.objects.create(
        team=team_a2,
        semester=sem_actual,
        captain=captain_a2,
        project_application=app,
    )
    TeamSemesterMember.objects.create(
        team_semester=ts_a2,
        user=captain_a2,
        semester=sem_actual,
        role=TeamSemesterMember.Role.LEADER,
    )

    ts_b1 = TeamSemester.objects.create(
        team=team_b1,
        semester=sem_actual,
        captain=captain_b1,
        project_application=app,
        mentor=mentor_b1,
    )
    ts_b1.mentors.add(mentor_b1)
    TeamSemesterMember.objects.create(
        team_semester=ts_b1,
        user=captain_b1,
        semester=sem_actual,
        role=TeamSemesterMember.Role.LEADER,
    )

    ts_a1_next = TeamSemester.objects.create(
        team=team_a1,
        semester=sem_next,
        captain=captain_a1,
        project_application=app,
    )

    checkpoint = EventType.objects.get(code="checkpoint")
    customer_meeting = EventType.objects.get(code="customer_meeting")

    return {
        "roles": roles,
        "inst_a": inst_a,
        "inst_b": inst_b,
        "sem_actual": sem_actual,
        "sem_next": sem_next,
        "group_a1": group_a1,
        "group_a2": group_a2,
        "group_b1": group_b1,
        "admin": admin_user,
        "cpds": cpds_user,
        "validator_a": validator_a,
        "validator_a2": validator_a2,
        "validator_b": validator_b,
        "mentor_a1": mentor_a1,
        "mentor_b1": mentor_b1,
        "captain_a1": captain_a1,
        "member_a1": member_a1,
        "captain_a2": captain_a2,
        "captain_b1": captain_b1,
        "ts_a1": ts_a1,
        "ts_a2": ts_a2,
        "ts_b1": ts_b1,
        "ts_a1_next": ts_a1_next,
        "checkpoint": checkpoint,
        "customer_meeting": customer_meeting,
        "direction": direction,
        "app": app,
    }


def _auth_client(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user)
    return client


def _future_dt(days: int = 5) -> str:
    return (timezone.now() + timedelta(days=days)).replace(microsecond=0).isoformat()


def test_starter_event_types_seeded():
    codes = set(EventType.objects.values_list("code", flat=True))
    expected = {code for code, _, _ in STARTER_EVENT_TYPES}
    assert expected.issubset(codes)


def test_event_types_catalog_and_role_permissions(env):
    EventType.objects.create(
        code="archived_type",
        title="Неактивный тип",
        is_active=False,
    )
    url = reverse("workflow:event-types")

    # Ответственный института видит активные типы с can_create=True
    resp_val = _auth_client(env["validator_a"]).get(url)
    assert resp_val.status_code == 200
    codes = {item["code"] for item in resp_val.data}
    assert "archived_type" not in codes
    assert {"checkpoint", "customer_meeting", "pre_defense", "defense"}.issubset(codes)
    assert all(item["can_create"] is True for item in resp_val.data)

    # Наставник пока не может создавать ни один тип
    resp_mentor = _auth_client(env["mentor_a1"]).get(url)
    assert resp_mentor.status_code == 200
    assert all(item["can_create"] is False for item in resp_mentor.data)

    resp_mentor_creatable = _auth_client(env["mentor_a1"]).get(f"{url}?creatable=true")
    assert resp_mentor_creatable.status_code == 200
    assert resp_mentor_creatable.data == []

    # Включаем наставнику право создавать "Встречу с заказчиком"
    env["customer_meeting"].allowed_creator_roles.add(env["roles"]["mentor"])
    resp_mentor_creatable_after = _auth_client(env["mentor_a1"]).get(
        f"{url}?creatable=true"
    )
    assert resp_mentor_creatable_after.status_code == 200
    assert [item["code"] for item in resp_mentor_creatable_after.data] == [
        "customer_meeting"
    ]

    # Студент не может создавать, но может читать справочник
    resp_student = _auth_client(env["member_a1"]).get(url)
    assert resp_student.status_code == 200
    assert all(item["can_create"] is False for item in resp_student.data)


def test_create_event_for_multiple_groups_and_team_calendar_auto_visibility(env):
    url = reverse("workflow:events")
    payload = {
        "title": "Установочная встреча",
        "event_type_id": env["checkpoint"].pk,
        "format": "online",
        "location": "Яндекс Телемост",
        "description": "Познакомиться с требованиями семестра",
        "date_type": "datetime",
        "starts_at": _future_dt(3),
        "study_group_ids": [env["group_a1"].pk, env["group_a2"].pk],
    }

    resp = _auth_client(env["validator_a"]).post(url, payload, format="json")
    assert resp.status_code == 201, resp.data
    assert resp.data["status"] == "planned"
    assert resp.data["semester_id"] == env["sem_actual"].pk
    assert resp.data["file"] is None
    assert len(resp.data["targets"]["study_groups"]) == 2
    assert resp.data["can_edit"] is True

    # Создаём новую команду в группе ИА-101 уже ПОСЛЕ создания мероприятия
    late_team = Team.objects.create(
        name="Поздняя команда", home_study_group=env["group_a1"]
    )
    late_captain = User.objects.create(
        email="late-cap@example.com", role=env["roles"]["student"]
    )
    late_ts = TeamSemester.objects.create(
        team=late_team,
        semester=env["sem_actual"],
        captain=late_captain,
        project_application=env["app"],
    )

    # И старая, и новая команды группы видят мероприятие в своём календаре
    for ts, viewer in (
        (env["ts_a1"], env["member_a1"]),
        (env["ts_a2"], env["captain_a2"]),
        (late_ts, late_captain),
    ):
        cal_resp = _auth_client(viewer).get(
            reverse("workflow:team-events", args=[ts.pk])
        )
        assert cal_resp.status_code == 200
        assert len(cal_resp.data) == 1
        item = cal_resp.data[0]
        assert set(item.keys()) == {
            "id",
            "title",
            "event_type",
            "status",
            "date_type",
            "starts_at",
            "start_date",
            "end_date",
        }
        assert item["title"] == "Установочная встреча"
        assert item["status"] == "planned"

    # Команда другого института и команда другого семестра не видят это мероприятие
    for ts, viewer in (
        (env["ts_b1"], env["captain_b1"]),
        (env["ts_a1_next"], env["captain_a1"]),
    ):
        cal_resp = _auth_client(viewer).get(
            reverse("workflow:team-events", args=[ts.pk])
        )
        assert cal_resp.status_code == 200
        assert cal_resp.data == []


def test_create_date_range_event_multipart_with_file_and_download(
    env, patched_event_storage
):
    today = timezone.localdate()
    pdf_file = SimpleUploadedFile(
        "schedule.pdf", b"%PDF-1.4\nhello", content_type="application/pdf"
    )
    url = reverse("workflow:events")
    resp = _auth_client(env["validator_a"]).post(
        url,
        {
            "title": "Предзащиты ИА",
            "event_type_id": env["checkpoint"].pk,
            "semester_id": "actual",
            "format": "offline",
            "location": "ауд. 1205",
            "description": "График предзащит",
            "date_type": "date_range",
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=4)).isoformat(),
            "team_semester_ids": f"[{env['ts_a1'].pk}]",
            "file": pdf_file,
            "file_title": "График выступлений",
        },
        format="multipart",
    )
    assert resp.status_code == 201, resp.data
    event_id = resp.data["id"]
    assert resp.data["date_type"] == "date_range"
    assert resp.data["starts_at"] is None
    assert resp.data["file"] is not None
    assert resp.data["file"]["title"] == "График выступлений"
    assert resp.data["file"]["original_name"] == "schedule.pdf"
    assert len(patched_event_storage.objects) == 1

    # Детали доступны участнику команды
    detail_resp = _auth_client(env["member_a1"]).get(
        reverse("workflow:event-detail", args=[event_id])
    )
    assert detail_resp.status_code == 200
    assert detail_resp.data["can_edit"] is False
    assert detail_resp.data["description"] == "График предзащит"

    # Скачивание файла (attachment и inline=1)
    dl_url = reverse("workflow:event-file-download", args=[event_id])
    dl_resp = _auth_client(env["member_a1"]).get(dl_url)
    assert dl_resp.status_code == 200
    assert dl_resp["X-Content-Type-Options"] == "nosniff"
    assert "attachment" in dl_resp["Content-Disposition"]
    assert b"".join(dl_resp.streaming_content) == b"%PDF-1.4\nhello"

    inline_resp = _auth_client(env["member_a1"]).get(f"{dl_url}?inline=1")
    assert inline_resp.status_code == 200
    assert "inline" in inline_resp["Content-Disposition"]

    # Чужой студент не может открыть детали и скачать файл
    assert (
        _auth_client(env["captain_b1"])
        .get(reverse("workflow:event-detail", args=[event_id]))
        .status_code
        == 403
    )
    assert _auth_client(env["captain_b1"]).get(dl_url).status_code == 403


def test_event_creation_permissions_and_validation(env, patched_event_storage):
    url = reverse("workflow:events")
    base = {
        "title": "Тест",
        "event_type_id": env["customer_meeting"].pk,
        "format": "offline",
        "date_type": "datetime",
        "starts_at": _future_dt(2),
        "study_group_ids": [env["group_a1"].pk],
    }

    # Студент не может создавать
    assert _auth_client(env["captain_a1"]).post(url, base, format="json").status_code == 403

    # Наставник не может создавать пока роль не включена в EventType
    assert _auth_client(env["mentor_a1"]).post(url, base, format="json").status_code == 403

    # Ответственный А не может назначать группе или команде института Б
    resp_foreign_group = _auth_client(env["validator_a"]).post(
        url, {**base, "study_group_ids": [env["group_b1"].pk]}, format="json"
    )
    assert resp_foreign_group.status_code == 403

    resp_foreign_team = _auth_client(env["validator_a"]).post(
        url,
        {
            **base,
            "study_group_ids": [],
            "team_semester_ids": [env["ts_b1"].pk],
        },
        format="json",
    )
    assert resp_foreign_team.status_code == 403

    # Включаем наставнику право создания customer_meeting
    env["customer_meeting"].allowed_creator_roles.add(env["roles"]["mentor"])
    # Своей команде/группе может
    resp_mentor_ok = _auth_client(env["mentor_a1"]).post(
        url,
        {
            **base,
            "study_group_ids": [],
            "team_semester_ids": [env["ts_a1"].pk],
        },
        format="json",
    )
    assert resp_mentor_ok.status_code == 201

    # Чужой группе не может
    resp_mentor_foreign = _auth_client(env["mentor_a1"]).post(
        url,
        {**base, "study_group_ids": [env["group_b1"].pk]},
        format="json",
    )
    assert resp_mentor_foreign.status_code == 403

    # Ошибки валидации
    assert (
        _auth_client(env["validator_a"])
        .post(
            url,
            {**base, "study_group_ids": [], "team_semester_ids": []},
            format="json",
        )
        .status_code
        == 400
    )
    assert (
        _auth_client(env["validator_a"])
        .post(url, {**base, "starts_at": _future_dt(-2)}, format="json")
        .status_code
        == 400
    )
    assert (
        _auth_client(env["validator_a"])
        .post(
            url,
            {
                **base,
                "date_type": "date_range",
                "starts_at": None,
                "start_date": "2026-12-20",
                "end_date": "2026-12-18",
            },
            format="json",
        )
        .status_code
        == 400
    )

    # Команда другого семестра при явном semester_id="actual"
    assert (
        _auth_client(env["validator_a"])
        .post(
            url,
            {
                **base,
                "semester_id": "actual",
                "study_group_ids": [],
                "team_semester_ids": [env["ts_a1_next"].pk],
            },
            format="json",
        )
        .status_code
        == 400
    )

    # Недопустимое расширение файла и пустой файл
    bad_file = SimpleUploadedFile("script.exe", b"mz", content_type="application/octet-stream")
    assert (
        _auth_client(env["validator_a"])
        .post(url, {**base, "file": bad_file}, format="multipart")
        .status_code
        == 400
    )
    empty_file = SimpleUploadedFile("empty.pdf", b"", content_type="application/pdf")
    assert (
        _auth_client(env["validator_a"])
        .post(url, {**base, "file": empty_file}, format="multipart")
        .status_code
        == 400
    )
    assert len(patched_event_storage.objects) == 0


def test_computed_status_and_patch_transitions_and_file_replace(
    env, patched_event_storage, django_capture_on_commit_callbacks
):
    now = timezone.now()
    # Создаём мероприятие на будущее
    event = WorkflowEvent.objects.create(
        title="Контрольная точка 1",
        event_type=env["checkpoint"],
        semester=env["sem_actual"],
        created_by=env["validator_a"],
        format=WorkflowEvent.Format.OFFLINE,
        location="ауд. 101",
        description="Описание",
        date_type=WorkflowEvent.DateType.DATETIME,
        starts_at=now + timedelta(days=3),
    )
    event.study_groups.add(env["group_a1"])

    detail_url = reverse("workflow:event-detail", args=[event.pk])

    # Ручная установка completed запрещена
    assert (
        _auth_client(env["validator_a"])
        .patch(detail_url, {"status": "completed"}, format="json")
        .status_code
        == 400
    )

    # Отмена работает (в том числе коллегой-ответственным того же института)
    cancel_resp = _auth_client(env["validator_a2"]).patch(
        detail_url, {"status": "cancelled"}, format="json"
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.data["status"] == "cancelled"

    # Чужой ответственный не может редактировать
    assert (
        _auth_client(env["validator_b"])
        .patch(detail_url, {"title": "Хак"}, format="json")
        .status_code
        == 403
    )

    # Наставник не может редактировать чужое мероприятие
    assert (
        _auth_client(env["mentor_a1"])
        .patch(detail_url, {"title": "Хак"}, format="json")
        .status_code
        == 403
    )

    # Возврат cancelled -> planned пока дата в будущем
    restore_resp = _auth_client(env["validator_a"]).patch(
        detail_url, {"status": "planned"}, format="json"
    )
    assert restore_resp.status_code == 200
    assert restore_resp.data["status"] == "planned"

    # Нельзя перенести дату в прошлое
    assert (
        _auth_client(env["validator_a"])
        .patch(detail_url, {"starts_at": (now - timedelta(hours=2)).isoformat()}, format="json")
        .status_code
        == 400
    )

    # Заменяем и удаляем файл
    f1 = SimpleUploadedFile("v1.pdf", b"%PDF-1", content_type="application/pdf")
    r1 = _auth_client(env["validator_a"]).patch(
        detail_url, {"file": f1, "file_title": "Версия 1"}, format="multipart"
    )
    assert r1.status_code == 200
    old_key = next(iter(patched_event_storage.objects.keys()))

    f2 = SimpleUploadedFile("v2.pdf", b"%PDF-2", content_type="application/pdf")
    with django_capture_on_commit_callbacks(execute=True):
        r2 = _auth_client(env["validator_a"]).patch(
            detail_url, {"file": f2, "file_title": "Версия 2"}, format="multipart"
        )
    assert r2.status_code == 200
    assert old_key in patched_event_storage.deleted_keys
    new_key = next(iter(patched_event_storage.objects.keys()))

    with django_capture_on_commit_callbacks(execute=True):
        r3 = _auth_client(env["validator_a"]).patch(
            detail_url, {"remove_file": True}, format="json"
        )
    assert r3.status_code == 200
    assert r3.data["file"] is None
    assert new_key in patched_event_storage.deleted_keys

    # Имитируем прошедшую дату -> статус автоматически становится completed
    WorkflowEvent.objects.filter(pk=event.pk).update(starts_at=now - timedelta(hours=1))
    completed_detail = _auth_client(env["validator_a"]).get(detail_url)
    assert completed_detail.status_code == 200
    assert completed_detail.data["status"] == "completed"

    # Отменять завершённое мероприятие нельзя
    assert (
        _auth_client(env["validator_a"])
        .patch(detail_url, {"status": "cancelled"}, format="json")
        .status_code
        == 400
    )

    # Но можно поправить описание и можно перенести дату вперёд (снова planned)
    edit_desc = _auth_client(env["validator_a"]).patch(
        detail_url, {"description": "Итоги подведены"}, format="json"
    )
    assert edit_desc.status_code == 200
    assert edit_desc.data["status"] == "completed"
    assert edit_desc.data["description"] == "Итоги подведены"

    reschedule = _auth_client(env["validator_a"]).patch(
        detail_url,
        {"date_type": "date_range", "start_date": timezone.localdate().isoformat(), "end_date": (timezone.localdate() + timedelta(days=2)).isoformat()},
        format="json",
    )
    assert reschedule.status_code == 200
    assert reschedule.data["status"] == "planned"
    assert reschedule.data["starts_at"] is None

    # Физическое удаление через DELETE запрещено (405)
    assert _auth_client(env["admin"]).delete(detail_url).status_code == 405


def test_manageable_list_scopes_filters_and_cross_institute_edit_protection(env):
    now = timezone.now()
    # Мероприятие, созданное админом сразу на два института
    multi_inst_event = WorkflowEvent.objects.create(
        title="Общеуниверситетская защита",
        event_type=env["checkpoint"],
        semester=env["sem_actual"],
        created_by=env["admin"],
        format=WorkflowEvent.Format.OFFLINE,
        date_type=WorkflowEvent.DateType.DATETIME,
        starts_at=now + timedelta(days=10),
    )
    multi_inst_event.study_groups.add(env["group_a1"], env["group_b1"])

    # Мероприятие только для группы ИА-101
    event_a = WorkflowEvent.objects.create(
        title="Чекпоинт ИА",
        event_type=env["checkpoint"],
        semester=env["sem_actual"],
        created_by=env["validator_a"],
        format=WorkflowEvent.Format.ONLINE,
        date_type=WorkflowEvent.DateType.DATETIME,
        starts_at=now + timedelta(days=2),
    )
    event_a.study_groups.add(env["group_a1"])

    # Мероприятие только для ИБ-101 (прошедшее)
    event_b = WorkflowEvent.objects.create(
        title="Прошедшее ИБ",
        event_type=env["customer_meeting"],
        semester=env["sem_actual"],
        created_by=env["validator_b"],
        format=WorkflowEvent.Format.OFFLINE,
        date_type=WorkflowEvent.DateType.DATE_RANGE,
        start_date=timezone.localdate() - timedelta(days=5),
        end_date=timezone.localdate() - timedelta(days=1),
    )
    event_b.study_groups.add(env["group_b1"])

    # Ответственный института А не может редактировать мульти-институтское мероприятие админа
    detail_multi = _auth_client(env["validator_a"]).get(
        reverse("workflow:event-detail", args=[multi_inst_event.pk])
    )
    assert detail_multi.status_code == 200
    assert detail_multi.data["can_edit"] is False
    assert (
        _auth_client(env["validator_a"])
        .patch(
            reverse("workflow:event-detail", args=[multi_inst_event.pk]),
            {"title": "Попытка"},
            format="json",
        )
        .status_code
        == 403
    )

    events_url = reverse("workflow:events")
    # Студент получает 403
    assert _auth_client(env["captain_a1"]).get(events_url).status_code == 403

    # Ответственный А видит оба события, затрагивающие Институт А, в хронологическом порядке
    resp_val_a = _auth_client(env["validator_a"]).get(f"{events_url}?semester_id=actual")
    assert resp_val_a.status_code == 200
    assert [item["id"] for item in resp_val_a.data] == [event_a.pk, multi_inst_event.pk]

    # Фильтр по чужому институту для validator_a -> 403
    assert (
        _auth_client(env["validator_a"])
        .get(f"{events_url}?institute_code=INST-B")
        .status_code
        == 403
    )

    # Наставник mentor_a1 видит события группы ИА-101
    resp_mentor = _auth_client(env["mentor_a1"]).get(events_url)
    assert resp_mentor.status_code == 200
    assert [item["id"] for item in resp_mentor.data] == [event_a.pk, multi_inst_event.pk]

    # Админ с фильтром status=completed видит только event_b
    resp_completed = _auth_client(env["admin"]).get(f"{events_url}?status=completed")
    assert resp_completed.status_code == 200
    assert [item["id"] for item in resp_completed.data] == [event_b.pk]

    # Админ с фильтром team_semester_id=ts_b1 видит event_b и multi_inst_event
    resp_ts_b1 = _auth_client(env["admin"]).get(
        f"{events_url}?team_semester_id={env['ts_b1'].pk}"
    )
    assert resp_ts_b1.status_code == 200
    assert [item["id"] for item in resp_ts_b1.data] == [event_b.pk, multi_inst_event.pk]


def test_file_size_limit_checked(env, patched_event_storage):
    oversized = SimpleUploadedFile(
        "huge.pdf",
        b"0" * (EVENT_MAX_FILE_SIZE_BYTES + 1),
        content_type="application/pdf",
    )
    resp = _auth_client(env["validator_a"]).post(
        reverse("workflow:events"),
        {
            "title": "С большим файлом",
            "event_type_id": env["checkpoint"].pk,
            "format": "offline",
            "date_type": "datetime",
            "starts_at": _future_dt(2),
            "study_group_ids": [env["group_a1"].pk],
            "file": oversized,
        },
        format="multipart",
    )
    assert resp.status_code == 400
    assert len(patched_event_storage.objects) == 0


def test_admin_clean_and_openapi_schema(env):
    bad_event = WorkflowEvent(
        title="Невалидные даты",
        event_type=env["checkpoint"],
        semester=env["sem_actual"],
        created_by=env["admin"],
        format=WorkflowEvent.Format.OFFLINE,
        date_type=WorkflowEvent.DateType.DATE_RANGE,
        start_date=date(2026, 12, 20),
        end_date=date(2026, 12, 18),
    )
    with pytest.raises(DjangoValidationError):
        bad_event.clean()

    from django.contrib import admin as django_admin

    assert EventType in django_admin.site._registry
    assert WorkflowEvent in django_admin.site._registry
    assert isinstance(django_admin.site._registry[EventType], EventTypeAdmin)
    event_admin = django_admin.site._registry[WorkflowEvent]
    assert isinstance(event_admin, WorkflowEventAdmin)

    ok_event = WorkflowEvent(
        title="Будущее",
        event_type=env["checkpoint"],
        semester=env["sem_actual"],
        created_by=env["admin"],
        format=WorkflowEvent.Format.ONLINE,
        date_type=WorkflowEvent.DateType.DATETIME,
        starts_at=timezone.now() + timedelta(days=1),
    )
    assert event_admin.computed_status(ok_event) == "Запланировано"

    schema = SchemaGenerator().get_schema(request=None, public=True)
    paths = schema["paths"]
    assert "/api/workflow/event-types/" in paths
    assert "/api/workflow/events/" in paths
    assert "/api/workflow/events/{event_id}/" in paths
    assert "/api/workflow/events/{event_id}/file/download/" in paths
    assert "/api/workflow/team-semesters/{team_semester_id}/events/" in paths


def test_restore_past_cancelled_event_file_title_update_and_date_filters(
    env, patched_event_storage
):
    now = timezone.now()
    today = timezone.localdate(now)

    # Прошедшее отменённое мероприятие
    past_cancelled = WorkflowEvent.objects.create(
        title="Отменённая в прошлом",
        event_type=env["checkpoint"],
        semester=env["sem_actual"],
        created_by=env["validator_a"],
        is_cancelled=True,
        format=WorkflowEvent.Format.ONLINE,
        date_type=WorkflowEvent.DateType.DATETIME,
        starts_at=now - timedelta(days=1),
    )
    past_cancelled.study_groups.add(env["group_a1"])

    detail_url = reverse("workflow:event-detail", args=[past_cancelled.pk])

    # Вернуть в planned без переноса даты вперёд нельзя
    assert (
        _auth_client(env["validator_a"])
        .patch(detail_url, {"status": "planned"}, format="json")
        .status_code
        == 400
    )

    # Возврат в planned с одновременным переносом даты вперёд + добавление файла
    pdf = SimpleUploadedFile("plan.pdf", b"%PDF-1.4", content_type="application/pdf")
    reschedule = _auth_client(env["validator_a"]).patch(
        detail_url,
        {
            "status": "planned",
            "starts_at": (now + timedelta(days=5)).isoformat(),
            "file": pdf,
            "file_title": "Черновик",
        },
        format="multipart",
    )
    assert reschedule.status_code == 200
    assert reschedule.data["status"] == "planned"
    assert reschedule.data["file"]["title"] == "Черновик"

    # Обновление file_title без перезаливки файла
    rename = _auth_client(env["validator_a"]).patch(
        detail_url,
        {"file_title": "Утверждённый план"},
        format="json",
    )
    assert rename.status_code == 200
    assert rename.data["file"]["title"] == "Утверждённый план"

    # Фильтрация date_from / date_to в календаре команды
    later = WorkflowEvent.objects.create(
        title="Дальний период",
        event_type=env["checkpoint"],
        semester=env["sem_actual"],
        created_by=env["validator_a"],
        format=WorkflowEvent.Format.OFFLINE,
        date_type=WorkflowEvent.DateType.DATE_RANGE,
        start_date=today + timedelta(days=20),
        end_date=today + timedelta(days=25),
    )
    later.study_groups.add(env["group_a1"])

    cal_url = reverse("workflow:team-events", args=[env["ts_a1"].pk])
    window_resp = _auth_client(env["member_a1"]).get(
        f"{cal_url}?date_from={(today + timedelta(days=18)).isoformat()}&date_to={(today + timedelta(days=22)).isoformat()}"
    )
    assert window_resp.status_code == 200
    assert [item["id"] for item in window_resp.data] == [later.pk]


def test_events_access_for_non_mentor_group_mentor_mixed_team_and_legacy_fallback(env):
    env["checkpoint"].allowed_creator_roles.add(env["roles"]["mentor"])

    dept_role, _ = Role.objects.get_or_create(
        code="department_validator", defaults={"name": "Department Validator"}
    )
    dept_mentor = User.objects.create(
        email="ev-dept-mentor@example.com",
        first_name="Кафедра",
        last_name="Наставников",
        role=dept_role,
    )
    legacy_mentor = User.objects.create(
        email="ev-legacy-mentor@example.com",
        first_name="Легаси",
        last_name="Группов",
        role=env["roles"]["mentor"],
    )

    # Группа А2: назначаем legacy StudyGroup.mentor и проверяем до/после создания StudyGroupSemester
    env["group_a2"].mentor = legacy_mentor
    env["group_a2"].save(update_fields=["mentor"])

    # Смешанная команда (home_study_group=None), где validator_a назначен прямым наставником
    mixed_team = Team.objects.create(name="Смешанная", home_study_group=None)
    ts_mixed = TeamSemester.objects.create(
        team=mixed_team,
        semester=env["sem_actual"],
        captain=env["captain_a1"],
        project_application=env["app"],
    )
    ts_mixed.mentors.add(env["validator_a"])

    # Событие на ts_mixed (создано админом)
    mixed_event = WorkflowEvent.objects.create(
        title="Событие смешанной команды",
        event_type=env["checkpoint"],
        semester=env["sem_actual"],
        created_by=env["admin"],
        format=WorkflowEvent.Format.ONLINE,
        date_type=WorkflowEvent.DateType.DATETIME,
        starts_at=timezone.now() + timedelta(days=3),
    )
    mixed_event.team_semesters.add(ts_mixed)

    # Событие на group_a2 (создано админом)
    group_a2_event = WorkflowEvent.objects.create(
        title="Событие ИА-102",
        event_type=env["checkpoint"],
        semester=env["sem_actual"],
        created_by=env["admin"],
        format=WorkflowEvent.Format.ONLINE,
        date_type=WorkflowEvent.DateType.DATETIME,
        starts_at=timezone.now() + timedelta(days=4),
    )
    group_a2_event.study_groups.add(env["group_a2"])

    events_url = reverse("workflow:events")

    # 1. Пока нет StudyGroupSemester для group_a2, legacy_mentor видит group_a2_event и может создавать для group_a2
    assert (
        _auth_client(legacy_mentor)
        .get(reverse("workflow:event-detail", args=[group_a2_event.pk]))
        .status_code
        == 200
    )
    leg_list = _auth_client(legacy_mentor).get(events_url)
    assert leg_list.status_code == 200
    assert [item["id"] for item in leg_list.data] == [group_a2_event.pk]

    # 2. Создаём StudyGroupSemester для group_a2 с dept_mentor (без legacy_mentor)
    sgs_a2 = StudyGroupSemester.objects.create(
        study_group=env["group_a2"], semester=env["sem_actual"]
    )
    sgs_a2.mentors.add(dept_mentor)

    # legacy_mentor теряет доступ, а dept_mentor получает права наставника
    assert (
        _auth_client(legacy_mentor)
        .get(reverse("workflow:event-detail", args=[group_a2_event.pk]))
        .status_code
        == 403
    )
    assert _auth_client(legacy_mentor).get(events_url).json() == []

    creatable = _auth_client(dept_mentor).get(
        f"{reverse('workflow:event-types')}?creatable=true"
    )
    assert creatable.status_code == 200
    assert any(item["code"] == "checkpoint" for item in creatable.data)

    dept_list = _auth_client(dept_mentor).get(events_url)
    assert dept_list.status_code == 200
    assert [item["id"] for item in dept_list.data] == [group_a2_event.pk]

    created = _auth_client(dept_mentor).post(
        events_url,
        {
            "title": "Встреча группы А2",
            "event_type_id": env["checkpoint"].pk,
            "format": "online",
            "date_type": "datetime",
            "starts_at": _future_dt(6),
            "study_group_ids": [env["group_a2"].pk],
            "team_semester_ids": [env["ts_a2"].pk],
        },
        format="json",
    )
    assert created.status_code == 201

    # 3. validator_a как прямой наставник смешанной команды видит и может таргетировать ts_mixed
    assert (
        _auth_client(env["validator_a"])
        .get(reverse("workflow:event-detail", args=[mixed_event.pk]))
        .status_code
        == 200
    )
    val_list = _auth_client(env["validator_a"]).get(events_url)
    assert val_list.status_code == 200
    assert mixed_event.pk in [item["id"] for item in val_list.data]

    created_mixed = _auth_client(env["validator_a"]).post(
        events_url,
        {
            "title": "Событие для смешанной",
            "event_type_id": env["checkpoint"].pk,
            "format": "online",
            "date_type": "datetime",
            "starts_at": _future_dt(7),
            "team_semester_ids": [ts_mixed.pk],
        },
        format="json",
    )
    assert created_mixed.status_code == 201
