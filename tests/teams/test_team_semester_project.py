"""Тесты GET /api/teams/team-semesters/{id}/project/."""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from accounts.models import ACTIVE_SEMESTER_SETTING_CODE, Role, Semester, Settings, User
from showcase.models import ApplicationInvolvedDepartment, ProjectApplication
from teams.models import (
    Direction,
    StudyGroup,
    StudyGroupSemester,
    Team,
    TeamSemester,
    TeamSemesterMember,
)


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def semester(db):
    semester = Semester.objects.create(code="s1", name="Семестр 1", position=1)
    Settings.objects.update_or_create(
        code=ACTIVE_SEMESTER_SETTING_CODE,
        defaults={"value": semester.code, "description": ""},
    )
    return semester


@pytest.fixture
def study_group(db, institute):
    direction = Direction.objects.create(
        code="38.03.01", name="Экономика", level=Direction.Level.BAKALAVRIAT
    )
    return StudyGroup.objects.create(
        name="G1", code="g1", direction=direction, institute=institute
    )


@pytest.fixture
def application(semester, statuses, departments):
    app = ProjectApplication.objects.create(
        title="Проект",
        company="ООО Заказчик",
        company_contacts="secret@example.com",
        author_lastname="Иванов",
        author_firstname="Иван",
        author_email="a@example.com",
        author_phone="+79990000000",
        semester=semester,
        status=statuses["approved"],
        goal="Цель",
        barrier="Барьер",
        existing_solutions="Решения",
        context="Контекст",
        project_level="L1",
        problem_holder="Носитель",
        recommended_teams_count=3,
        min_team_members=2,
        max_team_members=5,
    )
    ApplicationInvolvedDepartment.objects.create(
        application=app, department=departments["child"]
    )
    return app


@pytest.fixture
def team_semester(roles, make_user, study_group, semester, application):
    captain = make_user(role_code="student", email="cap@example.com")
    team = Team.objects.create(name="Alpha", home_study_group=study_group)
    ts = TeamSemester.objects.create(
        team=team, semester=semester, captain=captain, project_application=application
    )
    TeamSemesterMember.objects.create(
        team_semester=ts, user=captain, role=TeamSemesterMember.Role.LEADER
    )
    return ts


def _url(ts):
    return f"/api/teams/team-semesters/{ts.id}/project/"


@pytest.mark.django_db
class TestTeamSemesterProject:
    def test_member_gets_public_fields_only(self, api_client, team_semester):
        api_client.force_authenticate(user=team_semester.captain)
        resp = api_client.get(_url(team_semester))
        assert resp.status_code == 200
        assert resp.data["title"] == "Проект"
        assert resp.data["goal"] == "Цель"
        for hidden in (
            "company_contacts",
            "author_email",
            "enrolled_teams_count",
            "favorites_count",
            "can_enroll",
            "is_favorite",
        ):
            assert hidden not in resp.data
        assert "secret@example.com" not in str(resp.data)

    def test_mentor_has_access(self, api_client, team_semester, make_user):
        mentor = make_user(role_code="mentor", email="m@example.com")
        team_semester.mentors.add(mentor)
        api_client.force_authenticate(user=mentor)
        assert api_client.get(_url(team_semester)).status_code == 200

    def test_primary_mentor_has_access(self, api_client, team_semester, make_user):
        mentor = make_user(role_code="mentor", email="m2@example.com")
        TeamSemester.objects.filter(pk=team_semester.pk).update(mentor=mentor)
        team_semester.refresh_from_db()
        api_client.force_authenticate(user=mentor)
        assert api_client.get(_url(team_semester)).status_code == 200

    def test_admin_has_access(self, api_client, team_semester, make_user):
        admin = make_user(role_code="admin", email="adm@example.com")
        api_client.force_authenticate(user=admin)
        assert api_client.get(_url(team_semester)).status_code == 200

    def test_institute_validator_of_team_institute(
        self, api_client, team_semester, make_user, institute
    ):
        validator = make_user(role_code="institute_validator", email="v@example.com")
        validator.department = institute.department
        validator.save()
        api_client.force_authenticate(user=validator)
        assert api_client.get(_url(team_semester)).status_code == 200

    def test_institute_validator_without_institute_forbidden(
        self, api_client, team_semester, make_user
    ):
        validator = make_user(role_code="institute_validator", email="v2@example.com")
        validator.department = None
        validator.save()
        api_client.force_authenticate(user=validator)
        assert api_client.get(_url(team_semester)).status_code == 403

    def test_outsider_forbidden(self, api_client, team_semester, make_user):
        other = make_user(role_code="student", email="o@example.com")
        api_client.force_authenticate(user=other)
        assert api_client.get(_url(team_semester)).status_code == 403

    def test_anonymous_unauthorized(self, api_client, team_semester):
        assert api_client.get(_url(team_semester)).status_code in (401, 403)

    def test_no_project_returns_404(self, api_client, team_semester):
        TeamSemester.objects.filter(pk=team_semester.pk).update(
            project_application=None
        )
        api_client.force_authenticate(user=team_semester.captain)
        assert api_client.get(_url(team_semester)).status_code == 404

    def test_group_mentor_and_legacy_fallback_access(
        self, api_client, team_semester, make_user
    ):
        study_group = team_semester.team.home_study_group
        semester = team_semester.semester
        group_mentor = make_user(
            role_code="department_validator", email="gm-proj@example.com"
        )
        customer_role, _ = Role.objects.get_or_create(
            code="customer", defaults={"name": "Customer"}
        )
        customer_mentor = User.objects.create(
            email="cust-proj@example.com",
            first_name="Заказчик",
            last_name="Тест",
            role=customer_role,
        )
        legacy_mentor = make_user(role_code="mentor", email="leg-proj@example.com")
        student_in_mentors = make_user(
            role_code="student", email="stud-proj@example.com"
        )

        study_group.mentor = legacy_mentor
        study_group.save(update_fields=["mentor"])
        sgs = StudyGroupSemester.objects.create(
            study_group=study_group, semester=semester
        )
        sgs.mentors.add(group_mentor, customer_mentor, student_in_mentors)

        for allowed in (group_mentor, customer_mentor):
            api_client.force_authenticate(user=allowed)
            assert api_client.get(_url(team_semester)).status_code == 200

        # Студент и legacy StudyGroup.mentor при наличии StudyGroupSemester -> 403
        for denied in (student_in_mentors, legacy_mentor):
            api_client.force_authenticate(user=denied)
            assert api_client.get(_url(team_semester)).status_code == 403

        # Пустой StudyGroupSemester не откатывается к StudyGroup.mentor
        sgs.mentors.clear()
        api_client.force_authenticate(user=legacy_mentor)
        assert api_client.get(_url(team_semester)).status_code == 403

        # При отсутствии StudyGroupSemester работает fallback на StudyGroup.mentor
        sgs.delete()
        api_client.force_authenticate(user=legacy_mentor)
        assert api_client.get(_url(team_semester)).status_code == 200
