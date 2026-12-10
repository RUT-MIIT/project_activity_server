"""Чистая логика импорта групп и студентов ИЭФ из таблицы."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from accounts.domain.preregistered_student_import import parse_full_name
from teams.domain.study_group_import import normalize_cell

INSTITUTE_CODE = "IEF"
STUDENT_ROLE_CODE = "student"

REQUIRED_STUDENT_COLUMNS = ("Группа", "ФИО", "Почта", "Пароль")
IEF_GROUPS_REQUIRED_COLUMNS = (
    "Институт",
    "Название группы",
    "Курс",
    "Код",
    "Направление обучения",
)
FGOS_DIRECTIONS_REQUIRED_COLUMNS = ("level", "code", "name")


@dataclass(frozen=True)
class IefGroupCatalogEntry:
    """Запись справочника учебных групп ИЭФ."""

    institute_code: str
    name: str
    course_number: int
    external_group_id: str
    direction_code: str


@dataclass(frozen=True)
class FgosDirectionEntry:
    """Запись справочника направлений подготовки ФГОС ВО."""

    level: str
    code: str
    name: str


@dataclass(frozen=True)
class IefStudentImportRow:
    """Валидированная строка импорта студента ИЭФ."""

    line_no: int
    group_name: str
    last_name: str
    first_name: str
    middle_name: str
    email: str
    password: str


def _normalize_name_part(part: str) -> str:
    return normalize_cell(part).casefold().replace("ё", "е")


def normalize_person_name_key(
    last_name: str,
    first_name: str,
    middle_name: str = "",
) -> tuple[str, str, str]:
    """Возвращает нормализованный ключ ФИО для сопоставления в пределах группы."""
    return (
        _normalize_name_part(last_name),
        _normalize_name_part(first_name),
        _normalize_name_part(middle_name),
    )


def parse_ief_student_row(
    *,
    line_no: int,
    group_name: object,
    full_name: object,
    email: object,
    password: object,
) -> IefStudentImportRow:
    """Разбирает и валидирует одну строку таблицы студентов ИЭФ."""
    group_str = normalize_cell(group_name)
    if not group_str:
        raise ValueError("Пустая группа")

    last_name, first_name, middle_name = parse_full_name(normalize_cell(full_name))

    email_str = normalize_cell(email)
    if not email_str:
        raise ValueError("Пустая почта")
    if any(ch.isspace() for ch in email_str):
        raise ValueError(f"Некорректная почта: «{email_str}»")
    local, sep, domain = email_str.partition("@")
    if not sep or not local or not domain or "@" in domain:
        raise ValueError(f"Некорректная почта: «{email_str}»")

    password_str = normalize_cell(password)
    if not password_str:
        raise ValueError("Пустой пароль")

    return IefStudentImportRow(
        line_no=line_no,
        group_name=group_str,
        last_name=last_name,
        first_name=first_name,
        middle_name=middle_name,
        email=email_str,
        password=password_str,
    )


def load_ief_group_catalog(csv_path: Path) -> dict[str, IefGroupCatalogEntry]:
    """Читает справочник групп ИЭФ из CSV и возвращает словарь по названию группы."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"Справочник групп ИЭФ не найден: {csv_path}")

    catalog: dict[str, IefGroupCatalogEntry] = {}
    with csv_path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames is None:
            raise ValueError(f"CSV пуст или без заголовка: {csv_path}")
        missing = set(IEF_GROUPS_REQUIRED_COLUMNS) - set(reader.fieldnames)
        if missing:
            raise ValueError(
                "В справочнике групп ИЭФ отсутствуют колонки: "
                + ", ".join(sorted(missing))
            )

        for line_no, raw_row in enumerate(reader, start=2):
            institute_code = normalize_cell(raw_row.get("Институт"))
            if institute_code != INSTITUTE_CODE:
                continue

            name = normalize_cell(raw_row.get("Название группы"))
            course_raw = normalize_cell(raw_row.get("Курс"))
            external_group_id = normalize_cell(raw_row.get("Код"))
            direction_code = normalize_cell(raw_row.get("Направление обучения"))

            if not name:
                raise ValueError(
                    f"Справочник групп ИЭФ, строка {line_no}: пустое название группы"
                )
            try:
                course_number = int(course_raw)
            except ValueError as exc:
                raise ValueError(
                    f"Справочник групп ИЭФ, строка {line_no}: некорректный курс «{course_raw}»"
                ) from exc
            if course_number < 1:
                raise ValueError(
                    f"Справочник групп ИЭФ, строка {line_no}: некорректный курс «{course_raw}»"
                )

            catalog[name] = IefGroupCatalogEntry(
                institute_code=institute_code,
                name=name,
                course_number=course_number,
                external_group_id=external_group_id,
                direction_code=direction_code,
            )

    return catalog


def load_fgos_directions_catalog(csv_path: Path) -> dict[str, FgosDirectionEntry]:
    """Читает справочник направлений подготовки ФГОС ВО из CSV."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"Справочник направлений не найден: {csv_path}")

    catalog: dict[str, FgosDirectionEntry] = {}
    with csv_path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames is None:
            raise ValueError(f"CSV пуст или без заголовка: {csv_path}")
        missing = set(FGOS_DIRECTIONS_REQUIRED_COLUMNS) - set(reader.fieldnames)
        if missing:
            raise ValueError(
                "В справочнике направлений отсутствуют колонки: "
                + ", ".join(sorted(missing))
            )

        for line_no, raw_row in enumerate(reader, start=2):
            level = normalize_cell(raw_row.get("level"))
            code = normalize_cell(raw_row.get("code"))
            name = normalize_cell(raw_row.get("name"))
            if not level or not code or not name:
                raise ValueError(
                    f"Справочник направлений, строка {line_no}: пустые level, code или name"
                )
            catalog[code] = FgosDirectionEntry(
                level=level,
                code=code,
                name=name,
            )

    return catalog
