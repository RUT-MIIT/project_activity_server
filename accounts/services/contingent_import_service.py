"""Prepare and apply a selective contingent import from Django Admin."""

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from django.db import transaction

from accounts.domain.contingent_import import (
    ContingentImportError,
    group_row,
    student_row,
    validate_text,
)
from accounts.models import PreRegisteredStudent, Role, User
from showcase.models import Institute
from teams.models import Direction, StudyGroup

CREATE = "create"
UPDATE = "update"
UNCHANGED = "unchanged"
MAX_ROW_WARNINGS = 100


def key(text):
    return " ".join(text.split()).casefold()


def before(instance, fields):
    return [getattr(instance, name) for name in fields] if instance else None


@dataclass
class StudentChange:
    personnel_number: str
    fields: dict
    existing: PreRegisteredStudent | None
    status: str
    user: User | None
    move_from: str = ""

    @property
    def full_name(self):
        return " ".join(
            self.fields[name] for name in ("last_name", "first_name", "middle_name")
        ).strip()


@dataclass
class GroupChange:
    fields: dict
    institute_name: str
    direction: tuple[str, str]
    existing: StudyGroup | None = None
    status: str = CREATE
    students: list[StudentChange] = field(default_factory=list)

    @property
    def name_key(self):
        return key(self.fields["name"])

    @property
    def counts(self):
        counts = Counter(student.status for student in self.students)
        return {status: counts[status] for status in (CREATE, UPDATE, UNCHANGED)}

    @property
    def moves(self):
        return [student for student in self.students if student.move_from]


@dataclass
class ImportPlan:
    groups: dict[str, GroupChange] = field(default_factory=dict)
    unknown_institutes: Counter = field(default_factory=Counter)
    group_warnings: list[str] = field(default_factory=list)
    metadata_warnings: list[str] = field(default_factory=list)
    direction_warnings: list[str] = field(default_factory=list)
    row_warnings: list[str] = field(default_factory=list)
    skipped_rows: int = 0

    @property
    def unknown_institute_counts(self):
        return sorted(self.unknown_institutes.items())

    @property
    def group_list(self):
        return list(self.groups.values())

    def skip_row(self, number, reason):
        self.skipped_rows += 1
        if len(self.row_warnings) < MAX_ROW_WARNINGS:
            self.row_warnings.append(f"Строка {number}: {reason}")

    def signature(self):
        snapshot = []
        for group in self.groups.values():
            students = []
            for student in group.students:
                existing = student.existing
                students.append(
                    (
                        student.personnel_number,
                        student.status,
                        (
                            existing.pk,
                            existing.user_id,
                            existing.group_id,
                            before(existing, student.fields),
                        )
                        if existing
                        else None,
                        student.user.study_group_id if student.user else None,
                    )
                )
            snapshot.append(
                (
                    group.name_key,
                    group.status,
                    group.fields,
                    group.direction,
                    group.existing.pk if group.existing else None,
                    before(group.existing, group.fields),
                    students,
                )
            )
        snapshot.extend(
            (
                self.unknown_institutes,
                self.group_warnings,
                self.metadata_warnings,
                self.direction_warnings,
                self.row_warnings,
                self.skipped_rows,
            )
        )
        return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def prepare_import(rows, *, lock=False):
    plan = ImportPlan()
    institutes = Institute.objects.prefetch_related("department").order_by("pk")
    # Concurrent admin imports serialize here, including when both would insert a group.
    if lock:
        institutes = institutes.select_for_update()
    institutes_by_department_name = defaultdict(list)
    for institute in institutes:
        department = institute.department
        if department and (name := key(department.name)):
            institutes_by_department_name[name].append(institute)

    pending = defaultdict(list)
    variants = defaultdict(Counter)
    for number, row in rows:
        matches = institutes_by_department_name[key(row["institute"])]
        if len(matches) != 1:
            if not matches:
                plan.unknown_institutes[
                    row["institute"][:150] or "Институт не указан"
                ] += 1
            else:
                plan.skip_row(
                    number, "По названию подразделения найдено несколько институтов."
                )
            continue
        institute = matches[0]
        try:
            fields = group_row(row)
            level = row["level"].casefold()
            if level not in Direction.Level.values:
                raise ContingentImportError("Неизвестный уровень образования.")
            direction = (
                validate_text(row["direction_name"], "Специальность", 512),
                level,
            )
        except ContingentImportError as exc:
            plan.skip_row(number, str(exc))
            continue
        fields["institute_id"] = institute.pk
        name_key = key(fields["name"])
        plan.groups.setdefault(name_key, GroupChange(fields, institute.name, direction))
        variants[name_key][(tuple(fields.items()), direction)] += 1
        pending[name_key].append((number, row))

    existing = match_groups(plan, variants, lock=lock)
    resolve_directions(plan, variants)
    match_students(plan, pending, existing, lock=lock)
    plan.groups = dict(
        sorted(
            plan.groups.items(),
            key=lambda item: (item[1].institute_name, item[1].fields["name"], item[0]),
        )
    )
    return plan


def reject_group(plan, name_key, reason):
    group = plan.groups.pop(name_key)
    plan.group_warnings.append(
        f"{group.fields['name']}, {group.institute_name}: {reason}."
    )


def match_groups(plan, variants, *, lock):
    queryset = StudyGroup.objects.order_by("pk")
    if lock:
        queryset = queryset.select_for_update()
    existing = list(queryset)
    by_name = defaultdict(list)
    for group in existing:
        by_name[key(group.name)].append(group)
    for name_key, group in list(plan.groups.items()):
        matches = by_name[name_key]
        choices = variants[name_key]
        field_options = [dict(fields) for fields, _ in choices]
        if len({fields["institute_id"] for fields in field_options}) > 1:
            reject_group(
                plan, name_key, "в файле это название указано у разных институтов"
            )
            continue
        if len(matches) > 1:
            reject_group(plan, name_key, "в базе несколько групп с этим названием")
            continue
        target = matches[0] if matches else None
        if target and target.institute_id != group.fields["institute_id"]:
            reject_group(
                plan, name_key, "в базе это название закреплено за другим институтом"
            )
            continue

        (fields, group.direction), _ = choices.most_common(1)[0]
        group.fields = dict(fields)
        differing = {
            field
            for fields in field_options
            for field in fields.keys() | group.fields.keys()
            if field != "name" and fields.get(field) != group.fields.get(field)
        }
        labels = [
            str(
                StudyGroup._meta.get_field(
                    "direction" if field == "direction_id" else field
                ).verbose_name
            )
            for field in sorted(differing)
        ]
        if (
            len({direction for _, direction in choices}) > 1
            and "direction_id" not in differing
        ):
            labels.append("Название или уровень направления подготовки")
        if labels:
            policy = (
                "для расходящихся полей сохранены значения из базы"
                if target
                else "для новой группы взята самая частая строка с данными группы"
            )
            plan.metadata_warnings.append(
                f"{group.fields['name']}: {', '.join(labels)}. {policy}."
            )
        if target:
            group.existing = target
            group.fields["name"] = target.name
            for field in differing:
                group.fields[field] = getattr(target, field)
            group.status = (
                UPDATE
                if before(target, group.fields) != list(group.fields.values())
                else UNCHANGED
            )
    return {group.pk: group.name for group in existing}


def resolve_directions(plan, variants):
    by_code = defaultdict(list)
    for group in plan.groups.values():
        by_code[group.fields["direction_id"]].append(group)
    existing = Direction.objects.in_bulk(by_code)
    for code, groups in sorted(by_code.items()):
        options = {
            direction
            for group in groups
            for fields, direction in variants[group.name_key]
            if dict(fields)["direction_id"] == code
        }
        levels = {level for _, level in options}
        current = existing.get(code)
        if current:
            chosen = (current.name, current.level)
        else:
            specific = levels - {Direction.Level.BASIC_HIGHER}
            if len(specific) > 1:
                for group in groups:
                    reject_group(
                        plan,
                        group.name_key,
                        f"противоречивый уровень направления {code}",
                    )
                continue
            level = next(iter(specific or levels))
            # Use a name from the selected level, independent of file row ordering.
            chosen = min(option for option in options if option[1] == level)
        if levels and levels != {chosen[1]}:
            plan.direction_warnings.append(
                f"Направление {code}: в справочнике будет использован уровень «{chosen[1]}»."
            )
        for group in groups:
            group.direction = chosen


def match_students(plan, pending, group_names, *, lock):
    candidates = defaultdict(list)
    for group_id in plan.groups:
        for number, row in pending[group_id]:
            try:
                fields = student_row(row)
            except ContingentImportError as exc:
                plan.skip_row(number, str(exc))
                continue
            candidates[row["personnel_number"]].append((number, group_id, fields))

    unique = {}
    for personnel, entries in candidates.items():
        _, group_id, fields = entries[0]
        if any((target, values) != (group_id, fields) for _, target, values in entries):
            for number, _, _ in entries:
                plan.skip_row(
                    number, "Противоречивые записи с одинаковым ID_E человека."
                )
        else:
            unique[personnel] = entries[0]

    queryset = PreRegisteredStudent.objects.order_by("pk")
    # Check identifier ownership across all registrations, including employees.
    owners = {
        field: dict(
            queryset.exclude(**{field: ""}).values_list(field, "personnel_number")
        )
        for field in ("student_card", "snils")
    }
    counts = {
        field: Counter(
            values[field] for _, _, values in unique.values() if values[field]
        )
        for field in owners
    }
    if lock:
        queryset = queryset.select_for_update()
    existing = queryset.in_bulk(unique, field_name="personnel_number")
    user_groups = defaultdict(set)
    for personnel, registration in existing.items():
        if registration.user_id:
            user_groups[registration.user_id].add(unique[personnel][1])
    users = User.objects.order_by("pk")
    if lock:
        users = users.select_for_update()
    users = users.only("study_group").in_bulk(user_groups)

    for personnel, (number, group_id, fields) in unique.items():
        registration = existing.get(personnel)
        if registration and registration.role_id != "student":
            plan.skip_row(
                number, "ID_E человека уже используется предрегистрацией другой роли."
            )
            continue
        if any(
            value
            and (
                counts[name][value] > 1
                or owners[name].get(value, personnel) != personnel
            )
            for name in owners
            if (value := fields[name])
        ):
            plan.skip_row(
                number, "Студенческий билет или СНИЛС используется в другой записи."
            )
            continue
        group = plan.groups[group_id]
        target_pk = group.existing.pk if group.existing else None
        user = users.get(registration.user_id) if registration else None
        if user and len(user_groups[user.pk]) > 1:
            plan.skip_row(number, "Связанный аккаунт указан для нескольких групп.")
            continue
        status = CREATE
        if registration:
            has_changes = (
                before(registration, fields) != list(fields.values())
                or target_pk is None
                or registration.group_id != target_pk
            )
            status = UPDATE if has_changes else UNCHANGED
        move_from = ""
        if user and (target_pk is None or user.study_group_id != target_pk):
            move_from = group_names.get(user.study_group_id, "Без учебной группы")
            status = UPDATE
        group.students.append(
            StudentChange(personnel, fields, registration, status, user, move_from)
        )


def update_fields(instance, fields):
    for name, value in fields.items():
        setattr(instance, name, value)


@transaction.atomic
def apply_import(rows, selected, signature):
    plan = prepare_import(rows, lock=True)
    if plan.signature() != signature:
        raise ContingentImportError(
            "Данные изменились. Сформируйте предпросмотр заново."
        )
    if not selected or not selected <= plan.groups.keys():
        raise ContingentImportError("Выберите группы из предпросмотра.")
    groups = [group for group in plan.groups.values() if group.name_key in selected]
    if (
        any(group.counts[CREATE] for group in groups)
        and not Role.objects.filter(pk="student").exists()
    ):
        raise ContingentImportError("Роль «Студент» отсутствует в системе.")

    group_counts = Counter()
    student_counts = Counter()
    new_students = []
    changed_students = []
    moved_users = {}
    directions = set(
        Direction.objects.filter(
            pk__in={group.fields["direction_id"] for group in groups}
        ).values_list("pk", flat=True)
    )
    for group in groups:
        code = group.fields["direction_id"]
        if code not in directions:
            name, level = group.direction
            Direction.objects.create(pk=code, name=name, level=level)
            directions.add(code)
        if group.status == CREATE:
            group_pk = StudyGroup.objects.create(**group.fields).pk
        else:
            group_pk = group.existing.pk
            if group.status != UNCHANGED:
                StudyGroup.objects.filter(pk=group_pk).update(**group.fields)
        group_counts[group.status] += 1

        for student in group.students:
            student_counts[student.status] += 1
            if student.status == CREATE:
                new_students.append(
                    PreRegisteredStudent(
                        personnel_number=student.personnel_number,
                        group_id=group_pk,
                        role_id="student",
                        **student.fields,
                    )
                )
            elif student.status == UPDATE:
                update_fields(student.existing, student.fields)
                student.existing.group_id = group_pk
                changed_students.append(student.existing)
                if student.move_from:
                    student.user.study_group_id = group_pk
                    moved_users[student.user.pk] = student.user
    PreRegisteredStudent.objects.bulk_create(new_students, batch_size=500)
    PreRegisteredStudent.objects.bulk_update(
        changed_students,
        ["last_name", "first_name", "middle_name", "student_card", "snils", "group"],
        batch_size=500,
    )
    User.objects.bulk_update(
        list(moved_users.values()), ["study_group"], batch_size=500
    )
    return {
        "groups": dict(group_counts),
        "students": dict(student_counts),
        "moves": len(moved_users),
    }
