# Proposal

## Why

PD-23 требует реализовать механизм комментирования карточек задач на доске команды, чтобы участники проектной деятельности могли обсуждать выполнение задач и обмениваться информацией непосредственно внутри карточки. Сейчас в модуле `workflow` уже реализованы создание, редактирование, перемещение и журнал истории карточки (PD-20, PD-21, PD-22, PD-24), но нет сущности комментариев и API для работы с ними.

## What Changes

- Добавить модель `ProjectTaskComment` (связь с `ProjectTask` и `author`, поля `text`, `created_at`, `updated_at`) и миграцию БД.
- Добавить маршруты работы с комментариями карточки задачи:
  - `GET /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/comments/` — получение списка комментариев задачи в хронологическом порядке (от старых к новым, плоским массивом без пагинации);
  - `POST /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/comments/` — добавление нового комментария от имени авторизованного пользователя;
  - `PATCH /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/comments/{comment_id}/` — редактирование собственного комментария;
  - `DELETE /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/comments/{comment_id}/` — физическое удаление собственного комментария (`204 No Content`).
- Ввести доменные правила доступа для комментариев:
  - чтение и добавление доступны всем пользователям с правом `can_view_project_task` (участникам и капитану команды в семестре, закреплённому наставнику, ответственному от института своего института, `admin` и ЦПДС), для обычных и обязательных карточек;
  - редактирование и удаление доступны строго только автору комментария при сохранении активного права `can_view_project_task` (исключённый автор и остальные роли, включая `admin`/ЦПДС/капитана, получают `403`).
- Обеспечить валидацию текста комментария (обрезка крайних пробелов, запрет пустых/пробельных строк, ограничение до 2000 символов), идемпотентность `PATCH` при том же тексте и возврат `updated_at` / `is_edited`, `author` (`id`, `first_name`, `last_name`, `full_name`) и флагов `can_edit` / `can_delete`.
- Расширить `ProjectTaskEvent` и `GET .../history/` новым типом события `comment_added` (`changes = {"comment": {"before": null, "after": {"id": ..., "text": ...}}}`), чтобы добавление комментария атомарно фиксировалось в журнале карточки (редактирование и удаление комментария в историю не записываются).

## Capabilities

### New Capabilities
- `workflow-task-comments`: создание, чтение в хронологическом порядке, редактирование и удаление комментариев к карточке задачи с проверкой прав доступа, валидацией текста и фиксацией добавления комментария в истории задачи.

### Modified Capabilities

## Impact

- Затронутые модули `workflow`: `workflow/models.py`, новая миграция `workflow/migrations/`, `workflow/domain/task_access.py`, `workflow/task_access.py`, `workflow/domain/task_history.py`, `workflow/task_history.py`, `workflow/dto/task.py` (или `workflow/dto/comment.py`), `workflow/repositories/task_repository.py` (или `comment_repository.py`), `workflow/services/task_comment_service.py`, `workflow/serializers.py`, `workflow/views.py`, `workflow/urls.py`.
- Расширение `ProjectTaskEvent.Kind` (миграция длины поля `kind`) и OpenAPI-схемы в `workflow/views.py`.
- Новые автотесты и проверка OpenAPI-схемы (`tests/test_workflow_task_comments.py`).
