"""Доменные правила лобби формирования команд."""

from __future__ import annotations

from typing import TYPE_CHECKING

from showcase.constants import DEFAULT_MAX_TEAM_MEMBERS, DEFAULT_MIN_TEAM_MEMBERS
from teams.models import (
    TeamInvitation,
    TeamJoinRequest,
    TeamSemester,
    TeamSemesterMember,
)

if TYPE_CHECKING:
    from accounts.models import User
    from showcase.models import ProjectTrack


class TeamLobbyDomain:
    """Чистая бизнес-логика лобби и «Моей команды»."""

    @staticmethod
    def resolve_member_limits(
        team_track: ProjectTrack | None,
        *,
        group_tracks: list[ProjectTrack] | None = None,
    ) -> tuple[int, int]:
        """Лимиты размера команды.

        Приоритет:
        1) трек команды;
        2) effective по трекам группы: min(min), max(max);
        3) дефолты, если треков нет.
        """
        if team_track is not None:
            return team_track.min_team_members, team_track.max_team_members
        if group_tracks:
            min_members = min(track.min_team_members for track in group_tracks)
            max_members = max(track.max_team_members for track in group_tracks)
            return min_members, max_members
        return DEFAULT_MIN_TEAM_MEMBERS, DEFAULT_MAX_TEAM_MEMBERS

    @staticmethod
    def ensure_student_with_group(user: User) -> int:
        """Проверяет роль student и наличие учебной группы; возвращает group_id."""
        if not user.role or user.role.code != "student":
            raise PermissionError("Доступно только студентам")
        if not user.study_group_id:
            raise ValueError("У студента не указана учебная группа")
        return user.study_group_id

    @staticmethod
    def ensure_team_formation_open(*, is_open: bool) -> None:
        """Запрещает студенческие мутации формирования, когда оно закрыто."""
        if not is_open:
            raise ValueError("Формирование команд сейчас закрыто")

    @staticmethod
    def can_create_team(
        *,
        has_team: bool,
        teams_count: int = 0,
        recommended_teams_count: int = 0,
        team_formation_open: bool = True,
    ) -> bool:
        """True, если студент без команды и формирование открыто.

        Проверка слотов трека (recommendedTeamsCount) временно отключена.
        """
        return (not has_team) and team_formation_open

    @staticmethod
    def ensure_team_forming(team_semester: TeamSemester) -> None:
        """Запрещает изменения состава при подтверждённом составе."""
        if team_semester.status != TeamSemester.Status.FORMING:
            raise ValueError(
                "Состав команды подтверждён: изменения участников недоступны"
            )

    @staticmethod
    def ensure_is_captain(user: User, team_semester: TeamSemester) -> None:
        """Проверяет, что пользователь — капитан команды."""
        if team_semester.captain_id != user.id:
            raise PermissionError("Действие доступно только капитану команды")

    @staticmethod
    def ensure_invitation_role(role: str) -> None:
        """Приглашение не может назначать роль leader."""
        if role == TeamSemesterMember.Role.LEADER:
            raise ValueError("Нельзя пригласить с ролью руководителя")

    @staticmethod
    def ensure_approve_role(role: str) -> None:
        """При одобрении заявки нельзя назначить второго leader."""
        if role == TeamSemesterMember.Role.LEADER:
            raise ValueError("Нельзя назначить роль руководителя при одобрении заявки")

    @staticmethod
    def user_display_name(user: User) -> str:
        """ФИО пользователя для лога."""
        parts = [user.last_name, user.first_name, user.middle_name]
        return " ".join(part for part in parts if part).strip() or user.email

    @staticmethod
    def can_delete_team(
        *,
        is_captain: bool,
        status: str,
        members_count: int,
        team_formation_open: bool = True,
    ) -> bool:
        """Удаление: капитан, forming, в составе только он, формирование открыто."""
        return (
            team_formation_open
            and is_captain
            and status == TeamSemester.Status.FORMING
            and members_count <= 1
        )

    @staticmethod
    def can_confirm_composition(
        *,
        is_captain: bool,
        status: str,
        members_count: int,
        min_team_members: int,
        max_team_members: int,
        team_formation_open: bool = True,
    ) -> bool:
        """Подтверждение состава: формирование открыто, капитан, forming, размер в лимитах трека."""
        if not team_formation_open or not is_captain or status != TeamSemester.Status.FORMING:
            return False
        return min_team_members <= members_count <= max_team_members

    @staticmethod
    def ensure_same_study_group(user: User, group_id: int) -> None:
        """Проверяет, что пользователь из нужной учебной группы."""
        if user.study_group_id != group_id:
            raise ValueError("Студент должен быть из вашей учебной группы")

    @staticmethod
    def ensure_track_selected(track_id: int | None) -> int:
        """Требует выбранный проектный трек; возвращает track_id."""
        if track_id is None:
            raise ValueError("Выберите проектный трек для команды")
        return track_id

    @staticmethod
    def ensure_invitee_in_track_scope(
        *,
        invitee_group_id: int | None,
        allowed_group_ids: set[int],
    ) -> None:
        """Проверяет, что приглашаемый из группы треков учебной группы капитана."""
        if invitee_group_id is None or invitee_group_id not in allowed_group_ids:
            raise ValueError("Студент должен быть из группы ваших проектных треков")

    @staticmethod
    def ensure_invitee_registered(*, is_registered: bool) -> None:
        """Приглашать можно только зарегистрированного в системе студента."""
        if not is_registered:
            raise ValueError("Студент не зарегистрирован в системе: пригласить нельзя")

    @staticmethod
    def can_invite_candidate(
        *,
        is_registered: bool,
        in_team: bool,
        has_pending_invitation: bool,
        is_self: bool,
        team_formation_open: bool = True,
    ) -> bool:
        """True, если кандидата можно пригласить в команду."""
        return (
            team_formation_open
            and is_registered
            and not in_team
            and not has_pending_invitation
            and not is_self
        )

    @staticmethod
    def parse_name_query(raw: str, *, min_length: int = 2) -> list[str]:
        """Разбивает поисковую строку ФИО на токены; иначе ValueError."""
        tokens = [part for part in (raw or "").split() if part]
        if not tokens:
            raise ValueError(
                f"Укажите не менее {min_length} символов для поиска по ФИО"
            )
        if any(len(token) < min_length for token in tokens):
            raise ValueError(
                f"Каждый фрагмент ФИО должен содержать не менее {min_length} символов"
            )
        return tokens

    @staticmethod
    def ensure_join_request_pending(join_request: TeamJoinRequest) -> None:
        """Заявка должна быть в статусе pending."""
        if join_request.status != TeamJoinRequest.Status.PENDING:
            raise ValueError("Заявка уже рассмотрена или не актуальна")

    @staticmethod
    def ensure_invitation_pending(invitation: TeamInvitation) -> None:
        """Приглашение должно быть в статусе pending."""
        if invitation.status != TeamInvitation.Status.PENDING:
            raise ValueError("Приглашение уже рассмотрено или не актуально")
