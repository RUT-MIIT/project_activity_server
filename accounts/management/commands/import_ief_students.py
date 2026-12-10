"""Идемпотентный импорт учебных групп и студентов ИЭФ из CSV/Excel."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
import pandas as pd

from accounts.domain.ief_student_import import (
    INSTITUTE_CODE,
    REQUIRED_STUDENT_COLUMNS,
    STUDENT_ROLE_CODE,
    FgosDirectionEntry,
    IefGroupCatalogEntry,
    IefStudentImportRow,
    load_fgos_directions_catalog,
    load_ief_group_catalog,
    normalize_person_name_key,
    parse_ief_student_row,
)
from accounts.models import PreRegisteredStudent, Role
from showcase.models import Institute
from teams.domain.study_group_import import normalize_cell
from teams.models import Direction, StudyGroup, TeamSemester, TeamSemesterMember

User = get_user_model()

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_FILE = REPO_ROOT / "data" / "ief_students.csv"
IEF_GROUPS_CSV = REPO_ROOT / "teams" / "data" / "ief_study_groups.csv"
FGOS_DIRECTIONS_CSV = REPO_ROOT / "teams" / "data" / "fgos_specialitet_napravleniya.csv"


class Command(BaseCommand):
    """Импортирует учебные группы ИЭФ и учётные записи студентов."""

    help = (
        "Идемпотентный импорт учебных групп и студентов ИЭФ из таблицы "
        f"(по умолчанию: {DEFAULT_FILE})."
    )

    def add_arguments(self, parser) -> None:
        """Добавляет аргументы командной строки."""
        parser.add_argument(
            "--file",
            type=Path,
            default=DEFAULT_FILE,
            help=f"Путь к CSV/Excel файлу со студентами (по умолчанию: {DEFAULT_FILE})",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Проверить данные и показать статистику без сохранения изменений в БД",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        """Выполняет импорт групп и студентов ИЭФ."""
        file_path = Path(options["file"]).resolve()
        dry_run: bool = bool(options["dry_run"])

        student_rows = self._read_student_rows(file_path)
        student_role = self._get_student_role()
        institute = self._get_institute()
        ief_catalog, fgos_catalog = self._load_catalogs()

        directions_created = 0
        groups_created = 0
        groups_updated = 0
        students_created = 0
        students_updated = 0
        prereg_linked = 0
        students_skipped_conflict = 0

        with transaction.atomic():
            groups_by_name, directions_created, groups_created, groups_updated = (
                self._sync_study_groups(
                    student_rows=student_rows,
                    institute=institute,
                    ief_catalog=ief_catalog,
                    fgos_catalog=fgos_catalog,
                )
            )
            pre_reg_index = self._build_preregistered_index(
                group_ids=[group.pk for group in groups_by_name.values()]
            )

            for row in student_rows:
                group = groups_by_name[row.group_name]
                result = self._sync_student_row(
                    row=row,
                    group=group,
                    student_role=student_role,
                    pre_reg_index=pre_reg_index,
                )
                if result == "conflict":
                    students_skipped_conflict += 1
                elif result == "created":
                    students_created += 1
                elif result == "created_linked":
                    students_created += 1
                    prereg_linked += 1
                elif result == "updated":
                    students_updated += 1
                elif result == "updated_linked":
                    students_updated += 1
                    prereg_linked += 1

            if dry_run:
                transaction.set_rollback(True)

        mode_suffix = " (dry-run)" if dry_run else ""
        self.stdout.write(
            self.style.SUCCESS(
                f"Готово{mode_suffix}: направлений создано {directions_created}, "
                f"групп создано {groups_created}, обновлено {groups_updated}; "
                f"студентов создано {students_created}, обновлено {students_updated}, "
                f"привязано предрегистраций {prereg_linked}, "
                f"пропущено конфликтов {students_skipped_conflict}."
            )
        )

    def _read_student_rows(self, path: Path) -> list[IefStudentImportRow]:
        """Читает и валидирует строки студентов из CSV или Excel."""
        if not path.is_file():
            raise CommandError(f"Файл не найден: {path}")

        raw_records: list[tuple[int, dict[str, object]]]
        if path.suffix.lower() == ".csv":
            raw_records = self._read_csv_records(path)
        else:
            raw_records = self._read_excel_records(path)

        parsed_rows: list[IefStudentImportRow] = []
        seen_emails: dict[str, int] = {}

        for line_no, raw_row in raw_records:
            if all(
                not normalize_cell(raw_row.get(column))
                for column in REQUIRED_STUDENT_COLUMNS
            ):
                continue

            try:
                parsed = parse_ief_student_row(
                    line_no=line_no,
                    group_name=raw_row.get("Группа"),
                    full_name=raw_row.get("ФИО"),
                    email=raw_row.get("Почта"),
                    password=raw_row.get("Пароль"),
                )
            except ValueError as exc:
                raise CommandError(f"Строка {line_no}: {exc}") from exc

            email_key = parsed.email.casefold()
            if email_key in seen_emails:
                raise CommandError(
                    f"Дубликат почты «{parsed.email}» в файле: "
                    f"строки {seen_emails[email_key]} и {line_no}"
                )
            seen_emails[email_key] = line_no
            parsed_rows.append(parsed)

        if not parsed_rows:
            raise CommandError("Файл не содержит ни одной строки со студентом")

        return parsed_rows

    def _read_csv_records(self, path: Path) -> list[tuple[int, dict[str, object]]]:
        """Читает строки из CSV с проверкой обязательных колонок."""
        try:
            with path.open(encoding="utf-8-sig", newline="") as file:
                reader = csv.DictReader(file)
                if reader.fieldnames is None:
                    raise CommandError("Файл не содержит данных")
                missing = set(REQUIRED_STUDENT_COLUMNS) - set(reader.fieldnames)
                if missing:
                    raise CommandError(
                        "В файле отсутствуют обязательные колонки: "
                        + ", ".join(sorted(missing))
                    )
                return [
                    (line_no, dict(row))
                    for line_no, row in enumerate(reader, start=2)
                ]
        except OSError as exc:
            raise CommandError(f"Не удалось прочитать файл {path.name}: {exc}") from exc

    def _read_excel_records(self, path: Path) -> list[tuple[int, dict[str, object]]]:
        """Читает строки из Excel с проверкой обязательных колонок."""
        try:
            df = pd.read_excel(path, dtype=object)
        except (OSError, ValueError) as exc:
            raise CommandError(f"Не удалось прочитать файл {path.name}: {exc}") from exc

        if df.empty:
            raise CommandError("Файл не содержит данных")

        missing = set(REQUIRED_STUDENT_COLUMNS) - set(df.columns)
        if missing:
            raise CommandError(
                "В файле отсутствуют обязательные колонки: "
                + ", ".join(sorted(missing))
            )

        return [
            (line_no, row.to_dict())
            for line_no, (_, row) in enumerate(df.iterrows(), start=2)
        ]

    @staticmethod
    def _get_student_role() -> Role:
        """Возвращает роль student или выбрасывает CommandError."""
        role = Role.objects.filter(code=STUDENT_ROLE_CODE).first()
        if role is None:
            raise CommandError(
                "Роль student не найдена. Сначала выполните: python manage.py import_roles"
            )
        return role

    @staticmethod
    def _get_institute() -> Institute:
        """Возвращает институт IEF или выбрасывает CommandError."""
        institute = Institute.objects.filter(code=INSTITUTE_CODE).first()
        if institute is None:
            raise CommandError(
                f"Институт {INSTITUTE_CODE} не найден. "
                "Сначала выполните: python manage.py import_institutes"
            )
        return institute

    @staticmethod
    def _load_catalogs() -> (
        tuple[dict[str, IefGroupCatalogEntry], dict[str, FgosDirectionEntry]]
    ):
        """Загружает CSV-справочники групп ИЭФ и направлений ФГОС ВО."""
        try:
            ief_catalog = load_ief_group_catalog(IEF_GROUPS_CSV)
            fgos_catalog = load_fgos_directions_catalog(FGOS_DIRECTIONS_CSV)
        except (FileNotFoundError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        return ief_catalog, fgos_catalog

    def _sync_study_groups(
        self,
        *,
        student_rows: list[IefStudentImportRow],
        institute: Institute,
        ief_catalog: dict[str, IefGroupCatalogEntry],
        fgos_catalog: dict[str, FgosDirectionEntry],
    ) -> tuple[dict[str, StudyGroup], int, int, int]:
        """Создаёт или обновляет учебные группы, встречающиеся в файле студентов."""
        unique_group_names = list(dict.fromkeys(row.group_name for row in student_rows))
        groups_by_name: dict[str, StudyGroup] = {}
        directions_created = 0
        groups_created = 0
        groups_updated = 0

        for group_name in unique_group_names:
            catalog_entry = ief_catalog.get(group_name)
            existing_group = self._find_existing_group(
                group_name=group_name,
                institute=institute,
                catalog_entry=catalog_entry,
            )

            if existing_group is None and catalog_entry is None:
                raise CommandError(
                    f"Группа «{group_name}» не найдена ни в БД для {INSTITUTE_CODE}, "
                    f"ни в справочнике {IEF_GROUPS_CSV}"
                )

            direction: Direction | None = None
            if catalog_entry is not None and catalog_entry.direction_code:
                direction, dir_created = self._get_or_create_direction(
                    direction_code=catalog_entry.direction_code,
                    fgos_catalog=fgos_catalog,
                )
                if dir_created:
                    directions_created += 1

            if existing_group is None:
                assert catalog_entry is not None
                if direction is None:
                    raise CommandError(
                        f"Для группы «{group_name}» не указано направление обучения "
                        f"в справочнике {IEF_GROUPS_CSV}"
                    )
                group = StudyGroup.objects.create(
                    name=group_name,
                    institute=institute,
                    direction=direction,
                    course_number=catalog_entry.course_number,
                    external_group_id=catalog_entry.external_group_id,
                    is_end=False,
                )
                groups_created += 1
            else:
                group = existing_group
                update_fields: list[str] = []
                if group.name != group_name:
                    group.name = group_name
                    update_fields.append("name")
                if group.institute_id != institute.pk:
                    group.institute = institute
                    update_fields.append("institute")
                if group.is_end:
                    group.is_end = False
                    update_fields.append("is_end")
                if catalog_entry is not None:
                    if group.course_number != catalog_entry.course_number:
                        group.course_number = catalog_entry.course_number
                        update_fields.append("course_number")
                    if direction is not None and group.direction_id != direction.pk:
                        group.direction = direction
                        update_fields.append("direction")
                    if (
                        not group.external_group_id
                        and catalog_entry.external_group_id
                    ):
                        group.external_group_id = catalog_entry.external_group_id
                        update_fields.append("external_group_id")

                if update_fields:
                    group.save(update_fields=update_fields)
                    groups_updated += 1

            groups_by_name[group_name] = group

        return groups_by_name, directions_created, groups_created, groups_updated

    @staticmethod
    def _find_existing_group(
        *,
        group_name: str,
        institute: Institute,
        catalog_entry: IefGroupCatalogEntry | None,
    ) -> StudyGroup | None:
        """Ищет учебную группу сначала по ID 1С, затем по институту и названию."""
        if catalog_entry is not None and catalog_entry.external_group_id:
            by_external_id = StudyGroup.objects.filter(
                external_group_id=catalog_entry.external_group_id
            ).first()
            if by_external_id is not None:
                return by_external_id
        return StudyGroup.objects.filter(institute=institute, name=group_name).first()

    @staticmethod
    def _get_or_create_direction(
        *,
        direction_code: str,
        fgos_catalog: dict[str, FgosDirectionEntry],
    ) -> tuple[Direction, bool]:
        """Возвращает Direction из БД или создаёт его по справочнику ФГОС ВО."""
        existing = Direction.objects.filter(code=direction_code).first()
        if existing is not None:
            return existing, False

        fgos_entry = fgos_catalog.get(direction_code)
        if fgos_entry is None:
            raise CommandError(
                f"Направление подготовки «{direction_code}» не найдено ни в БД, "
                f"ни в справочнике {FGOS_DIRECTIONS_CSV}"
            )
        created = Direction.objects.create(
            code=fgos_entry.code,
            level=fgos_entry.level,
            name=fgos_entry.name,
        )
        return created, True

    @staticmethod
    def _build_preregistered_index(
        *, group_ids: list[int]
    ) -> dict[tuple[int, tuple[str, str, str]], list[PreRegisteredStudent]]:
        """Индексирует предрегистрации студентов по (group_id, нормализованное ФИО)."""
        index: dict[tuple[int, tuple[str, str, str]], list[PreRegisteredStudent]] = {}
        queryset = (
            PreRegisteredStudent.objects.filter(
                group_id__in=group_ids,
                role_id=STUDENT_ROLE_CODE,
            )
            .select_related("user")
            .order_by("id")
        )
        for pre_reg in queryset:
            if pre_reg.group_id is None:
                continue
            key = (
                pre_reg.group_id,
                normalize_person_name_key(
                    pre_reg.last_name,
                    pre_reg.first_name,
                    pre_reg.middle_name,
                ),
            )
            index.setdefault(key, []).append(pre_reg)
        return index

    @staticmethod
    def _select_matching_preregistered(
        candidates: list[PreRegisteredStudent],
        *,
        existing_user_id: int | None,
    ) -> PreRegisteredStudent | None:
        """Выбирает приоритетную запись предрегистрации среди кандидатов с тем же ФИО."""
        if not candidates:
            return None
        if existing_user_id is not None:
            for item in candidates:
                if item.user_id == existing_user_id:
                    return item
        for item in candidates:
            if item.user_id is None or item.has_placeholder_user:
                return item
        return candidates[0]

    def _sync_student_row(
        self,
        *,
        row: IefStudentImportRow,
        group: StudyGroup,
        student_role: Role,
        pre_reg_index: dict[tuple[int, tuple[str, str, str]], list[PreRegisteredStudent]],
    ) -> str:
        """Создаёт или обновляет одного студента и связывает его с PreRegisteredStudent."""
        normalized_email = User.objects.normalize_email(row.email).strip()
        existing_user = (
            User.objects.select_related("role")
            .filter(email__iexact=normalized_email)
            .first()
        )
        if existing_user is not None and (
            existing_user.is_staff
            or existing_user.is_superuser
            or (existing_user.role_id and existing_user.role_id != STUDENT_ROLE_CODE)
        ):
            raise CommandError(
                f"Строка {row.line_no}: почта «{normalized_email}» уже занята "
                "пользователем с нестуденческой ролью"
            )

        key = (
            group.pk,
            normalize_person_name_key(
                row.last_name,
                row.first_name,
                row.middle_name,
            ),
        )
        matching_pre_reg = self._select_matching_preregistered(
            pre_reg_index.get(key, []),
            existing_user_id=existing_user.pk if existing_user is not None else None,
        )

        if (
            matching_pre_reg is not None
            and matching_pre_reg.is_registered
            and matching_pre_reg.user is not None
            and matching_pre_reg.user.email.casefold() != normalized_email.casefold()
        ):
            full_name = " ".join(
                part
                for part in (row.last_name, row.first_name, row.middle_name)
                if part
            )
            self.stdout.write(
                self.style.WARNING(
                    f"Строка {row.line_no}: пропущена — студент «{full_name}» "
                    f"уже зарегистрирован с почтой {matching_pre_reg.user.email}"
                )
            )
            return "conflict"

        if existing_user is not None:
            self._apply_student_user_fields(
                user=existing_user,
                email=normalized_email,
                row=row,
                group=group,
                student_role=student_role,
            )
            linked = self._link_preregistered_to_existing_user(
                matching_pre_reg=matching_pre_reg,
                existing_user=existing_user,
            )
            return "updated_linked" if linked else "updated"

        if (
            matching_pre_reg is not None
            and matching_pre_reg.has_placeholder_user
            and matching_pre_reg.user is not None
            and matching_pre_reg.user.is_placeholder
        ):
            placeholder_user = matching_pre_reg.user
            self._apply_student_user_fields(
                user=placeholder_user,
                email=normalized_email,
                row=row,
                group=group,
                student_role=student_role,
            )
            matching_pre_reg.has_placeholder_user = False
            matching_pre_reg.save(update_fields=["has_placeholder_user"])
            return "created_linked"

        created_user = User.objects.create_user(
            email=normalized_email,
            password=row.password,
            first_name=row.first_name,
            last_name=row.last_name,
            middle_name=row.middle_name,
            role=student_role,
            study_group=group,
            is_active=True,
            is_placeholder=False,
        )
        if matching_pre_reg is not None and matching_pre_reg.user_id is None:
            matching_pre_reg.user = created_user
            matching_pre_reg.has_placeholder_user = False
            matching_pre_reg.save(update_fields=["user", "has_placeholder_user"])
            return "created_linked"

        return "created"

    @staticmethod
    def _apply_student_user_fields(
        *,
        user,
        email: str,
        row: IefStudentImportRow,
        group: StudyGroup,
        student_role: Role,
    ) -> None:
        """Обновляет поля существующего или placeholder-пользователя студента."""
        user.email = email
        user.last_name = row.last_name
        user.first_name = row.first_name
        user.middle_name = row.middle_name
        user.role = student_role
        user.study_group = group
        user.is_active = True
        user.is_placeholder = False
        user.set_password(row.password)
        user.save()

    @staticmethod
    def _link_preregistered_to_existing_user(
        *,
        matching_pre_reg: PreRegisteredStudent | None,
        existing_user,
    ) -> bool:
        """Привязывает PreRegisteredStudent к существующему User при необходимости."""
        if matching_pre_reg is None:
            return False

        if matching_pre_reg.user_id == existing_user.pk:
            if matching_pre_reg.has_placeholder_user:
                matching_pre_reg.has_placeholder_user = False
                matching_pre_reg.save(update_fields=["has_placeholder_user"])
                return True
            return False

        old_placeholder = (
            matching_pre_reg.user
            if (
                matching_pre_reg.has_placeholder_user
                and matching_pre_reg.user is not None
                and matching_pre_reg.user.is_placeholder
            )
            else None
        )
        if old_placeholder is not None:
            Command._transfer_placeholder_memberships(
                placeholder_user=old_placeholder,
                target_user=existing_user,
            )

        matching_pre_reg.user = existing_user
        matching_pre_reg.has_placeholder_user = False
        matching_pre_reg.save(update_fields=["user", "has_placeholder_user"])

        if (
            old_placeholder is not None
            and not TeamSemesterMember.objects.filter(user=old_placeholder).exists()
            and not TeamSemester.objects.filter(captain=old_placeholder).exists()
        ):
            old_placeholder.delete()

        return True

    @staticmethod
    def _transfer_placeholder_memberships(*, placeholder_user, target_user) -> None:
        """Переносит членство и капитанство placeholder-аккаунта на реального User."""
        for membership in TeamSemesterMember.objects.filter(
            user=placeholder_user
        ).select_related("team_semester"):
            already_in_semester = TeamSemesterMember.objects.filter(
                user=target_user,
                semester_id=membership.semester_id,
            ).exists()
            if not already_in_semester:
                membership.user = target_user
                membership.save(update_fields=["user"])
                if membership.team_semester.captain_id == placeholder_user.pk:
                    membership.team_semester.captain = target_user
                    membership.team_semester.save(update_fields=["captain"])
