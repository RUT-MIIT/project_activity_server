"""Репозиторий справочников и наборов этапов приложения workflow."""

from __future__ import annotations

from accounts.models import DEFAULT_PROJECT_STAGE_SET_SETTING_CODE, Settings
from workflow.models import ActivityArea, ProjectStageSet, TaskStatus


class WorkflowReferenceRepository:
    """Запросы к справочникам задач и наборам этапов."""

    def get_default_project_stage_set_setting_value(self) -> str | None:
        return (
            Settings.objects.filter(code=DEFAULT_PROJECT_STAGE_SET_SETTING_CODE)
            .values_list("value", flat=True)
            .first()
        )

    def get_project_stage_set_by_id(self, stage_set_id: int) -> ProjectStageSet | None:
        return ProjectStageSet.objects.filter(pk=stage_set_id).first()

    def stage_exists_in_set(self, stage_set: ProjectStageSet, stage_id: int) -> bool:
        return stage_set.items.filter(stage_id=stage_id).exists()

    def task_status_exists(self, status_id: int) -> bool:
        return TaskStatus.objects.filter(pk=status_id).exists()

    def get_existing_activity_area_ids(self, area_ids: set[int]) -> set[int]:
        return set(
            ActivityArea.objects.filter(pk__in=area_ids).values_list("pk", flat=True)
        )
