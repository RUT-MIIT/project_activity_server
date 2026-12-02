# Proposal

## Why

PD-21 требует предоставить участникам и сотрудникам с доступом к команде API для редактирования существующих карточек задач на доске команды. Сейчас в `workflow` уже есть создание карточек (PD-20), чтение истории (PD-22) и перемещение между этапами (PD-24), но отсутствует эндпоинт для изменения полей, исполнителей, сфер деятельности, сроков и статуса карточки.

## What Changes

- Добавить маршрут `PATCH /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/` для частичного обновления карточки задачи (без поддержки `DELETE`, возвращая `405 Method Not Allowed`).
- Ввести доменное правило `can_edit_project_task`:
  - для обычной карточки (`isRequired = false`) — автор (`created_by`), текущие исполнители (`assignees`), капитан команды в семестре, `admin` и ЦПДС при активном доступе к задачам команды;
  - для обязательной карточки (`isRequired = true`) — дополнительно все участники команды в семестре (`members`).
- Ограничить редактирование обязательных карточек (`isRequired = true`) полями `assignee_ids` и `status_id`: при передаче хотя бы одного из них прочие поля игнорируются, а при передаче только запрещённых полей возвращается `400 Bad Request`.
- Игнорировать `stage_id` и служебные поля в теле `PATCH` (перенос этапов остаётся в `PATCH .../stage/` из PD-24).
- Проверять валидность дат, сфер деятельности, статуса, актуального состава исполнителей при передаче `assignee_ids` и правило «без исполнителей допустим только статус "Запланировано" (`1`)».
- Фиксировать изменения атомарно через `capture_task_update` и возвращать `200 OK` с `ProjectTaskDTO.to_dict()`.

## Capabilities

### New Capabilities
- `workflow-task-edit`: частичное редактирование карточки задачи команды с проверкой прав, ограничений обязательных задач, инвариантов статуса/исполнителей и записью истории изменений.

### Modified Capabilities

## Impact

- Затронутые модули `workflow`: `workflow/domain/task_access.py`, `workflow/task_access.py`, `workflow/dto/task.py`, `workflow/repositories/task_repository.py`, `workflow/services/task_service.py`, `workflow/serializers.py`, `workflow/views.py`, `workflow/urls.py`.
- Новые тесты и проверка OpenAPI-схемы (`tests/test_workflow_task_edit.py`).
- Модели БД и миграции не меняются.
