"""Тесты настройки открытия/закрытия формирования команд (team_formation_open)."""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from accounts.models import (
    ACTIVE_SEMESTER_SETTING_CODE,
    TEAM_FORMATION_OPEN_SETTING_CODE,
    Semester,
    Settings,
)
from showcase.models import (
    ApplicationInvolvedDepartment,
    ProjectApplication,
    ProjectTrack,
    ProjectTrackApplication,
    ProjectTrackGroup,
)
from teams.models import (
    Direction,
    StudyGroup,
    StudyGroupSemester,
    Team,
    TeamInvitation,
    TeamJoinRequest,
    TeamSemester,
    TeamSemesterMember,
)


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


def _set_team_formation(value: str) -> None:
    Settings.objects.update_or_create(
        code=TEAM_FORMATION_OPEN_SETTING_CODE,
        defaults={"value": value, "description": ""},
    )


@pytest.fixture
def formation_setup(roles, make_user, institute, statuses, departments):
    """Создаёт окружение: семестр, группу, трек, капитана, участника, свободного студента и наставника."""
    semester = Semester.objects.create(code="s-tf", name="S-TF", position=1)
    Settings.objects.update_or_create(
        code=ACTIVE_SEMESTER_SETTING_CODE,
        defaults={"value": semester.code, "description": ""},
    )

    direction = Direction.objects.create(
        code="09.03.01",
        name="Информатика",
        level=Direction.Level.BAKALAVRIAT,
    )
    group = StudyGroup.objects.create(
        name="ИВТ-101",
        code="ivt-101",
        direction=direction,
        institute=institute,
    )

    admin = make_user(role_code="admin")
    mentor = make_user(role_code="mentor", email="mentor-tf@example.com")
    enrollment = StudyGroupSemester.objects.create(
        study_group=group,
        semester=semester,
    )
    enrollment.mentors.add(mentor)

    def _make_student(email: str, last_name: str):
        student = make_user(role_code="student", email=email)
        student.last_name = last_name
        student.first_name = "Студент"
        student.study_group = group
        student.save(update_fields=["last_name", "first_name", "study_group"])
        return student

    captain = _make_student("cap-tf@example.com", "Капитанов")
    member = _make_student("mem-tf@example.com", "Участников")
    free_student = _make_student("free-tf@example.com", "Свободный")
    applicant = _make_student("app-tf@example.com", "Заявитель")
    other_captain = _make_student("ocap-tf@example.com", "Другой")

    app = ProjectApplication.objects.create(
        title="Проект",
        company="ООО Тест",
        author_lastname="Иванов",
        author_firstname="Иван",
        author_email="author-tf@example.com",
        semester=semester,
        status=statuses["approved"],
        goal="Длинная цель проекта больше пятидесяти символов для валидации",
        problem_holder="Носитель",
        barrier="Длинный барьер больше пятидесяти символов для валидации",
        recommended_teams_count=3,
        min_team_members=2,
        max_team_members=5,
    )
    ApplicationInvolvedDepartment.objects.create(
        application=app, department=departments["child"]
    )
    track = ProjectTrack.objects.create(
        name="Трек 1",
        department=departments["child"],
        semester=semester,
        author=admin,
        min_team_members=2,
        max_team_members=5,
        recommended_teams_count=3,
    )
    ProjectTrackGroup.objects.create(project_track=track, study_group=group)
    ProjectTrackApplication.objects.create(project_track=track, project_application=app)

    team = Team.objects.create(name="Alpha", home_study_group=group)
    ts = TeamSemester.objects.create(
        team=team,
        semester=semester,
        project_track=track,
        captain=captain,
        status=TeamSemester.Status.FORMING,
    )
    TeamSemesterMember.objects.create(
        team_semester=ts, user=captain, role=TeamSemesterMember.Role.LEADER
    )
    TeamSemesterMember.objects.create(
        team_semester=ts, user=member, role=TeamSemesterMember.Role.MEMBER
    )

    solo_team = Team.objects.create(name="Solo", home_study_group=group)
    solo_ts = TeamSemester.objects.create(
        team=solo_team,
        semester=semester,
        project_track=track,
        captain=other_captain,
        status=TeamSemester.Status.FORMING,
    )
    TeamSemesterMember.objects.create(
        team_semester=solo_ts, user=other_captain, role=TeamSemesterMember.Role.LEADER
    )

    join_request = TeamJoinRequest.objects.create(
        team_semester=ts,
        user=applicant,
        status=TeamJoinRequest.Status.PENDING,
    )
    invitation = TeamInvitation.objects.create(
        team_semester=ts,
        user=free_student,
        invited_by=captain,
        role=TeamSemesterMember.Role.MEMBER,
        status=TeamInvitation.Status.PENDING,
    )

    return {
        "semester": semester,
        "group": group,
        "track": track,
        "mentor": mentor,
        "captain": captain,
        "member": member,
        "free_student": free_student,
        "applicant": applicant,
        "other_captain": other_captain,
        "team_semester": ts,
        "solo_team_semester": solo_ts,
        "join_request": join_request,
        "invitation": invitation,
    }


@pytest.mark.django_db
class TestTeamFormationSettingUnit:
    """Юнит-тесты Settings.get_bool / is_team_formation_open и data-миграции."""

    def test_migration_seeds_team_formation_open_as_false(self) -> None:
        setting = Settings.objects.get(code=TEAM_FORMATION_OPEN_SETTING_CODE)
        assert setting.value == "false"
        assert Settings.is_team_formation_open() is False

    def test_missing_or_empty_value_defaults_to_true(self) -> None:
        Settings.objects.filter(code=TEAM_FORMATION_OPEN_SETTING_CODE).delete()
        assert Settings.is_team_formation_open() is True

        _set_team_formation("   ")
        assert Settings.is_team_formation_open() is True

    @pytest.mark.parametrize("raw", ["true", "TRUE", "1", "yes", "on", "да", " True "])
    def test_truthy_values_return_true(self, raw: str) -> None:
        _set_team_formation(raw)
        assert Settings.is_team_formation_open() is True

    @pytest.mark.parametrize("raw", ["false", "FALSE", "0", "no", "off", "нет", " False "])
    def test_falsy_values_return_false(self, raw: str) -> None:
        _set_team_formation(raw)
        assert Settings.is_team_formation_open() is False

    def test_unknown_value_falls_back_to_default(self) -> None:
        _set_team_formation("unexpected")
        assert Settings.is_team_formation_open() is True
        assert Settings.get_bool(TEAM_FORMATION_OPEN_SETTING_CODE, default=False) is False


@pytest.mark.django_db
class TestTeamFormationReadFlags:
    """Проверка флагов чтения при закрытом и открытом формировании."""

    def test_lobby_flags_follow_setting(self, api_client: APIClient, formation_setup) -> None:
        api_client.force_authenticate(user=formation_setup["free_student"])

        _set_team_formation("false")
        closed = api_client.get("/api/teams/lobby/")
        assert closed.status_code == 200
        assert closed.data["teamFormationOpen"] is False
        assert closed.data["canCreateTeam"] is False
        assert all(t["canCreateTeam"] is False for t in closed.data["tracks"])

        _set_team_formation("true")
        opened = api_client.get("/api/teams/lobby/")
        assert opened.status_code == 200
        assert opened.data["teamFormationOpen"] is True
        assert opened.data["canCreateTeam"] is True
        assert all(t["canCreateTeam"] is True for t in opened.data["tracks"])

    def test_my_team_flags_follow_setting_for_captain_and_member(
        self, api_client: APIClient, formation_setup
    ) -> None:
        _set_team_formation("false")

        api_client.force_authenticate(user=formation_setup["captain"])
        cap_closed = api_client.get("/api/teams/my-team/")
        assert cap_closed.status_code == 200
        assert cap_closed.data["teamFormationOpen"] is False
        assert cap_closed.data["canLeave"] is False
        assert cap_closed.data["canConfirmComposition"] is False
        assert cap_closed.data["canDeleteTeam"] is False
        assert cap_closed.data["canInvite"] is False
        assert cap_closed.data["canKick"] is False

        api_client.force_authenticate(user=formation_setup["member"])
        mem_closed = api_client.get("/api/teams/my-team/")
        assert mem_closed.status_code == 200
        assert mem_closed.data["teamFormationOpen"] is False
        assert mem_closed.data["canLeave"] is False

        _set_team_formation("true")
        api_client.force_authenticate(user=formation_setup["captain"])
        cap_open = api_client.get("/api/teams/my-team/")
        assert cap_open.status_code == 200
        assert cap_open.data["teamFormationOpen"] is True
        assert cap_open.data["canConfirmComposition"] is True
        assert cap_open.data["canInvite"] is True
        assert cap_open.data["canKick"] is True

        api_client.force_authenticate(user=formation_setup["member"])
        mem_open = api_client.get("/api/teams/my-team/")
        assert mem_open.status_code == 200
        assert mem_open.data["teamFormationOpen"] is True
        assert mem_open.data["canLeave"] is True

    def test_invite_candidates_can_invite_false_when_closed(
        self, api_client: APIClient, formation_setup
    ) -> None:
        _set_team_formation("false")
        api_client.force_authenticate(user=formation_setup["captain"])
        response = api_client.get(
            "/api/teams/my-team/invite-candidates/",
            {"q": "Заявит"},
        )
        assert response.status_code == 200
        assert len(response.data["results"]) == 1
        assert response.data["results"][0]["canInvite"] is False

    def test_my_study_group_exposes_team_formation_open(
        self, api_client: APIClient, formation_setup
    ) -> None:
        api_client.force_authenticate(user=formation_setup["free_student"])

        _set_team_formation("false")
        res_no_sem = api_client.get("/api/teams/study-groups/my/")
        assert res_no_sem.status_code == 200
        assert res_no_sem.data["team_formation_open"] is False

        res_with_sem = api_client.get("/api/teams/study-groups/my/?semester_id=actual")
        assert res_with_sem.status_code == 200
        assert res_with_sem.data["team_formation_open"] is False

        _set_team_formation("true")
        res_open = api_client.get("/api/teams/study-groups/my/?semester_id=actual")
        assert res_open.status_code == 200
        assert res_open.data["team_formation_open"] is True


@pytest.mark.django_db
class TestTeamFormationMutationsBlocked:
    """Проверка блокировки всех 11 студенческих мутаций и доступности API наставника."""

    def test_all_student_mutations_return_400_when_closed(
        self, api_client: APIClient, formation_setup
    ) -> None:
        _set_team_formation("false")
        ts = formation_setup["team_semester"]
        solo_ts = formation_setup["solo_team_semester"]
        join_req = formation_setup["join_request"]
        invitation = formation_setup["invitation"]
        free_student = formation_setup["free_student"]
        applicant = formation_setup["applicant"]
        captain = formation_setup["captain"]
        member = formation_setup["member"]
        other_captain = formation_setup["other_captain"]

        initial_teams_count = TeamSemester.objects.count()
        initial_members_count = ts.members.count()

        # 1. create_team
        api_client.force_authenticate(user=free_student)
        r1 = api_client.post(
            "/api/teams/lobby/teams/",
            {"track_id": formation_setup["track"].id, "name": "BlockedTeam"},
            format="json",
        )
        # 2. create_join_request
        r2 = api_client.post(f"/api/teams/lobby/teams/{ts.id}/join-requests/")
        # 3. accept_invitation
        r3 = api_client.post(f"/api/teams/lobby/invitations/{invitation.id}/accept/")
        # 4. reject_invitation
        r4 = api_client.post(f"/api/teams/lobby/invitations/{invitation.id}/reject/")

        # 5. create_invitation
        api_client.force_authenticate(user=captain)
        r5 = api_client.post(
            "/api/teams/my-team/invitations/",
            {"user_id": applicant.id, "role": "member"},
            format="json",
        )
        # 6. approve_join_request
        r6 = api_client.post(
            f"/api/teams/my-team/join-requests/{join_req.id}/approve/",
            {"role": "member"},
            format="json",
        )
        # 7. reject_join_request
        r7 = api_client.post(
            f"/api/teams/my-team/join-requests/{join_req.id}/reject/",
        )
        # 8. kick_member
        r8 = api_client.delete(f"/api/teams/my-team/members/{member.id}/")
        # 9. confirm_composition
        r9 = api_client.post("/api/teams/my-team/confirm-composition/")

        # 10. leave
        api_client.force_authenticate(user=member)
        r10 = api_client.post("/api/teams/my-team/leave/")

        # 11. delete_team
        api_client.force_authenticate(user=other_captain)
        r11 = api_client.delete("/api/teams/my-team/")

        for idx, resp in enumerate(
            (r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11), start=1
        ):
            assert resp.status_code == 400, f"Mutation #{idx} returned {resp.status_code}: {resp.data}"
            assert resp.data == {"error": "Формирование команд сейчас закрыто"}

        # Состояние БД не изменилось
        assert TeamSemester.objects.count() == initial_teams_count
        assert ts.members.count() == initial_members_count
        join_req.refresh_from_db()
        assert join_req.status == TeamJoinRequest.Status.PENDING
        invitation.refresh_from_db()
        assert invitation.status == TeamInvitation.Status.PENDING
        ts.refresh_from_db()
        assert ts.status == TeamSemester.Status.FORMING
        assert TeamSemester.objects.filter(pk=solo_ts.id).exists()

    def test_mentor_can_create_team_when_student_formation_closed(
        self, api_client: APIClient, formation_setup
    ) -> None:
        _set_team_formation("false")
        api_client.force_authenticate(user=formation_setup["mentor"])
        resp = api_client.post(
            f"/api/teams/study-groups/{formation_setup['group'].id}/teams/?semester_id=actual",
            {
                "name": "MentorTeam",
                "captainId": formation_setup["free_student"].id,
            },
            format="json",
        )
        assert resp.status_code == 201, resp.data
        assert resp.data["name"] == "MentorTeam"
