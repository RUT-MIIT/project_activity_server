"""Репозиторий задач и истории изменений приложения workflow."""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet

from teams.models import TeamSemester
from workflow.models import ProjectTask, ProjectTaskArtifact, ProjectTaskEvent


_SCALAR_TASK_UPDATE_FIELDS = {
    "title": "title",
    "description": "description",
    "status_id": "status",
    "start_date": "start_date",
    "due_date": "due_date",
}


class WorkflowTaskRepository:
    """ORM-операции над задачами проекта и их событиями."""

    def get_team_semester_for_update(self, team_semester_id: int) -> TeamSemester | None:
        return (
            TeamSemester.objects.select_for_update(of=("self",))
            .select_related("team__home_study_group")
            .filter(pk=team_semester_id)
            .first()
        )

    def get_team_member_user_ids(
        self, team_semester: TeamSemester, user_ids: set[int]
    ) -> set[int]:
        return set(
            team_semester.members.filter(user_id__in=user_ids).values_list(
                "user_id", flat=True
            )
        )

    def create_project_task(
        self,
        *,
        team_semester: TeamSemester,
        stage_id: int,
        status_id: int,
        created_by: Any,
        title: str,
        description: str,
        start_date: Any,
        due_date: Any,
        assignee_ids: list[int],
        activity_area_ids: list[int],
        is_required: bool = False,
    ) -> ProjectTask:
        task = ProjectTask.objects.create(
            team_semester=team_semester,
            stage_id=stage_id,
            status_id=status_id,
            created_by=created_by,
            title=title,
            description=description,
            start_date=start_date,
            due_date=due_date,
            is_required=is_required,
        )
        task.assignees.set(assignee_ids)
        task.activity_areas.set(activity_area_ids)
        return task

    def get_task_with_team_semester(
        self, task_id: int, team_semester_id: int
    ) -> ProjectTask | None:
        return (
            ProjectTask.objects.select_related(
                "team_semester",
                "team_semester__team__home_study_group",
            )
            .filter(pk=task_id, team_semester_id=team_semester_id)
            .first()
        )

    def get_task_with_team_semester_for_update(
        self, task_id: int, team_semester_id: int
    ) -> ProjectTask | None:
        return (
            ProjectTask.objects.select_for_update(of=("self",))
            .select_related(
                "team_semester",
                "team_semester__semester",
                "team_semester__team__home_study_group",
            )
            .filter(pk=task_id, team_semester_id=team_semester_id)
            .first()
        )

    def get_task_for_update(self, task_id: int) -> ProjectTask:
        return ProjectTask.objects.select_for_update().get(pk=task_id)

    def update_task_stage(self, task: ProjectTask, stage_id: int) -> ProjectTask:
        task.stage_id = stage_id
        task.save(update_fields=["stage"])
        return task

    def get_task_assignee_ids(self, task: ProjectTask) -> set[int]:
        return set(task.assignees.values_list("pk", flat=True))

    def update_project_task(
        self,
        task: ProjectTask,
        *,
        scalar_fields: dict[str, Any],
        assignee_ids: list[int] | None = None,
        activity_area_ids: list[int] | None = None,
    ) -> ProjectTask:
        if scalar_fields:
            update_fields: list[str] = []
            for field_name, value in scalar_fields.items():
                setattr(task, field_name, value)
                update_fields.append(_SCALAR_TASK_UPDATE_FIELDS[field_name])
            task.save(update_fields=update_fields)
        if assignee_ids is not None:
            task.assignees.set(assignee_ids)
        if activity_area_ids is not None:
            task.activity_areas.set(activity_area_ids)
        return task

    def get_task_artifact_files(self, task_id: int) -> list[tuple[Any, str]]:
        artifacts = (
            ProjectTaskArtifact.objects.filter(
                task_id=task_id,
                type=ProjectTaskArtifact.Type.FILE,
            )
            .exclude(file="")
            .exclude(file__isnull=True)
            .only("id", "file")
        )
        return [
            (artifact.file.storage, artifact.file.name)
            for artifact in artifacts
            if artifact.file and artifact.file.name
        ]

    def delete_project_task(self, task: ProjectTask) -> None:
        task.delete()

    def get_task_events_queryset(self, task_id: int) -> QuerySet[ProjectTaskEvent]:
        return ProjectTaskEvent.objects.filter(task_id=task_id)

    def get_team_semester_for_activity(
        self, team_semester_id: int
    ) -> TeamSemester | None:
        return (
            TeamSemester.objects.select_related("team__home_study_group")
            .filter(pk=team_semester_id)
            .first()
        )

    def get_team_events_queryset(
        self,
        team_semester_id: int,
        *,
        actor_id: int | None = None,
        kind: str | None = None,
    ) -> QuerySet[ProjectTaskEvent]:
        queryset = (
            ProjectTaskEvent.objects.select_related("task")
            .defer("task__description")
            .filter(task__team_semester_id=team_semester_id)
        )
        if kind is not None:
            queryset = queryset.filter(kind=kind)
        if actor_id is not None:
            queryset = queryset.filter(actor__id=actor_id)
        return queryset

    def create_task_event(
        self,
        *,
        task: ProjectTask,
        kind: str,
        actor: dict[str, Any],
        changes: dict[str, Any],
    ) -> ProjectTaskEvent:
        return ProjectTaskEvent.objects.create(
            task=task,
            kind=kind,
            actor=actor,
            changes=changes,
        )
