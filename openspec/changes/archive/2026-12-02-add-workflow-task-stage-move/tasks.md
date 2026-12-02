# Tasks

## 1. Доступ и репозиторий задачи

- [x] 1.1 Добавить `can_move_project_task` в `workflow/domain/task_access.py` (и реэкспорт в `workflow/task_access.py`) с проверкой `can_view_project_task` и принадлежности пользователя к `created_by` или `assignees`, проверив юнит-тестами права автора, исполнителя, постороннего участника, админа и исключённого участника в `tests/test_workflow_task_stage_move.py`.
- [x] 1.2 Добавить в `workflow/repositories/task_repository.py` методы получения задачи под `select_for_update()` по `(task_id, team_semester_id)` и обновления `stage_id`, проверив сохранение нового `stage_id` в `tests/test_workflow_task_stage_move.py`.

## 2. Сервис, сериализатор и API-маршрут

- [x] 2.1 Реализовать `ProjectTaskService.move_task_stage` в `workflow/services/task_service.py` (порядок проверок: `404` -> `403` -> `is_required` `400` -> валидация `stage_id` в действующем наборе этапов `400` -> идемпотентный возврат или атомарное обновление через `capture_task_update`), проверив запись события `updated` и откат при ошибке записи истории в `tests/test_workflow_task_stage_move.py`.
- [x] 2.2 Добавить `ProjectTaskMoveStageSerializer` в `workflow/serializers.py`, `ProjectTaskMoveStageView` в `workflow/views.py` и маршрут `team-semesters/<int:team_semester_id>/tasks/<int:task_id>/stage/` в `workflow/urls.py`, проверив `PATCH` (200, 400, 401, 403, 404), идемпотентность и OpenAPI-схему.

## 3. Проверка регрессий

- [x] 3.1 Запустить полный набор тестов `workflow` (`pytest --no-cov tests/test_workflow_*.py tests/test_semester_stage_set_selection.py`) и убедиться, что все тесты и OpenAPI-генерация проходят без ошибок.
