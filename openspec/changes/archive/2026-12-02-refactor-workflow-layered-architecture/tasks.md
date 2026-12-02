# Tasks

## 1. Структура слоёв и доменные исключения

- [x] 1.1 Создать пакеты `workflow/domain/`, `workflow/repositories/`, `workflow/dto/`, `workflow/services/` с `__init__.py` и модуль `workflow/domain/exceptions.py` (`WorkflowNotFoundError`, `WorkflowPermissionError`, `WorkflowValidationError`), проверив импорт новых модулей через Python.

## 2. Репозитории (`workflow/repositories/`)

- [x] 2.1 Реализовать `workflow/repositories/reference_repository.py` (получение `ProjectStageSet` по id, проверка наличия этапа в наборе, проверка существования `TaskStatus` и `ActivityArea`, чтение настройки `DEFAULT_PROJECT_STAGE_SET_SETTING_CODE`), проверив тестами `tests/test_semester_stage_set_selection.py` и `tests/test_workflow_task_creation.py`.
- [x] 2.2 Реализовать `workflow/repositories/task_repository.py` (получение и блокировка `TeamSemester` и `ProjectTask`, проверка состава команды, создание `ProjectTask` с M2M `assignees`/`activity_areas`, выборка `ProjectTaskEvent` и создание событий истории), проверив тестами `tests/test_workflow_task_creation.py` и `tests/test_workflow_task_history.py`.

## 3. Доменный слой (`workflow/domain/`)

- [x] 3.1 Перенести логику выбора набора этапов и проверки прав доступа в `workflow/domain/stage_sets.py` и `workflow/domain/task_access.py`, оставив обратную совместимость реэкспортов в `workflow/stage_sets.py` и `workflow/task_access.py`, и прогнать `tests/test_semester_stage_set_selection.py` и `tests/test_workflow_task_creation.py`.
- [x] 3.2 Перенести расчёт snapshot/identity/diff и `capture_task_update` / `record_task_creation` в `workflow/domain/task_history.py` поверх `TaskRepository`, оставив реэкспорт в `workflow/task_history.py`, и прогнать `tests/test_workflow_task_history.py`.

## 4. DTO и сервисный слой (`workflow/dto/`, `workflow/services/`)

- [x] 4.1 Реализовать `workflow/dto/task.py` (`CreateProjectTaskInputDTO`, `ProjectTaskDTO.to_dict()`, `ProjectTaskEventDTO.to_dict()`) и проверить соответствие ключей JSON-ответа текущим контрактам (`isRequired`, `team_semester_id`, `assignee_ids`, `activity_area_ids`, поля события истории).
- [x] 4.2 Реализовать `workflow/services/task_service.py` (`create_task`) и `workflow/services/task_history_service.py` (`get_task_history_queryset`) с транзакционностью, бизнес-валидацией и доменными исключениями без импортов `rest_framework`, проверив отсутствие импортов DRF в `services/` и `domain/`.

## 5. Контроллеры и финальная проверка (`workflow/views.py`, `workflow/serializers.py`)

- [x] 5.1 Обновить `workflow/serializers.py` (оставить `TaskStatusSerializer`, `ActivityAreaSerializer` и лёгкий input-сериализатор `ProjectTaskCreateSerializer` без ORM/бизнес-логики, убрав `ModelSerializer` для задач и истории) и `workflow/views.py` (вызов сервисов, маппинг доменных исключений, выдача `DTO.to_dict()` в `ProjectTaskCreateView` и `ProjectTaskHistoryView` с `CursorPagination`).
- [x] 5.2 Запустить полный набор тестов `workflow` (`pytest tests/test_workflow_catalogs.py tests/test_workflow_project_stages.py tests/test_workflow_task_creation.py tests/test_workflow_task_history.py tests/test_semester_stage_set_selection.py`) и проверку генерации OpenAPI-схемы (`manage.py spectacular --validate` или эквивалентную проверку проекта).
