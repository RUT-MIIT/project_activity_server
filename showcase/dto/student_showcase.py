"""DTO студенческой витрины проектов."""

from __future__ import annotations

from typing import Any

from showcase.models import ProjectApplication, ProjectTrack, Tag
from teams.models import TeamSemester


def _tag_brief(tag: Tag) -> dict[str, Any]:
    return {
        "id": tag.id,
        "name": tag.name,
        "category": tag.category,
    }


class StudentShowcaseProjectListItemDTO:
    """Карточка проекта в списке трека витрины."""

    def __init__(
        self,
        application: ProjectApplication,
        *,
        enrolled_teams_count: int,
        favorites_count: int = 0,
        is_favorite: bool = False,
    ) -> None:
        self.id = application.id
        self.title = application.title or ""
        self.application_kind = application.application_kind
        self.customer_type = application.customer_type
        self.case_description = application.case_description
        self.company = application.company
        self.max_teams = application.recommended_teams_count
        self.enrolled_teams_count = enrolled_teams_count
        self.favorites_count = favorites_count
        self.is_favorite = is_favorite
        self.min_team_members = application.min_team_members
        self.max_team_members = application.max_team_members
        self.is_continuing = application.is_continuing
        self.is_competitive_selection = application.is_competitive_selection
        self.tags = [_tag_brief(tag) for tag in application.tags.all()]

    def to_dict(self) -> dict[str, Any]:
        """Преобразует DTO в словарь для API."""
        return {
            "id": self.id,
            "title": self.title,
            "applicationKind": self.application_kind,
            "customerType": self.customer_type,
            "caseDescription": self.case_description,
            "company": self.company,
            "maxTeams": self.max_teams,
            "enrolledTeamsCount": self.enrolled_teams_count,
            "isFavorite": self.is_favorite,
            "favoritesCount": self.favorites_count,
            "minTeamMembers": self.min_team_members,
            "maxTeamMembers": self.max_team_members,
            "isContinuing": self.is_continuing,
            "isCompetitiveSelection": self.is_competitive_selection,
            "tags": self.tags,
        }


class StudentShowcaseTrackDTO:
    """Трек с вложенными проектами для витрины."""

    def __init__(self, track: ProjectTrack, projects: list[dict[str, Any]]) -> None:
        self.id = track.id
        self.name = track.name
        self.description = track.description or ""
        self.projects = projects

    def to_dict(self) -> dict[str, Any]:
        """Преобразует DTO в словарь для API."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "projects": self.projects,
        }


class TeamProjectPublicDTO:
    """Витринные данные проекта команды (без контактов и счётчиков записи)."""

    def __init__(self, application: ProjectApplication, *, track_id: int | None):
        self.id = application.id
        self.title = application.title or ""
        self.application_kind = application.application_kind
        self.customer_type = application.customer_type
        self.case_description = application.case_description
        self.company = application.company
        self.problem_holder = application.problem_holder or ""
        self.goal = application.goal
        self.barrier = application.barrier
        self.existing_solutions = application.existing_solutions
        self.context = application.context or ""
        self.stakeholders = application.stakeholders
        self.project_level = application.project_level
        self.tags = [_tag_brief(tag) for tag in application.tags.all()]
        self.recommended_teams_count = application.recommended_teams_count
        self.min_team_members = application.min_team_members
        self.max_team_members = application.max_team_members
        self.is_continuing = application.is_continuing
        self.is_competitive_selection = application.is_competitive_selection
        self.track_id = track_id

    def to_dict(self) -> dict[str, Any]:
        """Преобразует DTO в словарь для API."""
        return {
            "id": self.id,
            "title": self.title,
            "application_kind": self.application_kind,
            "customer_type": self.customer_type,
            "case_description": self.case_description,
            "company": self.company,
            "problem_holder": self.problem_holder,
            "goal": self.goal,
            "barrier": self.barrier,
            "existing_solutions": self.existing_solutions,
            "context": self.context,
            "stakeholders": self.stakeholders,
            "project_level": self.project_level,
            "tags": self.tags,
            "recommended_teams_count": self.recommended_teams_count,
            "min_team_members": self.min_team_members,
            "max_team_members": self.max_team_members,
            "is_continuing": self.is_continuing,
            "is_competitive_selection": self.is_competitive_selection,
            "track_id": self.track_id,
        }


class StudentShowcaseProjectDetailDTO:
    """Детали проекта для студента (без контактов)."""

    def __init__(
        self,
        application: ProjectApplication,
        *,
        track_id: int,
        enrolled_teams_count: int,
        can_enroll: bool,
        favorites_count: int = 0,
        is_favorite: bool = False,
    ) -> None:
        self.id = application.id
        self.title = application.title or ""
        self.application_kind = application.application_kind
        self.customer_type = application.customer_type
        self.case_description = application.case_description
        self.company = application.company
        self.problem_holder = application.problem_holder or ""
        self.goal = application.goal
        self.barrier = application.barrier
        self.existing_solutions = application.existing_solutions
        self.context = application.context or ""
        self.stakeholders = application.stakeholders
        self.project_level = application.project_level
        self.tags = [_tag_brief(tag) for tag in application.tags.all()]
        self.max_teams = application.recommended_teams_count
        self.enrolled_teams_count = enrolled_teams_count
        self.favorites_count = favorites_count
        self.is_favorite = is_favorite
        self.min_team_members = application.min_team_members
        self.max_team_members = application.max_team_members
        self.is_continuing = application.is_continuing
        self.is_competitive_selection = application.is_competitive_selection
        self.track_id = track_id
        self.can_enroll = can_enroll

    def to_dict(self) -> dict[str, Any]:
        """Преобразует DTO в словарь для API."""
        return {
            "id": self.id,
            "title": self.title,
            "application_kind": self.application_kind,
            "customer_type": self.customer_type,
            "case_description": self.case_description,
            "company": self.company,
            "problem_holder": self.problem_holder,
            "goal": self.goal,
            "barrier": self.barrier,
            "existing_solutions": self.existing_solutions,
            "context": self.context,
            "stakeholders": self.stakeholders,
            "project_level": self.project_level,
            "tags": self.tags,
            "recommended_teams_count": self.max_teams,
            "enrolled_teams_count": self.enrolled_teams_count,
            "is_favorite": self.is_favorite,
            "favorites_count": self.favorites_count,
            "min_team_members": self.min_team_members,
            "max_team_members": self.max_team_members,
            "is_continuing": self.is_continuing,
            "is_competitive_selection": self.is_competitive_selection,
            "track_id": self.track_id,
            "can_enroll": self.can_enroll,
        }


class StudentShowcaseEnrollResultDTO:
    """Результат записи команды на проект."""

    def __init__(self, team_semester: TeamSemester) -> None:
        application = team_semester.project_application
        self.team_semester_id = team_semester.id
        self.project_id = application.id if application else None
        self.project_title = (application.title or "") if application else ""
        self.application_kind = application.application_kind if application else None
        self.customer_type = application.customer_type if application else None
        self.case_description = application.case_description if application else ""

    def to_dict(self) -> dict[str, Any]:
        """Преобразует DTO в словарь для API."""
        return {
            "teamSemesterId": self.team_semester_id,
            "projectId": self.project_id,
            "projectTitle": self.project_title,
            "applicationKind": self.application_kind,
            "customerType": self.customer_type,
            "caseDescription": self.case_description,
        }


class StudentShowcaseFavoriteResultDTO:
    """Результат добавления/снятия проекта в избранном команды."""

    def __init__(
        self,
        *,
        project_id: int,
        is_favorite: bool,
        favorites_count: int,
    ) -> None:
        self.project_id = project_id
        self.is_favorite = is_favorite
        self.favorites_count = favorites_count

    def to_dict(self) -> dict[str, Any]:
        """Преобразует DTO в словарь для API."""
        return {
            "projectId": self.project_id,
            "isFavorite": self.is_favorite,
            "favoritesCount": self.favorites_count,
        }
