"""Репозиторий пакетного read-only чтения сводок для наставника и студента."""

from __future__ import annotations

from collections import defaultdict

from django.db.models import Exists, OuterRef, Prefetch, Q

from accounts.models import Semester
from teams.models import StudyGroupSemester, TeamSemester, TeamSemesterMember
from workflow.models import (
    ProjectStageSetItem,
    ProjectTask,
    RequiredProjectTaskTemplate,
)


class WorkflowSummaryRepository:
    """Пакетные ORM-запросы без N+1 и без выборки тяжёлых полей."""

    def get_semester_by_id(self, semester_id: int) -> Semester:
        return Semester.objects.select_related("default_project_stage_set").get(
            pk=semester_id
        )

    def _team_semester_base_queryset(self):
        return TeamSemester.objects.select_related(
            "team",
            "team__home_study_group",
            "captain",
            "captain__study_group",
            "semester",
            "semester__default_project_stage_set",
            "project_stage_set",
            "project_application",
        ).prefetch_related(
            Prefetch(
                "members",
                queryset=TeamSemesterMember.objects.select_related(
                    "user", "user__study_group"
                ).order_by("role", "joined_at", "id"),
            )
        )

    def list_mentored_team_semesters(
        self, *, user_id: int, semester_id: int
    ) -> list[TeamSemester]:
        """Возвращает команды семестра, где пользователь является наставником."""
        direct_m2m_mentor = TeamSemester.mentors.through.objects.filter(
            teamsemester_id=OuterRef("pk"),
            user_id=user_id,
        )
        sgs_exists_for_group = StudyGroupSemester.objects.filter(
            study_group_id=OuterRef("team__home_study_group_id"),
            semester_id=semester_id,
        )
        sgs_mentor_for_group = StudyGroupSemester.objects.filter(
            study_group_id=OuterRef("team__home_study_group_id"),
            semester_id=semester_id,
            mentors__id=user_id,
        )
        return list(
            self._team_semester_base_queryset()
            .filter(semester_id=semester_id)
            .annotate(
                _is_direct_m2m=Exists(direct_m2m_mentor),
                _has_home_sgs=Exists(sgs_exists_for_group),
                _is_home_sgs_mentor=Exists(sgs_mentor_for_group),
            )
            .filter(
                Q(mentor_id=user_id)
                | Q(_is_direct_m2m=True)
                | Q(
                    team__home_study_group_id__isnull=False,
                    _is_home_sgs_mentor=True,
                )
                | Q(
                    team__home_study_group_id__isnull=False,
                    _has_home_sgs=False,
                    team__home_study_group__mentor_id=user_id,
                )
            )
            .order_by("team__name", "id")
        )

    def get_student_team_semester(
        self, *, user_id: int, semester_id: int
    ) -> TeamSemester | None:
        """Возвращает команду студента в семестре или None."""
        member_exists = TeamSemesterMember.objects.filter(
            team_semester_id=OuterRef("pk"),
            user_id=user_id,
        )
        return (
            self._team_semester_base_queryset()
            .filter(semester_id=semester_id)
            .annotate(_is_member=Exists(member_exists))
            .filter(Q(_is_member=True) | Q(captain_id=user_id))
            .order_by("id")
            .first()
        )

    def get_stage_ids_by_stage_set_ids(
        self, stage_set_ids: set[int]
    ) -> dict[int, set[int]]:
        if not stage_set_ids:
            return {}
        result: dict[int, set[int]] = defaultdict(set)
        for stage_set_id, stage_id in ProjectStageSetItem.objects.filter(
            stage_set_id__in=stage_set_ids
        ).values_list("stage_set_id", "stage_id"):
            result[stage_set_id].add(stage_id)
        return dict(result)

    def get_active_required_template_ids_by_stage_sets(
        self, stage_ids_by_set: dict[int, set[int]]
    ) -> dict[int, set[int]]:
        if not stage_ids_by_set:
            return {}
        result: dict[int, set[int]] = defaultdict(set)
        for stage_set_id, stage_id, template_id in (
            RequiredProjectTaskTemplate.objects.filter(
                stage_set_id__in=stage_ids_by_set.keys(),
                is_active=True,
            ).values_list("stage_set_id", "stage_id", "pk")
        ):
            if stage_id in stage_ids_by_set.get(stage_set_id, set()):
                result[stage_set_id].add(template_id)
        return dict(result)

    def get_task_stats_rows(
        self, team_semester_ids: list[int]
    ) -> list[tuple[int, int, int, int | None]]:
        """Загружает облегчённые кортежи задач без description."""
        if not team_semester_ids:
            return []
        return list(
            ProjectTask.objects.filter(team_semester_id__in=team_semester_ids).values_list(
                "team_semester_id",
                "stage_id",
                "status_id",
                "required_template_id",
            )
        )
