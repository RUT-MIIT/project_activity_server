# Proposal

## Why

В приложении `workflow` бизнес-логика, ORM-запросы, правила доступа, расчёт истории изменений и HTTP-обработка сейчас смешаны в плоских модулях (`views.py`, `serializers.py`, `stage_sets.py`, `task_access.py`, `task_history.py`). Это усложняет дальнейшее развитие модуля (редактирование, списки задач, канбан-операции) и расходится со слоистой архитектурой, принятой в остальных приложениях проекта (`teams`, `showcase`, `accounts`).

## What Changes

- Выделить в `workflow/` четыре слоя: `domain/`, `repositories/`, `dto/`, `services/` по аналогии с `teams/` и `showcase/`.
- Перенести все ORM-запросы задач, команд и справочников в `workflow/repositories/`.
- Вынести чистые бизнес-правила (проверка доступа, выбор набора этапов, расчёт diff/snapshot истории, доменные проверки создания задачи) в `workflow/domain/`.
- Ввести входные и выходные DTO в `workflow/dto/` с `to_dict()` для ответов задач и событий истории, отказавшись от `ModelSerializer` на выходе для этих эндпоинтов.
- Вынести оркестрацию сценариев создания задач и чтения истории в `workflow/services/`, изолировав `services/` и `domain/` от DRF-исключений через доменные исключения и маппинг в `workflow/views.py`.
- Сохранить `workflow/views.py` как место размещения контроллеров, оставить простые справочники (`TaskStatusListView`, `ActivityAreaListView`) на стандартном `ListAPIView` + `ModelSerializer`, и оставить лёгкий input-сериализатор для форматной валидации и `@extend_schema` в `ProjectTaskCreateView`.
- Сохранить обратную совместимость публичного HTTP API, форматов ошибок и существующих импортов в тестах (или обновить реэкспорты/тесты без изменения поведения).

## Capabilities

### New Capabilities

<!-- Pure internal refactor: no new externally observable capabilities. -->

### Modified Capabilities

<!-- Pure internal refactor: externally observable API behavior, permissions, and validation contracts remain unchanged (`skip_specs: true` in `.openspec.yaml`). -->

## Impact

- Затронутые модули: `workflow/views.py`, `workflow/serializers.py`, `workflow/stage_sets.py`, `workflow/task_access.py`, `workflow/task_history.py`, а также новые пакеты `workflow/domain/`, `workflow/repositories/`, `workflow/dto/`, `workflow/services/`.
- Зависимые тесты: `tests/test_workflow_task_creation.py`, `tests/test_workflow_task_history.py`, `tests/test_semester_stage_set_selection.py`, `tests/test_workflow_catalogs.py`, `tests/test_workflow_project_stages.py`.
- Внешние HTTP-эндпоинты (`workflow/urls.py`), модели БД и миграции не меняются.
