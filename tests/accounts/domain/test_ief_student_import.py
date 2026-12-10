"""Тесты чистой доменной логики импорта групп и студентов ИЭФ."""

from __future__ import annotations

from collections import Counter
import csv
from pathlib import Path

import pytest

from accounts.domain.ief_student_import import (
    load_fgos_directions_catalog,
    load_ief_group_catalog,
    normalize_person_name_key,
    parse_ief_student_row,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


class TestParseIefStudentRow:
    """Проверка разбора строк таблицы студентов ИЭФ."""

    def test_parses_three_word_full_name(self) -> None:
        row = parse_ief_student_row(
            line_no=2,
            group_name=" ЭЭП-311 ",
            full_name=" Тиунова Виктория Вячеславовна ",
            email=" student1@test.ru ",
            password=" Student0283 ",
        )

        assert row.line_no == 2
        assert row.group_name == "ЭЭП-311"
        assert row.last_name == "Тиунова"
        assert row.first_name == "Виктория"
        assert row.middle_name == "Вячеславовна"
        assert row.email == "student1@test.ru"
        assert row.password == "Student0283"

    def test_parses_two_word_full_name(self) -> None:
        row = parse_ief_student_row(
            line_no=17,
            group_name="ЭЭП-311",
            full_name="Мэндсайхан Мунхжаргал",
            email="student16@test.ru",
            password="Student0230",
        )

        assert (row.last_name, row.first_name, row.middle_name) == (
            "Мэндсайхан",
            "Мунхжаргал",
            "",
        )

    def test_parses_four_word_full_name(self) -> None:
        row = parse_ief_student_row(
            line_no=41,
            group_name="ЭЭФ-311",
            full_name="Бамбо Паскаль Анемон Лис",
            email="student40@test.ru",
            password="Student1952",
        )

        assert (row.last_name, row.first_name, row.middle_name) == (
            "Бамбо",
            "Паскаль",
            "Анемон Лис",
        )

    @pytest.mark.parametrize(
        ("kwargs", "error_pattern"),
        [
            (
                {
                    "group_name": "  ",
                    "full_name": "Иванов Иван",
                    "email": "a@b.ru",
                    "password": "pass",
                },
                "Пустая группа",
            ),
            (
                {
                    "group_name": "ЭЭП-311",
                    "full_name": "Иванов",
                    "email": "a@b.ru",
                    "password": "pass",
                },
                "Некорректное ФИО",
            ),
            (
                {
                    "group_name": "ЭЭП-311",
                    "full_name": "Иванов Иван",
                    "email": "not-an-email",
                    "password": "pass",
                },
                "Некорректная почта",
            ),
            (
                {
                    "group_name": "ЭЭП-311",
                    "full_name": "Иванов Иван",
                    "email": "a@b.ru",
                    "password": "",
                },
                "Пустой пароль",
            ),
        ],
    )
    def test_validation_errors(
        self, kwargs: dict[str, str], error_pattern: str
    ) -> None:
        with pytest.raises(ValueError, match=error_pattern):
            parse_ief_student_row(line_no=2, **kwargs)


def test_normalize_person_name_key_normalizes_yo_case_and_spaces() -> None:
    assert normalize_person_name_key(" Сизов ", "Фёдор", " Дмитриевич ") == (
        "сизов",
        "федор",
        "дмитриевич",
    )
    assert normalize_person_name_key("СИЗОВ", "Федор", "Дмитриевич") == (
        "сизов",
        "федор",
        "дмитриевич",
    )


def test_load_catalogs_from_repo_files() -> None:
    ief_catalog = load_ief_group_catalog(
        REPO_ROOT / "teams" / "data" / "ief_study_groups.csv"
    )
    fgos_catalog = load_fgos_directions_catalog(
        REPO_ROOT / "teams" / "data" / "fgos_specialitet_napravleniya.csv"
    )

    assert ief_catalog["ЭГП-111"].direction_code == "38.03.02"
    assert ief_catalog["ЭЭП-311"].external_group_id == "139518"
    assert ief_catalog["ЭЭП-311"].course_number == 3
    assert ief_catalog["ЭПИ-311"].direction_code == "09.03.03"
    assert ief_catalog["ЭЭФ-311"].direction_code == "38.03.01"
    assert ief_catalog["ЭСБ-341"].direction_code == "38.05.01"

    assert fgos_catalog["09.03.03"].level == "бакалавриат"
    assert fgos_catalog["38.03.01"].name == "Экономика"
    assert fgos_catalog["38.05.01"].level == "специалитет"


def test_default_ief_students_csv_integrity() -> None:
    csv_path = REPO_ROOT / "data" / "ief_students.csv"
    assert csv_path.is_file()

    with csv_path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 98
    group_counts = Counter(row["Группа"] for row in rows)
    assert dict(group_counts) == {
        "ЭЭП-311": 33,
        "ЭПИ-311": 28,
        "ЭЭФ-311": 19,
        "ЭСБ-341": 18,
    }
    for index, row in enumerate(rows, start=2):
        parsed = parse_ief_student_row(
            line_no=index,
            group_name=row["Группа"],
            full_name=row["ФИО"],
            email=row["Почта"],
            password=row["Пароль"],
        )
        assert not parsed.email.endswith("*")
        assert not parsed.password.endswith("*")
