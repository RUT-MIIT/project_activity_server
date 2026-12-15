"""Сервис загрузки списка команд наставника со сводной статистикой задач."""

from __future__ import annotations

from typing import Any

from accounts.models import Semester
from teams.domain.team_semester_mentors import is_eligible_mentor_user
from teams.models import TeamSemester
from workflow.domain.exceptions import WorkflowPermissionError, WorkflowValidationError
from workflow.domain.progress import TeamTaskStats, compute_team_task_stats
from workflow.domain.stage_sets import parse_stage_set_id
from workflow.dto.mentor_teams import MentorTeamSummaryDTO
from workflow.repositories.reference_repository import WorkflowReferenceRepository
from workflow.repositories.summary_repository import WorkflowSummaryRepository


def resolve_batch_stage_set_ids(
    team_semesters: list[TeamSemester],
    *,
    semester: Semester,
    reference_repo: WorkflowReferenceRepository,
) -> dict[int, int | None]:
    """Определяет stage_set_id для списка команд с не более чем 1 запросом к Settings."""
    global_fallback_loaded = False
    global_fallback_id: int | None = None
    result: dict[int, int | None] = {}

    for ts in team_semesters:
        if ts.project_application_id is None:
            result[ts.pk] = None
            continue
        if ts.project_stage_set_id is not None:
            result[ts.pk] = ts.project_stage_set_id
            continue
        if semester.default_project_stage_set_id is not None:
            result[ts.pk] = semester.default_project_stage_set_id
            continue
        if not global_fallback_loaded:
            raw_id = reference_repo.get_default_project_stage_set_setting_value()
            parsed_id = parse_stage_set_id(raw_id)
            if parsed_id is not None:
                stage_set = reference_repo.get_project_stage_set_by_id(parsed_id)
                global_fallback_id = stage_set.pk if stage_set is not None else None
            global_fallback_loaded = True
        result[ts.pk] = global_fallback_id

    return result


class MentorTeamsService:
    """Read-only сводка подопечных команд наставника в семестре."""

    def __init__(
        self,
        *,
        summary_repo: WorkflowSummaryRepository | None = None,
        reference_repo: WorkflowReferenceRepository | None = None,
    ) -> None:
        self.summary_repo = summary_repo or WorkflowSummaryRepository()
        self.reference_repo = reference_repo or WorkflowReferenceRepository()

    def list_my_teams(
        self,
        *,
        actor: Any,
        semester_id_raw: str | None = None,
    ) -> list[MentorTeamSummaryDTO]:
        if not is_eligible_mentor_user(actor):
            raise WorkflowPermissionError("Доступ запрещён для студентов.")

        effective_raw = "actual" if semester_id_raw is None else semester_id_raw
        try:
            semester_id = Semester.resolve_list_semester_id(effective_raw)
        except ValueError as exc:
            raise WorkflowValidationError({"semester_id": str(exc)}) from exc

        semester = self.summary_repo.get_semester_by_id(semester_id)
        team_semesters = self.summary_repo.list_mentored_team_semesters(
            user_id=actor.pk,
            semester_id=semester.pk,
        )
        if not team_semesters:
            return []

        project_teams = [
            ts for ts in team_semesters if ts.project_application_id is not None
        ]
        stats_by_ts: dict[int, TeamTaskStats] = {}
        if project_teams:
            stage_set_id_by_ts = resolve_batch_stage_set_ids(
                project_teams,
                semester=semester,
                reference_repo=self.reference_repo,
            )
            stage_set_ids = {
                stage_set_id
                for stage_set_id in stage_set_id_by_ts.values()
                if stage_set_id is not None
            }
            stage_ids_by_set = self.summary_repo.get_stage_ids_by_stage_set_ids(
                stage_set_ids
            )
            active_template_ids_by_set = (
                self.summary_repo.get_active_required_template_ids_by_stage_sets(
                    stage_ids_by_set
                )
            )
            task_rows = self.summary_repo.get_task_stats_rows(
                [ts.pk for ts in project_teams]
            )
            stats_by_ts = compute_team_task_stats(
                project_teams,
                stage_set_id_by_ts=stage_set_id_by_ts,
                stage_ids_by_set=stage_ids_by_set,
                active_template_ids_by_set=active_template_ids_by_set,
                task_rows=task_rows,
            )

        return [
            MentorTeamSummaryDTO(
                ts,
                tasks_stats=stats_by_ts.get(ts.pk, TeamTaskStats()),
            )
            for ts in team_semesters
        ]
