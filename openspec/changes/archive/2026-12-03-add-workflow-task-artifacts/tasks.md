# Tasks

## 1. Модель данных, константы, права доступа и история

- [x] 1.1 Добавить константы артефактов (лимит 20 МБ, белые списки расширений для загрузки и inline-предпросмотра) в `workflow/constants.py`, модель `ProjectTaskArtifact` с `task_artifact_upload_to` и `ProjectTaskEvent.Kind.ARTIFACT_ADDED` в `workflow/models.py`, сгенерировать и применить миграцию `workflow/migrations/`, подтвердив отсутствие расхождений командой `python manage.py makemigrations --check --dry-run`.
- [x] 1.2 Добавить доменные правила `can_view_project_task_artifacts` и `can_add_project_task_artifact` в `workflow/domain/task_access.py` (и реэкспорты в `workflow/task_access.py`) и функции `build_artifact_addition_changes`, `record_task_artifact_creation` в `workflow/domain/task_history.py` (с реэкспортами в `workflow/task_history.py`), покрыв права ролей, утрату доступа и снимок `artifact_added` тестами в `tests/test_workflow_task_artifacts.py`.

## 2. Репозиторий, DTO и сервис артефактов

- [x] 2.1 Реализовать `WorkflowTaskArtifactRepository` в `workflow/repositories/artifact_repository.py` и `ProjectTaskArtifactDTO` в `workflow/dto/artifact.py` (с переиспользованием сериализации автора, относительным URL скачивания для `file` и полями `original_name`, `mime_type`, `size`), проверив сортировку от новых к старым и контракт DTO в `tests/test_workflow_task_artifacts.py`.
- [x] 2.2 Реализовать `ProjectTaskArtifactService` в `workflow/services/task_artifact_service.py` (получение списка, добавление `link` и `file` с проверкой прав до записи в storage, валидацией `title`/`url`/размера/расширения, атомарной записью `artifact_added`, компенсационным `storage.delete(...)` при сбое и S3-совместимым открытием потока файла для скачивания/inline без `.path`), покрыв все сценарии, имитацию S3-storage (без `.path`) и откат транзакции в `tests/test_workflow_task_artifacts.py`.

## 3. Сериализатор, контроллеры, маршруты и OpenAPI

- [x] 3.1 Добавить `ProjectTaskArtifactCreateSerializer` в `workflow/serializers.py`, контроллеры `ProjectTaskArtifactListCreateView` (`GET`/`POST`, `pagination_class = None`, JSON + multipart) и `ProjectTaskArtifactDownloadView` (`GET` → `FileResponse` + `X-Content-Type-Options: nosniff` + опциональный `?inline=1`), OpenAPI-схемы (`_PROJECT_TASK_ARTIFACT_SCHEMA`, схемы запросов и `artifact_added` в `_PROJECT_TASK_EVENT_SCHEMA`) в `workflow/views.py` и маршруты в `workflow/urls.py`, проверив все HTTP-коды (`200`, `201`, `400`, `401`, `403`, `404`, `405`) и схему OpenAPI в `tests/test_workflow_task_artifacts.py`.

## 4. Проверка интеграции и качества

- [x] 4.1 Запустить набор тестов `workflow` (`tests/test_workflow_*.py`), `ruff check workflow/` и `mypy workflow/`, подтвердив прохождение всех тестов, отсутствие регрессий (включая `GET .../history/`) и отсутствие новых ошибок линтера и типов.

## Workflow follow-up

- Выполнить архивирование изменения после завершения реализации и прохождения ревью.
