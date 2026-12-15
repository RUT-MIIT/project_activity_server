"""Тесты синхронизации TeamSemester / TeamSemesterMember, админки и миграции 0030."""

from __future__ import annotations

from importlib import import_module

import pytest
from django.apps import apps
from django.contrib.admin.sites import AdminSite
from django.core.exceptions import ValidationError
from django.test import RequestFactory

from accounts.models import Semester
from showcase.models import ProjectApplication
from teams.admin import (
    TeamSemesterAdmin,
    TeamSemesterAdminForm,
    TeamSemesterMemberAdmin,
)
from teams.models import (
    Direction,
    StudyGroup,
    Team,
    TeamSemester,
    TeamSemesterMember,
)


@pytest.fixture
def sync_env(db, roles, make_user, institute):
    sem1 = Semester.objects.create(code="sync-s1", name="Семестр 1", position=1)
    sem2 = Semester.objects.create(code="sync-s2", name="Семестр 2", position=2)
    direction = Direction.objects.create(
        code="09.03.01-s",
        name="Информатика",
        level=Direction.Level.BAKALAVRIAT,
    )
    group = StudyGroup.objects.create(
        name="СНК-101",
        code="snk-101",
        direction=direction,
        institute=institute,
    )
    captain = make_user(role_code="student", email="sync-cap@example.com")
    member1 = make_user(role_code="student", email="sync-m1@example.com")
    member2 = make_user(role_code="student", email="sync-m2@example.com")
    admin_user = make_user(
        role_code="admin",
        email="sync-admin@example.com",
    )
    admin_user.is_staff = True
    admin_user.is_superuser = True
    admin_user.save(update_fields=["is_staff", "is_superuser"])
    return {
        "sem1": sem1,
        "sem2": sem2,
        "group": group,
        "captain": captain,
        "member1": member1,
        "member2": member2,
        "admin": admin_user,
    }


@pytest.mark.django_db
def test_team_semester_save_syncs_member_semesters(sync_env):
    sem1, sem2 = sync_env["sem1"], sync_env["sem2"]
    captain, member1 = sync_env["captain"], sync_env["member1"]

    team = Team.objects.create(name="Команда Save", home_study_group=sync_env["group"])
    ts = TeamSemester.objects.create(team=team, semester=sem1, captain=captain)
    m_cap = TeamSemesterMember.objects.create(
        team_semester=ts, user=captain, role=TeamSemesterMember.Role.LEADER
    )
    m_mem = TeamSemesterMember.objects.create(
        team_semester=ts, user=member1, role=TeamSemesterMember.Role.MEMBER
    )

    ts.semester = sem2
    ts.save()

    m_cap.refresh_from_db()
    m_mem.refresh_from_db()
    assert m_cap.semester_id == sem2.id
    assert m_mem.semester_id == sem2.id


@pytest.mark.django_db
def test_team_semester_member_clean_sets_semester_and_checks_conflict(sync_env):
    sem1 = sync_env["sem1"]
    captain, member1 = sync_env["captain"], sync_env["member1"]

    team1 = Team.objects.create(name="К1", home_study_group=sync_env["group"])
    ts1 = TeamSemester.objects.create(team=team1, semester=sem1, captain=captain)
    TeamSemesterMember.objects.create(
        team_semester=ts1, user=member1, role=TeamSemesterMember.Role.MEMBER
    )

    team2 = Team.objects.create(name="К2", home_study_group=sync_env["group"])
    ts2 = TeamSemester.objects.create(team=team2, semester=sem1, captain=captain)

    dup = TeamSemesterMember(
        team_semester=ts2,
        user=member1,
        role=TeamSemesterMember.Role.MEMBER,
    )
    with pytest.raises(ValidationError):
        dup.clean()


@pytest.mark.django_db
def test_team_semester_admin_form_blocks_semester_change_on_member_conflict(sync_env):
    sem1, sem2 = sync_env["sem1"], sync_env["sem2"]
    captain, member1 = sync_env["captain"], sync_env["member1"]
    other_cap = sync_env["member2"]

    team1 = Team.objects.create(name="К-конфликт-1", home_study_group=sync_env["group"])
    ts1 = TeamSemester.objects.create(team=team1, semester=sem1, captain=captain)
    TeamSemesterMember.objects.create(
        team_semester=ts1, user=captain, role=TeamSemesterMember.Role.LEADER
    )
    TeamSemesterMember.objects.create(
        team_semester=ts1, user=member1, role=TeamSemesterMember.Role.MEMBER
    )

    # У member1 уже есть команда в sem2
    team2 = Team.objects.create(name="К-конфликт-2", home_study_group=sync_env["group"])
    ts2 = TeamSemester.objects.create(team=team2, semester=sem2, captain=other_cap)
    TeamSemesterMember.objects.create(
        team_semester=ts2, user=member1, role=TeamSemesterMember.Role.MEMBER
    )

    form = TeamSemesterAdminForm(
        data={
            "team": ts1.team_id,
            "semester": sem2.id,
            "status": ts1.status,
            "captain": captain.id,
        },
        instance=ts1,
    )
    assert not form.is_valid()
    assert "__all__" in form.errors


@pytest.mark.django_db
def test_team_semester_admin_creates_and_transfers_captain_membership(sync_env):
    sem1, sem2 = sync_env["sem1"], sync_env["sem2"]
    captain, member1 = sync_env["captain"], sync_env["member1"]
    team = Team.objects.create(name="АдминКоманда", home_study_group=sync_env["group"])

    admin_obj = TeamSemesterAdmin(TeamSemester, AdminSite())
    request = RequestFactory().post("/admin/teams/teamsemester/add/")
    request.user = sync_env["admin"]

    # 1. Создание в админке без ручного добавления капитана в inline
    create_form = TeamSemesterAdminForm(
        data={
            "team": team.id,
            "semester": sem1.id,
            "status": TeamSemester.Status.FORMING,
            "captain": captain.id,
        }
    )
    assert create_form.is_valid(), create_form.errors
    ts = create_form.save(commit=False)
    ts.save()
    admin_obj.save_related(request, create_form, formsets=[], change=False)

    cap_member = TeamSemesterMember.objects.get(team_semester=ts, user=captain)
    assert cap_member.role == TeamSemesterMember.Role.LEADER
    assert cap_member.semester_id == sem1.id

    # Добавляем второго участника
    TeamSemesterMember.objects.create(
        team_semester=ts, user=member1, role=TeamSemesterMember.Role.MEMBER
    )

    # 2. Смена семестра и капитана в админке
    edit_form = TeamSemesterAdminForm(
        data={
            "team": team.id,
            "semester": sem2.id,
            "status": TeamSemester.Status.ASSEMBLED,
            "captain": member1.id,
        },
        instance=ts,
    )
    assert edit_form.is_valid(), edit_form.errors
    ts = edit_form.save(commit=False)
    ts.save()
    admin_obj.save_related(request, edit_form, formsets=[], change=True)

    members_by_user = {
        m.user_id: m for m in TeamSemesterMember.objects.filter(team_semester=ts)
    }
    assert members_by_user[captain.id].role == TeamSemesterMember.Role.MEMBER
    assert members_by_user[captain.id].semester_id == sem2.id
    assert members_by_user[member1.id].role == TeamSemesterMember.Role.LEADER
    assert members_by_user[member1.id].semester_id == sem2.id

    member_admin = TeamSemesterMemberAdmin(TeamSemesterMember, AdminSite())
    assert "semester" in member_admin.readonly_fields
    assert "semester" not in member_admin.autocomplete_fields


@pytest.mark.django_db
def test_migration_0030_syncs_mismatched_and_skips_conflicts(sync_env, caplog):
    migration = import_module(
        "teams.migrations.0030_sync_team_semester_member_semester"
    )
    sem1, sem2 = sync_env["sem1"], sync_env["sem2"]
    captain, member1, member2 = (
        sync_env["captain"],
        sync_env["member1"],
        sync_env["member2"],
    )
    project = ProjectApplication.objects.create(title="Проект миграции")

    team_main = Team.objects.create(name="Мигр-1", home_study_group=sync_env["group"])
    ts_main = TeamSemester.objects.create(
        team=team_main,
        semester=sem2,
        captain=captain,
        project_application=project,
    )
    m_cap = TeamSemesterMember.objects.create(
        team_semester=ts_main, user=captain, role=TeamSemesterMember.Role.LEADER
    )
    m_ok = TeamSemesterMember.objects.create(
        team_semester=ts_main, user=member1, role=TeamSemesterMember.Role.MEMBER
    )
    m_conflict_src = TeamSemesterMember.objects.create(
        team_semester=ts_main, user=member2, role=TeamSemesterMember.Role.MEMBER
    )

    # Создаём у member2 реальную запись в sem2 в другой команде и отводим m_ok, m_conflict_src в sem1
    team_other = Team.objects.create(name="Мигр-2", home_study_group=sync_env["group"])
    ts_other = TeamSemester.objects.create(
        team=team_other, semester=sem2, captain=member2
    )
    TeamSemesterMember.objects.filter(pk=m_conflict_src.pk).update(semester_id=sem1.id)
    TeamSemesterMember.objects.filter(pk=m_ok.pk).update(semester_id=sem1.id)
    TeamSemesterMember.objects.create(
        team_semester=ts_other, user=member2, role=TeamSemesterMember.Role.LEADER
    )

    with caplog.at_level("WARNING"):
        migration.sync_member_semesters(apps, None)

    m_cap.refresh_from_db()
    m_ok.refresh_from_db()
    m_conflict_src.refresh_from_db()
    assert m_cap.semester_id == sem2.id
    assert m_ok.semester_id == sem2.id
    # Конфликтная запись пропущена без падения миграции
    assert m_conflict_src.semester_id == sem1.id
    assert any("конфликт уникальности" in rec.message for rec in caplog.records)
