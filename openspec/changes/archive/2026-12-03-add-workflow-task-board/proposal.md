# Proposal

## Why

PD-18 требует реализовать API-запрос для получения исходных данных доски задач команды по этапам и механизм обязательных задач, которые администратор настраивает в Django Admin и которые автоматически появляются на доске команды при её первом открытии. При этом загрузка доски должна быть лёгкой и без проблем N+1 (без тяжёлого текста описаний и вложенных списков комментариев/артефактов/истории), а полные данные конкретной карточки должны подгружаться отдельно при клике по задаче.

## What Changes

- Добавить модель `RequiredProjectTaskTemplate` (привязка к этапу внутри конкретного набора этапов `stage_set` + `stage`, `title`, `description`, опциональные `start_date`, `due_date`, `activity_areas`, порядок `position`, флаг активности `is_active`) и зарегистрировать её в Django Admin с валидацией принадлежности этапа набору и проверкой дат.
- Расширить модель `ProjectTask`:
  - сделать `created_by` и `due_date` nullable (`null=True, blank=True`) для поддержки автоматически создаваемых обязательных задач (при сохранении обязательности `due_date` для ручного создания и редактирования обычных задач через API);
  - добавить ссылку `required_template` (`ForeignKey(RequiredProjectTaskTemplate, on_delete=SET_NULL, null=True, blank=True)`) с частичным `UniqueConstraint(fields=["team_semester", "required_template"], condition=Q(required_template__isnull=False))` для защиты от дублей при конкурентном открытии доски.
- Реализовать лёгкий маршрут получения доски задач команды:
  - `GET /api/workflow/team-semesters/{team_semester_id}/board/` — возвращает объект `{team_semester_id, stage_set, stages, out_of_set_tasks}`;
  - каждый этап в `stages` содержит `id`, `title`, `description`, `position`, `tasks`;
  - каждая карточка на доске содержит облегчённый набор полей (`id`, `stage_id`, `status_id`, `created_by_id`, `title`, `start_date`, `due_date`, `isRequired`, `assignee_ids`, `activity_area_ids`, `comments_count`, `artifacts_count`) без `description` и без N+1 запросов (фиксированное константное число SQL-запросов независимо от количества этапов и карточек).
- Добавить маршрут детального чтения карточки по клику:
  - `GET /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/` — возвращает полные данные задачи (`ProjectTaskDTO`, включая `description`).
- Реализовать идемпотентную автоматическую материализацию недостающих активных шаблонов обязательных задач для действующего набора этапов при открытии `GET .../board/`:
  - на «тёплой» доске (все активные шаблоны уже созданы) не выполняется ни одной операции записи и ни одной блокировки `FOR UPDATE`;
  - при наличии недостающих активных шаблонов они атомарно досоздаются под блокировкой `TeamSemester` пакетом (`bulk_create` + пакетная запись M2M `activity_areas`) с `is_required=True`, статусом «Запланировано» (`1`), `created_by=None` и без создания системного события `created` в истории карточки;
  - уже созданные обязательные задачи команды сохраняют снимок на момент создания и не перезаписываются при редактировании шаблона.
- Определить граничные случаи: `400 Bad Request`, если команда ещё не записана на проект; `200 OK` с `stage_set: null`, `stages: []` (и существующими задачами в `out_of_set_tasks`), если у команды не задан набор этапов; отображение всех статусов (включая «В архиве»); сортировка внутри каждого этапа — сначала обязательные по `(position, id)`, затем обычные по `id`.

## Capabilities

### New Capabilities
- `workflow-task-board`: шаблоны обязательных задач в админке, идемпотентная материализация при открытии доски, лёгкий эндпоинт доски `GET .../board/` без N+1 и детальное чтение карточки `GET .../tasks/{task_id}/`.

### Modified Capabilities
- `workflow-task-edit`: учёт nullable `due_date` и `created_by` в `ProjectTaskDTO`, истории и валидации обязательных карточек (для обычных задач `due_date` остаётся обязательным).

## Impact

- Затронутые модули `workflow`: `workflow/models.py`, новая миграция `workflow/migrations/`, `workflow/admin.py`, `workflow/domain/task_history.py`, `workflow/dto/task.py`, `workflow/dto/board.py`, `workflow/repositories/reference_repository.py`, `workflow/repositories/task_repository.py`, `workflow/repositories/board_repository.py`, `workflow/services/task_service.py`, `workflow/services/task_board_service.py`, `workflow/views.py`, `workflow/urls.py`.
- Обновление OpenAPI-схем (`drf-spectacular`) в `workflow/views.py`.
- Новые автотесты (`tests/test_workflow_task_board.py`), включая проверку прав, материализации, конкурентности, админки, OpenAPI и жёсткий контроль отсутствия N+1 через `django_assert_num_queries`.
