import json
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import Client
from django.urls import reverse
from openpyxl import Workbook

from accounts.domain.contingent_import import REQUIRED_COLUMNS
from accounts.models import PreRegisteredStudent
from showcase.models import Institute
from teams.models import Direction, StudyGroup

pytestmark = pytest.mark.django_db


@pytest.fixture
def operator(user_model, roles):
    return user_model.objects.create_superuser(
        email="contingent-admin@example.com",
        password="test-password",
        first_name="Admin",
        last_name="Admin",
        role=roles["admin"],
    )


@pytest.fixture
def import_client(client, operator):
    client.force_login(operator)
    return client


@pytest.fixture
def url():
    return reverse("admin:accounts_preregisteredstudent_import_students")


def row(suffix="200", **changes):
    return {
        "group_id": suffix,
        "group_name": f"ИТ-{suffix}",
        "group_code": f"ИТ-2026-{suffix}",
        "institute": "Parent Dept",
        "course": 1,
        "direction_code": "09.03.01",
        "direction_name": "Информатика",
        "level": "бакалавриат",
        "profile": "Программирование",
        "form": "Очная",
        "personnel_number": f"P-{suffix}",
        "full_name": "Иванов Иван",
        "student_card": f"B-{suffix}",
        "snils": "",
        **changes,
    }


def excel(*rows, with_group_ids=False):
    # Reverse the actual report order and include an unused column.
    columns = dict(reversed(REQUIRED_COLUMNS.items()))
    if with_group_ids:
        columns["group_id"] = "ID группы"
    book = Workbook()
    sheet = book.active
    sheet.append(["Контингент"])
    sheet.append(["Неиспользуемые данные", *columns.values()])
    for data in rows:
        sheet.append(["служебное поле", *(data[name] for name in columns)])
    result = BytesIO()
    book.save(result)
    return result.getvalue()


def send(client, url, data, operation="preview", token="", groups=(), **more):
    return client.post(
        url,
        {
            "operation": operation,
            "file": SimpleUploadedFile("контингент.xlsx", data),
            "preview": token,
            "groups": json.dumps(list(groups)),
            **more,
        },
    )


def test_preview_selective_apply_and_repeat(import_client, url, institute):
    assert (
        url
        in import_client.get(
            reverse("admin:accounts_preregisteredstudent_changelist")
        ).content.decode()
    )
    assert 'id="contingent-file"' in import_client.get(url).content.decode()
    data = excel(row(), row("201"), row("202", institute="Нет в справочнике"))
    preview = send(import_client, url, data)
    assert preview.status_code == 200
    assert set(preview.context_data["plan"].groups) == {"ит-200", "ит-201"}
    assert "Нет в справочнике" in preview.content.decode()
    assert not StudyGroup.objects.exists()
    assert not PreRegisteredStudent.objects.exists()
    assert not Direction.objects.exists()

    applied = send(
        import_client, url, data, "apply", preview.context_data["token"], ["ит-200"]
    )
    assert applied.status_code == 200
    group = StudyGroup.objects.get()
    assert group.name == "ИТ-200"
    assert group.external_group_id == ""
    assert PreRegisteredStudent.objects.get().group == group
    again = send(import_client, url, data)
    assert again.context_data["plan"].groups["ит-200"].status == "unchanged"
    assert again.context_data["plan"].groups["ит-200"].counts["unchanged"] == 1
    applied = send(
        import_client, url, data, "apply", again.context_data["token"], ["ит-200"]
    )
    assert applied.context_data["result"]["groups"] == {"unchanged": 1}
    assert applied.context_data["result"]["students"] == {"unchanged": 1}


def test_matches_only_linked_department_names(import_client, url, institute):
    data = excel(
        row(institute="  PARENT   Dept  "),
        row("201", institute=institute.name),
        row("202", institute="Child Dept"),
    )
    preview = send(import_client, url, data)
    plan = preview.context_data["plan"]
    assert set(plan.groups) == {"ит-200"}
    assert plan.groups["ит-200"].fields["institute_id"] == institute.pk
    assert plan.unknown_institutes == {institute.name: 1, "Child Dept": 1}

    Institute.objects.create(
        code="OTHER",
        name="Another Institute",
        department=institute.department,
        position=2,
    )
    preview = send(import_client, url, data)
    assert not preview.context_data["plan"].groups
    assert "найдено несколько институтов" in preview.content.decode()


def test_match_by_name_updates_group_and_moves_account(
    import_client, url, institute, make_user
):
    direction = Direction.objects.create(
        pk="09.03.01", name="Старое название", level="бакалавриат"
    )
    target = StudyGroup.objects.create(
        name="ИТ-200",
        external_group_id="saved-id",
        code="ИТ-2026-200",
        direction=direction,
        institute=institute,
    )
    old = StudyGroup.objects.create(
        name="Старая группа",
        external_group_id="old",
        direction=direction,
        institute=institute,
    )
    account = make_user(role_code="student")
    account.study_group = old
    account.save(update_fields=["study_group"])
    registration = PreRegisteredStudent.objects.create(
        personnel_number="P-200",
        first_name="Иван",
        last_name="Иванов",
        student_card="B-200",
        user=account,
        group=old,
    )
    untouched = PreRegisteredStudent.objects.create(
        personnel_number="untouched",
        first_name="Анна",
        last_name="Иванова",
        group=old,
    )
    data = excel(row(level="базовое высшее образование"))
    preview = send(import_client, url, data)
    assert preview.context_data["plan"].groups["ит-200"].status == "update"
    assert "Старая группа" in preview.content.decode()
    applied = send(
        import_client, url, data, "apply", preview.context_data["token"], ["ит-200"]
    )
    assert applied.status_code == 200
    target.refresh_from_db()
    account.refresh_from_db()
    registration.refresh_from_db()
    untouched.refresh_from_db()
    direction.refresh_from_db()
    assert target.external_group_id == "saved-id"
    assert registration.group == account.study_group == target
    assert untouched.group == old
    assert direction.level == "бакалавриат"


def test_levels_and_duplicate_group_names(import_client, url, institute):
    old_direction = Direction.objects.create(
        pk="09.03.01", name="Информатика", level="бакалавриат"
    )
    StudyGroup.objects.create(
        name="ИТ-200",
        code="ИТ-2026-200",
        external_group_id="old",
        direction=old_direction,
        institute=institute,
    )
    StudyGroup.objects.create(
        name="ит-200",
        external_group_id="another-id",
        direction=old_direction,
        institute=institute,
    )
    data = excel(
        row(),
        row("201", level="базовое высшее образование", direction_code="44.03.01"),
        row("202", level="базовое высшее образование", direction_code="43.03.02"),
        row("203", direction_code="44.03.01"),
    )
    preview = send(import_client, url, data)
    plan = preview.context_data["plan"]
    assert set(plan.groups) == {"ит-201", "ит-202", "ит-203"}
    assert len(plan.group_warnings) == len(plan.direction_warnings) == 1
    applied = send(
        import_client,
        url,
        data,
        "apply",
        preview.context_data["token"],
        ["ит-201", "ит-202"],
    )
    assert applied.status_code == 200
    assert Direction.objects.get(pk="44.03.01").level == Direction.Level.BAKALAVRIAT
    assert Direction.objects.get(pk="43.03.02").level == Direction.Level.BASIC_HIGHER


def test_apply_is_bound_to_preview_file_selection_and_state(
    import_client, url, institute
):
    data = excel(row())
    token = send(import_client, url, data).context_data["token"]
    for supplied, preview, groups in [
        (data, "", ["ит-200"]),
        (data, token, ["not-previewed"]),
        (data, token, []),
        (excel(row("201")), token, ["ит-200"]),
    ]:
        assert (
            send(import_client, url, supplied, "apply", preview, groups).status_code
            == 400
        )
    Direction.objects.create(pk="09.03.01", name="Вручную", level="специалитет")
    assert send(import_client, url, data, "apply", token, ["ит-200"]).status_code == 400
    assert not StudyGroup.objects.exists()


def test_requires_superuser_and_csrf(client, url, operator, make_user):
    assert client.get(url).status_code == 302
    staff = make_user()
    staff.is_staff = True
    staff.save(update_fields=["is_staff"])
    client.force_login(staff)
    assert client.get(url).status_code == 403
    assert send(client, url, excel(row())).status_code == 403
    secured = Client(enforce_csrf_checks=True)
    secured.force_login(operator)
    assert send(secured, url, excel(row())).status_code == 403


def test_merges_rows_by_group_name_despite_different_ids_and_metadata(
    import_client, url, institute
):
    direction = Direction.objects.create(
        pk="09.03.01", name="Информатика", level="бакалавриат"
    )
    group = StudyGroup.objects.create(
        name="ИТ-200",
        profile="Сохранённый профиль",
        external_group_id="old",
        direction=direction,
        institute=institute,
    )
    data = excel(
        row(profile="Первый профиль"),
        row("201", group_name="  ит-200 ", profile="Второй профиль"),
        with_group_ids=True,
    )
    preview = send(import_client, url, data)
    plan = preview.context_data["plan"]
    assert set(plan.groups) == {"ит-200"}
    assert plan.groups["ит-200"].counts["create"] == 2
    assert "Профиль" in preview.content.decode()
    applied = send(
        import_client, url, data, "apply", preview.context_data["token"], ["ит-200"]
    )
    assert applied.status_code == 200
    group.refresh_from_db()
    assert group.profile == "Сохранённый профиль"
    assert group.external_group_id == "old"
    assert PreRegisteredStudent.objects.filter(group=group).count() == 2


def test_new_groups_use_name_and_most_common_metadata(import_client, url, institute):
    data = excel(
        row(profile="Редкий профиль", level="бакалавриат"),
        row(
            "201",
            group_name="ИТ-200",
            group_code="ИТ-2026-200",
            profile="Частый профиль",
            level="базовое высшее образование",
        ),
        row(
            "202",
            group_name="ИТ-200",
            group_code="ИТ-2026-200",
            profile="Частый профиль",
            level="базовое высшее образование",
        ),
        row("203", group_id="200"),
        with_group_ids=True,
    )
    preview = send(import_client, url, data)
    assert set(preview.context_data["plan"].groups) == {"ит-200", "ит-203"}
    assert preview.context_data["plan"].groups["ит-200"].counts["create"] == 3
    applied = send(
        import_client,
        url,
        data,
        "apply",
        preview.context_data["token"],
        ["ит-200", "ит-203"],
    )
    assert applied.status_code == 200
    assert StudyGroup.objects.get(name="ИТ-200").profile == "Частый профиль"
    assert StudyGroup.objects.count() == 2
    assert Direction.objects.get(pk="09.03.01").level == Direction.Level.BAKALAVRIAT


def test_same_group_name_at_different_institutes_is_blocked(
    import_client, url, institute, departments
):
    Institute.objects.create(
        code="OTHER",
        name="Another Institute",
        department=departments["child"],
        position=2,
    )
    preview = send(
        import_client,
        url,
        excel(row(), row("201", group_name="ит-200", institute="Child Dept")),
    )
    assert not preview.context_data["plan"].groups
    assert "указано у разных институтов" in preview.content.decode()


def test_write_failure_rolls_back_groups_and_directions(
    import_client, url, institute, monkeypatch
):
    data = excel(row())
    token = send(import_client, url, data).context_data["token"]

    def fail(*args, **kwargs):
        raise IntegrityError("injected insert failure")

    monkeypatch.setattr(PreRegisteredStudent.objects, "bulk_create", fail)
    applied = send(import_client, url, data, "apply", token, ["ит-200"])
    assert applied.status_code == 409
    assert not StudyGroup.objects.exists()
    assert not Direction.objects.exists()


def test_invalid_workbook_returns_a_validation_message(import_client, url):
    response = send(import_client, url, b"not an Excel file")
    assert response.status_code == 400
    assert "Не удалось прочитать файл Excel" in response.content.decode()
