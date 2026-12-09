"""Сервис управления подзадачами карточки задачи проекта."""

from __future__ import annotations

from typing import Any

from django.db import transaction
from django.utils import timezone

from teams.models import TeamSemester
from workflow.constants import SUBTASK_TEXT_MAX_LENGTH
from workflow.domain.exceptions import (
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowValidationError,
)
from workflow.domain.task_access import (
    can_create_project_task_subtask,
    can_delete_project_task_subtask,
    can_manage_project_task_subtasks,
    can_toggle_project_task_subtask,
    can_view_project_task_subtasks,
)
from workflow.domain.task_history import (
    build_subtask_snapshot,
    record_task_subtask_creation,
    record_task_subtask_deletion,
    record_task_subtask_update,
)
from workflow.dto.subtask import (
    CreateProjectTaskSubtaskInputDTO,
    ProjectTaskSubtaskDTO,
    UpdateProjectTaskSubtaskInputDTO,
    subtask_sort_key,
)
from workflow.repositories.board_repository import WorkflowBoardRepository
from workflow.repositories.reference_repository import WorkflowReferenceRepository
from workflow.repositories.subtask_repository import WorkflowTaskSubtaskRepository
from workflow.repositories.task_repository import WorkflowTaskRepository


class ProjectTaskSubtaskService:
    """Оркестрация операций чтения, создания, редактирования и удаления подзадач."""

    def __init__(
        self,
        *,
        task_repo: WorkflowTaskRepository | None = None,
        subtask_repo: WorkflowTaskSubtaskRepository | None = None,
        reference_repo: WorkflowReferenceRepository | None = None,
        board_repo: WorkflowBoardRepository | None = None,
    ) -> None:
        self.task_repo = task_repo or WorkflowTaskRepository()
        self.subtask_repo = subtask_repo or WorkflowTaskSubtaskRepository()
        self.reference_repo = reference_repo or WorkflowReferenceRepository()
        self.board_repo = board_repo or WorkflowBoardRepository()

    def _normalize_text(self, text: Any) -> str:
        if not isinstance(text, str):
            raise WorkflowValidationError(
                {"text": "Текст подзадачи должен быть строкой."}
            )
        normalized = text.strip()
        if not normalized:
            raise WorkflowValidationError(
                {"text": "Текст подзадачи не может быть пустым."}
            )
        if len(normalized) > SUBTASK_TEXT_MAX_LENGTH:
            raise WorkflowValidationError(
                {
                    "text": (
                        f"Текст подзадачи не может превышать "
                        f"{SUBTASK_TEXT_MAX_LENGTH} символов."
                    )
                }
            )
        return normalized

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

    def _validate_activity_areas(self, activity_area_ids: set[int]) -> None:
        if not activity_area_ids:
            return
        existing_areas = self.reference_repo.get_existing_activity_area_ids(
            activity_area_ids
        )
        if activity_area_ids != existing_areas:
            raise WorkflowValidationError(
                {"activity_area_ids": "Сфера деятельности не найдена."}
            )

    def list_subtasks(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
    ) -> list[ProjectTaskSubtaskDTO]:
        task = self.task_repo.get_task_with_team_semester(task_id, team_semester_id)
        if task is None:
            raise WorkflowNotFoundError("Задача не найдена.")
        if not can_view_project_task_subtasks(actor, task):
            raise WorkflowPermissionError("Нет доступа к подзадачам этой задачи.")

        subtasks = self.subtask_repo.get_task_subtasks(task.pk)
        if task.required_template_id is not None:
            active_map = self.board_repo.get_active_required_subtask_template_pairs(
                {task.required_template_id}
            )
            active_sub_tpl_ids = set(active_map.get(task.required_template_id, ()))
            if active_sub_tpl_ids:
                existing_sub_tpl_ids = {
                    s.required_template_id
                    for s in subtasks
                    if s.required_template_id is not None
                }
                if active_sub_tpl_ids - existing_sub_tpl_ids:
                    self.board_repo.materialize_missing_required_subtasks(
                        team_semester_id=task.team_semester_id,
                        required_task_ids=[task.pk],
                    )
                    subtasks = self.subtask_repo.get_task_subtasks(task.pk)

        subtasks.sort(key=subtask_sort_key)
        subtask_ids = [subtask.pk for subtask in subtasks]
        assignees_map = self.subtask_repo.get_subtask_assignee_ids_map(subtask_ids)
        areas_map = self.subtask_repo.get_subtask_activity_area_ids_map(subtask_ids)
        can_manage = can_manage_project_task_subtasks(actor, task)

        result: list[ProjectTaskSubtaskDTO] = []
        for subtask in subtasks:
            subtask_assignees = assignees_map.get(subtask.pk, [])
            can_toggle = can_manage or (actor.pk in subtask_assignees)
            result.append(
                ProjectTaskSubtaskDTO(
                    subtask,
                    actor=actor,
                    can_manage=can_manage,
                    can_toggle=can_toggle,
                    assignee_ids=subtask_assignees,
                    activity_area_ids=areas_map.get(subtask.pk, []),
                )
            )
        return result

    @transaction.atomic
    def create_subtask(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
        data: CreateProjectTaskSubtaskInputDTO,
    ) -> ProjectTaskSubtaskDTO:
        task = self.task_repo.get_task_with_team_semester_for_update(
            task_id, team_semester_id
        )
        if task is None:
            raise WorkflowNotFoundError("Задача не найдена.")
        if not can_create_project_task_subtask(actor, task):
            raise WorkflowPermissionError(
                "Нет доступа к созданию подзадач этой задачи."
            )

        normalized_text = self._normalize_text(data.text)
        self._validate_team_assignees(task.team_semester, set(data.assignee_ids))
        self._validate_activity_areas(set(data.activity_area_ids))

        subtask = self.subtask_repo.create_subtask(
            task=task,
            author=actor,
            text=normalized_text,
            assignee_ids=data.assignee_ids,
            activity_area_ids=data.activity_area_ids,
        )
        record_task_subtask_creation(subtask, actor=actor, task_repo=self.task_repo)
        return ProjectTaskSubtaskDTO(
            subtask, actor=actor, can_manage=True, can_toggle=True
        )

    @transaction.atomic
    def update_subtask(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
        subtask_id: int,
        data: UpdateProjectTaskSubtaskInputDTO,
    ) -> ProjectTaskSubtaskDTO:
        subtask = self.subtask_repo.get_subtask_for_update(
            subtask_id=subtask_id,
            task_id=task_id,
            team_semester_id=team_semester_id,
        )
        if subtask is None:
            raise WorkflowNotFoundError("Подзадача не найдена.")

        can_manage = can_manage_project_task_subtasks(actor, subtask.task)
        can_toggle = can_manage or can_toggle_project_task_subtask(actor, subtask)
        if not can_toggle:
            raise WorkflowPermissionError(
                "Нет доступа к редактированию этой подзадачи."
            )
        if subtask.is_required and (data.provided_fields - {"is_completed"}):
            raise WorkflowPermissionError(
                "В обязательной подзадаче можно изменять только статус выполнения."
            )
        if (data.provided_fields - {"is_completed"}) and not can_manage:
            raise WorkflowPermissionError(
                "Нет доступа к редактированию этой подзадачи."
            )

        if not data.provided_fields:
            return ProjectTaskSubtaskDTO(
                subtask, actor=actor, can_manage=can_manage, can_toggle=can_toggle
            )

        normalized_text: str | None = None
        if "text" in data.provided_fields:
            normalized_text = self._normalize_text(data.text)

        if "assignee_ids" in data.provided_fields:
            assert data.assignee_ids is not None
            self._validate_team_assignees(
                subtask.task.team_semester, set(data.assignee_ids)
            )

        if "activity_area_ids" in data.provided_fields:
            assert data.activity_area_ids is not None
            self._validate_activity_areas(set(data.activity_area_ids))

        scalar_fields: dict[str, Any] = {}
        if normalized_text is not None and normalized_text != subtask.text:
            scalar_fields["text"] = normalized_text

        now = timezone.now()
        if "is_completed" in data.provided_fields:
            assert data.is_completed is not None
            if data.is_completed != subtask.is_completed:
                scalar_fields["is_completed"] = data.is_completed
                if data.is_completed:
                    scalar_fields["completed_by"] = actor
                    scalar_fields["completed_at"] = now
                else:
                    scalar_fields["completed_by"] = None
                    scalar_fields["completed_at"] = None

        assignees_changed = (
            "assignee_ids" in data.provided_fields
            and set(data.assignee_ids or [])
            != self.subtask_repo.get_subtask_assignee_ids(subtask)
        )
        areas_changed = (
            "activity_area_ids" in data.provided_fields
            and set(data.activity_area_ids or [])
            != self.subtask_repo.get_subtask_activity_area_ids(subtask)
        )

        if not scalar_fields and not assignees_changed and not areas_changed:
            return ProjectTaskSubtaskDTO(
                subtask, actor=actor, can_manage=can_manage, can_toggle=can_toggle
            )

        before = build_subtask_snapshot(subtask)
        scalar_fields["updated_at"] = now
        self.subtask_repo.update_subtask(
            subtask,
            scalar_fields=scalar_fields,
            assignee_ids=data.assignee_ids if assignees_changed else None,
            activity_area_ids=data.activity_area_ids if areas_changed else None,
        )
        subtask.refresh_from_db()
        after = build_subtask_snapshot(subtask)
        record_task_subtask_update(
            subtask.task,
            before=before,
            after=after,
            actor=actor,
            task_repo=self.task_repo,
        )
        return ProjectTaskSubtaskDTO(
            subtask, actor=actor, can_manage=can_manage, can_toggle=can_toggle
        )

    @transaction.atomic
    def delete_subtask(
        self,
        *,
        actor: Any,
        team_semester_id: int,
        task_id: int,
        subtask_id: int,
    ) -> None:
        subtask = self.subtask_repo.get_subtask_for_update(
            subtask_id=subtask_id,
            task_id=task_id,
            team_semester_id=team_semester_id,
        )
        if subtask is None:
            raise WorkflowNotFoundError("Подзадача не найдена.")
        if subtask.is_required:
            raise WorkflowPermissionError("Обязательную подзадачу нельзя удалить.")
        if not can_delete_project_task_subtask(actor, subtask):
            raise WorkflowPermissionError("Нет доступа к удалению этой подзадачи.")

        task = subtask.task
        before = build_subtask_snapshot(subtask)
        self.subtask_repo.delete_subtask(subtask)
        record_task_subtask_deletion(
            task,
            before=before,
            actor=actor,
            task_repo=self.task_repo,
        )
