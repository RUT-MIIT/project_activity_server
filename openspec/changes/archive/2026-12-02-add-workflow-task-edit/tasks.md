# Tasks

## 1. Доступ, DTO и репозиторий задачи

- [x] 1.1 Добавить `can_edit_project_task` в `workflow/domain/task_access.py` (и реэкспорт в `workflow/task_access.py`) с проверкой `can_view_project_task`, прав автора/исполнителя/капитана/`admin`/ЦПДС для обычных карточек и участников команды для `isRequired = true`; покрыть тестами в `tests/test_workflow_task_edit.py`.
- [x] 1.2 Добавить `UpdateProjectTaskInputDTO` в `workflow/dto/task.py` с учётом `provided_fields` и методы чтения/обновления полей и M2M-связей в `workflow/repositories/task_repository.py`.

## 2. Сервис, сериализатор и API-маршрут

- [x] 2.1 Вынести общие проверки валидации в `ProjectTaskService` и реализовать `update_task` в `workflow/services/task_service.py` (проверки `404` -> `403` -> `isRequired` -> валидация полей/статусов/исполнителей -> атомарное обновление через `capture_task_update`), проверив все сценарии и откат транзакции в `tests/test_workflow_task_edit.py`.
- [x] 2.2 Добавить `ProjectTaskUpdateSerializer` в `workflow/serializers.py`, `ProjectTaskUpdateView` в `workflow/views.py` и маршрут `team-semesters/<int:team_semester_id>/tasks/<int:task_id>/` в `workflow/urls.py`, проверив `PATCH`, запрет `DELETE` (`405`) и схему OpenAPI в `tests/test_workflow_task_edit.py`.

## 3. Проверка регрессий

- [x] 3.1 Запустить набор тестов `workflow`, `ruff check` и `mypy workflow`, подтвердив прохождение 81 теста и отсутствие новых ошибок линтера и типов.
