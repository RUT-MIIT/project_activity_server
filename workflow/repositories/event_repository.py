"""Репозиторий для работы со справочником типов и мероприятиями workflow."""

from __future__ import annotations

from datetime import date, datetime, time

from django.db.models import F, Q, QuerySet
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from accounts.models import User
from teams.domain.institute_access import get_role_code
from teams.models import StudyGroup, TeamSemester
from workflow.domain.event_access import is_workflow_event_admin
from workflow.models import EventType, WorkflowEvent


class WorkflowEventRepository:
    """Запросы к типам мероприятий и календарным мероприятиям workflow."""

    def list_active_event_types(self) -> list[EventType]:
        return list(
            EventType.objects.filter(is_active=True)
            .prefetch_related("allowed_creator_roles")
            .order_by("title", "id")
        )

    def get_event_type_by_id(self, event_type_id: int) -> EventType | None:
        return (
            EventType.objects.prefetch_related("allowed_creator_roles")
            .filter(pk=event_type_id)
            .first()
        )

    def get_event_by_id(self, event_id: int) -> WorkflowEvent | None:
        return (
            WorkflowEvent.objects.select_related(
                "event_type", "created_by", "semester"
            )
            .prefetch_related("study_groups", "team_semesters__team__home_study_group")
            .filter(pk=event_id)
            .first()
        )

    def get_team_semester_by_id(self, team_semester_id: int) -> TeamSemester | None:
        return (
            TeamSemester.objects.select_related("team__home_study_group", "semester")
            .filter(pk=team_semester_id)
            .first()
        )

    def get_study_groups_by_ids(self, group_ids: list[int]) -> list[StudyGroup]:
        if not group_ids:
            return []
        return list(StudyGroup.objects.filter(pk__in=group_ids))

    def get_team_semesters_by_ids(
        self, team_semester_ids: list[int]
    ) -> list[TeamSemester]:
        if not team_semester_ids:
            return []
        return list(
            TeamSemester.objects.select_related(
                "team__home_study_group", "semester"
            ).filter(pk__in=team_semester_ids)
        )

    def _apply_common_filters(
        self,
        queryset: QuerySet[WorkflowEvent],
        *,
        status_filter: str | None = None,
        event_type_id: int | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        now: datetime | None = None,
    ) -> QuerySet[WorkflowEvent]:
        current_now = now or timezone.now()
        current_tz = timezone.get_current_timezone()
        today = timezone.localdate(current_now)

        if event_type_id is not None:
            queryset = queryset.filter(event_type_id=event_type_id)

        if status_filter is not None:
            past_q = Q(
                date_type=WorkflowEvent.DateType.DATETIME,
                starts_at__lte=current_now,
            ) | Q(
                date_type=WorkflowEvent.DateType.DATE_RANGE,
                end_date__lt=today,
            )
            if status_filter == WorkflowEvent.Status.CANCELLED:
                queryset = queryset.filter(is_cancelled=True)
            elif status_filter == WorkflowEvent.Status.COMPLETED:
                queryset = queryset.filter(is_cancelled=False).filter(past_q)
            elif status_filter == WorkflowEvent.Status.PLANNED:
                queryset = queryset.filter(is_cancelled=False).exclude(past_q)

        if date_from is not None:
            dt_from = timezone.make_aware(
                datetime.combine(date_from, time.min), current_tz
            )
            queryset = queryset.filter(
                Q(date_type=WorkflowEvent.DateType.DATETIME, starts_at__gte=dt_from)
                | Q(date_type=WorkflowEvent.DateType.DATE_RANGE, end_date__gte=date_from)
            )

        if date_to is not None:
            dt_to = timezone.make_aware(
                datetime.combine(date_to, time.max), current_tz
            )
            queryset = queryset.filter(
                Q(date_type=WorkflowEvent.DateType.DATETIME, starts_at__lte=dt_to)
                | Q(date_type=WorkflowEvent.DateType.DATE_RANGE, start_date__lte=date_to)
            )

        return (
            queryset.distinct()
            .annotate(_sort_date=Coalesce(TruncDate("starts_at"), "start_date"))
            .order_by("_sort_date", "starts_at", "id")
        )

    def list_events_for_team_semester(
        self,
        team_semester: TeamSemester,
        *,
        status_filter: str | None = None,
        event_type_id: int | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        now: datetime | None = None,
    ) -> list[WorkflowEvent]:
        audience_q = Q(team_semesters=team_semester)
        if team_semester.team.home_study_group_id is not None:
            audience_q |= Q(
                semester_id=team_semester.semester_id,
                study_groups=team_semester.team.home_study_group_id,
            )

        queryset = WorkflowEvent.objects.select_related("event_type").filter(audience_q)
        return list(
            self._apply_common_filters(
                queryset,
                status_filter=status_filter,
                event_type_id=event_type_id,
                date_from=date_from,
                date_to=date_to,
                now=now,
            )
        )

    def list_events_for_manager(
        self,
        user: User,
        *,
        semester_id: int | None = None,
        institute_codes: list[str] | None = None,
        study_group_id: int | None = None,
        team_semester: TeamSemester | None = None,
        event_type_id: int | None = None,
        status_filter: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        now: datetime | None = None,
    ) -> list[WorkflowEvent]:
        queryset = WorkflowEvent.objects.select_related("event_type")

        if semester_id is not None:
            queryset = queryset.filter(semester_id=semester_id)

        role_code = get_role_code(user)
        if is_workflow_event_admin(user):
            if institute_codes is not None:
                queryset = queryset.filter(
                    Q(study_groups__institute_id__in=institute_codes)
                    | Q(
                        team_semesters__team__home_study_group__institute_id__in=institute_codes
                    )
                )
        elif role_code == "institute_validator":
            scoped_codes = institute_codes or []
            if not scoped_codes:
                return []
            queryset = queryset.filter(
                Q(study_groups__institute_id__in=scoped_codes)
                | Q(
                    team_semesters__team__home_study_group__institute_id__in=scoped_codes
                )
            )
        elif role_code == "mentor":
            queryset = queryset.filter(
                Q(created_by_id=user.pk)
                | Q(team_semesters__mentor_id=user.pk)
                | Q(team_semesters__mentors=user)
                | Q(
                    team_semesters__team__home_study_group__semester_enrollments__mentors=user,
                    team_semesters__team__home_study_group__semester_enrollments__semester_id=F(
                        "semester_id"
                    ),
                )
                | Q(
                    study_groups__semester_enrollments__mentors=user,
                    study_groups__semester_enrollments__semester_id=F("semester_id"),
                )
            )
        else:
            return []

        if study_group_id is not None:
            queryset = queryset.filter(
                Q(study_groups=study_group_id)
                | Q(team_semesters__team__home_study_group_id=study_group_id)
            )

        if team_semester is not None:
            team_q = Q(team_semesters=team_semester)
            if team_semester.team.home_study_group_id is not None:
                team_q |= Q(
                    semester_id=team_semester.semester_id,
                    study_groups=team_semester.team.home_study_group_id,
                )
            queryset = queryset.filter(team_q)

        return list(
            self._apply_common_filters(
                queryset,
                status_filter=status_filter,
                event_type_id=event_type_id,
                date_from=date_from,
                date_to=date_to,
                now=now,
            )
        )
