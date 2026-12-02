# Proposal

## Why

PD-24 позволяет участникам доски перемещать обычную карточку задачи между столбцами (этапами) через Drag-and-Drop на фронтенде. Сейчас в `workflow` есть создание и чтение истории карточки, но нет API для смены её этапа.

## What Changes

- Добавить маршрут `PATCH /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/stage/` для перемещения карточки в другой этап.
- Ввести строгую проверку прав на перемещение: перемещать карточку могут только автор (`created_by`) и назначенные исполнители (`assignees`) при наличии актуального доступа к задачам команды (`can_view_project_task`).
- Запретить перемещение обязательных карточек (`isRequired = true`) с возвратом `400 Bad Request`.
- Проверять принадлежность целевого `stage_id` действующему набору этапов команды; повторное перемещение в текущий этап обрабатывать идемпотентно (`200 OK` без лишней записи в историю).
- Записывать событие `updated` (с `before`/`after` этапа и автором) атомарно с обновлением карточки через `capture_task_update` и возвращать обновлённую карточку.

## Capabilities

### New Capabilities
- `workflow-task-stage-move`: перемещение обычной карточки задачи между этапами действующего набора команды с проверкой прав и фиксацией в истории изменений.

### Modified Capabilities

## Impact

- Затронутые модули `workflow`: `workflow/domain/task_access.py`, `workflow/repositories/task_repository.py`, `workflow/services/task_service.py`, `workflow/serializers.py`, `workflow/views.py`, `workflow/urls.py`, `workflow/task_access.py`.
- Новые тесты и проверка OpenAPI-схемы (`tests/test_workflow_task_stage_move.py`).
- Модели БД и миграции не меняются (позиция внутри столбца не вводится).
