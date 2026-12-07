# Tasks

## 1. Модель данных, миграция и Django Admin

- [x] 1.1 Добавить модель `RequiredProjectTaskTemplate` и обновить `ProjectTask` (`created_by` nullable, `due_date` nullable, `required_template` FK с `SET_NULL` и частичным `UniqueConstraint`, индекс `(team_semester, id)`) в `workflow/models.py`, сгенерировать и применить миграцию `workflow/migrations/`, подтвердив чистоту через `python manage.py makemigrations --check --dry-run`.
- [x] 1.2 Зарегистрировать `RequiredProjectTaskTemplate` в `workflow/admin.py` (фильтры по набору этапов, этапу и активности, поиск по названию, `filter_horizontal` для `activity_areas`, валидация принадлежности этапа набору и дат) и проверить сохранение и отклонение невалидных шаблонов тестами.
- [x] 1.3 Обновить `workflow/domain/task_history.py` (`build_task_snapshot` для `due_date = None`) и `workflow/dto/task.py` (`ProjectTaskDTO` для `due_date = None` и `created_by_id = None`), проверив редактирование обязательных задач без `due_date` и `created_by`.

## 2. Репозитории, DTO и сервисы доски и детальной карточки

- [x] 2.1 Реализовать `WorkflowBoardRepository` в `workflow/repositories/board_repository.py` (загрузка `TeamSemester` с `select_related`, этапов набора с `select_related`, активных шаблонов, облегчённых `ProjectTask` с `.only(...)` без `description`, пакетное создание обязательных задач и их M2M `activity_areas`, 4 пакетных запроса для `assignee_ids`, `activity_area_ids`, `comments_count`, `artifacts_count` без N+1).
- [x] 2.2 Реализовать DTO доски (`workflow/dto/board.py`: `ProjectBoardTaskDTO`, `ProjectBoardStageDTO`, `ProjectBoardDTO`) и сервис `ProjectTaskBoardService` (`workflow/services/task_board_service.py`) с проверкой прав, проверкой записи на проект, идемпотентной материализацией недостающих активных шаблонов, сортировкой карточек внутри этапов и выделением `out_of_set_tasks`.
- [x] 2.3 Добавить метод `ProjectTaskService.get_task(...)` в `workflow/services/task_service.py` (и при необходимости метод выборки в `WorkflowTaskRepository`) для детального чтения карточки по клику.

## 3. Контроллеры, маршруты и OpenAPI

- [x] 3.1 Добавить контроллер `ProjectTaskBoardView` (`GET /api/workflow/team-semesters/{team_semester_id}/board/`), расширить `ProjectTaskUpdateView` / `ProjectTaskDetailView` методом `GET` (`/api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/`), обновить OpenAPI-схемы (`_PROJECT_TASK_RESPONSE_SCHEMA` с nullable `created_by_id`/`due_date`, схемы доски) в `workflow/views.py` и маршруты в `workflow/urls.py`.

## 4. Тестирование, проверка N+1 и качество кода

- [x] 4.1 Написать комплексный набор тестов `tests/test_workflow_task_board.py`: права доступа всех ролей, команда без проекта (`400`) и без набора этапов (`200`), первичная и повторная материализация шаблонов, неизменяемость при правке/деактивации/удалении шаблона, сортировка и архивные задачи, `out_of_set_tasks`, детальный `GET` карточки, редактирование обязательной задачи без `due_date`, админка шаблонов, OpenAPI-схема и жёсткий тест отсутствия N+1 (`django_assert_num_queries` при разном количестве этапов, задач, исполнителей, сфер, комментариев и артефактов).
- [x] 4.2 Прогнать все тесты `workflow` (`pytest tests/test_workflow_*.py`), проверку миграций, `ruff check workflow/` и `mypy workflow/`, убедившись в отсутствии ошибок и регрессий.
