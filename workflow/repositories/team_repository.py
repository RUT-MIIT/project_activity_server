"""Репозиторий чтения информации о команде в семестре для workflow."""

from __future__ import annotations

from django.db.models import Prefetch

from accounts.models import User
from teams.models import StudyGroupSemester, TeamSemester, TeamSemesterMember


class WorkflowTeamRepository:
    """ORM-запросы для получения карточки информации о команде."""

    def get_team_semester_detail(self, team_semester_id: int) -> TeamSemester | None:
        return (
            TeamSemester.objects.select_related(
                "team",
                "team__home_study_group",
                "team__home_study_group__institute",
                "team__home_study_group__mentor",
                "semester",
                "project_application",
                "mentor",
            )
            .prefetch_related(
                Prefetch(
                    "members",
                    queryset=TeamSemesterMember.objects.select_related(
                        "user", "user__study_group"
                    ).order_by("role", "joined_at", "id"),
                ),
                Prefetch(
                    "mentors",
                    queryset=User.objects.order_by("id"),
                ),
            )
            .filter(pk=team_semester_id)
            .first()
        )

    def get_home_study_group_semester(
        self,
        *,
        study_group_id: int,
        semester_id: int,
    ) -> StudyGroupSemester | None:
        return (
            StudyGroupSemester.objects.prefetch_related(
                Prefetch("mentors", queryset=User.objects.order_by("id")),
            )
            .filter(study_group_id=study_group_id, semester_id=semester_id)
            .first()
        )
