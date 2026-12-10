from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.security.websocket import OriginValidator
from channels.testing import WebsocketCommunicator
from drf_spectacular.generators import SchemaGenerator
import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from accounts.models import ACTIVE_SEMESTER_SETTING_CODE, Department, Semester, Settings
from config.asgi import application
from showcase.models import Institute
from teams.board_consumer import MAX_BOARD_MESSAGE
from teams.models import (
    Direction,
    StudyGroup,
    StudyGroupSemester,
    Team,
    TeamSemester,
    TeamSemesterMember,
)

BOARD_URL = "/api/teams/my-team/board/"
ORIGIN = "https://board.example.test"
EMPTY = {"document": {"store": {}}}
SNAPSHOT = {"document": {"store": {"shape:abc": {"opaque": [1, "рисунок"]}}}}
STROKE = {
    "id": "shape:abc",
    "type": "draw",
    "typeName": "shape",
    "props": {"pts": [0, 0, 0.5], "done": False},
}
LIVE_SNAPSHOT = {"document": {"store": {"shape:abc": STROKE}}}


@pytest.fixture
def board_team(db, institute, make_user):
    semester = Semester.objects.create(code="boards", name="Boards", position=1)
    Settings.objects.update_or_create(
        code=ACTIVE_SEMESTER_SETTING_CODE, defaults={"value": semester.code}
    )
    direction = Direction.objects.create(
        code="38.03.01", name="Direction", level=Direction.Level.BAKALAVRIAT
    )
    group = StudyGroup.objects.create(
        name="Group", code="board-group", direction=direction, institute=institute
    )
    users = []
    for index in range(4):
        user = make_user(role_code="student", email=f"board{index}@example.test")
        user.study_group = group
        user.save(update_fields=["study_group"])
        users.append(user)
    first, second, other, outsider = users
    room = TeamSemester.objects.create(
        team=Team.objects.create(name="First", home_study_group=group),
        semester=semester,
        captain=first,
    )
    other_room = TeamSemester.objects.create(
        team=Team.objects.create(name="Other", home_study_group=group),
        semester=semester,
        captain=other,
    )
    for user, team in [(first, room), (second, room), (other, other_room)]:
        TeamSemesterMember.objects.create(
            team_semester=team, user=user, semester=semester
        )
    return first, second, other, outsider, room, other_room


def client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
    return client


def test_rest_snapshot(board_team):
    first, second, other, outsider, room, _ = board_team
    client = client_for(first)
    assert client.get(BOARD_URL).json() == {"snapshot": EMPTY}
    assert (
        client.put(BOARD_URL, {"snapshot": SNAPSHOT}, format="json").status_code == 200
    )
    peer = client_for(second)
    assert peer.get(BOARD_URL).json() == {"snapshot": SNAPSHOT}
    assert peer.put(BOARD_URL, {"snapshot": {}}, format="json").json() == {
        "snapshot": {}
    }
    assert client.get(BOARD_URL).json() == {"snapshot": {}}
    assert client_for(other).get(BOARD_URL).json() == {"snapshot": EMPTY}
    assert client_for(outsider).get(BOARD_URL).status_code == 403
    assert (
        client_for(outsider).put(BOARD_URL, {"snapshot": {}}, format="json").status_code
        == 403
    )
    assert APIClient().get(BOARD_URL).status_code == 401

    next_semester = Semester.objects.create(code="boards-next", name="Next", position=2)
    assert client.get(BOARD_URL, {"semester_id": next_semester.pk}).status_code == 403
    next_room = TeamSemester.objects.create(
        team=room.team, semester=next_semester, captain=first
    )
    TeamSemesterMember.objects.create(
        team_semester=next_room, user=first, semester=next_semester
    )
    assert client.get(BOARD_URL, {"semester_id": next_semester.pk}).json() == {
        "snapshot": EMPTY
    }

    for malformed in (b'{"snapshot":', b'{"snapshot":[]}', b"{}"):
        assert (
            client.put(
                BOARD_URL, malformed, content_type="application/json"
            ).status_code
            == 400
        )
    oversized = b'{"snapshot":{}}' + b" " * (8 * 1024 * 1024)
    assert (
        client.put(BOARD_URL, oversized, content_type="application/json").status_code
        == 413
    )
    assert client.get(BOARD_URL).json() == {"snapshot": {}}


@pytest.mark.django_db(transaction=True)
def test_websocket_room_and_rest_reconnect(board_team, settings):
    first, second, other, _, room, other_room = board_team
    settings.CHANNEL_LAYERS = {
        "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
    }
    # Build the OriginValidator with the test origin without reloading Django.
    websocket = application.application_mapping["websocket"].application
    socket_app = OriginValidator(websocket, [ORIGIN])
    tokens = [str(AccessToken.for_user(user)) for user in (first, second, other)]
    refresh = str(RefreshToken.for_user(first))

    def socket(team, token, origin=ORIGIN):
        return WebsocketCommunicator(
            socket_app,
            f"/ws/teams/{team.pk}/board/?token={token}",
            headers=[(b"origin", origin.encode())],
        )

    async def exchange():
        rejected = [
            socket(room, tokens[2]),
            socket(room, "invalid"),
            socket(room, refresh),
            socket(room, tokens[0], "https://untrusted.example.test"),
        ]
        for connection in rejected:
            assert not (await connection.connect())[0]
            await connection.disconnect()
        a, b, c = (
            socket(room, tokens[0]),
            socket(room, tokens[1]),
            socket(other_room, tokens[2]),
        )
        for connection in (a, b, c):
            assert (await connection.connect())[0]
            assert (await connection.receive_json_from())["snapshot"] == EMPTY
        try:
            diff = {
                "type": "diff",
                "clientId": "tab-a",
                "diff": {"added": {"shape:abc": STROKE}, "removed": {}, "updated": {}},
            }
            await a.send_json_to(diff)
            assert (await b.receive_json_from())["diff"]["updated"] == {
                "shape:abc": [None, STROKE]
            }
            assert await a.receive_nothing()
            assert await c.receive_nothing()
            await a.send_json_to(
                {"type": "snapshot", "clientId": "tab-a", "snapshot": SNAPSHOT}
            )
            await a.send_json_to({"type": "hello", "clientId": "tab-a"})
            assert await a.receive_json_from() == {
                "type": "snapshot",
                "clientId": "server",
                "snapshot": LIVE_SNAPSHOT,
            }
            assert await b.receive_nothing()
            await a.send_to(text_data=" " * (MAX_BOARD_MESSAGE + 1))
            assert await a.receive_output() == {"type": "websocket.close", "code": 1009}
            assert await b.receive_nothing()
        finally:
            for connection in (a, b, c):
                await connection.disconnect()

    async_to_sync(exchange)()
    client = client_for(first)
    assert client.get(BOARD_URL).json() == {"snapshot": LIVE_SNAPSHOT}
    stale_save = client.put(BOARD_URL, {"snapshot": SNAPSHOT}, format="json")
    assert stale_save.status_code == 200
    assert stale_save.json() == {"snapshot": LIVE_SNAPSHOT}

    async def reconnect():
        connection = socket(room, tokens[1])
        assert (await connection.connect())[0]
        expected = {"type": "snapshot", "clientId": "server", "snapshot": LIVE_SNAPSHOT}
        try:
            assert await connection.receive_json_from() == expected
            await connection.send_json_to({"type": "hello", "clientId": "tab-b"})
            assert await connection.receive_json_from() == expected
        finally:
            await connection.disconnect()

    async_to_sync(reconnect)()


import base64
import json


@pytest.mark.django_db(transaction=True)
def test_edit_ack_stroke_and_oversized_record_survive_reconnect(board_team, settings):
    first, second, _, _, room, _ = board_team
    settings.CHANNEL_LAYERS = {
        "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
    }
    websocket = application.application_mapping["websocket"].application
    socket_app = OriginValidator(websocket, [ORIGIN])

    def socket(user):
        return WebsocketCommunicator(
            socket_app,
            f"/ws/teams/{room.pk}/board/?token={AccessToken.for_user(user)}&sync=2",
            headers=[(b"origin", ORIGIN.encode())],
        )

    async def exercise():
        sender, peer = socket(first), socket(second)
        for connection in (sender, peer):
            assert (await connection.connect())[0]
            initial = await connection.receive_json_from()
            assert initial["protocol"] == 2 and initial["revision"] == 0

        async def edit(sequence, *, records=None, strokes=None):
            message = {
                "type": "edit",
                "clientId": "author",
                "sequence": sequence,
                "changes": {
                    "records": records or {},
                    "removed": [],
                    "strokes": strokes or {},
                },
            }
            await sender.send_json_to(message)

        try:
            await edit(1, records={"shape:abc": STROKE})
            assert await sender.receive_json_from() == {
                "type": "ack",
                "sequence": 1,
                "revision": 1,
            }
            assert (await peer.receive_json_from())["changes"]["records"] == {
                "shape:abc": STROKE
            }
            await edit(
                2,
                strokes={
                    "shape:abc": {"offset": 0, "points": [1, 2, 0.5], "done": True}
                },
            )
            retry = await sender.receive_json_from()
            assert retry["retry"] == 2 and retry["revision"] == 1
            await edit(
                3,
                strokes={
                    "shape:abc": {"offset": 3, "points": [1, 2, 0.5], "done": True}
                },
            )
            assert await sender.receive_json_from() == {
                "type": "ack",
                "sequence": 3,
                "revision": 2,
            }
            remote = await peer.receive_json_from()
            assert remote["revision"] == 2
            assert remote["changes"]["strokes"]["shape:abc"]["points"] == [1, 2, 0.5]

            asset = {"id": "asset:large", "src": "x" * (MAX_BOARD_MESSAGE + 1)}
            large = json.dumps(
                {
                    "type": "edit",
                    "clientId": "author",
                    "sequence": 4,
                    "changes": {
                        "records": {"asset:large": asset},
                        "removed": [],
                        "strokes": {},
                    },
                }
            ).encode()
            step = 64 * 1024
            for offset in range(0, len(large), step):
                data = large[offset : offset + step]
                await sender.send_json_to(
                    {
                        "type": "edit-chunk",
                        "clientId": "author",
                        "offset": offset,
                        "data": base64.b64encode(data).decode(),
                        "final": offset + len(data) == len(large),
                    }
                )
            assert await sender.receive_json_from() == {
                "type": "ack",
                "sequence": 4,
                "revision": 3,
            }
            assert await peer.receive_json_from() == {
                "type": "invalidate",
                "revision": 3,
            }
            await sender.disconnect()
            sender = socket(first)
            assert (await sender.connect())[0]
            restored = await sender.receive_json_from()
            assert restored["revision"] == 3
            records = restored["snapshot"]["document"]["store"]
            assert records["shape:abc"]["props"] == {
                "pts": [0, 0, 0.5, 1, 2, 0.5],
                "done": True,
            }
            assert records["asset:large"] == asset
        finally:
            await sender.disconnect()
            await peer.disconnect()

    async_to_sync(exercise)()


@pytest.fixture
def board_roles_case(board_team, institute, make_user):
    first, second, other, outsider, room, other_room = board_team
    semester = room.semester
    group = room.team.home_study_group
    direction = group.direction

    other_dept = Department.objects.create(name="Other Dept", short_name="OD")
    other_institute = Institute.objects.create(
        code="INST-OTHER", name="Other Institute", position=2, department=other_dept
    )
    other_group = StudyGroup.objects.create(
        name="Other Group",
        code="other-board-group",
        direction=direction,
        institute=other_institute,
    )

    direct_mentor = make_user(role_code="mentor", email="direct-mentor@example.test")
    group_mentor = make_user(role_code="mentor", email="group-mentor@example.test")
    legacy_mentor = make_user(role_code="mentor", email="legacy-mentor@example.test")
    other_mentor = make_user(role_code="mentor", email="other-mentor@example.test")

    validator = make_user(
        role_code="institute_validator",
        with_department=True,
        email="board-validator@example.test",
    )
    other_validator = make_user(
        role_code="institute_validator",
        with_department=False,
        email="board-other-validator@example.test",
    )
    other_validator.department = other_dept
    other_validator.save(update_fields=["department"])

    dept_validator = make_user(
        role_code="department_validator",
        with_department=True,
        email="board-dept-validator@example.test",
    )
    admin_user = make_user(role_code="admin", email="board-admin@example.test")
    cpds_user = make_user(role_code="cpds", email="board-cpds@example.test")

    room.mentors.add(direct_mentor)
    group.mentor = legacy_mentor
    group.save(update_fields=["mentor"])
    group_semester = StudyGroupSemester.objects.create(
        study_group=group, semester=semester
    )
    group_semester.mentors.add(group_mentor)

    # Команда с группой без StudyGroupSemester для проверки legacy StudyGroup.mentor
    legacy_group = StudyGroup.objects.create(
        name="Legacy Group",
        code="legacy-board-group",
        direction=direction,
        institute=institute,
        mentor=legacy_mentor,
    )
    legacy_captain = make_user(
        role_code="student", email="legacy-captain@example.test"
    )
    legacy_captain.study_group = legacy_group
    legacy_captain.save(update_fields=["study_group"])
    legacy_room = TeamSemester.objects.create(
        team=Team.objects.create(name="Legacy Team", home_study_group=legacy_group),
        semester=semester,
        captain=legacy_captain,
    )
    TeamSemesterMember.objects.create(
        team_semester=legacy_room, user=legacy_captain, semester=semester
    )

    # Смешанная команда без home_study_group и студент без study_group_id
    mixed_student = make_user(role_code="student", email="mixed-student@example.test")
    mixed_room = TeamSemester.objects.create(
        team=Team.objects.create(name="Mixed Team", home_study_group=None),
        semester=semester,
        captain=mixed_student,
    )
    mixed_room.mentors.add(direct_mentor)
    TeamSemesterMember.objects.create(
        team_semester=mixed_room,
        user=mixed_student,
        semester=semester,
        role=TeamSemesterMember.Role.LEADER,
    )

    return {
        "first": first,
        "second": second,
        "other": other,
        "outsider": outsider,
        "room": room,
        "other_room": other_room,
        "other_group": other_group,
        "group_semester": group_semester,
        "direct_mentor": direct_mentor,
        "group_mentor": group_mentor,
        "legacy_mentor": legacy_mentor,
        "other_mentor": other_mentor,
        "validator": validator,
        "other_validator": other_validator,
        "dept_validator": dept_validator,
        "admin": admin_user,
        "cpds": cpds_user,
        "legacy_room": legacy_room,
        "mixed_student": mixed_student,
        "mixed_room": mixed_room,
    }


@pytest.mark.django_db(transaction=True)
def test_websocket_mentor_and_workflow_role_access(board_roles_case, settings):
    settings.CHANNEL_LAYERS = {
        "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
    }
    websocket = application.application_mapping["websocket"].application
    socket_app = OriginValidator(websocket, [ORIGIN])

    room = board_roles_case["room"]
    legacy_room = board_roles_case["legacy_room"]
    mixed_room = board_roles_case["mixed_room"]
    first = board_roles_case["first"]
    second = board_roles_case["second"]
    direct_mentor = board_roles_case["direct_mentor"]
    group_mentor = board_roles_case["group_mentor"]
    legacy_mentor = board_roles_case["legacy_mentor"]

    def socket(team_id, user):
        return WebsocketCommunicator(
            socket_app,
            f"/ws/teams/{team_id}/board/?token={AccessToken.for_user(user)}&sync=2",
            headers=[(b"origin", ORIGIN.encode())],
        )

    async def verify_access_and_collaboration():
        # 1. Прямой наставник и наставник группы (из «Мои группы») подключаются и обмениваются правками со студентом
        student_conn = socket(room.pk, first)
        direct_conn = socket(room.pk, direct_mentor)
        group_conn = socket(room.pk, group_mentor)
        for conn in (student_conn, direct_conn, group_conn):
            assert (await conn.connect())[0]
            initial = await conn.receive_json_from()
            assert initial["protocol"] == 2 and initial["revision"] == 0

        try:
            await direct_conn.send_json_to(
                {
                    "type": "edit",
                    "clientId": "mentor-tab",
                    "sequence": 1,
                    "changes": {
                        "records": {"shape:abc": STROKE},
                        "removed": [],
                        "strokes": {},
                    },
                }
            )
            assert await direct_conn.receive_json_from() == {
                "type": "ack",
                "sequence": 1,
                "revision": 1,
            }
            student_msg = await student_conn.receive_json_from()
            assert student_msg["changes"]["records"] == {"shape:abc": STROKE}
            group_msg = await group_conn.receive_json_from()
            assert group_msg["changes"]["records"] == {"shape:abc": STROKE}

            updated_stroke = {
                **STROKE,
                "id": "shape:student",
            }
            await student_conn.send_json_to(
                {
                    "type": "edit",
                    "clientId": "student-tab",
                    "sequence": 2,
                    "changes": {
                        "records": {"shape:student": updated_stroke},
                        "removed": [],
                        "strokes": {},
                    },
                }
            )
            assert await student_conn.receive_json_from() == {
                "type": "ack",
                "sequence": 2,
                "revision": 2,
            }
            assert (await direct_conn.receive_json_from())["changes"]["records"] == {
                "shape:student": updated_stroke
            }
            assert (await group_conn.receive_json_from())["changes"]["records"] == {
                "shape:student": updated_stroke
            }
        finally:
            for conn in (student_conn, direct_conn, group_conn):
                await conn.disconnect()

        # 2. Остальные разрешённые роли для room
        for key in ("validator", "admin", "cpds"):
            conn = socket(room.pk, board_roles_case[key])
            assert (await conn.connect())[0], key
            snap = await conn.receive_json_from()
            assert snap["protocol"] == 2 and snap["revision"] == 2
            await conn.disconnect()

        # 3. Отказ посторонним ролям, legacy-наставнику при наличии StudyGroupSemester и несуществующей команде
        for key in (
            "legacy_mentor",
            "other_mentor",
            "other_validator",
            "dept_validator",
            "outsider",
            "other",
        ):
            conn = socket(room.pk, board_roles_case[key])
            assert not (await conn.connect())[0], key
            await conn.disconnect()

        missing_conn = socket(999999, first)
        assert not (await missing_conn.connect())[0]
        await missing_conn.disconnect()

        # 4. Исключённый участник теряет доступ к WebSocket
        await database_sync_to_async(room.members.filter(user=second).delete)()
        kicked_conn = socket(room.pk, second)
        assert not (await kicked_conn.connect())[0]
        await kicked_conn.disconnect()

        # 5. Legacy StudyGroup.mentor допускается, пока нет StudyGroupSemester, и теряет доступ после её создания
        legacy_conn = socket(legacy_room.pk, legacy_mentor)
        assert (await legacy_conn.connect())[0]
        await legacy_conn.disconnect()

        await database_sync_to_async(StudyGroupSemester.objects.create)(
            study_group=legacy_room.team.home_study_group,
            semester=legacy_room.semester,
        )
        legacy_denied = socket(legacy_room.pk, legacy_mentor)
        assert not (await legacy_denied.connect())[0]
        await legacy_denied.disconnect()

        # 6. Смешанная команда без home_study_group: студент без study_group и прямой наставник пускаются,
        # а institute_validator без назначения наставником — нет
        for allowed_user in (board_roles_case["mixed_student"], direct_mentor):
            conn = socket(mixed_room.pk, allowed_user)
            assert (await conn.connect())[0]
            await conn.disconnect()

        mixed_denied = socket(mixed_room.pk, board_roles_case["validator"])
        assert not (await mixed_denied.connect())[0]
        await mixed_denied.disconnect()

    async_to_sync(verify_access_and_collaboration)()


def test_rest_board_mentor_and_team_semester_access(board_roles_case):
    room = board_roles_case["room"]
    mixed_room = board_roles_case["mixed_room"]
    team_board_url = f"/api/teams/team-semesters/{room.pk}/board/"

    for key in ("first", "direct_mentor", "group_mentor", "validator", "admin", "cpds"):
        client = client_for(board_roles_case[key])
        assert client.get(team_board_url).status_code == 200, key
        assert (
            client.get(BOARD_URL, {"team_id": room.pk}).status_code == 200
        ), key
        assert (
            client.get(BOARD_URL, {"team_semester_id": room.pk}).status_code == 200
        ), key

    mentor_client = client_for(board_roles_case["group_mentor"])
    # Наставник без team_id/team_semester_id не получает чужую или случайную доску на /my-team/board/
    assert mentor_client.get(BOARD_URL).status_code == 403
    assert mentor_client.put(BOARD_URL, {"snapshot": SNAPSHOT}, format="json").status_code == 403

    # Наставник может загрузить и прочитать исходный snapshot через team-semesters/{id}/board/ и my-team/board/?team_id=
    put_resp = mentor_client.put(team_board_url, {"snapshot": SNAPSHOT}, format="json")
    assert put_resp.status_code == 200
    assert put_resp.json() == {"snapshot": SNAPSHOT}
    assert client_for(board_roles_case["first"]).get(BOARD_URL).json() == {
        "snapshot": SNAPSHOT
    }
    assert client_for(board_roles_case["direct_mentor"]).get(
        BOARD_URL, {"team_id": room.pk}
    ).json() == {"snapshot": SNAPSHOT}

    # Запрещённые роли получают 403
    for denied_key in (
        "legacy_mentor",
        "other_mentor",
        "other_validator",
        "dept_validator",
        "outsider",
        "other",
    ):
        denied_client = client_for(board_roles_case[denied_key])
        assert denied_client.get(team_board_url).status_code == 403, denied_key
        assert (
            denied_client.put(team_board_url, {"snapshot": {}}, format="json").status_code
            == 403
        ), denied_key
        assert (
            denied_client.get(BOARD_URL, {"team_id": room.pk}).status_code == 403
        ), denied_key

    # Несуществующая команда -> 404, невалидные или конфликтующие параметры -> 400
    assert mentor_client.get("/api/teams/team-semesters/999999/board/").status_code == 404
    assert mentor_client.get(BOARD_URL, {"team_id": "abc"}).status_code == 400
    assert (
        mentor_client.get(
            BOARD_URL, {"team_id": room.pk, "team_semester_id": room.pk + 1}
        ).status_code
        == 400
    )

    other_semester = Semester.objects.create(
        code="boards-mismatch", name="Mismatch", position=99
    )
    assert (
        mentor_client.get(
            team_board_url, {"semester_id": other_semester.pk}
        ).status_code
        == 400
    )

    # Студент смешанной команды без study_group_id работает и через /my-team/board/
    mixed_client = client_for(board_roles_case["mixed_student"])
    assert mixed_client.get(BOARD_URL).json() == {"snapshot": EMPTY}
    assert (
        mixed_client.put(BOARD_URL, {"snapshot": SNAPSHOT}, format="json").status_code
        == 200
    )
    assert client_for(board_roles_case["direct_mentor"]).get(
        f"/api/teams/team-semesters/{mixed_room.pk}/board/"
    ).json() == {"snapshot": SNAPSHOT}


def test_team_board_openapi_schema():
    schema = SchemaGenerator().get_schema(public=True)
    assert "/api/teams/my-team/board/" in schema["paths"]
    assert "/api/teams/team-semesters/{team_id}/board/" in schema["paths"]
