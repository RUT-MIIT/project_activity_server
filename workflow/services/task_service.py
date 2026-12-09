"""Сервис управления задачами проекта."""

from __future__ import annotations

from contextlib import suppress
from datetime import date
from typing import Any

from django.db import transaction

from teams.models import TeamSemester
from workflow.constants import (
    ARCHIVED_STATUS_ID,
    CREATE_ALLOWED_STATUS_IDS,
    NO_ASSIGNEE_ALLOWED_STATUS_IDS,
)
from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.domain.stage_sets import resolve_project_stage_set
from workflow.domain.task_access import (
    can_change_project_task_status,
    can_create_project_task,
    can_delete_project_task,
    can_edit_project_task,
    can_move_project_task,
    can_view_project_task,
)
from workflow.domain.task_history import capture_task_update, record_task_creation
from workflow.dto.task import (
    CreateProjectTaskInputDTO,
    ProjectTaskDTO,
    UpdateProjectTaskInputDTO,
)
from workflow.models import ProjectTask
from workflow.repositories.reference_repository import WorkflowReferenceRepository
from workflow.repositories.task_repository import WorkflowTaskRepository

_REQUIRED_TASK_EDITABLE_FIELDS = frozenset({"status_id", "assignee_ids"})
_SCALAR_EDIT_FIELDS = ("title", "description", "status_id", "start_date", "due_date")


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

    def _validate_dates(self, start_date: date | None, due_date: date | None) -> None:
        if start_date and due_date is not None and due_date < start_date:
            raise WorkflowValidationError(
                {"due_date": "Дата окончания должна быть не раньше даты начала."}
            )

    def _validate_status(self, status_id: int) -> None:
        if not self.reference_repo.task_status_exists(status_id):
            raise WorkflowValidationError({"status_id": "Статус не найден."})

    def _validate_activity_areas(self, activity_area_ids: list[int]) -> None:
        areas = set(activity_area_ids)
        if not areas:
            raise WorkflowValidationError(
                {"activity_area_ids": "Укажите хотя бы одну сферу деятельности."}
            )
        existing_areas = self.reference_repo.get_existing_activity_area_ids(areas)
        if areas != existing_areas:
            raise WorkflowValidationError(
                {"activity_area_ids": "Сфера деятельности не найдена."}
            )

    def _validate_status_requires_assignee(
        self, status_id: int, assignee_ids: set[int]
    ) -> None:
        if not assignee_ids and status_id not in NO_ASSIGNEE_ALLOWED_STATUS_IDS:
            raise WorkflowValidationError(
                {"assignee_ids": "Для этого статуса нужен исполнитель."}
            )

    def _validate_team_assignees(
        self, team_semester: TeamSemester, assignee_ids: set[int]
    ) -> None:
        if not assignee_ids:
            return
        members = self.task_repo.get_team_member_user_ids(team_semester, assignee_ids)
        if assignee_ids - {team_semester.captain_id} - members:
            raise WorkflowValidationError(
                {"assignee_ids": "Исполнители должны входить в команду в этом семестре."}
            )

    def _resolve_editable_fields(
        self, task: ProjectTask, provided_fields: frozenset[str]
    ) -> frozenset[str]:
        if not task.is_required:
            return provided_fields
        allowed_fields = provided_fields & _REQUIRED_TASK_EDITABLE_FIELDS
        forbidden_fields = provided_fields - _REQUIRED_TASK_EDITABLE_FIELDS
        if not allowed_fields and forbidden_fields:
            raise WorkflowValidationError(
                {
                    "isRequired": (
                        "В обязательной задаче можно изменять только "
                        "исполнителей и статус."
                    )
                }
            )
        return allowed_fields

    def _validate_task_update(
        self,
        task: ProjectTask,
        data: UpdateProjectTaskInputDTO,
        effective_fields: frozenset[str],
    ) -> None:
        if "start_date" in effective_fields or "due_date" in effective_fields:
            start_date = (
                data.start_date if "start_date" in effective_fields else task.start_date
            )
            due_date = (
                data.due_date if "due_date" in effective_fields else task.due_date
            )
            self._validate_dates(start_date, due_date)

        if "status_id" in effective_fields:
            assert data.status_id is not None
            if task.is_required and data.status_id == ARCHIVED_STATUS_ID:
                raise WorkflowValidationError(
                    {"status_id": "Обязательную задачу нельзя перевести в архив."}
                )
            self._validate_status(data.status_id)

        if "activity_area_ids" in effective_fields:
            assert data.activity_area_ids is not None
            self._validate_activity_areas(data.activity_area_ids)

        if "assignee_ids" in effective_fields:
            assert data.assignee_ids is not None
            resulting_assignees = set(data.assignee_ids)
            self._validate_team_assignees(task.team_semester, resulting_assignees)
        else:
            resulting_assignees = self.task_repo.get_task_assignee_ids(task)

        resulting_status_id = (
            data.status_id if "status_id" in effective_fields else task.status_id
        )
        assert resulting_status_id is not None
        self._validate_status_requires_assignee(
            resulting_status_id, resulting_assignees
        )

    def get_task(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
    ) -> ProjectTaskDTO:
        task = self.task_repo.get_task_with_team_semester(task_id, team_semester_id)
        if task is None:
            raise WorkflowNotFoundError("Задача не найдена.")
        if not can_view_project_task(actor, task.team_semester):
            raise WorkflowPermissionError("Нет доступа к просмотру этой задачи.")
        return ProjectTaskDTO(task)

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
        self._validate_dates(data.start_date, data.due_date)
        if data.status_id not in CREATE_ALLOWED_STATUS_IDS:
            raise WorkflowValidationError(
                {
                    "status_id": (
                        "При создании задачи допустимы только статусы "
                        "«Запланирована» и «В работе»."
                    )
                }
            )
        self._validate_status(data.status_id)
        self._validate_activity_areas(data.activity_area_ids)

        assignees = set(data.assignee_ids)
        self._validate_status_requires_assignee(data.status_id, assignees)
        self._validate_team_assignees(team_semester, assignees)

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
    def update_task(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
        data: UpdateProjectTaskInputDTO,
    ) -> ProjectTaskDTO:
        task = self.task_repo.get_task_with_team_semester_for_update(
            task_id, team_semester_id
        )
        if task is None:
            raise WorkflowNotFoundError("Задача не найдена.")
        if not can_edit_project_task(actor, task):
            raise WorkflowPermissionError("Нет доступа к редактированию этой задачи.")

        effective_fields = self._resolve_editable_fields(task, data.provided_fields)
        if not effective_fields:
            return ProjectTaskDTO(task)

        if "status_id" in effective_fields:
            assert data.status_id is not None
            if not can_change_project_task_status(actor, task, data.status_id):
                raise WorkflowPermissionError(
                    "Только наставник, администратор или ЦПДС могут переводить "
                    "задачу в статус «Выполнено» или снимать его."
                )

        self._validate_task_update(task, data, effective_fields)

        scalar_fields = {
            field: getattr(data, field)
            for field in _SCALAR_EDIT_FIELDS
            if field in effective_fields
        }
        assignee_ids = data.assignee_ids if "assignee_ids" in effective_fields else None
        activity_area_ids = (
            data.activity_area_ids if "activity_area_ids" in effective_fields else None
        )

        with capture_task_update(
            task.pk, actor=actor, task_repo=self.task_repo
        ) as locked_task:
            self.task_repo.update_project_task(
                locked_task,
                scalar_fields=scalar_fields,
                assignee_ids=assignee_ids,
                activity_area_ids=activity_area_ids,
            )
        task.refresh_from_db()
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

    @transaction.atomic
    def delete_task(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
    ) -> None:
        task = self.task_repo.get_task_with_team_semester_for_update(
            task_id, team_semester_id
        )
        if task is None:
            raise WorkflowNotFoundError("Задача не найдена.")
        if not can_delete_project_task(actor, task):
            raise WorkflowPermissionError("Нет доступа к удалению этой задачи.")
        if task.is_required:
            raise WorkflowValidationError(
                {"isRequired": "Обязательную задачу нельзя удалить."}
            )

        artifact_files = self.task_repo.get_task_artifact_files(task.pk)
        self.task_repo.delete_project_task(task)
        if artifact_files:

            def _cleanup_files() -> None:
                for storage, file_name in artifact_files:
                    with suppress(Exception):
                        storage.delete(file_name)

            transaction.on_commit(_cleanup_files)
