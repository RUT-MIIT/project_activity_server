"""Тесты для ProjectApplicationViewSet - проверка API endpoints."""

from django.contrib.auth import get_user_model
import pytest
from rest_framework.test import APIClient

from accounts.models import (
    ACTIVE_SEMESTER_SETTING_CODE,
    NEXT_SEMESTER_SETTING_CODE,
    Semester,
    Settings,
)
from showcase.models import ApplicationStatus, Institute, ProjectApplication

User = get_user_model()


@pytest.mark.django_db
class TestProjectApplicationViewSetSimple:
    """Тесты для упрощенного создания заявок (simple endpoint)."""

    def test_simple_create_sets_is_external_true(self, statuses):
        """POST /api/showcase/project-applications/simple/ устанавливает is_external=True и статус require_assignment."""
        client = APIClient()
        data = {
            "company": "Test Company",
            "title": "Test Project",
            "company_contacts": "Контакты представителя",
            "existing_solutions": "Описание существующих решений",
            "author_lastname": "Иванов",
            "author_firstname": "Иван",
            "author_email": "test@example.com",
            "author_phone": "+79990000000",
            "goal": "Длинная цель проекта, больше 50 символов для консультации",
            "problem_holder": "Носитель проблемы",
            "barrier": "Длинное описание барьера",
            "project_level": "L1",
        }

        response = client.post(
            "/api/showcase/project-applications/simple/", data, format="json"
        )

        assert response.status_code == 201
        assert response.data["is_external"] is True
        assert response.data["status"]["code"] == "require_assignment"

        # Проверяем в БД
        app_id = response.data["id"]
        app = ProjectApplication.objects.get(pk=app_id)
        assert app.is_external is True
        assert app.status.code == "require_assignment"

    def test_simple_create_returns_is_external_in_response(self, statuses):
        """POST /api/showcase/project-applications/simple/ возвращает is_external в ответе."""
        client = APIClient()
        data = {
            "company": "Test Company",
            "title": "Test Project",
            "company_contacts": "Контакты представителя",
            "existing_solutions": "Описание существующих решений",
            "author_lastname": "Иванов",
            "author_firstname": "Иван",
            "author_email": "test@example.com",
            "author_phone": "+79990000000",
            "goal": "Длинная цель проекта, больше 50 символов для консультации",
            "problem_holder": "Носитель проблемы",
            "barrier": "Длинное описание барьера",
            "project_level": "L1",
        }

        response = client.post(
            "/api/showcase/project-applications/simple/", data, format="json"
        )

        assert response.status_code == 201
        assert "is_external" in response.data
        assert response.data["is_external"] is True
        assert response.data["status"]["code"] == "require_assignment"

    def test_simple_create_adds_cpds_department(self, statuses):
        """POST /api/showcase/project-applications/simple/ добавляет причастное подразделение ЦПДС."""
        from accounts.models import Department

        # Создаем подразделение ЦПДС если его нет
        cpds_department, _ = Department.objects.get_or_create(
            short_name="ЦПДС", defaults={"name": "Центр проектного развития"}
        )

        client = APIClient()
        data = {
            "company": "Test Company",
            "title": "Test Project",
            "company_contacts": "Контакты представителя",
            "existing_solutions": "Описание существующих решений",
            "author_lastname": "Иванов",
            "author_firstname": "Иван",
            "author_email": "test@example.com",
            "author_phone": "+79990000000",
            "goal": "Длинная цель проекта, больше 50 символов для консультации",
            "problem_holder": "Носитель проблемы",
            "barrier": "Длинное описание барьера",
            "project_level": "L1",
        }

        response = client.post(
            "/api/showcase/project-applications/simple/", data, format="json"
        )

        assert response.status_code == 201

        # Проверяем в БД, что подразделение ЦПДС добавлено как причастное
        app_id = response.data["id"]
        app = ProjectApplication.objects.get(pk=app_id)

        from showcase.models import ApplicationInvolvedDepartment

        assert ApplicationInvolvedDepartment.objects.filter(
            application=app, department=cpds_department
        ).exists()


@pytest.mark.django_db
class TestProjectApplicationViewSetExternal:
    """Тесты для получения списка внешних заявок (external endpoint)."""

    def test_external_list_requires_authentication(self, statuses):
        """GET /api/showcase/project-applications/external/ требует авторизации."""
        client = APIClient()

        response = client.get("/api/showcase/project-applications/external/")

        assert response.status_code == 401  # Unauthorized

    def test_external_list_returns_only_external_applications(
        self, statuses, make_user
    ):
        """GET /api/showcase/project-applications/external/ возвращает только внешние заявки."""
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        # Создаём внешнюю заявку через репозиторий
        from showcase.dto.application import ProjectApplicationCreateDTO
        from showcase.services.application_service import ProjectApplicationService

        service = ProjectApplicationService()

        dto_external = ProjectApplicationCreateDTO(
            company="External Corp",
            title="External Project",
            company_contacts="Контакты представителя",
            existing_solutions="Описание существующих решений",
            author_lastname="Иванов",
            author_firstname="Иван",
            author_email="external@example.com",
            author_phone="+79990000000",
            goal="Длинная цель проекта, больше 50 символов для консультации",
            problem_holder="Носитель",
            barrier="Длинное описание барьера",
            target_institutes=[],
            project_level="L1",
        )
        app_external = service.submit_application(dto_external, user, is_external=True)

        # Создаём обычную заявку
        dto_internal = ProjectApplicationCreateDTO(
            company="Internal Corp",
            title="Internal Project",
            company_contacts="Контакты представителя",
            existing_solutions="Описание существующих решений",
            author_lastname="Петров",
            author_firstname="Пётр",
            author_email="internal@example.com",
            author_phone="+79990000001",
            goal="Длинная цель проекта, больше 50 символов для консультации",
            problem_holder="Носитель",
            barrier="Длинное описание барьера",
            target_institutes=[],
            project_level="L1",
        )
        app_internal = service.submit_application(dto_internal, user, is_external=False)

        # Получаем список внешних заявок
        response = client.get("/api/showcase/project-applications/external/")

        assert response.status_code == 200
        assert isinstance(
            response.data, (list, dict)
        )  # Может быть список или пагинированный ответ

        # Если пагинация включена, данные в response.data["results"]
        if isinstance(response.data, dict) and "results" in response.data:
            results = response.data["results"]
        else:
            results = response.data

        external_ids = {item["id"] for item in results}
        assert app_external.id in external_ids
        assert app_internal.id not in external_ids

        # Проверяем, что все заявки имеют is_external=True
        for item in results:
            assert item["is_external"] is True


@pytest.mark.django_db
class TestSemesterAssignViewSet:
    """Тесты для ручки массового назначения семестра."""

    def _create_application(self, service, user, company_suffix: str = ""):
        from showcase.dto.application import ProjectApplicationCreateDTO

        dto = ProjectApplicationCreateDTO(
            company=f"Company {company_suffix}",
            title=f"Project {company_suffix}",
            company_contacts="Контакты представителя",
            existing_solutions="Описание существующих решений",
            author_lastname="Иванов",
            author_firstname="Иван",
            author_email=f"test{company_suffix}@example.com",
            author_phone="+79990000000",
            goal="Длинная цель проекта, больше 50 символов для консультации",
            problem_holder="Носитель проблемы",
            barrier="Длинное описание барьера",
            target_institutes=[],
            project_level="L1",
        )
        return service.submit_application(dto, user, is_external=False)

    def test_assigns_only_without_semester(self, statuses, make_user):
        user = make_user(role_code="cpds", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        from showcase.services.application_service import ProjectApplicationService

        service = ProjectApplicationService()
        app_without_semester = self._create_application(service, user, "A")
        app_with_semester = self._create_application(service, user, "B")

        # Создаем семестры после заявок, чтобы авто-подстановка не сработала
        target_semester = Semester.objects.create(code="fall", name="Осень", position=1)
        other_semester = Semester.objects.create(
            code="spring", name="Весна", position=2
        )

        app_with_semester.semester = other_semester
        app_with_semester.save(update_fields=["semester"])

        response = client.post(
            f"/api/showcase/semesters/{target_semester.id}/assign-empty-applications/"
        )

        assert response.status_code == 204

        app_without_semester.refresh_from_db()
        app_with_semester.refresh_from_db()

        assert app_without_semester.semester_id == target_semester.id
        assert app_with_semester.semester_id == other_semester.id

    def test_forbidden_for_non_privileged(self, statuses, make_user):
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        target_semester = Semester.objects.create(code="fall", name="Осень", position=1)

        response = client.post(
            f"/api/showcase/semesters/{target_semester.id}/assign-empty-applications/"
        )

        assert response.status_code == 403

    def test_not_found_semester_returns_404(self, statuses, make_user):
        user = make_user(role_code="cpds", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        response = client.post("/api/showcase/semesters/999/assign-empty-applications/")

        assert response.status_code == 404

    def test_external_list_includes_is_external_field(self, statuses, make_user):
        """GET /api/showcase/project-applications/external/ включает поле is_external в ответе."""
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        # Создаём внешнюю заявку
        from showcase.dto.application import ProjectApplicationCreateDTO
        from showcase.services.application_service import ProjectApplicationService

        service = ProjectApplicationService()

        dto = ProjectApplicationCreateDTO(
            company="External Corp",
            title="External Project",
            company_contacts="Контакты представителя",
            existing_solutions="Описание существующих решений",
            author_lastname="Иванов",
            author_firstname="Иван",
            author_email="external@example.com",
            author_phone="+79990000000",
            goal="Длинная цель проекта, больше 50 символов для консультации",
            problem_holder="Носитель",
            barrier="Длинное описание барьера",
            target_institutes=[],
            project_level="L1",
        )
        service.submit_application(dto, user, is_external=True)

        # Получаем список внешних заявок
        response = client.get("/api/showcase/project-applications/external/")

        assert response.status_code == 200

        # Если пагинация включена, данные в response.data["results"]
        if isinstance(response.data, dict) and "results" in response.data:
            results = response.data["results"]
        else:
            results = response.data

        assert len(results) > 0
        assert "is_external" in results[0]
        assert results[0]["is_external"] is True


@pytest.mark.django_db
class TestProjectApplicationListSemesterFilter:
    """Фильтр ?semester_id= в GET-списке заявок."""

    @staticmethod
    def _list_results(response):
        if isinstance(response.data, dict) and "results" in response.data:
            return response.data["results"]
        return response.data

    def _create_app(self, user, semester):
        from showcase.dto.application import ProjectApplicationCreateDTO
        from showcase.services.application_service import ProjectApplicationService

        dto = ProjectApplicationCreateDTO(
            company="Test Company",
            title="Test Project",
            company_contacts="Контактные данные представителя",
            existing_solutions="Описание существующих решений",
            author_lastname="Иванов",
            author_firstname="Иван",
            author_email="list-filter@example.com",
            author_phone="+79990000000",
            goal="Длинная цель проекта, больше 50 символов для консультации",
            problem_holder="Носитель проблемы",
            barrier="Длинное описание барьера",
            target_institutes=[],
            project_level="L1",
            semester_id=semester.id,
        )
        return ProjectApplicationService().submit_application(dto, user)

    def test_list_filter_by_numeric_id(self, statuses, make_user):
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        sem_a = Semester.objects.create(code="a", name="A", position=1)
        sem_b = Semester.objects.create(code="b", name="B", position=2)
        self._create_app(user, sem_a)
        self._create_app(user, sem_b)

        response = client.get(
            f"/api/showcase/project-applications/?semester_id={sem_a.id}"
        )
        assert response.status_code == 200
        results = self._list_results(response)
        ids = {item["id"] for item in results}
        apps = ProjectApplication.objects.filter(author=user, semester=sem_a)
        assert ids == set(apps.values_list("id", flat=True))

    def test_list_filter_by_next(self, statuses, make_user):
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        sem_next = Semester.objects.create(code="next-one", name="Next", position=1)
        sem_other = Semester.objects.create(code="other", name="Other", position=2)
        Settings.objects.update_or_create(
            code=NEXT_SEMESTER_SETTING_CODE,
            defaults={"value": sem_next.code, "description": ""},
        )
        self._create_app(user, sem_next)
        self._create_app(user, sem_other)

        response = client.get("/api/showcase/project-applications/?semester_id=next")
        assert response.status_code == 200
        results = self._list_results(response)
        assert all(item["semester_id"] == sem_next.id for item in results)

    def test_list_filter_by_actual(self, statuses, make_user):
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        sem_actual = Semester.objects.create(code="act", name="Act", position=1)
        sem_other = Semester.objects.create(code="oth", name="Oth", position=2)
        Settings.objects.update_or_create(
            code=ACTIVE_SEMESTER_SETTING_CODE,
            defaults={"value": sem_actual.code, "description": ""},
        )
        self._create_app(user, sem_actual)
        self._create_app(user, sem_other)

        response = client.get("/api/showcase/project-applications/?semester_id=actual")
        assert response.status_code == 200
        results = self._list_results(response)
        assert all(item["semester_id"] == sem_actual.id for item in results)

    def test_list_invalid_semester_id_returns_400(self, statuses, make_user):
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        response = client.get("/api/showcase/project-applications/?semester_id=bad")
        assert response.status_code == 400


@pytest.mark.django_db
class TestProjectApplicationSemesterAutoAssign:
    """Автоподстановка семестра при создании заявки."""

    def _base_payload(self):
        return {
            "company": "Test Company",
            "title": "Test Project",
            "company_contacts": "Контактные данные представителя",
            "existing_solutions": "Описание существующих решений",
            "author_lastname": "Иванов",
            "author_firstname": "Иван",
            "author_email": "test@example.com",
            "author_phone": "+79990000000",
            "goal": "Длинная цель проекта, больше 50 символов для консультации",
            "problem_holder": "Носитель проблемы",
            "barrier": "Длинное описание барьера",
            "project_level": "L1",
        }

    def test_create_accepts_null_author_phone(self, statuses, make_user):
        """POST /api/showcase/project-applications/ принимает author_phone=null."""
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        payload = self._base_payload()
        payload["author_phone"] = None

        response = client.post(
            "/api/showcase/project-applications/", payload, format="json"
        )

        assert response.status_code == 201, response.data
        app = ProjectApplication.objects.get(pk=response.data["id"])
        assert app.author_phone == ""

    @pytest.mark.parametrize("phone", ["-", "Не указан", "12345"])
    def test_create_accepts_short_or_placeholder_author_phone(
        self, statuses, make_user, phone
    ):
        """POST /api/showcase/project-applications/ принимает короткий или заглушечный author_phone."""
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        payload = self._base_payload()
        payload["author_phone"] = phone

        response = client.post(
            "/api/showcase/project-applications/", payload, format="json"
        )

        assert response.status_code == 201, response.data
        app = ProjectApplication.objects.get(pk=response.data["id"])
        assert app.author_phone == phone

    @pytest.mark.parametrize("phone", ["Не указан", "-", ""])
    def test_patch_accepts_short_or_placeholder_author_phone(
        self, statuses, make_user, phone
    ):
        """PATCH /api/showcase/project-applications/{id}/ принимает короткий, пустой или заглушечный author_phone."""
        user = make_user(role_code="cpds", with_department=False)
        client = APIClient()
        client.force_authenticate(user=user)

        create_response = client.post(
            "/api/showcase/project-applications/", self._base_payload(), format="json"
        )
        assert create_response.status_code == 201, create_response.data
        app_id = create_response.data["id"]

        patch_response = client.patch(
            f"/api/showcase/project-applications/{app_id}/",
            {"author_phone": phone},
            format="json",
        )

        assert patch_response.status_code == 200, patch_response.data
        app = ProjectApplication.objects.get(pk=app_id)
        assert app.author_phone == phone

    def test_patch_rejects_author_phone_longer_than_max_length(
        self, statuses, make_user
    ):
        """PATCH отклоняет author_phone длиннее 20 символов."""
        user = make_user(role_code="cpds", with_department=False)
        client = APIClient()
        client.force_authenticate(user=user)

        create_response = client.post(
            "/api/showcase/project-applications/", self._base_payload(), format="json"
        )
        assert create_response.status_code == 201, create_response.data
        app_id = create_response.data["id"]

        patch_response = client.patch(
            f"/api/showcase/project-applications/{app_id}/",
            {"author_phone": "1" * 21},
            format="json",
        )

        assert patch_response.status_code == 400
        assert "author_phone" in patch_response.data["errors"]

    def test_author_phone_model_field_allows_blank(self):
        """Поле author_phone модели ProjectApplication допускает пустое значение (blank=True)."""
        assert ProjectApplication._meta.get_field("author_phone").blank is True

    @pytest.mark.parametrize(
        ("with_department", "department_field", "expected_department"),
        [
            (True, {}, "child"),
            (True, {"main_department_id": None}, "child"),
            (True, {"main_department_id": "parent"}, "parent"),
            (False, {}, None),
        ],
    )
    def test_sets_main_department_on_create(
        self,
        statuses,
        make_user,
        departments,
        with_department,
        department_field,
        expected_department,
    ):
        user = make_user(role_code="user", with_department=with_department)
        client = APIClient()
        client.force_authenticate(user=user)

        payload = {**self._base_payload(), **department_field}
        department_key = payload.get("main_department_id")
        if department_key is not None:
            payload["main_department_id"] = departments[department_key].id
        expected_id = (
            departments[expected_department].id if expected_department else None
        )

        response = client.post(
            "/api/showcase/project-applications/", payload, format="json"
        )

        assert response.status_code == 201, response.data
        assert response.data["main_department_id"] == expected_id
        app = ProjectApplication.objects.get(pk=response.data["id"])
        assert app.main_department_id == expected_id

    def test_sets_next_semester_from_settings_when_not_provided(
        self, statuses, make_user
    ):
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        Semester.objects.create(code="old", name="Old", position=1)
        target_semester = Semester.objects.create(
            code="latest", name="Latest", position=5
        )
        Semester.objects.create(code="other", name="Other", position=10)
        Settings.objects.update_or_create(
            code=NEXT_SEMESTER_SETTING_CODE,
            defaults={"value": target_semester.code, "description": ""},
        )

        response = client.post(
            "/api/showcase/project-applications/", self._base_payload(), format="json"
        )

        assert response.status_code == 201
        assert response.data["semester_id"] == target_semester.id

        app = ProjectApplication.objects.get(pk=response.data["id"])
        assert app.semester_id == target_semester.id

    def test_leaves_empty_if_next_semester_setting_missing(self, statuses, make_user):
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        Semester.objects.create(code="sem-1", name="Sem 1", position=1)
        Semester.objects.create(code="sem-2", name="Sem 2", position=2)

        response = client.post(
            "/api/showcase/project-applications/", self._base_payload(), format="json"
        )

        assert response.status_code == 201
        assert response.data["semester_id"] is None

        app = ProjectApplication.objects.get(pk=response.data["id"])
        assert app.semester_id is None

    def test_respects_explicit_semester_id(self, statuses, make_user):
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        explicit = Semester.objects.create(code="explicit", name="Explicit", position=2)
        Semester.objects.create(code="another", name="Another", position=5)
        Settings.objects.update_or_create(
            code=NEXT_SEMESTER_SETTING_CODE,
            defaults={"value": "another", "description": ""},
        )

        payload = self._base_payload()
        payload["semester_id"] = explicit.id

        response = client.post(
            "/api/showcase/project-applications/", payload, format="json"
        )

        assert response.status_code == 201
        assert response.data["semester_id"] == explicit.id

        app = ProjectApplication.objects.get(pk=response.data["id"])
        assert app.semester_id == explicit.id


@pytest.mark.django_db
class TestProjectApplicationViewSetTransferToInstitute:
    """Тесты для действия передачи заявки в институт по коду института."""

    def _create_external_app_require_assignment(self, user):
        from showcase.dto.application import ProjectApplicationCreateDTO
        from showcase.services.application_service import ProjectApplicationService

        service = ProjectApplicationService()
        dto = ProjectApplicationCreateDTO(
            company="External Corp",
            title="External Project",
            company_contacts="Контакты представителя",
            existing_solutions="Описание существующих решений",
            author_lastname="Иванов",
            author_firstname="Иван",
            author_email="external@example.com",
            author_phone="+79990000000",
            goal="Длинная цель проекта, больше 50 символов для консультации",
            problem_holder="Носитель",
            barrier="Длинное описание барьера",
            target_institutes=[],
            project_level="L1",
        )
        return service.submit_application(dto, user, is_external=True)

    def test_transfer_to_institute_success(self, statuses, make_user):
        """POST /api/showcase/project-applications/{id}/transfer_to_institute/ с корректным code."""
        user = make_user(role_code="cpds", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        # Внешняя заявка в статусе require_assignment
        app = self._create_external_app_require_assignment(user)
        assert app.status.code == "require_assignment"

        # Институт с привязанным подразделением
        department = user.department
        institute = Institute.objects.create(
            code="INST_TRANSFER",
            name="Институт передачи",
            position=1,
            is_active=True,
            department=department,
        )

        url = f"/api/showcase/project-applications/{app.id}/transfer_to_institute/"
        response = client.post(url, {"code": institute.code}, format="json")

        assert response.status_code == 200
        assert response.data["status"] == "await_institute"
        assert response.data["message"] == "Заявка передана в институт"
        assert "available_actions" in response.data

        app.refresh_from_db()
        assert app.status.code == "await_institute"

    def test_transfer_to_institute_missing_code(self, statuses, make_user):
        """Отсутствующий параметр code возвращает 400."""
        user = make_user(role_code="cpds", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        app = self._create_external_app_require_assignment(user)

        url = f"/api/showcase/project-applications/{app.id}/transfer_to_institute/"
        response = client.post(url, {}, format="json")

        assert response.status_code == 400
        assert "error" in response.data
        assert "code обязателен" in response.data["error"]

    def test_transfer_to_institute_invalid_code(self, statuses, make_user):
        """Несуществующий код института возвращает 400 от сервиса."""
        user = make_user(role_code="cpds", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        app = self._create_external_app_require_assignment(user)

        url = f"/api/showcase/project-applications/{app.id}/transfer_to_institute/"
        response = client.post(url, {"code": "UNKNOWN"}, format="json")

        assert response.status_code == 400
        assert (
            "Институт с кодом 'UNKNOWN' не найден или неактивен"
            in response.data["error"]
        )

    def test_transfer_to_institute_no_department_on_institute(
        self, statuses, make_user
    ):
        """Институт без связанного подразделения возвращает 400."""
        user = make_user(role_code="cpds", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        app = self._create_external_app_require_assignment(user)

        institute = Institute.objects.create(
            code="NO_DEPT",
            name="Институт без подразделения",
            position=1,
            is_active=True,
            department=None,
        )

        url = f"/api/showcase/project-applications/{app.id}/transfer_to_institute/"
        response = client.post(url, {"code": institute.code}, format="json")

        assert response.status_code == 400
        assert "не настроено связанное подразделение" in response.data["error"]

    def test_external_list_filters_by_status(self, statuses, make_user):
        """GET /api/showcase/project-applications/external/?status=... фильтрует внешние заявки по коду статуса."""
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        from showcase.dto.application import ProjectApplicationCreateDTO
        from showcase.models import ApplicationStatus
        from showcase.services.application_service import ProjectApplicationService

        service = ProjectApplicationService()

        # Создаём две внешние заявки
        dto1 = ProjectApplicationCreateDTO(
            company="External Corp 1",
            title="External Project 1",
            company_contacts="Контакты представителя",
            existing_solutions="Описание существующих решений",
            author_lastname="Иванов",
            author_firstname="Иван",
            author_email="ext1@example.com",
            author_phone="+79990000000",
            goal="Длинная цель проекта, больше 50 символов для консультации",
            problem_holder="Носитель",
            barrier="Длинное описание барьера",
            target_institutes=[],
            project_level="L1",
        )
        app1 = service.submit_application(dto1, user, is_external=True)

        dto2 = ProjectApplicationCreateDTO(
            company="External Corp 2",
            title="External Project 2",
            company_contacts="Контакты представителя",
            existing_solutions="Описание существующих решений",
            author_lastname="Петров",
            author_firstname="Пётр",
            author_email="ext2@example.com",
            author_phone="+79990000001",
            goal="Длинная цель проекта, больше 50 символов для консультации",
            problem_holder="Носитель",
            barrier="Длинное описание барьера",
            target_institutes=[],
            project_level="L1",
        )
        app2 = service.submit_application(dto2, user, is_external=True)

        # Меняем статус второй заявки на await_institute
        app2.status = ApplicationStatus.objects.get(code="await_institute")
        app2.save()

        # Фильтруем по статусу require_assignment
        response = client.get(
            "/api/showcase/project-applications/external/?status=require_assignment"
        )

        assert response.status_code == 200

        if isinstance(response.data, dict) and "results" in response.data:
            results = response.data["results"]
        else:
            results = response.data

        ids = {item["id"] for item in results}
        assert app1.id in ids
        assert app2.id not in ids

    def test_external_list_invalid_status_returns_400(self, statuses, make_user):
        """GET /api/showcase/project-applications/external/?status=... с несуществующим статусом возвращает 400."""
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        response = client.get(
            "/api/showcase/project-applications/external/?status=unknown_status"
        )

        assert response.status_code == 400
        assert "error" in response.data


@pytest.mark.django_db
class TestProjectApplicationViewSetIsExternalInResponses:
    """Тесты для проверки наличия поля is_external в ответах API."""

    def test_create_returns_is_external(self, statuses, make_user):
        """POST /api/showcase/project-applications/ возвращает is_external в ответе."""
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        data = {
            "company": "Test Company",
            "title": "Test Project",
            "company_contacts": "Контактные данные представителя",
            "existing_solutions": "Описание существующих решений",
            "author_lastname": "Иванов",
            "author_firstname": "Иван",
            "author_email": "test@example.com",
            "author_phone": "+79990000000",
            "goal": "Длинная цель проекта, больше 50 символов для консультации",
            "problem_holder": "Носитель проблемы",
            "barrier": "Длинное описание барьера",
            "project_level": "L1",
        }

        response = client.post(
            "/api/showcase/project-applications/", data, format="json"
        )

        assert response.status_code == 201
        assert "is_external" in response.data
        assert response.data["is_external"] is False  # Обычная заявка

    def test_retrieve_returns_is_external(self, statuses, make_user):
        """GET /api/showcase/project-applications/{id}/ возвращает is_external в ответе."""
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        # Создаём заявку
        from showcase.dto.application import ProjectApplicationCreateDTO
        from showcase.services.application_service import ProjectApplicationService

        service = ProjectApplicationService()

        dto = ProjectApplicationCreateDTO(
            company="Test Company",
            title="Test Project",
            company_contacts="Контактные данные представителя",
            existing_solutions="Описание существующих решений",
            author_lastname="Иванов",
            author_firstname="Иван",
            author_email="test@example.com",
            author_phone="+79990000000",
            goal="Длинная цель проекта, больше 50 символов для консультации",
            problem_holder="Носитель",
            barrier="Длинное описание барьера",
            target_institutes=[],
            project_level="L1",
        )
        app = service.submit_application(dto, user, is_external=False)

        # Получаем заявку
        response = client.get(f"/api/showcase/project-applications/{app.id}/")

        assert response.status_code == 200
        assert "is_external" in response.data
        assert response.data["is_external"] is False

    def test_list_returns_is_external(self, statuses, make_user):
        """GET /api/showcase/project-applications/ возвращает is_external в списке."""
        user = make_user(role_code="user", with_department=True)
        client = APIClient()
        client.force_authenticate(user=user)

        # Создаём заявку
        from showcase.dto.application import ProjectApplicationCreateDTO
        from showcase.services.application_service import ProjectApplicationService

        service = ProjectApplicationService()

        dto = ProjectApplicationCreateDTO(
            company="Test Company",
            title="Test Project",
            company_contacts="Контактные данные представителя",
            existing_solutions="Описание существующих решений",
            author_lastname="Иванов",
            author_firstname="Иван",
            author_email="test@example.com",
            author_phone="+79990000000",
            goal="Длинная цель проекта, больше 50 символов для консультации",
            problem_holder="Носитель",
            barrier="Длинное описание барьера",
            target_institutes=[],
            project_level="L1",
        )
        service.submit_application(dto, user, is_external=False)

        # Получаем список заявок
        response = client.get("/api/showcase/project-applications/")

        assert response.status_code == 200

        # Если пагинация включена, данные в response.data["results"]
        if isinstance(response.data, dict) and "results" in response.data:
            results = response.data["results"]
        else:
            results = response.data

        assert len(results) > 0
        assert "is_external" in results[0]
