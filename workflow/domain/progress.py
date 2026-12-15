"""Чистые функции расчёта прогресса и статистики задач команд."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from teams.models import TeamSemester
from workflow.constants import (
    ARCHIVED_STATUS_ID,
    DONE_STATUS_ID,
    IN_REVIEW_STATUS_ID,
)


@dataclass(frozen=True, slots=True)
class TeamTaskStats:
    """Сводная статистика задач команды в семестре."""

    total_tasks: int = 0
    completed_tasks: int = 0
    in_review_tasks: int = 0
    progress_percent: int = 0


def calculate_progress_percent(completed_tasks: int, total_tasks: int) -> int:
    """Вычисляет целочисленный процент выполнения (0 при отсутствии задач)."""
    if total_tasks <= 0:
        return 0
    return round(completed_tasks * 100 / total_tasks)


def compute_team_task_stats(
    team_semesters: Iterable[TeamSemester],
    *,
    stage_set_id_by_ts: dict[int, int | None],
    stage_ids_by_set: dict[int, set[int]],
    active_template_ids_by_set: dict[int, set[int]],
    task_rows: Iterable[tuple[int, int, int, int | None]],
) -> dict[int, TeamTaskStats]:
    """Считает статистику задач по командам в памяти без записи в БД.

    Учитывает ещё не материализованные активные обязательные шаблоны,
    исключая уже существующие (включая архивные) задачи по этим шаблонам.
    """
    rows_by_ts: dict[int, list[tuple[int, int, int | None]]] = defaultdict(list)
    for ts_id, stage_id, status_id, required_template_id in task_rows:
        rows_by_ts[ts_id].append((stage_id, status_id, required_template_id))

    result: dict[int, TeamTaskStats] = {}
    for ts in team_semesters:
        if ts.project_application_id is None:
            result[ts.pk] = TeamTaskStats()
            continue

        stage_set_id = stage_set_id_by_ts.get(ts.pk)
        stage_ids = (
            stage_ids_by_set.get(stage_set_id, set())
            if stage_set_id is not None
            else set()
        )
        existing_template_ids: set[int] = set()
        total_tasks = 0
        completed_tasks = 0
        in_review_tasks = 0

        for stage_id, status_id, required_template_id in rows_by_ts.get(ts.pk, ()):
            if required_template_id is not None:
                existing_template_ids.add(required_template_id)
            if status_id == ARCHIVED_STATUS_ID:
                continue
            if status_id == IN_REVIEW_STATUS_ID:
                in_review_tasks += 1
            if stage_id in stage_ids:
                total_tasks += 1
                if status_id == DONE_STATUS_ID:
                    completed_tasks += 1

        if stage_set_id is not None:
            active_templates = active_template_ids_by_set.get(stage_set_id, set())
            total_tasks += len(active_templates - existing_template_ids)

        result[ts.pk] = TeamTaskStats(
            total_tasks=total_tasks,
            completed_tasks=completed_tasks,
            in_review_tasks=in_review_tasks,
            progress_percent=calculate_progress_percent(completed_tasks, total_tasks),
        )

    return result
