"""Обратная совместимость: реэкспорт доменной логики выбора набора этапов."""

from workflow.domain.stage_sets import parse_stage_set_id, resolve_project_stage_set

__all__ = ["parse_stage_set_id", "resolve_project_stage_set"]
