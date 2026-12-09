"""Репозиторий студенческой витрины проектов (без N+1)."""

from __future__ import annotations

from django.db import IntegrityError
from django.db.models import Count, Prefetch

from showcase.models import (
    ProjectApplication,
    ProjectTrack,
    ProjectTrackApplication,
    TeamProjectFavorite,
)
from teams.models import TeamEventLog, TeamSemester, TeamSemesterMember


class StudentShowcaseRepository:
    """Запросы и запись для студенческой витрины проектов."""

    def list_group_tracks_with_projects(
        self, *, group_id: int, semester_id: int
    ) -> list[ProjectTrack]:
        """Треки группы в семестре с одобренными проектами и тегами."""
        approved_links = (
            ProjectTrackApplication.objects.filter(
                project_application__status__code="approved"
            )
            .select_related("project_application", "project_application__status")
            .prefetch_related("project_application__tags")
            .order_by("project_application__title")
        )
        return list(
            ProjectTrack.objects.filter(
                semester_id=semester_id,
                group_links__study_group_id=group_id,
            )
            .distinct()
            .prefetch_related(Prefetch("application_links", queryset=approved_links))
            .order_by("name")
        )

    def map_enrolled_teams_counts(
        self,
        *,
        semester_id: int,
        application_ids: list[int],
    ) -> dict[int, int]:
        """Карта application_id → число записанных команд (по всем трекам)."""
        if not application_ids:
            return {}
        rows = (
            TeamSemester.objects.filter(
                semester_id=semester_id,
                project_application_id__in=application_ids,
                project_application_id__isnull=False,
            )
            .values("project_application_id")
            .annotate(enrolled=Count("id"))
        )
        return {
            int(row["project_application_id"]): int(row["enrolled"]) for row in rows
        }

    def get_accessible_project(
        self,
        *,
        project_id: int,
        group_id: int,
        semester_id: int,
    ) -> tuple[ProjectApplication, int] | None:
        """Одобренный проект, доступный группе в семестре; (application, track_id)."""
        link = (
            ProjectTrackApplication.objects.filter(
                project_application_id=project_id,
                project_application__status__code="approved",
                project_track__semester_id=semester_id,
                project_track__group_links__study_group_id=group_id,
            )
            .select_related(
                "project_application",
                "project_application__status",
                "project_track",
            )
            .prefetch_related("project_application__tags")
            .distinct()
            .first()
        )
        if link is None:
            return None
        return link.project_application, link.project_track_id

    def count_enrolled_teams(
        self,
        *,
        semester_id: int,
        application_id: int,
    ) -> int:
        """Число команд, записанных на заявку в семестре (все треки)."""
        return TeamSemester.objects.filter(
            semester_id=semester_id,
            project_application_id=application_id,
            project_application_id__isnull=False,
        ).count()

    def get_user_team_semester_for_update(
        self, *, user_id: int, semester_id: int
    ) -> TeamSemester | None:
        """Команда пользователя в семестре с блокировкой строки."""
        team_semester_id = (
            TeamSemester.objects.filter(
                semester_id=semester_id,
                members__user_id=user_id,
            )
            .values_list("id", flat=True)
            .first()
        )
        if team_semester_id is None:
            return None

        try:
            # of=("self",): на PostgreSQL FOR UPDATE нельзя на nullable стороне OUTER JOIN
            # (captain / project_track / project_application — nullable FK).
            team_semester = (
                TeamSemester.objects.select_for_update(of=("self",))
                .select_related(
                    "team", "captain", "project_track", "project_application"
                )
                .get(pk=team_semester_id)
            )
        except TeamSemester.DoesNotExist:
            return None

        # Участников подгружаем отдельно: FOR UPDATE нельзя сочетать с JOIN prefetch.
        members = list(
            TeamSemesterMember.objects.filter(
                team_semester_id=team_semester.id
            ).select_related("user")
        )
        team_semester._prefetched_objects_cache = {"members": members}  # noqa: SLF001
        return team_semester

    def get_user_team_semester(
        self, *, user_id: int, semester_id: int
    ) -> TeamSemester | None:
        """Команда пользователя в семестре (без блокировки)."""
        return (
            TeamSemester.objects.filter(
                semester_id=semester_id,
                members__user_id=user_id,
            )
            .select_related("team", "captain", "project_track", "project_application")
            .prefetch_related(
                Prefetch(
                    "members",
                    queryset=TeamSemesterMember.objects.select_related("user"),
                )
            )
            .distinct()
            .first()
        )

    def get_project_track_link(
        self, *, project_id: int, track_id: int, semester_id: int
    ) -> ProjectTrackApplication | None:
        """Связь проект↔трек с проверкой семестра и статуса approved."""
        return (
            ProjectTrackApplication.objects.filter(
                project_application_id=project_id,
                project_track_id=track_id,
                project_track__semester_id=semester_id,
                project_application__status__code="approved",
            )
            .select_related("project_application", "project_track")
            .first()
        )

    def get_team_semester_for_update(
        self, *, team_semester_id: int
    ) -> TeamSemester | None:
        """Команда семестра с блокировкой строки и составом."""
        try:
            team_semester = (
                TeamSemester.objects.select_for_update(of=("self",))
                .select_related(
                    "team", "captain", "project_track", "project_application"
                )
                .get(pk=team_semester_id)
            )
        except TeamSemester.DoesNotExist:
            return None

        members = list(
            TeamSemesterMember.objects.filter(
                team_semester_id=team_semester.id
            ).select_related("user")
        )
        team_semester._prefetched_objects_cache = {"members": members}  # noqa: SLF001
        return team_semester

    def count_enrolled_teams_for_update(
        self,
        *,
        semester_id: int,
        application_id: int,
        exclude_team_semester_id: int | None = None,
    ) -> int:
        """Счётчик записанных команд заявки с блокировкой строк TeamSemester."""
        qs = TeamSemester.objects.filter(
            semester_id=semester_id,
            project_application_id=application_id,
            project_application_id__isnull=False,
        )
        if exclude_team_semester_id is not None:
            qs = qs.exclude(pk=exclude_team_semester_id)
        return qs.select_for_update().count()

    def enroll_team(
        self,
        *,
        team_semester: TeamSemester,
        application: ProjectApplication,
        actor_id: int,
        log_text: str | None = None,
        project_track_id: int | None = None,
    ) -> TeamSemester:
        """Привязывает проект (и опционально трек) к команде и пишет лог."""
        team_semester.project_application = application
        update_fields = ["project_application", "updated_at"]
        if project_track_id is not None:
            team_semester.project_track_id = project_track_id
            update_fields.insert(1, "project_track")
        team_semester.save(update_fields=update_fields)
        title = application.title or f"#{application.pk}"
        TeamEventLog.objects.create(
            team_id=team_semester.team_id,
            team_semester_id=team_semester.id,
            user_id=actor_id,
            text=log_text or f"Команда записана на проект «{title}»",
        )
        return team_semester

    def map_favorites_counts(
        self,
        *,
        semester_id: int,
        application_ids: list[int],
    ) -> dict[int, int]:
        """Карта application_id → число команд, добавивших проект в избранное в семестре."""
        if not application_ids:
            return {}
        rows = (
            TeamProjectFavorite.objects.filter(
                team_semester__semester_id=semester_id,
                project_application_id__in=application_ids,
            )
            .values("project_application_id")
            .annotate(favorites=Count("id"))
        )
        return {
            int(row["project_application_id"]): int(row["favorites"]) for row in rows
        }

    def count_favorites(self, *, semester_id: int, application_id: int) -> int:
        """Число команд, добавивших проект в избранное в семестре."""
        return TeamProjectFavorite.objects.filter(
            team_semester__semester_id=semester_id,
            project_application_id=application_id,
        ).count()

    def get_user_team_semester_id(
        self, *, user_id: int, semester_id: int
    ) -> int | None:
        """ID команды пользователя в семестре (без лишних JOIN)."""
        return (
            TeamSemester.objects.filter(
                semester_id=semester_id,
                members__user_id=user_id,
            )
            .values_list("id", flat=True)
            .first()
        )

    def get_team_favorite_application_ids(
        self,
        *,
        team_semester_id: int,
        application_ids: list[int],
    ) -> set[int]:
        """Множество ID проектов из списка, добавленных командой в избранное."""
        if not application_ids:
            return set()
        return set(
            TeamProjectFavorite.objects.filter(
                team_semester_id=team_semester_id,
                project_application_id__in=application_ids,
            ).values_list("project_application_id", flat=True)
        )

    def is_project_favorited_by_team(
        self, *, team_semester_id: int, application_id: int
    ) -> bool:
        """Проверяет, добавила ли команда проект в избранное."""
        return TeamProjectFavorite.objects.filter(
            team_semester_id=team_semester_id,
            project_application_id=application_id,
        ).exists()

    def add_favorite(
        self,
        *,
        team_semester_id: int,
        application_id: int,
        actor_id: int,
    ) -> None:
        """Идемпотентно добавляет проект в избранное команды."""
        try:
            TeamProjectFavorite.objects.get_or_create(
                team_semester_id=team_semester_id,
                project_application_id=application_id,
                defaults={"created_by_id": actor_id},
            )
        except IntegrityError:
            pass

    def remove_favorite(
        self,
        *,
        team_semester_id: int,
        application_id: int,
    ) -> None:
        """Идемпотентно удаляет проект из избранного команды."""
        TeamProjectFavorite.objects.filter(
            team_semester_id=team_semester_id,
            project_application_id=application_id,
        ).delete()
