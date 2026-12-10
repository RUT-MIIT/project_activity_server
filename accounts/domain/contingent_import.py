"""Reading the columns used by the admin student import."""

from collections import Counter
from pathlib import Path
from zipfile import BadZipFile

import pandas as pd
from openpyxl.utils.exceptions import InvalidFileException
from xlrd.biffh import XLRDError

from accounts.domain.preregistered_student_import import (
    normalize_snils,
    parse_full_name,
)
from teams.domain.study_group_import import PERMANENT_GROUP_PATTERN

MAX_FILE_SIZE = 64 * 1024 * 1024
MAX_ROWS = 50_000
REQUIRED_COLUMNS = {
    "group_id": "ID группы",
    "group_name": "Группа",
    "group_code": "Постоянная группа",
    "institute": "Институт",
    "course": "Курс",
    "direction_code": "Код специальности",
    "direction_name": "Специальность",
    "level": "Вид уровня образования",
    "profile": "Профиль/специализация/программа",
    "form": "Форма обучения",
    "personnel_number": "ID_E человека",
    "full_name": "ФИО (полное)",
    "student_card": "Студенческий билет",
    "snils": "СНИЛС",
}
OPTIONAL_COLUMNS = {"permanent_id": "ID постоянной группы"}


class ContingentImportError(ValueError):
    """An import error that can be shown in the admin."""


def cell_text(value):
    if pd.isna(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_contingent(file):
    if file.size > MAX_FILE_SIZE:
        raise ContingentImportError("Размер файла превышает 64 МБ.")
    engine = {".xls": "xlrd", ".xlsx": "openpyxl"}.get(Path(file.name).suffix.lower())
    if engine is None:
        raise ContingentImportError("Загрузите файл .xls или .xlsx.")
    try:
        frame = pd.read_excel(
            file,
            engine=engine,
            header=None,
            skiprows=1,
            nrows=MAX_ROWS + 2,
            dtype=object,
            keep_default_na=False,
        )
    except (
        ValueError,
        TypeError,
        OSError,
        XLRDError,
        BadZipFile,
        InvalidFileException,
        KeyError,
        IndexError,
        AssertionError,
        EOFError,
        SyntaxError,
        OverflowError,
    ) as exc:
        raise ContingentImportError("Не удалось прочитать файл Excel.") from exc

    if frame.empty:
        raise ContingentImportError("В Excel не найдена строка заголовков.")
    if len(frame) > MAX_ROWS + 1:
        raise ContingentImportError(f"В файле больше {MAX_ROWS} строк с данными.")
    headers = [cell_text(value) for value in frame.iloc[0]]
    counts = Counter(headers)
    missing = set(REQUIRED_COLUMNS.values()) - counts.keys()
    if missing:
        raise ContingentImportError(
            "Отсутствуют обязательные колонки: " + ", ".join(sorted(missing)) + "."
        )
    indices = {}
    for field, column in (REQUIRED_COLUMNS | OPTIONAL_COLUMNS).items():
        if counts[column] > 1:
            raise ContingentImportError(f"Колонка «{column}» указана несколько раз.")
        if counts[column]:
            indices[field] = headers.index(column)

    rows = []
    for number, values in enumerate(
        frame.iloc[1:].itertuples(index=False, name=None), 3
    ):
        row = {field: cell_text(values[index]) for field, index in indices.items()}
        if any(row.values()):
            rows.append((number, row))
    if not rows:
        raise ContingentImportError("В Excel нет строк с данными.")
    return rows


def validate_text(value, label, limit, *, required=True):
    if (required and not value) or len(value) > limit or "\x00" in value:
        raise ContingentImportError(f"Недопустимое значение в колонке «{label}».")
    return value


def group_row(row):
    code = validate_text(row["group_code"], "Постоянная группа", 64)
    match = PERMANENT_GROUP_PATTERN.fullmatch(code)
    course = row["course"]
    if (
        not course.isascii()
        or not course.isdecimal()
        or len(course) > 2
        or int(course) < 1
    ):
        raise ContingentImportError("Недопустимое значение в колонке «Курс».")
    fields = {
        "external_group_id": validate_text(row["group_id"], "ID группы", 64),
        "name": validate_text(row["group_name"], "Группа", 255),
        "code": code,
        "course_number": int(course),
        "profile": validate_text(
            row["profile"], "Профиль/специализация/программа", 512, required=False
        ),
        "form": validate_text(row["form"], "Форма обучения", 64, required=False),
        "direction_id": validate_text(row["direction_code"], "Код специальности", 9),
        "is_end": False,
    }
    if match:
        fields["enrollment_year"] = int(match["year"])
    if "permanent_id" in row:
        fields["external_permanent_group_id"] = validate_text(
            row["permanent_id"], "ID постоянной группы", 64, required=False
        )
    return fields


def student_row(row):
    validate_text(row["personnel_number"], "ID_E человека", 32)
    try:
        last_name, first_name, middle_name = parse_full_name(row["full_name"])
        snils = normalize_snils(row["snils"])
    except ValueError as exc:
        raise ContingentImportError("Проверьте ФИО и СНИЛС.") from exc
    for part in (last_name, first_name, middle_name):
        validate_text(part, "ФИО (полное)", 150, required=False)
    return {
        "last_name": last_name,
        "first_name": first_name,
        "middle_name": middle_name,
        "snils": snils,
        "student_card": validate_text(row["student_card"], "Студенческий билет", 32),
    }
