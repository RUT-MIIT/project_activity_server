# Design

## Context

Модуль `workflow` использует 4-слойную архитектуру (`domain/`, `repositories/`, `dto/`, `services/`), тонкий слой контроллеров в `workflow/views.py`, ответы задач через `ProjectTaskDTO.to_dict()` и механизм атомарной фиксации истории `capture_task_update`. В модели `ProjectTask` уже есть связь `stage` (`ForeignKey(ProjectStage)`), а позиция внутри столбца не хранится. Мотивация изменений описана в `proposal.md`.

## Goals / Non-Goals

**Goals:**
- Добавить эндпоинт смены этапа карточки с соблюдением слоистой архитектуры `workflow`.
- Реализовать строгую доменную политику прав (`can_move_project_task`) и запрет перемещения обязательных задач.
- Переиспользовать `resolve_project_stage_set` и `capture_task_update` для валидации этапа и атомарной записи истории.

**Non-Goals:**
- Реализация редактирования остальных полей карточки (отдельная задача PD-21).
- Добавление сортировки/позиции карточек внутри столбца и миграций БД.
- Изменение правил доступа для создания (`PD-20`) и чтения (`PD-22`) карточек.

## Decisions

1. **Выделенный маршрут `PATCH /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/stage/`:**
   - Принимает `{"stage_id": <int>}` через лёгкий input-сериализатор `ProjectTaskMoveStageSerializer` (`TaskIdentifierField`), отдаёт `200 OK` с `ProjectTaskDTO.to_dict()`.
   - *Альтернатива:* общий `PATCH .../tasks/{task_id}/` или `POST .../move/`. Выбран выделенный `PATCH .../stage/`, чтобы не смешивать политику прав и ограничений перемещения с будущим редактированием полей из PD-21.

2. **Доменное правило доступа `can_move_project_task(user, task)` в `workflow/domain/task_access.py`:**
   - Проверяет одновременное выполнение двух условий:
     1) пользователь имеет актуальный доступ к задачам команды (`can_view_project_task(user, task.team_semester)` — отсекает исключённых участников/бывших авторов),
     2) пользователь является автором (`task.created_by_id == user.pk`) либо входит в `task.assignees`.
   - *Альтернатива:* проверять только авторство/исполнительство без статуса в команде или пускать всех участников команды/админов. Отклонены: первое даёт доступ исключённым участникам, второе противоречит требованию PD-24.

3. **Порядок проверок и статус для `is_required`:**
   - Внутри `ProjectTaskService.move_task_stage` под `@transaction.atomic` и `select_for_update()`:
     1) Поиск задачи по `(task_id, team_semester_id)` → `WorkflowNotFoundError` (`404`).
     2) Проверка `can_move_project_task` → `WorkflowPermissionError` (`403`).
     3) Проверка `task.is_required` → `WorkflowValidationError({"isRequired": "..."})` (`400`, чтобы не раскрывать свойства карточки неавторизованным/посторонним до `403`, и единообразно с доменными валидациями `workflow`/`teams`).
     4) Валидация `stage_id` через `resolve_project_stage_set` и `stage_exists_in_set` → `WorkflowValidationError({"stage_id": "..."})` (`400`).

4. **Идемпотентность и запись истории через `capture_task_update`:**
   - Если `task.stage_id == target_stage_id`, возвращаем `ProjectTaskDTO(task)` без изменений БД.
   - При смене этапа используем `capture_task_update(task.pk, actor=actor, task_repo=self.task_repo)` (который уже берет `select_for_update()`, сравнивает снимок `stage` до и после и откатывает всё в транзакции при сбое записи события). Примечание: чтобы избежать лишнего повторного запроса или сохранить единую транзакцию, блокировка `select_for_update()` и обновление выполняются в общей транзакции `move_task_stage`.

## Risks / Trade-offs

- **Параллельные изменения одной карточки (race condition между проверкой прав/этапа и `capture_task_update`)** → Блокировка строки `ProjectTask` с `select_for_update()` берётся в самом начале `move_task_stage` внутри `@transaction.atomic` (до проверки `assignees`, `is_required` и смены этапа), поэтому `capture_task_update` внутри той же транзакции работает над уже заблокированной строкой.
- **Проверка `assignees` для `can_move_project_task`** → В `WorkflowTaskRepository` используем `exists()` по `task.assignees` (или предзагрузку/проверку без лишних N+1) до изменения `stage_id`.
