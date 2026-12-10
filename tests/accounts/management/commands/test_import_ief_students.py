"""Тесты Django management-команды import_ief_students."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
import pandas as pd
import pytest

from accounts.models import PreRegisteredStudent, Role, Semester
from showcase.models import Institute
from teams.models import Direction, StudyGroup, Team, TeamSemester, TeamSemesterMember
from teams.repositories.contingent_student import ContingentStudentRepository

User = get_user_model()


def _create_base_refs() -> tuple[Role, Institute]:
    role, _ = Role.objects.get_or_create(
        code="student",
        defaults={"name": "Студент"},
    )
    institute, _ = Institute.objects.get_or_create(
        code="IEF",
        defaults={"name": "Институт экономики и финансов", "position": 1},
    )
    return role, institute


@pytest.mark.django_db
def test_import_default_csv_creates_groups_directions_and_students() -> None:
    _create_base_refs()

    out = StringIO()
    call_command("import_ief_students", stdout=out)

    assert Direction.objects.filter(
        code__in=["09.03.03", "38.03.01", "38.05.01"]
    ).count() == 3

    groups = {
        group.name: group
        for group in StudyGroup.objects.filter(institute_id="IEF")
    }
    assert set(groups) == {"ЭЭП-311", "ЭПИ-311", "ЭЭФ-311", "ЭСБ-341"}
    assert groups["ЭЭП-311"].external_group_id == "139518"
    assert groups["ЭПИ-311"].external_group_id == "189005"
    assert groups["ЭЭФ-311"].external_group_id == "139793"
    assert groups["ЭСБ-341"].external_group_id == "193994"

    students = User.objects.filter(role_id="student")
    assert students.count() == 98

    first_student = User.objects.get(email="student1@test.ru")
    assert (first_student.last_name, first_student.first_name, first_student.middle_name) == (
        "Тиунова",
        "Виктория",
        "Вячеславовна",
    )
    assert first_student.study_group == groups["ЭЭП-311"]
    assert first_student.department is None
    assert first_student.is_active is True
    assert first_student.is_placeholder is False
    assert first_student.check_password("Student0283")

    last_student = User.objects.get(email="student98@test.ru")
    assert (last_student.last_name, last_student.first_name, last_student.middle_name) == (
        "Петруччиоли",
        "Алессандро",
        "",
    )
    assert last_student.study_group == groups["ЭЭФ-311"]
    assert last_student.check_password("Student7786")

    contingent_repo = ContingentStudentRepository()
    assert len(contingent_repo.list_for_group(groups["ЭЭП-311"].pk)) == 33
    assert len(contingent_repo.list_for_group(groups["ЭПИ-311"].pk)) == 28
    assert len(contingent_repo.list_for_group(groups["ЭЭФ-311"].pk)) == 19
    assert len(contingent_repo.list_for_group(groups["ЭСБ-341"].pk)) == 18

    assert "студентов создано 98, обновлено 0" in out.getvalue()


@pytest.mark.django_db
def test_repeat_run_is_idempotent_and_updates_existing_user(tmp_path: Path) -> None:
    _create_base_refs()
    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "Группа,ФИО,Почта,Пароль\n"
        "ЭЭП-311,Тиунова Виктория Вячеславовна,student1@test.ru,Pass1\n",
        encoding="utf-8",
    )

    call_command("import_ief_students", file=csv_path)
    user_before = User.objects.get(email="student1@test.ru")

    csv_path.write_text(
        "Группа,ФИО,Почта,Пароль\n"
        "ЭПИ-311,Тиунова Виктория Ивановна,student1@test.ru,Pass2\n",
        encoding="utf-8",
    )
    out = StringIO()
    call_command("import_ief_students", file=csv_path, stdout=out)

    assert User.objects.filter(role_id="student").count() == 1
    user_after = User.objects.get(email="student1@test.ru")
    assert user_after.pk == user_before.pk
    assert user_after.middle_name == "Ивановна"
    assert user_after.study_group.name == "ЭПИ-311"
    assert user_after.check_password("Pass2")
    assert "групп создано 1" in out.getvalue()
    assert "студентов создано 0, обновлено 1" in out.getvalue()


@pytest.mark.django_db
def test_preregistered_student_linking_placeholder_conversion_and_conflict(
    tmp_path: Path,
) -> None:
    role, institute = _create_base_refs()
    direction = Direction.objects.create(
        code="38.03.01",
        level=Direction.Level.BAKALAVRIAT,
        name="Экономика",
    )
    group = StudyGroup.objects.create(
        name="ЭЭП-311",
        code="ЭЭП-2024-11",
        enrollment_year=2024,
        course_number=3,
        direction=direction,
        institute=institute,
        profile="Экономика предприятий и организаций",
        form="очная",
        external_group_id="139518",
        is_end=True,
    )
    semester = Semester.objects.create(code="2026-autumn", name="Осень", position=1)

    unlinked_prereg = PreRegisteredStudent.objects.create(
        last_name="Тиунова",
        first_name="Виктория",
        middle_name="Вячеславовна",
        role=role,
        personnel_number="100001",
        group=group,
    )

    placeholder_user = User.objects.create_user(
        email="placeholder.100002@preregistered.internal",
        password="secret",
        first_name="Дарья",
        last_name="Шайтуро",
        middle_name="Сергеевна",
        role=role,
        study_group=group,
        is_active=False,
        is_placeholder=True,
    )
    placeholder_prereg = PreRegisteredStudent.objects.create(
        last_name="Шайтуро",
        first_name="Дарья",
        middle_name="Сергеевна",
        role=role,
        personnel_number="100002",
        group=group,
        user=placeholder_user,
        has_placeholder_user=True,
    )
    team = Team.objects.create(name="Команда 1", home_study_group=group)
    team_semester = TeamSemester.objects.create(
        team=team,
        semester=semester,
        captain=placeholder_user,
    )
    TeamSemesterMember.objects.create(
        team_semester=team_semester,
        user=placeholder_user,
        semester=semester,
        role=TeamSemesterMember.Role.LEADER,
    )

    real_user = User.objects.create_user(
        email="real.student@rut.ru",
        password="RealPassword1",
        first_name="Владислав",
        last_name="Назаров",
        middle_name="Денисович",
        role=role,
        study_group=group,
        is_active=True,
        is_placeholder=False,
    )
    real_prereg = PreRegisteredStudent.objects.create(
        last_name="Назаров",
        first_name="Владислав",
        middle_name="Денисович",
        role=role,
        personnel_number="100003",
        group=group,
        user=real_user,
        has_placeholder_user=False,
    )

    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "Группа,ФИО,Почта,Пароль\n"
        "ЭЭП-311,Тиунова Виктория Вячеславовна,student1@test.ru,Pass1\n"
        "ЭЭП-311,Шайтуро Дарья Сергеевна,student4@test.ru,Pass4\n"
        "ЭЭП-311,Назаров Владислав Денисович,student7@test.ru,Pass7\n",
        encoding="utf-8",
    )

    out = StringIO()
    call_command("import_ief_students", file=csv_path, stdout=out)

    group.refresh_from_db()
    assert group.code == "ЭЭП-2024-11"
    assert group.profile == "Экономика предприятий и организаций"
    assert group.form == "очная"
    assert group.is_end is False

    unlinked_prereg.refresh_from_db()
    assert unlinked_prereg.user is not None
    assert unlinked_prereg.user.email == "student1@test.ru"
    assert unlinked_prereg.is_registered is True

    placeholder_prereg.refresh_from_db()
    placeholder_user.refresh_from_db()
    assert placeholder_prereg.user_id == placeholder_user.pk
    assert placeholder_prereg.has_placeholder_user is False
    assert placeholder_user.email == "student4@test.ru"
    assert placeholder_user.is_active is True
    assert placeholder_user.is_placeholder is False
    assert placeholder_user.check_password("Pass4")
    assert TeamSemesterMember.objects.filter(
        team_semester=team_semester, user=placeholder_user
    ).exists()

    real_prereg.refresh_from_db()
    real_user.refresh_from_db()
    assert real_user.email == "real.student@rut.ru"
    assert not User.objects.filter(email="student7@test.ru").exists()

    contingent = ContingentStudentRepository().list_for_group(group.pk)
    assert len(contingent) == 3

    output = out.getvalue()
    assert "уже зарегистрирован с почтой real.student@rut.ru" in output
    assert "привязано предрегистраций 2, пропущено конфликтов 1" in output


@pytest.mark.django_db
def test_excel_file_and_dry_run(tmp_path: Path) -> None:
    _create_base_refs()
    xlsx_path = tmp_path / "students.xlsx"
    pd.DataFrame(
        [
            {
                "Группа": "ЭЭП-311",
                "ФИО": "Тиунова Виктория Вячеславовна",
                "Почта": "student1@test.ru",
                "Пароль": "Pass1",
            },
            {
                "Группа": "ЭСБ-341",
                "ФИО": "Володин Борис Викторович",
                "Почта": "student14@test.ru",
                "Пароль": "Pass14",
            },
        ]
    ).to_excel(xlsx_path, index=False)

    out_dry = StringIO()
    call_command("import_ief_students", file=xlsx_path, dry_run=True, stdout=out_dry)
    assert "(dry-run)" in out_dry.getvalue()
    assert StudyGroup.objects.count() == 0
    assert User.objects.count() == 0

    call_command("import_ief_students", file=xlsx_path)
    assert StudyGroup.objects.count() == 2
    assert User.objects.filter(role_id="student").count() == 2


@pytest.mark.django_db
def test_error_cases(tmp_path: Path) -> None:
    Role.objects.filter(code="student").delete()
    Institute.objects.filter(code="IEF").delete()

    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "Группа,ФИО,Почта,Пароль\n"
        "ЭЭП-311,Тиунова Виктория Вячеславовна,student1@test.ru,Pass1\n",
        encoding="utf-8",
    )

    with pytest.raises(CommandError, match="Роль student не найдена"):
        call_command("import_ief_students", file=csv_path)

    Role.objects.get_or_create(code="student", defaults={"name": "Студент"})
    with pytest.raises(CommandError, match="Институт IEF не найден"):
        call_command("import_ief_students", file=csv_path)

    Institute.objects.get_or_create(
        code="IEF", defaults={"name": "ИЭФ", "position": 1}
    )

    unknown_group_csv = tmp_path / "unknown_group.csv"
    unknown_group_csv.write_text(
        "Группа,ФИО,Почта,Пароль\n"
        "НЕИЗВ-999,Иванов Иван Иванович,ivanov@test.ru,Pass1\n",
        encoding="utf-8",
    )
    with pytest.raises(CommandError, match="НЕИЗВ-999"):
        call_command("import_ief_students", file=unknown_group_csv)

    dup_email_csv = tmp_path / "dup.csv"
    dup_email_csv.write_text(
        "Группа,ФИО,Почта,Пароль\n"
        "ЭЭП-311,Иванов Иван,dup@test.ru,Pass1\n"
        "ЭЭП-311,Петров Петр,DUP@test.ru,Pass2\n",
        encoding="utf-8",
    )
    with pytest.raises(CommandError, match="Дубликат почты"):
        call_command("import_ief_students", file=dup_email_csv)

    mentor_role, _ = Role.objects.get_or_create(
        code="mentor", defaults={"name": "Наставник"}
    )
    User.objects.create_user(
        email="student1@test.ru",
        password="secret",
        first_name="Наставник",
        last_name="Тестовый",
        role=mentor_role,
    )
    with pytest.raises(CommandError, match="нестуденческой ролью"):
        call_command("import_ief_students", file=csv_path)
