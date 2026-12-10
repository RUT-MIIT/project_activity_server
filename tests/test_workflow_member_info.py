import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import Department, Role, Semester, User
from showcase.models import Institute, ProjectApplication
from teams.models import Direction, StudyGroup, StudyGroupSemester, Team, TeamSemester
from workflow.models import (
    ActivityArea,
    ProjectStage,
    ProjectTask,
    ProjectTaskArtifact,
    ProjectTaskComment,
)


def _client(user):
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def _url(team_semester_id, user_id):
    return reverse("workflow:member-detail", args=[team_semester_id, user_id])


@pytest.fixture
def case(db):
    call_command("import_workflow_task_statuses")
    department = Department.objects.create(name="Институт участника", short_name="ИУ")
    other_department = Department.objects.create(name="Чужой институт", short_name="ЧИ")
    institute = Institute.objects.create(
        code="mem", name="Институт участника", position=1, department=department
    )
    Institute.objects.create(
        code="omem", name="Чужой институт", position=2, department=other_department
    )
    direction = Direction.objects.create(
        code="mem", name="Направление", level=Direction.Level.BAKALAVRIAT
    )
    group = StudyGroup.objects.create(name="М-101", direction=direction, institute=institute)
    semester = Semester.objects.create(code="mem-sem", name="Семестр", position=1)

    def user(email, first, **kwargs):
        return User.objects.create(email=email, first_name=first, **kwargs)

    captain = user("mi-cap@example.com", "Анна", last_name="Капитанова", study_group=group)
    member = user("mi-mem@example.com", "Борис", last_name="Участников", study_group=group)
    other_member = user("mi-mem2@example.com", "Виктор", last_name="Второй")
    outsider = user("mi-out@example.com", "Глеб", last_name="Посторонний")

    entry = TeamSemester.objects.create(
        team=Team.objects.create(name="Member Team", home_study_group=group),
        semester=semester,
        captain=captain,
        project_application=ProjectApplication.objects.create(title="Проект"),
    )
    entry.members.create(user=captain, role="leader")
    entry.members.create(user=member)
    entry.members.create(user=other_member)

    mentor_role, _ = Role.objects.get_or_create(code="mentor", defaults={"name": "Mentor"})
    mentor = user("mi-mentor@example.com", "Елена", role=mentor_role)
    entry.mentors.add(mentor)
    validator_role, _ = Role.objects.get_or_create(
        code="institute_validator", defaults={"name": "Validator"}
    )
    validator = user("mi-val@example.com", "Жанна", role=validator_role, department=department)
    other_validator = user(
        "mi-oval@example.com", "Игорь", role=validator_role, department=other_department
    )
    admin_role, _ = Role.objects.get_or_create(code="admin", defaults={"name": "Admin"})
    admin = user("mi-adm@example.com", "Админ", role=admin_role, is_staff=True)

    stage = ProjectStage.objects.create(title="Этап 1", description="d")
    area = ActivityArea.objects.create(id=1, title="Аналитика", description="a")

    def task(title, status_id, assignees=(), due=None):
        item = ProjectTask.objects.create(
            team_semester=entry,
            stage=stage,
            status_id=status_id,
            created_by=captain,
            title=title,
            description="секретное описание",
            due_date=due,
        )
        item.assignees.set(assignees)
        item.activity_areas.add(area)
        return item

    return {
        "entry": entry,
        "stage": stage,
        "captain": captain,
        "member": member,
        "other_member": other_member,
        "outsider": outsider,
        "mentor": mentor,
        "validator": validator,
        "other_validator": other_validator,
        "admin": admin,
        "task": task,
    }


def test_access_and_edge_cases(case):
    entry, member = case["entry"], case["member"]
    case["task"]("T", 2, [member])

    assert _client(None).get(_url(entry.pk, member.pk)).status_code == 401
    for allowed in ("captain", "member", "other_member", "mentor", "validator", "admin"):
        response = _client(case[allowed]).get(_url(entry.pk, member.pk))
        assert response.status_code == 200, allowed
    for denied in ("outsider", "other_validator"):
        assert _client(case[denied]).get(_url(entry.pk, member.pk)).status_code == 403

    client = _client(case["captain"])
    assert client.get(_url(999999, member.pk)).status_code == 404
    assert client.get(_url(entry.pk, case["outsider"].pk)).status_code == 404
    assert client.post(_url(entry.pk, member.pk)).status_code == 405

    TeamSemester.objects.filter(pk=entry.pk).update(project_application=None)
    assert client.get(_url(entry.pk, member.pk)).status_code == 400


def test_member_profile_tasks_progress_and_subtasks(case):
    entry, member, captain = case["entry"], case["member"], case["captain"]
    done = case["task"]("Done", 4, [member])
    active = case["task"]("Active", 2, [member, captain], due="2026-12-31")
    case["task"]("Archived", 5, [member])
    case["task"]("Not mine", 2, [captain])
    active.subtasks.create(author=captain, text="s1", is_completed=True)
    active.subtasks.create(author=captain, text="s2")
    done.subtasks.create(author=captain, text="s3")

    data = _client(case["mentor"]).get(_url(entry.pk, member.pk)).json()

    assert data["team_semester_id"] == entry.pk
    assert data["member"]["id"] == member.pk
    assert data["member"]["role"] == "member"
    assert data["member"]["full_name"]
    assert data["progress"] == {"total_tasks": 2, "completed_tasks": 1, "progress_percent": 50}
    assert [t["title"] for t in data["tasks"]] == ["Active", "Done"]
    first = data["tasks"][0]
    assert first["subtasks_count"] == 2
    assert first["completed_subtasks_count"] == 1
    assert first["activity_area_ids"] == [1]
    assert first["subtasks"][0]["can_toggle_completed"] is False
    assert "description" not in first
    assert "секретное описание" not in str(data)


def test_member_without_tasks_has_zero_progress(case):
    data = _client(case["captain"]).get(_url(case["entry"].pk, case["member"].pk)).json()
    assert data["tasks"] == []
    assert data["progress"] == {"total_tasks": 0, "completed_tasks": 0, "progress_percent": 0}
    assert data["artifacts"] == [] and data["comments"] == []


def test_member_comments_and_artifacts_only_own_and_not_archived(case):
    entry, member, captain = case["entry"], case["member"], case["captain"]
    own = case["task"]("Own", 2, [captain])  # не его задача, но он автор
    archived = case["task"]("Arch", 5, [member])
    own.comments.create(author=member, text="c1")
    own.comments.create(author=captain, text="чужой")
    archived.comments.create(author=member, text="в архиве")
    ProjectTaskArtifact.objects.create(
        task=own, author=member, type="link", title="L", external_url="https://e.com"
    )
    ProjectTaskArtifact.objects.create(
        task=own, author=captain, type="link", title="чужой", external_url="https://e.com"
    )
    ProjectTaskArtifact.objects.create(
        task=archived, author=member, type="link", title="arch", external_url="https://e.com"
    )

    data = _client(captain).get(_url(entry.pk, member.pk)).json()

    assert data["comments_total"] == 1
    assert data["comments"][0]["text"] == "c1"
    assert data["comments"][0]["task"] == {"id": own.pk, "title": "Own"}
    assert data["comments"][0]["author"]["id"] == member.pk
    assert data["artifacts_total"] == 1
    assert data["artifacts"][0]["title"] == "L"
    assert data["artifacts"][0]["task"] == {"id": own.pk, "title": "Own"}


def test_recent_limit_and_total(case, monkeypatch):
    monkeypatch.setattr("workflow.services.member_info_service.MEMBER_INFO_RECENT_LIMIT", 2)
    task = case["task"]("T", 2, [case["member"]])
    for index in range(3):
        ProjectTaskComment.objects.create(task=task, author=case["member"], text=f"c{index}")
    data = _client(case["captain"]).get(_url(case["entry"].pk, case["member"].pk)).json()
    assert data["comments_total"] == 3
    assert [c["text"] for c in data["comments"]] == ["c2", "c1"]


def test_member_info_has_no_n_plus_one_and_no_description(case):
    entry, member, captain = case["entry"], case["member"], case["captain"]

    def populate(count):
        for index in range(count):
            item = case["task"](f"T{index}", 2, [member])
            item.subtasks.create(author=captain, text="s")
            item.comments.create(author=member, text="c")
            ProjectTaskArtifact.objects.create(
                task=item, author=member, type="link", title="a", external_url="https://e.com"
            )

    client = _client(captain)
    populate(1)
    client.get(_url(entry.pk, member.pk))
    with CaptureQueriesContext(connection) as small:
        client.get(_url(entry.pk, member.pk))
    populate(6)
    with CaptureQueriesContext(connection) as large:
        client.get(_url(entry.pk, member.pk))

    assert len(large) == len(small)
    selects = [q["sql"] for q in large if "workflow_projecttask" in q["sql"]]
    assert all("workflow_projecttask\".\"description\"" not in sql for sql in selects)
    assert not any(q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")) for q in large)


def test_group_mentor_and_non_mentor_role_access(case):
    entry = case["entry"]
    member = case["member"]
    study_group = entry.team.home_study_group
    entry.mentors.clear()

    dept_role, _ = Role.objects.get_or_create(
        code="department_validator", defaults={"name": "Department Validator"}
    )
    student_role, _ = Role.objects.get_or_create(code="student", defaults={"name": "Student"})
    dept_mentor = User.objects.create(
        email="mi-dept-mentor@example.com", first_name="Кафедра", role=dept_role
    )
    student_in_mentors = User.objects.create(
        email="mi-stud-mentor@example.com", first_name="Студент", role=student_role
    )
    sgs = StudyGroupSemester.objects.create(
        study_group=study_group, semester=entry.semester
    )
    sgs.mentors.add(dept_mentor, student_in_mentors)

    assert _client(dept_mentor).get(_url(entry.pk, member.pk)).status_code == 200
    assert _client(student_in_mentors).get(_url(entry.pk, member.pk)).status_code == 403
