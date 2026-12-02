from datetime import date
from unittest.mock import patch

import pytest
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import Semester, User
from showcase.models import ProjectApplication
from teams.models import Team, TeamSemester
from workflow.models import ActivityArea, ProjectStage, ProjectStageSet, ProjectTask, TaskStatus
from workflow.task_history import capture_task_update
from workflow.views import ProjectTaskHistoryPagination


@pytest.fixture
def card():
    captain = User.objects.create(email="history@example.com", first_name="Анна")
    entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Team"),
        semester=Semester.objects.create(code="history", name="Semester", position=1),
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Project"),
    )
    stage = ProjectStage.objects.create(title="Анализ")
    stage_set = ProjectStageSet.objects.create(title="План")
    stage_set.items.create(stage=stage, position=1)
    entry.project_stage_set = stage_set
    entry.save(update_fields=["project_stage_set"])
    card = ProjectTask.objects.create(
        team_semester=entry, stage=stage, created_by=captain,
        status=TaskStatus.objects.create(id=1, code="Запланировано"),
        title="Задача", description="Описание", due_date=date(2026, 12, 9),
    )
    card.activity_areas.add(ActivityArea.objects.create(id=1, title="Аналитика"))
    return card


def test_update_records_one_event_and_preserves_names(card):
    actor = card.created_by
    second = User.objects.create(email="second-history@example.com", first_name="Иван")
    status = TaskStatus.objects.create(id=2, code="В работе")
    with capture_task_update(card.pk, actor=actor) as task:
        task.status = status
        task.save(update_fields=["status"])
        task.assignees.set([second, actor])

    second.first_name = "Пётр"
    second.save(update_fields=["first_name"])
    with capture_task_update(card.pk, actor=actor) as task:
        task.assignees.set([actor, second])
    event = card.events.get()
    assert event.kind == "updated"
    assert event.actor == {"id": actor.pk, "name": "Анна"}
    assert event.changes == {
        "status": {"before": {"id": 1, "name": "Запланировано"}, "after": {"id": 2, "name": "В работе"}},
        "assignees": {"before": [], "after": [{"id": actor.pk, "name": "Анна"}, {"id": second.pk, "name": "Иван"}]},
    }


def test_update_rolls_back_card_and_relations_if_history_write_fails(card):
    with patch("workflow.task_history.ProjectTaskEvent.objects.create", side_effect=RuntimeError), pytest.raises(RuntimeError):
        with capture_task_update(card.pk, actor=card.created_by) as task:
            task.title = "Новое название"
            task.save(update_fields=["title"])
            task.activity_areas.clear()
    card.refresh_from_db()
    assert card.title == "Задача"
    assert card.activity_areas.count() == 1
    assert not card.events.exists()


@pytest.fixture
def creator(card):
    client = APIClient()
    client.force_authenticate(card.created_by)
    url = reverse("workflow:task-create", args=[card.team_semester_id])
    payload = {
        "title": "Новая", "description": "Подробности", "stage_id": card.stage_id,
        "due_date": "2026-12-09", "status_id": card.status_id,
        "assignee_ids": [card.created_by_id], "activity_area_ids": [1],
    }
    return client, url, payload


def test_post_records_initial_values(card, creator):
    client, url, payload = creator
    response = client.post(url, payload, format="json")
    assert response.status_code == 201
    event = ProjectTask.objects.get(pk=response.data["id"]).events.get()
    assert event.kind == "created"
    assert all(value["before"] is None for value in event.changes.values())
    assert event.changes["assignees"]["after"] == [{"id": card.created_by_id, "name": "Анна"}]
    assert event.changes["activity_areas"]["after"] == [{"id": 1, "name": "Аналитика"}]
    assert event.changes["stage"]["after"] == {"id": card.stage_id, "name": "Анализ"}
    assert event.changes["due_date"]["after"] == "2026-12-09"


def test_post_rolls_back_new_card_if_history_write_fails(creator):
    client, url, payload = creator
    with patch("workflow.task_history.ProjectTaskEvent.objects.create", side_effect=RuntimeError), pytest.raises(RuntimeError):
        client.post(url, payload, format="json")
    assert ProjectTask.objects.count() == 1


def test_history_access_and_empty_history(card):
    client = APIClient()
    url = reverse("workflow:task-history", args=[card.team_semester_id, card.pk])
    assert client.get(url).status_code == 401
    client.force_authenticate(User.objects.create(email="history-outsider@example.com"))
    assert client.get(url).status_code == 403
    client.force_authenticate(card.created_by)
    wrong_url = reverse("workflow:task-history", args=[card.team_semester_id + 1, card.pk])
    assert client.get(wrong_url).status_code == 404
    assert client.get(url).json() == {"next": None, "previous": None, "results": []}


def test_history_cursor_remains_stable_after_new_events(card, monkeypatch):
    monkeypatch.setattr(ProjectTaskHistoryPagination, "page_size", 2)
    client = APIClient()
    client.force_authenticate(card.created_by)
    url = reverse("workflow:task-history", args=[card.team_semester_id, card.pk])

    def update_title(title):
        with capture_task_update(card.pk, actor=card.created_by) as task:
            task.title = title
            task.save(update_fields=["title"])

    for title in ("Первое", "Второе", "Третье"):
        update_title(title)
    page = client.get(url).json()
    assert [event["changes"]["title"]["after"] for event in page["results"]] == ["Третье", "Второе"]
    assert page["results"][0]["actor"] == {"id": card.created_by_id, "name": "Анна"}
    update_title("Четвёртое")
    next_page = client.get(page["next"]).json()
    assert [event["changes"]["title"]["after"] for event in next_page["results"]] == ["Первое"]
    assert next_page["next"] is None


def test_history_openapi_documents_cursor_and_events():
    schema = SchemaGenerator().get_schema(public=True)
    operation = schema["paths"]["/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/history/"]["get"]
    assert any(parameter["name"] == "cursor" for parameter in operation["parameters"])
    response = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    components = schema["components"]["schemas"]
    assert set(components[response.rsplit("/", 1)[-1]]["properties"]) == {"next", "previous", "results"}
    assert set(components["ProjectTaskEvent"]["properties"]) == {"id", "kind", "created_at", "actor", "changes"}
