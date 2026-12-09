"""Сервис студенческой витрины проектов."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from accounts.models import Semester
from showcase.domain.student_showcase import StudentShowcaseDomain
from showcase.dto.student_showcase import (
    StudentShowcaseEnrollResultDTO,
    StudentShowcaseFavoriteResultDTO,
    StudentShowcaseProjectDetailDTO,
    StudentShowcaseProjectListItemDTO,
    StudentShowcaseTrackDTO,
)
from showcase.repositories.student_showcase import StudentShowcaseRepository
from teams.domain.institute_responsible import InstituteResponsibleDomain
from teams.repositories.institute_responsible import InstituteResponsibleRepository

if TYPE_CHECKING:
    from accounts.models import User as UserType


class StudentShowcaseService:
    """Оркестрация Domain + Repository для студенческой витрины."""

    def __init__(self) -> None:
        self.repository = StudentShowcaseRepository()
        self.domain = StudentShowcaseDomain()
        self.institute_repository = InstituteResponsibleRepository()
        self.institute_domain = InstituteResponsibleDomain()

    def _resolve_semester_id(self, semester_id_raw: str | None) -> int:
        """Резолвит semester_id; по умолчанию actual."""
        return Semester.resolve_list_semester_id(semester_id_raw or "actual")

    def _is_institute_registration_open(self, user: UserType, semester_id: int) -> bool:
        """Открыта ли запись на проекты для института группы студента."""
        study_group = getattr(user, "study_group", None)
        institute_code = None
        if study_group is not None:
            institute_code = getattr(study_group, "institute_id", None)
        if not institute_code:
            return False
        settings = self.institute_repository.get_settings(
            institute_code=institute_code,
            semester_id=semester_id,
        )
        return self.institute_domain.is_registration_open(settings)

    def list_tracks(
        self, user: UserType, semester_id_raw: str | None = None
    ) -> list[dict]:
        """Список треков группы студента с проектами и счётчиками записи и избранного."""
        group_id = self.domain.ensure_student_with_group(user)
        semester_id = self._resolve_semester_id(semester_id_raw)
        team_semester_id = self.repository.get_user_team_semester_id(
            user_id=user.id, semester_id=semester_id
        )
        return self.list_tracks_for_group(
            group_id, semester_id, team_semester_id=team_semester_id
        )

    def list_tracks_for_group(
        self,
        group_id: int,
        semester_id: int,
        *,
        team_semester_id: int | None = None,
    ) -> list[dict]:
        """Треки группы с проектами, enrolledTeamsCount и избранным."""
        tracks = self.repository.list_group_tracks_with_projects(
            group_id=group_id, semester_id=semester_id
        )
        application_ids: list[int] = []
        for track in tracks:
            for link in track.application_links.all():
                application_ids.append(link.project_application_id)

        enrolled_map = self.repository.map_enrolled_teams_counts(
            semester_id=semester_id,
            application_ids=application_ids,
        )
        favorites_map = self.repository.map_favorites_counts(
            semester_id=semester_id,
            application_ids=application_ids,
        )
        team_favorite_ids = (
            self.repository.get_team_favorite_application_ids(
                team_semester_id=team_semester_id,
                application_ids=application_ids,
            )
            if team_semester_id is not None
            else set()
        )

        result: list[dict] = []
        for track in tracks:
            projects: list[dict] = []
            for link in track.application_links.all():
                application = link.project_application
                enrolled = enrolled_map.get(application.id, 0)
                favorites = favorites_map.get(application.id, 0)
                projects.append(
                    StudentShowcaseProjectListItemDTO(
                        application,
                        enrolled_teams_count=enrolled,
                        favorites_count=favorites,
                        is_favorite=application.id in team_favorite_ids,
                    ).to_dict()
                )
            result.append(StudentShowcaseTrackDTO(track, projects).to_dict())
        return result

    def get_project(
        self,
        user: UserType,
        project_id: int,
        semester_id_raw: str | None = None,
    ) -> dict:
        """Детали проекта, доступного группе студента."""
        group_id = self.domain.ensure_student_with_group(user)
        semester_id = self._resolve_semester_id(semester_id_raw)

        accessible = self.repository.get_accessible_project(
            project_id=project_id,
            group_id=group_id,
            semester_id=semester_id,
        )
        if accessible is None:
            raise ValueError(f"Проект с id={project_id} не найден")

        application, track_id = accessible
        enrolled = self.repository.count_enrolled_teams(
            semester_id=semester_id,
            application_id=application.id,
        )
        favorites_count = self.repository.count_favorites(
            semester_id=semester_id,
            application_id=application.id,
        )

        team_semester = self.repository.get_user_team_semester(
            user_id=user.id, semester_id=semester_id
        )
        can_enroll = False
        is_favorite = False
        registration_open = self._is_institute_registration_open(user, semester_id)
        if team_semester is not None:
            is_favorite = self.repository.is_project_favorited_by_team(
                team_semester_id=team_semester.id,
                application_id=application.id,
            )
            members_count = len(list(team_semester.members.all()))
            can_enroll = self.domain.can_enroll(
                is_captain=team_semester.captain_id == user.id,
                status=team_semester.status,
                has_project=team_semester.project_application_id is not None,
                members_count=members_count,
                min_team_members=application.min_team_members,
                max_team_members=application.max_team_members,
                enrolled_count=enrolled,
                max_teams=application.recommended_teams_count,
                project_track_id=team_semester.project_track_id,
                application_track_id=track_id,
                registration_open=registration_open,
            )

        return StudentShowcaseProjectDetailDTO(
            application,
            track_id=track_id,
            enrolled_teams_count=enrolled,
            can_enroll=can_enroll,
            favorites_count=favorites_count,
            is_favorite=is_favorite,
        ).to_dict()

    def _resolve_captain_favorite_context(
        self,
        *,
        user: UserType,
        project_id: int,
        semester_id_raw: str | None = None,
    ) -> tuple[int, int, int]:
        """Проверяет права капитана и доступность проекта; (team_semester_id, app_id, semester_id)."""
        group_id = self.domain.ensure_student_with_group(user)
        semester_id = self._resolve_semester_id(semester_id_raw)
        team_semester = self.repository.get_user_team_semester(
            user_id=user.id, semester_id=semester_id
        )
        if team_semester is None:
            raise ValueError("Вы не состоите в команде в этом семестре")
        self.domain.ensure_is_captain(user, team_semester)

        accessible = self.repository.get_accessible_project(
            project_id=project_id,
            group_id=group_id,
            semester_id=semester_id,
        )
        if accessible is None:
            raise LookupError(f"Проект с id={project_id} не найден")
        application, _ = accessible
        return team_semester.id, application.id, semester_id

    @transaction.atomic
    def add_favorite(
        self,
        user: UserType,
        project_id: int,
        semester_id_raw: str | None = None,
    ) -> dict:
        """Добавляет проект в избранное команды капитана (идемпотентно)."""
        team_semester_id, application_id, semester_id = (
            self._resolve_captain_favorite_context(
                user=user,
                project_id=project_id,
                semester_id_raw=semester_id_raw,
            )
        )
        self.repository.add_favorite(
            team_semester_id=team_semester_id,
            application_id=application_id,
            actor_id=user.id,
        )
        favorites_count = self.repository.count_favorites(
            semester_id=semester_id,
            application_id=application_id,
        )
        return StudentShowcaseFavoriteResultDTO(
            project_id=application_id,
            is_favorite=True,
            favorites_count=favorites_count,
        ).to_dict()

    @transaction.atomic
    def remove_favorite(
        self,
        user: UserType,
        project_id: int,
        semester_id_raw: str | None = None,
    ) -> dict:
        """Убирает проект из избранного команды капитана (идемпотентно)."""
        team_semester_id, application_id, semester_id = (
            self._resolve_captain_favorite_context(
                user=user,
                project_id=project_id,
                semester_id_raw=semester_id_raw,
            )
        )
        self.repository.remove_favorite(
            team_semester_id=team_semester_id,
            application_id=application_id,
        )
        favorites_count = self.repository.count_favorites(
            semester_id=semester_id,
            application_id=application_id,
        )
        return StudentShowcaseFavoriteResultDTO(
            project_id=application_id,
            is_favorite=False,
            favorites_count=favorites_count,
        ).to_dict()

    @transaction.atomic
    def enroll(
        self,
        user: UserType,
        project_id: int,
        semester_id_raw: str | None = None,
    ) -> dict:
        """Записывает команду капитана на проект."""
        self.domain.ensure_student_with_group(user)
        semester_id = self._resolve_semester_id(semester_id_raw)
        self.domain.ensure_institute_registration_open(
            is_open=self._is_institute_registration_open(user, semester_id)
        )

        team_semester = self.repository.get_user_team_semester_for_update(
            user_id=user.id, semester_id=semester_id
        )
        if team_semester is None:
            raise ValueError("Вы не состоите в команде в этом семестре")

        self.domain.ensure_is_captain(user, team_semester)
        self.domain.ensure_team_assembled(team_semester)
        self.domain.ensure_no_project_yet(team_semester)

        group_id = user.study_group_id
        accessible = self.repository.get_accessible_project(
            project_id=project_id,
            group_id=group_id,
            semester_id=semester_id,
        )
        if accessible is None:
            raise ValueError(
                "Проект не найден среди треков вашей группы или недоступен для записи"
            )
        application, track_id = accessible

        members_count = len(list(team_semester.members.all()))
        self.domain.ensure_members_fit_project(
            members_count=members_count,
            application=application,
        )

        enrolled = self.repository.count_enrolled_teams_for_update(
            semester_id=semester_id,
            application_id=application.id,
        )
        self.domain.ensure_enrollment_slot_available(
            enrolled_count=enrolled,
            max_teams=application.recommended_teams_count,
        )

        team_semester = self.repository.enroll_team(
            team_semester=team_semester,
            application=application,
            actor_id=user.id,
            project_track_id=track_id,
        )
        return StudentShowcaseEnrollResultDTO(team_semester).to_dict()
