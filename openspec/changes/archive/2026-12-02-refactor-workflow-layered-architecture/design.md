# Design

## Context

Приложение `workflow` сейчас состоит из плоских модулей (`views.py`, `serializers.py`, `stage_sets.py`, `task_access.py`, `task_history.py`), где ORM-запросы, бизнес-валидации, проверки прав, расчёт истории и DRF-логика перемешаны. Внешние тесты напрямую импортируют `capture_task_update` из `workflow.task_history`, `resolve_project_stage_set` из `workflow.stage_sets`, `can_create_project_task` из `workflow.task_access` и `ProjectTaskHistoryPagination` из `workflow.views`. Мотивация изменений описана в `proposal.md`.

## Goals / Non-Goals

**Goals:**
- Выстроить в `workflow/` 4-слойную архитектуру (`domain/`, `repositories/`, `dto/`, `services/`) по стандарту `teams/` и `showcase/`.
- Изолировать `services/` и `domain/` от DRF (`rest_framework`) и HTTP-деталей.
- Перевести ответы задач и истории задач на `DTO.to_dict()`.
- Сохранить 100% обратную совместимость HTTP-контракта, форматов ошибок и существующих тестов.

**Non-Goals:**
- Изменение моделей БД, миграций, URL-маршрутов или прав доступа.
- Перенос контроллеров в `workflow/entities/` (контроллеры остаются в `workflow/views.py`).
- Перевод простых справочников (`TaskStatusListView`, `ActivityAreaListView`) с `ListAPIView` + `ModelSerializer` на сервисы/DTO.
- Добавление новой функциональности (редактирование/удаление/список задач) — только подготовка архитектуры под неё.

## Decisions

1. **Четыре слоя (`domain/`, `repositories/`, `dto/`, `services/`):**
   - `workflow/repositories/`:
     - `task_repository.py` — получение и блокировка (`select_for_update`) `TeamSemester` и `ProjectTask`, создание задачи с установкой M2M (`assignees`, `activity_areas`), выборка `ProjectTaskEvent`, запись событий истории.
     - `reference_repository.py` — проверка существования `TaskStatus`, `ActivityArea`, получение/проверка этапов в `ProjectStageSet`, чтение `DEFAULT_PROJECT_STAGE_SET_SETTING_CODE` из `Settings`.
   - `workflow/domain/`:
     - `exceptions.py` — доменные исключения (`WorkflowNotFoundError`, `WorkflowPermissionError`, `WorkflowValidationError` с поддержкой словаря ошибок по полям).
     - `task_access.py` — правила доступа к созданию/просмотру задач команды.
     - `stage_sets.py` — чистая логика приоритетного выбора `ProjectStageSet` и парсинга ID из настройки.
     - `task_history.py` — чистые функции построения snapshot/identity/diff и контекстный менеджер `capture_task_update` поверх репозитория/транзакции.
   - `workflow/dto/`:
     - `task.py` — `CreateProjectTaskInputDTO`, `ProjectTaskDTO` (с `to_dict()`), `ProjectTaskEventDTO` (с `to_dict()`).
   - `workflow/services/`:
     - `task_service.py` — оркестрация создания задачи (`transaction.atomic()`, блокировка `TeamSemester`, проверка прав, бизнес-валидации этапа/статуса/сфер/исполнителей, сохранение, запись события `CREATED`, возврат `ProjectTaskDTO`).
     - `task_history_service.py` — проверка доступа к задаче и выдача queryset событий истории через репозиторий.
   - *Альтернатива:* 3 слоя без `domain/`. Отклонена, так как в `teams/` и `showcase/` уже принята 4-слойная модель и в `workflow` уже есть выраженная доменная логика (доступ, этапы, diff истории).

2. **Контроллеры в `workflow/views.py`:**
   - Оставляем view-классы в `workflow/views.py` (в отличие от `teams/entities/`), так как эндпоинтов в `workflow` немного и текущие тесты ссылаются на `workflow.views`.

3. **Сериализаторы по образу `teams/entities/TeamLobby.py`:**
   - На выходе для `ProjectTaskCreateView` и `ProjectTaskHistoryView` `ModelSerializer` убираются — ответы формируются через `ProjectTaskDTO.to_dict()` и `ProjectTaskEventDTO.to_dict()`.
   - На входе в `ProjectTaskCreateView` остаётся лёгкий `ProjectTaskCreateInputSerializer` (бывший `ProjectTaskCreateSerializer`, очищенный от ORM-запросов и `create()`), который отвечает только за формат полей (`TaskDateField`, `TaskIdentifierField`, `max_length`, `ChoiceField`) и `@extend_schema`, после чего данные передаются в `CreateProjectTaskInputDTO`.
   - `TaskStatusListView` и `ActivityAreaListView` сохраняют стандартные `ListAPIView` + `TaskStatusSerializer` / `ActivityAreaSerializer`.

4. **Изоляция сервисов от DRF:**
   - `services/` и `domain/` не импортируют `rest_framework` и кидают `WorkflowNotFoundError`, `WorkflowPermissionError`, `WorkflowValidationError`.
   - `workflow/views.py` маппит доменные исключения в DRF `NotFound`, `PermissionDenied`, `ValidationError`, сохраняя точный формат JSON-ошибок (включая field-level ошибки при валидации).

5. **Курсорная пагинация в `ProjectTaskHistoryView`:**
   - `ProjectTaskHistoryView` переводится на `GenericAPIView` (или `APIView` с `ProjectTaskHistoryPagination`), где `TaskHistoryService.get_task_history_queryset(actor, team_semester_id, task_id)` проверяет существование задачи и права доступа, возвращая queryset событий, а `paginate_queryset` + `ProjectTaskEventDTO(event).to_dict()` формируют стандартный ответ `CursorPagination` (`next`, `previous`, `results`).

6. **Обратная совместимость импортов в тестах:**
   - В `workflow/stage_sets.py`, `workflow/task_access.py`, `workflow/task_history.py` оставляются тонкие реэкспорты публичных функций (`resolve_project_stage_set`, `can_create_project_task`, `can_view_project_task`, `record_task_creation`, `capture_task_update`) либо соответствующие тесты обновляются в рамках рефакторинга (предпочтительно сохранить реэкспорты на переходный период, чтобы не ломать существующие тесты).

## Risks / Trade-offs

- **Генерация OpenAPI-схемы (`drf-spectacular`)** → При удалении `ProjectTaskSerializer` и `ProjectTaskEventSerializer` может измениться/пропасть схема ответа в `@extend_schema`. Митигация: оставить/использовать лёгкие schema-описания или `inline_serializer` в `@extend_schema` только для документации, не используя их в runtime-сериализации.
- **Потеря блокировки `select_for_update` при переносе из view в сервис** → Митигация: явно перенести `transaction.atomic()` на методы `TaskService`, а `select_for_update()` — в методы `TaskRepository`.
- **Изменение формата ошибок валидации при переносе из `Serializer.validate()` в `TaskService`** → Митигация: передавать в `WorkflowValidationError(errors={...})` ровно те же ключи полей и тексты сообщений, а во `views.py` оборачивать их в `rest_framework.exceptions.ValidationError(exc.errors)`.
