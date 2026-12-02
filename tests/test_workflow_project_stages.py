import pytest
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.urls import reverse

from accounts.models import Role
from workflow.models import ProjectStage, ProjectStageSet, ProjectStageSetItem


@pytest.fixture
def stages():
    return [
        ProjectStage.objects.create(title=title, description="Описание")
        for title in ("Анализ", "Разработка")
    ]


@pytest.fixture
def stage_admin(client, django_user_model):
    role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Администратор"})
    user = django_user_model.objects.create_superuser("stages-admin@example.com", role=role)
    client.force_login(user)
    return client


def test_shared_stage_and_independent_order(stages):
    first = ProjectStageSet.objects.create(title="Первый")
    second = ProjectStageSet.objects.create(title="Второй")
    for stage_set, order in ((first, stages), (second, reversed(stages))):
        for position, stage in enumerate(order, 1):
            stage_set.items.create(stage=stage, position=position)

    assert list(first.items.values_list("stage_id", flat=True)) == [stage.pk for stage in stages]
    assert list(second.items.values_list("stage_id", flat=True)) == [stage.pk for stage in reversed(stages)]

    with pytest.raises(ProtectedError):
        stages[0].delete()

    first.delete()
    assert ProjectStageSetItem.objects.count() == 2
    assert ProjectStage.objects.count() == 2


def test_stage_set_constraints(stages):
    stage_set = ProjectStageSet.objects.create(title="Набор")
    stage_set.items.create(stage=stages[0], position=1)

    for stage, position in ((stages[0], 2), (stages[1], 1), (stages[1], 0)):
        with pytest.raises(IntegrityError), transaction.atomic():
            stage_set.items.create(stage=stage, position=position)

    assert stage_set.items.count() == 1


def set_form(title, rows, initial=0):
    data = {
        "title": title,
        "items-TOTAL_FORMS": len(rows),
        "items-INITIAL_FORMS": initial,
    }
    for index, row in enumerate(rows):
        data.update({f"items-{index}-{key}": value for key, value in row.items()})
    return data


def test_admin_creates_set_and_edits_shared_stage(stage_admin, stages):
    add_url = reverse("admin:workflow_projectstageset_add")
    second = ProjectStageSet.objects.create(title="Другой")
    second.items.create(stage=stages[0], position=2)
    response = stage_admin.post(
        add_url,
        set_form("Новый набор", [{"stage": stages[0].pk, "position": 1}]),
    )
    assert response.status_code == 302
    first = ProjectStageSet.objects.get(title="Новый набор")
    assert first.items.get().stage_id == stages[0].pk

    edit_url = reverse("admin:workflow_projectstage_change", args=[stages[0].pk])
    response = stage_admin.post(edit_url, {"title": "Уточнённый этап", "description": "Новый текст"})
    assert response.status_code == 302
    for stage_set in (first, second):
        stage = stage_set.items.get().stage
        assert stage.pk == stages[0].pk
        assert (stage.title, stage.description) == ("Уточнённый этап", "Новый текст")


def test_stage_admin_uses_standard_permissions(client, django_user_model):
    add_urls = [
        reverse("admin:workflow_projectstage_add"),
        reverse("admin:workflow_projectstageset_add"),
    ]
    for url in add_urls:
        assert client.get(url).status_code == 302
    staff = django_user_model.objects.create(email="stages-staff@example.com", is_staff=True)
    client.force_login(staff)
    for url in add_urls:
        assert client.get(url).status_code == 403


@pytest.fixture
def populated_sets(stages):
    first = ProjectStageSet.objects.create(title="Первый")
    second = ProjectStageSet.objects.create(title="Второй")
    for stage_set in (first, second):
        for position, stage in enumerate(stages, 1):
            stage_set.items.create(stage=stage, position=position)
    return first, second


def current_rows(stage_set):
    return list(stage_set.items.values("id", "stage_id", "position"))


@pytest.mark.parametrize("field", ["position", "stage"])
def test_admin_can_swap_occupied_slots(stage_admin, populated_sets, field):
    first, second = populated_sets
    url = reverse("admin:workflow_projectstageset_change", args=[first.pk])
    before_first = current_rows(first)
    before_second = current_rows(second)
    rows = [
        {"id": item.pk, "stage": item.stage_id, "position": item.position}
        for item in first.items.all()
    ]
    rows[0][field], rows[1][field] = rows[1][field], rows[0][field]
    response = stage_admin.post(url, set_form(first.title, rows, initial=2))
    assert response.status_code == 302
    assert list(first.items.values_list("stage_id", flat=True)) == [
        row["stage_id"] for row in reversed(before_first)
    ]
    assert set(first.items.values_list("pk", flat=True)) == {row["id"] for row in before_first}
    assert current_rows(second) == before_second


@pytest.mark.parametrize("field", ["position", "stage"])
def test_admin_rejects_duplicate_membership_fields(stage_admin, populated_sets, field):
    first, _ = populated_sets
    url = reverse("admin:workflow_projectstageset_change", args=[first.pk])
    before = current_rows(first)
    rows = [
        {"id": item.pk, "stage": item.stage_id, "position": item.position}
        for item in first.items.all()
    ]
    rows[1][field] = rows[0][field]
    response = stage_admin.post(url, set_form("Несохранённое название", rows, initial=2))
    assert response.status_code == 200
    assert response.context["inline_admin_formsets"][0].formset.non_form_errors()
    first.refresh_from_db()
    assert first.title == "Первый"
    assert current_rows(first) == before


def test_admin_removes_membership_and_protects_shared_stage(stage_admin, populated_sets):
    first, second = populated_sets
    removed, kept = first.items.all()
    rows = [
        {"id": removed.pk, "stage": removed.stage_id, "position": 1, "DELETE": "on"},
        {"id": kept.pk, "stage": kept.stage_id, "position": 1},
    ]
    edit_url = reverse("admin:workflow_projectstageset_change", args=[first.pk])
    response = stage_admin.post(edit_url, set_form(first.title, rows, initial=2))
    assert response.status_code == 302
    assert first.items.get().pk == kept.pk
    assert second.items.filter(stage_id=removed.stage_id).exists()

    delete_url = reverse("admin:workflow_projectstage_delete", args=[removed.stage_id])
    response = stage_admin.post(delete_url, {"post": "yes"})
    assert response.status_code == 200
    assert response.context["protected"]
    assert ProjectStage.objects.filter(pk=removed.stage_id).exists()
