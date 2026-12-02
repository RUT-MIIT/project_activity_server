"""Сервис управления задачами проекта."""

from __future__ import annotations

from typing import Any

from django.db import transaction

from teams.models import TeamSemester
from workflow.constants import PLANNED_STATUS_ID
from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.domain.stage_sets import resolve_project_stage_set
from workflow.domain.task_access import (
    can_create_project_task,
    can_move_project_task,
)
from workflow.domain.task_history import capture_task_update, record_task_creation
from workflow.dto.task import CreateProjectTaskInputDTO, ProjectTaskDTO
from workflow.repositories.reference_repository import WorkflowReferenceRepository
from workflow.repositories.task_repository import WorkflowTaskRepository


class ProjectTaskService:
    """Оркестрация бизнес-операций над задачами проекта."""

    def __init__(
        self,
        *,
        task_repo: WorkflowTaskRepository | None = None,
        reference_repo: WorkflowReferenceRepository | None = None,
    ) -> None:
        self.task_repo = task_repo or WorkflowTaskRepository()
        self.reference_repo = reference_repo or WorkflowReferenceRepository()

    def _validate_stage_in_active_set(
        self, team_semester: TeamSemester, stage_id: int
    ) -> None:
        stage_set = resolve_project_stage_set(
            team_semester, reference_repo=self.reference_repo
        )
        if stage_set is None or not self.reference_repo.stage_exists_in_set(
            stage_set, stage_id
        ):
            raise WorkflowValidationError(
                {"stage_id": "Этап не входит в действующий набор команды."}
            )

    @transaction.atomic
    def create_task(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        data: CreateProjectTaskInputDTO,
    ) -> ProjectTaskDTO:
        team_semester = self.task_repo.get_team_semester_for_update(team_semester_id)
        if team_semester is None:
            raise WorkflowNotFoundError("Команда в семестре не найдена.")
        if not can_create_project_task(actor, team_semester):
            raise WorkflowPermissionError("Нет доступа к созданию задач этой команды.")
        if team_semester.project_application_id is None:
            raise WorkflowValidationError(
                {"team_semester_id": "Команда ещё не записана на проект."}
            )

        self._validate_stage_in_active_set(team_semester, data.stage_id)
        if data.start_date and data.due_date < data.start_date:
            raise WorkflowValidationError(
                {"due_date": "Дата окончания должна быть не раньше даты начала."}
            )
        if not self.reference_repo.task_status_exists(data.status_id):
            raise WorkflowValidationError({"status_id": "Статус не найден."})

        areas = set(data.activity_area_ids)
        existing_areas = self.reference_repo.get_existing_activity_area_ids(areas)
        if areas != existing_areas:
            raise WorkflowValidationError(
                {"activity_area_ids": "Сфера деятельности не найдена."}
            )

        assignees = set(data.assignee_ids)
        if not assignees and data.status_id != PLANNED_STATUS_ID:
            raise WorkflowValidationError(
                {"assignee_ids": "Для этого статуса нужен исполнитель."}
            )
        members = self.task_repo.get_team_member_user_ids(team_semester, assignees)
        if assignees - {team_semester.captain_id} - members:
            raise WorkflowValidationError(
                {"assignee_ids": "Исполнители должны входить в команду в этом семестре."}
            )

        task = self.task_repo.create_project_task(
            team_semester=team_semester,
            stage_id=data.stage_id,
            status_id=data.status_id,
            created_by=actor,
            title=data.title,
            description=data.description,
            start_date=data.start_date,
            due_date=data.due_date,
            assignee_ids=data.assignee_ids,
            activity_area_ids=data.activity_area_ids,
            is_required=False,
        )
        record_task_creation(task, actor=actor, task_repo=self.task_repo)
        return ProjectTaskDTO(task)

    @transaction.atomic
    def move_task_stage(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
        stage_id: int,
    ) -> ProjectTaskDTO:
        task = self.task_repo.get_task_with_team_semester_for_update(
            task_id, team_semester_id
        )
        if task is None:
            raise WorkflowNotFoundError("Задача не найдена.")
        if not can_move_project_task(actor, task):
            raise WorkflowPermissionError("Нет доступа к перемещению этой задачи.")
        if task.is_required:
            raise WorkflowValidationError(
                {"isRequired": "Обязательную задачу нельзя перемещать между столбцами."}
            )
        self._validate_stage_in_active_set(task.team_semester, stage_id)

        if task.stage_id != stage_id:
            with capture_task_update(
                task.pk, actor=actor, task_repo=self.task_repo
            ) as locked_task:
                self.task_repo.update_task_stage(locked_task, stage_id)
            task.refresh_from_db()
        return ProjectTaskDTO(task)
