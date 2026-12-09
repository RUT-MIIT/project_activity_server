"""Сервис загрузки облегчённой доски задач команды и материализации обязательных задач."""

from __future__ import annotations

import sys
from collections import defaultdict
from typing import Any

from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.domain.stage_sets import resolve_project_stage_set
from workflow.domain.task_access import can_view_project_task
from workflow.dto.board import (
    ProjectBoardDTO,
    ProjectBoardStageDTO,
    ProjectBoardTaskDTO,
)
from workflow.models import ProjectTask
from workflow.repositories.board_repository import WorkflowBoardRepository
from workflow.repositories.reference_repository import WorkflowReferenceRepository


def _board_task_sort_key(task: ProjectTask) -> tuple[int, int, int]:
    """Сортирует задачи в столбце: обязательные (по position шаблона и id), затем обычные по id."""
    if task.is_required:
        template_position = (
            task.required_template.position
            if task.required_template_id is not None and task.required_template is not None
            else sys.maxsize
        )
        return (0, template_position, task.pk)
    return (1, 0, task.pk)


class ProjectTaskBoardService:
    """Оркестрация чтения доски задач без N+1 и досоздания обязательных карточек."""

    def __init__(
        self,
        *,
        board_repo: WorkflowBoardRepository | None = None,
        reference_repo: WorkflowReferenceRepository | None = None,
    ) -> None:
        self.board_repo = board_repo or WorkflowBoardRepository()
        self.reference_repo = reference_repo or WorkflowReferenceRepository()

    def get_board(
        self,
        *,
        actor: Any,
        team_semester_id: int,
    ) -> ProjectBoardDTO:
        team_semester = self.board_repo.get_team_semester_for_board(team_semester_id)
        if team_semester is None:
            raise WorkflowNotFoundError("Команда в семестре не найдена.")
        if not can_view_project_task(actor, team_semester):
            raise WorkflowPermissionError("Нет доступа к доске задач этой команды.")
        if team_semester.project_application_id is None:
            raise WorkflowValidationError(
                {"team_semester_id": "Команда ещё не записана на проект."}
            )

        stage_set = resolve_project_stage_set(
            team_semester, reference_repo=self.reference_repo
        )
        stage_items = (
            self.board_repo.get_stage_set_items(stage_set.pk)
            if stage_set is not None
            else []
        )
        stage_ids = {item.stage_id for item in stage_items}

        tasks = self.board_repo.get_board_tasks(team_semester.pk)

        if stage_set is not None and stage_ids:
            active_template_ids = self.board_repo.get_active_required_template_ids(
                stage_set.pk, stage_ids
            )
            if active_template_ids:
                existing_template_ids = {
                    task.required_template_id
                    for task in tasks
                    if task.required_template_id is not None
                }
                if active_template_ids - existing_template_ids:
                    self.board_repo.materialize_missing_required_tasks(
                        team_semester_id=team_semester.pk,
                        stage_set_id=stage_set.pk,
                        stage_ids=stage_ids,
                    )
                    tasks = self.board_repo.get_board_tasks(team_semester.pk)

        self.board_repo.ensure_required_subtasks_materialized(
            team_semester_id=team_semester.pk,
            tasks=tasks,
        )

        task_ids = [task.pk for task in tasks]
        assignees_map = self.board_repo.get_task_assignee_ids_map(task_ids)
        areas_map = self.board_repo.get_task_activity_area_ids_map(task_ids)
        comments_count_map = self.board_repo.get_task_comments_count_map(task_ids)
        artifacts_count_map = self.board_repo.get_task_artifacts_count_map(task_ids)
        subtasks_counts_map = self.board_repo.get_task_subtasks_counts_map(task_ids)

        tasks_by_stage: dict[int, list[ProjectTask]] = defaultdict(list)
        out_of_set_raw: list[ProjectTask] = []
        for task in tasks:
            if task.stage_id in stage_ids:
                tasks_by_stage[task.stage_id].append(task)
            else:
                out_of_set_raw.append(task)

        def _build_dto(task: ProjectTask) -> ProjectBoardTaskDTO:
            subtasks_count, completed_subtasks_count = subtasks_counts_map.get(
                task.pk, (0, 0)
            )
            return ProjectBoardTaskDTO(
                task,
                assignee_ids=assignees_map.get(task.pk, []),
                activity_area_ids=areas_map.get(task.pk, []),
                comments_count=comments_count_map.get(task.pk, 0),
                artifacts_count=artifacts_count_map.get(task.pk, 0),
                subtasks_count=subtasks_count,
                completed_subtasks_count=completed_subtasks_count,
            )

        stages_dto = [
            ProjectBoardStageDTO(
                item,
                tasks=[
                    _build_dto(task)
                    for task in sorted(
                        tasks_by_stage.get(item.stage_id, []),
                        key=_board_task_sort_key,
                    )
                ],
            )
            for item in stage_items
        ]
        out_of_set_dto = [
            _build_dto(task)
            for task in sorted(out_of_set_raw, key=_board_task_sort_key)
        ]

        return ProjectBoardDTO(
            team_semester_id=team_semester.pk,
            stage_set=stage_set,
            stages=stages_dto,
            out_of_set_tasks=out_of_set_dto,
        )
