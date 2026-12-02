"""Доменная логика выбора набора этапов проекта."""

from __future__ import annotations

from teams.models import TeamSemester
from workflow.models import ProjectStageSet
from workflow.repositories.reference_repository import WorkflowReferenceRepository


def parse_stage_set_id(raw_value: str | None) -> int | None:
    """Извлекает валидный положительный BigInt ID набора этапов из строки настройки."""
    value = (raw_value or "").strip()
    if not value.isascii() or not value.isdecimal():
        return None

    significant_digits = value.lstrip("0")
    if not significant_digits or len(significant_digits) > 19:
        return None
    stage_set_id = int(significant_digits)
    if stage_set_id > 2**63 - 1:
        return None
    return stage_set_id


def resolve_project_stage_set(
    team_semester: TeamSemester,
    *,
    reference_repo: WorkflowReferenceRepository | None = None,
) -> ProjectStageSet | None:
    """Определяет действующий набор этапов: команда в семестре -> семестр -> глобальная настройка."""
    if team_semester.project_stage_set_id is not None:
        return team_semester.project_stage_set

    semester_default = team_semester.semester.default_project_stage_set
    if semester_default is not None:
        return semester_default

    repo = reference_repo or WorkflowReferenceRepository()
    raw_id = repo.get_default_project_stage_set_setting_value()
    stage_set_id = parse_stage_set_id(raw_id)
    if stage_set_id is None:
        return None
    return repo.get_project_stage_set_by_id(stage_set_id)
