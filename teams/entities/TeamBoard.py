import json

from django.db.models import Q
from rest_framework import status
from rest_framework.exceptions import (
    NotFound,
    ParseError,
    PermissionDenied,
    UnsupportedMediaType,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.utils.json import loads
from rest_framework.views import APIView

from accounts.models import Semester
from teams.board import MAX_BOARD_BODY, load_board_snapshot, save_board_snapshot
from teams.domain.team_semester_access import can_access_team_semester
from teams.models import TeamSemester


class TeamBoardView(APIView):
    permission_classes = [IsAuthenticated]
    renderer_classes = [JSONRenderer]

    @staticmethod
    def _parse_positive_int(raw_value: str) -> int:
        try:
            value = int(raw_value)
        except (TypeError, ValueError) as exc:
            raise ParseError("Invalid team_id.") from exc
        if value <= 0:
            raise ParseError("Invalid team_id.")
        return value

    def _resolve_explicit_team_id(self, request, team_id: int | None) -> int | None:
        if team_id is not None:
            return team_id
        raw_team_semester_id = request.query_params.get("team_semester_id")
        raw_team_id = request.query_params.get("team_id")
        if raw_team_semester_id is None and raw_team_id is None:
            return None
        parsed_team_semester_id = (
            self._parse_positive_int(raw_team_semester_id)
            if raw_team_semester_id is not None
            else None
        )
        parsed_team_id = (
            self._parse_positive_int(raw_team_id)
            if raw_team_id is not None
            else None
        )
        if (
            parsed_team_semester_id is not None
            and parsed_team_id is not None
            and parsed_team_semester_id != parsed_team_id
        ):
            raise ParseError("Conflicting team_id and team_semester_id.")
        return (
            parsed_team_semester_id
            if parsed_team_semester_id is not None
            else parsed_team_id
        )

    def get_team_id(self, request, team_id: int | None = None) -> int:
        target_id = self._resolve_explicit_team_id(request, team_id)
        if target_id is not None:
            raw_semester_id = request.query_params.get("semester_id")
            if raw_semester_id:
                try:
                    expected_semester_id = Semester.resolve_list_semester_id(
                        raw_semester_id
                    )
                except ValueError as exc:
                    raise ParseError(str(exc)) from exc
            else:
                expected_semester_id = None
            team_semester = (
                TeamSemester.objects.select_related("team__home_study_group")
                .filter(pk=target_id)
                .first()
            )
            if team_semester is None:
                raise NotFound("Команда в семестре не найдена.")
            if not can_access_team_semester(request.user, team_semester):
                raise PermissionDenied("Нет доступа к доске этой команды.")
            if (
                expected_semester_id is not None
                and team_semester.semester_id != expected_semester_id
            ):
                raise ParseError("Команда не относится к указанному семестру.")
            return team_semester.pk

        try:
            semester_id = Semester.resolve_list_semester_id(
                request.query_params.get("semester_id") or "actual"
            )
        except ValueError as exc:
            raise ParseError(str(exc)) from exc
        resolved_team_id = (
            TeamSemester.objects.filter(semester_id=semester_id)
            .filter(
                Q(members__user_id=request.user.pk) | Q(captain_id=request.user.pk)
            )
            .values_list("pk", flat=True)
            .distinct()
            .first()
        )
        if resolved_team_id is None:
            raise PermissionDenied("You are not a member of a team in this semester.")
        return resolved_team_id

    def get(self, request, team_id: int | None = None):
        return Response(
            {"snapshot": load_board_snapshot(self.get_team_id(request, team_id))}
        )

    def put(self, request, team_id: int | None = None):
        resolved_team_id = self.get_team_id(request, team_id)
        body = request.read(MAX_BOARD_BODY + 1)
        if len(body) > MAX_BOARD_BODY:
            return Response(status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        if request.content_type.split(";", 1)[0].strip().lower() != "application/json":
            raise UnsupportedMediaType(request.content_type)
        try:
            data = loads(body)
            # Verify values can also round-trip through a database JSON field.
            json.dumps(data, allow_nan=False, ensure_ascii=False).encode()
        except (ValueError, RecursionError) as exc:
            raise ParseError("Expected valid JSON.") from exc
        snapshot = data.get("snapshot") if isinstance(data, dict) else None
        if not isinstance(snapshot, dict):
            raise ParseError("snapshot must be a JSON object.")
        return Response({"snapshot": save_board_snapshot(resolved_team_id, snapshot)})
