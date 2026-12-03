# Tasks

## 1. Модель данных, права доступа и события истории

- [x] 1.1 Добавить модель `ProjectTaskComment` и расширить `ProjectTaskEvent` (`Kind.COMMENT_ADDED`, `max_length=32`) в `workflow/models.py`, сгенерировать и применить миграцию `workflow/migrations/`, подтвердив отсутствие расхождений командой `python manage.py makemigrations --check --dry-run`.
- [x] 1.2 Добавить доменные правила доступа к комментариям (`can_view_project_task_comments`, `can_comment_project_task`, `can_edit_project_task_comment`, `can_delete_project_task_comment`) в `workflow/domain/task_access.py` (и реэкспорты в `workflow/task_access.py`) и функцию `record_task_comment_creation` в `workflow/domain/task_history.py` (с реэкспортом в `workflow/task_history.py`), покрыв правила ролей, утрату доступа исключённым автором и снимок `comment_added` тестами в `tests/test_workflow_task_comments.py`.

## 2. Репозиторий, DTO и сервис комментариев

- [x] 2.1 Реализовать `WorkflowTaskCommentRepository` в `workflow/repositories/comment_repository.py` и `ProjectTaskCommentDTO` в `workflow/dto/comment.py` (формат `author`, ISO 8601 для `created_at`/`updated_at`, поля `is_edited`, `can_edit`, `can_delete`), проверив хронологическую сортировку и формат DTO в `tests/test_workflow_task_comments.py`.
- [x] 2.2 Реализовать `ProjectTaskCommentService` в `workflow/services/task_comment_service.py` (получение списка, добавление с обрезкой пробелов и лимитом 2000 символов, идемпотентное редактирование, физическое удаление, порядок проверок `404` → `403` → `400`, атомарная запись `comment_added` и откат при сбое), покрыв все бизнес-сценарии и откат транзакции в `tests/test_workflow_task_comments.py`.

## 3. Сериализатор, контроллеры, маршруты и OpenAPI

- [x] 3.1 Добавить `ProjectTaskCommentWriteSerializer` в `workflow/serializers.py`, контроллеры `ProjectTaskCommentListCreateView` (`GET`/`POST`, `pagination_class = None`) и `ProjectTaskCommentDetailView` (`PATCH`/`DELETE`), OpenAPI-схемы (`_PROJECT_TASK_COMMENT_SCHEMA`, обновление `_PROJECT_TASK_EVENT_SCHEMA`) в `workflow/views.py` и маршруты в `workflow/urls.py`, проверив все HTTP-статусы, валидацию и OpenAPI-схему в `tests/test_workflow_task_comments.py`.

## 4. Проверка интеграции и качества

- [x] 4.1 Запустить тесты `workflow` (`tests/test_workflow*`), `ruff check` и `mypy workflow`, подтвердив прохождение всех тестов, отсутствие регрессий (включая `GET .../history/`) и чистоту статического анализа.

## Workflow follow-up

- Выполнить архивирование изменения после завершения реализации и прохождения ревью.
