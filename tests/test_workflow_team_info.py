import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from accounts.models import Department, Role, Semester, User
from showcase.models import Institute, ProjectApplication
from teams.models import (
    Direction,
    StudyGroup,
    StudyGroupSemester,
    Team,
    TeamSemester,
    TeamSemesterMember,
)


@pytest.fixture
def team_info_case():
    student_role, _ = Role.objects.get_or_create(
        code="student", defaults={"name": "Student"}
    )
    mentor_role, _ = Role.objects.get_or_create(
        code="mentor", defaults={"name": "Mentor"}
    )
    validator_role, _ = Role.objects.get_or_create(
        code="institute_validator", defaults={"name": "Institute Validator"}
    )
    dept_validator_role, _ = Role.objects.get_or_create(
        code="department_validator", defaults={"name": "Department Validator"}
    )
    admin_role, _ = Role.objects.get_or_create(
        code="admin", defaults={"name": "Admin"}
    )
    cpds_role, _ = Role.objects.get_or_create(
        code="cpds", defaults={"name": "CPDS"}
    )

    department = Department.objects.create(name="Институт цифровой экономики", short_name="ИЦЭ")
    other_department = Department.objects.create(name="Другой институт", short_name="ДРИН")
    institute = Institute.objects.create(
        code="ice",
        name="Институт цифровой экономики",
        position=1,
        department=department,
    )
    other_institute = Institute.objects.create(
        code="other",
        name="Другой институт",
        position=2,
        department=other_department,
    )
    direction = Direction.objects.create(
        code="09.03.01",
        name="Информатика и вычислительная техника",
        level=Direction.Level.BAKALAVRIAT,
    )
    group = StudyGroup.objects.create(
        name="УВП-211",
        direction=direction,
        institute=institute,
    )
    other_group = StudyGroup.objects.create(
        name="ДРУ-101",
        direction=direction,
        institute=other_institute,
    )

    semester = Semester.objects.create(
        code="2026-fall", name="Осень 2026", position=1
    )

    captain = User.objects.create(
        email="ti-captain@example.com",
        first_name="Анна",
        last_name="Смирнова",
        middle_name="Игоревна",
        role=student_role,
        study_group=group,
    )
    member = User.objects.create(
        email="ti-member@example.com",
        first_name="Борис",
        last_name="Иванов",
        middle_name="",
        role=student_role,
        study_group=group,
    )
    outsider = User.objects.create(
        email="ti-outsider@example.com",
        first_name="Дарья",
        last_name="Сидорова",
        role=student_role,
        study_group=other_group,
    )

    direct_mentor = User.objects.create(
        email="ti-direct-mentor@example.com",
        first_name="Елена",
        last_name="Волкова",
        middle_name="Петровна",
        role=mentor_role,
        position="Доцент",
        academic_degree="к.т.н.",
        academic_title="Доцент",
    )
    group_mentor = User.objects.create(
        email="ti-group-mentor@example.com",
        first_name="Алексей",
        last_name="Соколов",
        middle_name="Сергеевич",
        role=mentor_role,
        position="Профессор",
        academic_degree="д.т.н.",
        academic_title="Профессор",
    )
    legacy_group_mentor = User.objects.create(
        email="ti-legacy-group-mentor@example.com",
        first_name="Виктор",
        last_name="Легаси",
        role=mentor_role,
    )
    other_mentor = User.objects.create(
        email="ti-other-mentor@example.com",
        first_name="Игорь",
        last_name="Орлов",
        role=mentor_role,
    )

    validator = User.objects.create(
        email="ti-validator@example.com",
        first_name="Жанна",
        last_name="Соколова",
        role=validator_role,
        department=department,
    )
    other_validator = User.objects.create(
        email="ti-other-validator@example.com",
        first_name="Олег",
        last_name="Морозов",
        role=validator_role,
        department=other_department,
    )
    dept_validator = User.objects.create(
        email="ti-dept-validator@example.com",
        first_name="Нина",
        last_name="Белова",
        role=dept_validator_role,
        department=department,
    )
    admin_user = User.objects.create(
        email="ti-admin@example.com",
        first_name="Админ",
        last_name="Порталов",
        role=admin_role,
    )
    cpds_user = User.objects.create(
        email="ti-cpds@example.com",
        first_name="ЦПДС",
        last_name="Сотрудников",
        role=cpds_role,
    )

    group.mentor = legacy_group_mentor
    group.save(update_fields=["mentor"])
    group_semester = StudyGroupSemester.objects.create(
        study_group=group, semester=semester
    )
    group_semester.mentors.add(group_mentor)

    project = ProjectApplication.objects.create(
        title="Портал проектной деятельности",
        application_kind=ProjectApplication.Kind.CASE,
        customer_type=ProjectApplication.CustomerType.INTERNAL,
        case_description="Разработка модулей workflow",
    )
    team = Team.objects.create(
        name="Команда Альфа",
        description="Разрабатываем бэкенд",
        home_study_group=group,
    )
    entry = TeamSemester.objects.create(
        team=team,
        semester=semester,
        captain=captain,
        status=TeamSemester.Status.ASSEMBLED,
        project_application=project,
    )
    # Создаём обычного участника раньше капитана, чтобы проверить сортировку leader первым
    TeamSemesterMember.objects.create(
        team_semester=entry,
        user=member,
        role=TeamSemesterMember.Role.MEMBER,
    )
    TeamSemesterMember.objects.create(
        team_semester=entry,
        user=captain,
        role=TeamSemesterMember.Role.LEADER,
    )

    return {
        "entry": entry,
        "team": team,
        "group": group,
        "other_group": other_group,
        "group_semester": group_semester,
        "semester": semester,
        "institute": institute,
        "project": project,
        "captain": captain,
        "member": member,
        "outsider": outsider,
        "direct_mentor": direct_mentor,
        "group_mentor": group_mentor,
        "legacy_group_mentor": legacy_group_mentor,
        "other_mentor": other_mentor,
        "validator": validator,
        "other_validator": other_validator,
        "dept_validator": dept_validator,
        "admin": admin_user,
        "cpds": cpds_user,
        "student_role": student_role,
        "mentor_role": mentor_role,
    }


def test_team_info_access_roles_and_methods(team_info_case):
    entry = team_info_case["entry"]
    url = reverse("workflow:team-detail", args=[entry.pk])

    client = APIClient()
    assert client.get(url).status_code == 401

    for denied_key in (
        "outsider",
        "other_mentor",
        "legacy_group_mentor",
        "other_validator",
        "dept_validator",
    ):
        client.force_authenticate(team_info_case[denied_key])
        assert client.get(url).status_code == 403, denied_key

    # Исключённый участник теряет доступ
    removed_member = team_info_case["member"]
    entry.members.filter(user=removed_member).delete()
    client.force_authenticate(removed_member)
    assert client.get(url).status_code == 403
    TeamSemesterMember.objects.create(
        team_semester=entry,
        user=removed_member,
        role=TeamSemesterMember.Role.MEMBER,
    )

    client.force_authenticate(team_info_case["captain"])
    assert (
        client.get(reverse("workflow:team-detail", args=[999999])).status_code == 404
    )
    assert client.post(url, {}, format="json").status_code == 405
    assert client.patch(url, {}, format="json").status_code == 405
    assert client.put(url, {}, format="json").status_code == 405
    assert client.delete(url).status_code == 405

    for allowed_key in (
        "captain",
        "member",
        "group_mentor",
        "validator",
        "admin",
        "cpds",
    ):
        client.force_authenticate(team_info_case[allowed_key])
        resp = client.get(url)
        assert resp.status_code == 200, allowed_key
        assert resp.json()["is_captain"] is (allowed_key == "captain")


def test_team_info_payload_structure_and_members_ordering(team_info_case):
    entry = team_info_case["entry"]
    team = team_info_case["team"]
    group = team_info_case["group"]
    institute = team_info_case["institute"]
    semester = team_info_case["semester"]
    project = team_info_case["project"]
    captain = team_info_case["captain"]
    member = team_info_case["member"]
    group_mentor = team_info_case["group_mentor"]

    client = APIClient()
    client.force_authenticate(team_info_case["validator"])
    resp = client.get(reverse("workflow:team-detail", args=[entry.pk]))
    assert resp.status_code == 200

    assert resp.json() == {
        "id": entry.pk,
        "team_id": team.pk,
        "name": "Команда Альфа",
        "description": "Разрабатываем бэкенд",
        "status": "assembled",
        "is_captain": False,
        "has_project": True,
        "project": {
            "id": project.pk,
            "title": "Портал проектной деятельности",
            "applicationKind": "case",
            "customerType": "internal",
            "caseDescription": "Разработка модулей workflow",
        },
        "semester": {
            "id": semester.pk,
            "code": "2026-fall",
            "name": "Осень 2026",
        },
        "study_group": {
            "id": group.pk,
            "name": "УВП-211",
            "institute": {
                "code": institute.code,
                "name": institute.name,
            },
        },
        "members": [
            {
                "id": captain.pk,
                "full_name": "Смирнова Анна Игоревна",
                "first_name": "Анна",
                "last_name": "Смирнова",
                "middle_name": "Игоревна",
                "role": "leader",
                "study_group": {"id": group.pk, "name": "УВП-211"},
            },
            {
                "id": member.pk,
                "full_name": "Иванов Борис",
                "first_name": "Борис",
                "last_name": "Иванов",
                "middle_name": "",
                "role": "member",
                "study_group": {"id": group.pk, "name": "УВП-211"},
            },
        ],
        "mentors": [
            {
                "id": group_mentor.pk,
                "full_name": "Соколов Алексей Сергеевич",
                "first_name": "Алексей",
                "last_name": "Соколов",
                "middle_name": "Сергеевич",
                "email": "ti-group-mentor@example.com",
                "position": "Профессор",
                "academic_degree": "д.т.н.",
                "academic_title": "Профессор",
            }
        ],
    }
    assert all("email" not in m for m in resp.json()["members"])


def test_team_info_without_project_and_mixed_team(team_info_case):
    semester = team_info_case["semester"]
    captain = team_info_case["captain"]
    outsider = team_info_case["outsider"]
    other_group = team_info_case["other_group"]
    direct_mentor = team_info_case["direct_mentor"]
    student_role = team_info_case["student_role"]

    no_group_member = User.objects.create(
        email="ti-nogroup@example.com",
        first_name="Ольга",
        last_name="Безгруппная",
        role=student_role,
        study_group=None,
    )
    mixed_team = Team.objects.create(
        name="Смешанная команда",
        description="",
        home_study_group=None,
    )
    mixed_entry = TeamSemester.objects.create(
        team=mixed_team,
        semester=semester,
        captain=outsider,
        status=TeamSemester.Status.FORMING,
        project_application=None,
    )
    mixed_entry.mentors.add(direct_mentor)
    TeamSemesterMember.objects.create(
        team_semester=mixed_entry,
        user=outsider,
        role=TeamSemesterMember.Role.LEADER,
    )
    TeamSemesterMember.objects.create(
        team_semester=mixed_entry,
        user=no_group_member,
        role=TeamSemesterMember.Role.MEMBER,
    )

    url = reverse("workflow:team-detail", args=[mixed_entry.pk])
    client = APIClient()

    # Для смешанной команды (home_study_group=None) institute_validator не имеет доступа
    client.force_authenticate(team_info_case["validator"])
    assert client.get(url).status_code == 403

    # Капитан смешанной команды без проекта получает 200 OK
    client.force_authenticate(outsider)
    resp = client.get(url)
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_captain"] is True
    assert body["has_project"] is False
    assert body["project"] is None
    assert body["study_group"] is None
    assert body["members"] == [
        {
            "id": outsider.pk,
            "full_name": "Сидорова Дарья",
            "first_name": "Дарья",
            "last_name": "Сидорова",
            "middle_name": "",
            "role": "leader",
            "study_group": {"id": other_group.pk, "name": other_group.name},
        },
        {
            "id": no_group_member.pk,
            "full_name": "Безгруппная Ольга",
            "first_name": "Ольга",
            "last_name": "Безгруппная",
            "middle_name": "",
            "role": "member",
            "study_group": None,
        },
    ]
    assert [m["id"] for m in body["mentors"]] == [direct_mentor.pk]

    # Прямой наставник смешанной команды тоже имеет доступ
    client.force_authenticate(direct_mentor)
    assert client.get(url).status_code == 200


def test_team_info_mentor_resolution_priority_and_legacy_fallback(team_info_case):
    entry = team_info_case["entry"]
    direct_mentor = team_info_case["direct_mentor"]
    group_mentor = team_info_case["group_mentor"]
    legacy_group_mentor = team_info_case["legacy_group_mentor"]
    group_semester = team_info_case["group_semester"]
    mentor_role = team_info_case["mentor_role"]
    student_role = team_info_case["student_role"]
    dept_validator = team_info_case["dept_validator"]
    url = reverse("workflow:team-detail", args=[entry.pk])

    legacy_team_mentor = User.objects.create(
        email="ti-legacy-team-mentor@example.com",
        first_name="Тимур",
        last_name="Командный",
        role=mentor_role,
    )

    client = APIClient()

    # 1. Объединение: legacy TeamSemester.mentor + StudyGroupSemester.mentors
    entry.mentor = legacy_team_mentor
    entry.save(update_fields=["mentor"])
    client.force_authenticate(legacy_team_mentor)
    resp = client.get(url)
    assert resp.status_code == 200
    assert [m["id"] for m in resp.json()["mentors"]] == sorted(
        [legacy_team_mentor.pk, group_mentor.pk]
    )

    # 2. Объединение прямых M2M TeamSemester.mentors + StudyGroupSemester.mentors (дедупликация и сортировка по id)
    entry.mentors.add(direct_mentor, legacy_team_mentor, group_mentor)
    group_semester.mentors.add(dept_validator, team_info_case["outsider"])
    client.force_authenticate(direct_mentor)
    resp_m2m = client.get(url)
    assert resp_m2m.status_code == 200
    assert [m["id"] for m in resp_m2m.json()["mentors"]] == sorted(
        [direct_mentor.pk, legacy_team_mentor.pk, group_mentor.pk, dept_validator.pk]
    )
    # Сотрудник с ролью не mentor (department_validator), назначенный в группу, имеет доступ, а студент — нет
    client.force_authenticate(dept_validator)
    assert client.get(url).status_code == 200
    client.force_authenticate(group_mentor)
    assert client.get(url).status_code == 200
    assert team_info_case["outsider"].role_id == student_role.pk
    client.force_authenticate(team_info_case["outsider"])
    assert client.get(url).status_code == 403

    # Очищаем прямых наставников команды
    entry.mentors.clear()
    entry.mentor = None
    entry.save(update_fields=["mentor"])

    # 3. Если StudyGroupSemester существует, но её mentors пуст -> пустой список (нет отката к StudyGroup.mentor)
    group_semester.mentors.clear()
    client.force_authenticate(legacy_group_mentor)
    assert client.get(url).status_code == 403
    client.force_authenticate(team_info_case["captain"])
    resp_empty_sgs = client.get(url)
    assert resp_empty_sgs.status_code == 200
    assert resp_empty_sgs.json()["mentors"] == []

    # 4. Если запись StudyGroupSemester отсутствует -> fallback на StudyGroup.mentor
    group_semester.delete()
    client.force_authenticate(legacy_group_mentor)
    resp_legacy_group = client.get(url)
    assert resp_legacy_group.status_code == 200
    assert [m["id"] for m in resp_legacy_group.json()["mentors"]] == [
        legacy_group_mentor.pk
    ]


def test_team_info_has_no_n_plus_one_queries(team_info_case):
    entry = team_info_case["entry"]
    group = team_info_case["group"]
    group_semester = team_info_case["group_semester"]
    student_role = team_info_case["student_role"]
    mentor_role = team_info_case["mentor_role"]
    url = reverse("workflow:team-detail", args=[entry.pk])

    client = APIClient()
    client.force_authenticate(team_info_case["group_mentor"])

    with CaptureQueriesContext(connection) as small_ctx:
        small_resp = client.get(url)
    assert small_resp.status_code == 200
    assert len(small_resp.json()["members"]) == 2
    assert len(small_resp.json()["mentors"]) == 1

    # Добавляем больше участников и наставников
    for idx in range(5):
        extra_student = User.objects.create(
            email=f"ti-extra-student-{idx}@example.com",
            first_name=f"Студент{idx}",
            last_name="Тестов",
            role=student_role,
            study_group=group,
        )
        TeamSemesterMember.objects.create(
            team_semester=entry,
            user=extra_student,
            role=TeamSemesterMember.Role.MEMBER,
        )

    for idx in range(3):
        extra_mentor = User.objects.create(
            email=f"ti-extra-mentor-{idx}@example.com",
            first_name=f"Наставник{idx}",
            last_name="Тестов",
            role=mentor_role,
        )
        group_semester.mentors.add(extra_mentor)

    with CaptureQueriesContext(connection) as large_ctx:
        large_resp = client.get(url)
    assert large_resp.status_code == 200
    assert len(large_resp.json()["members"]) == 7
    assert len(large_resp.json()["mentors"]) == 4
    assert len(large_ctx.captured_queries) == len(small_ctx.captured_queries)


def test_team_info_openapi_schema():
    schema = SchemaGenerator().get_schema(public=True)
    components = schema["components"]["schemas"]

    path_item = schema["paths"]["/api/workflow/team-semesters/{team_semester_id}/"]
    assert set(path_item.keys()) == {"get"}

    resp_ref = path_item["get"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ]["$ref"]
    assert resp_ref.endswith("/WorkflowTeamInfo")

    info_props = components["WorkflowTeamInfo"]["properties"]
    assert set(info_props) == {
        "id",
        "team_id",
        "name",
        "description",
        "status",
        "is_captain",
        "has_project",
        "project",
        "semester",
        "study_group",
        "members",
        "mentors",
    }
    assert set(components["WorkflowTeamProject"]["properties"]) == {
        "id",
        "title",
        "applicationKind",
        "customerType",
        "caseDescription",
    }
    assert set(components["WorkflowTeamSemester"]["properties"]) == {
        "id",
        "code",
        "name",
    }
    assert set(components["WorkflowTeamStudyGroup"]["properties"]) == {
        "id",
        "name",
        "institute",
    }
    assert set(components["WorkflowTeamInstitute"]["properties"]) == {"code", "name"}
    assert set(components["WorkflowTeamMember"]["properties"]) == {
        "id",
        "full_name",
        "first_name",
        "last_name",
        "middle_name",
        "role",
        "study_group",
    }
    assert set(components["WorkflowTeamMemberStudyGroup"]["properties"]) == {
        "id",
        "name",
    }
    assert set(components["WorkflowTeamMentor"]["properties"]) == {
        "id",
        "full_name",
        "first_name",
        "last_name",
        "middle_name",
        "email",
        "position",
        "academic_degree",
        "academic_title",
    }
