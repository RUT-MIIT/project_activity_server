# Proposal

## Why

PD-25 требует реализовать механизм прикрепления и получения артефактов карточки задачи (файлов, документов, изображений и внешних ссылок), чтобы участники команды, наставники и ответственные сотрудники могли хранить материалы по задачам внутри карточки и переиспользовать их в сводках артефактов команды (PD-29, PD-30). Сейчас в `workflow` уже реализованы карточки, их редактирование, перемещение, история и комментарии (PD-20–PD-24), но нет сущности артефактов и API для работы с ними.

## What Changes

- Добавить модель `ProjectTaskArtifact` (связь с `ProjectTask` и `author`, поля `title`, `type` (`file` | `link`), `external_url`, `file` поверх Django Storage API / S3-совместимого `FileField`, `original_name`, `mime_type`, `file_size`, `created_at`) и миграцию БД.
- Добавить маршруты работы с артефактами карточки задачи:
  - `GET /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/artifacts/` — плоский JSON-массив всех артефактов задачи без пагинации, отсортированный от новых к старым (`order_by("-id")`);
  - `POST /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/artifacts/` — добавление внешней ссылки (`type: "link"`, `title`, `url`) или загружаемого файла (`type: "file"`, `title`, `file`) от имени авторизованного пользователя (`201 Created`);
  - `GET /api/workflow/team-semesters/{team_semester_id}/tasks/{task_id}/artifacts/{artifact_id}/download/` — защищённая выдача файла через Django Storage API (`artifact.file.open("rb")` → `FileResponse` без использования `.path`, с `Content-Disposition: attachment` по умолчанию и опциональным `?inline=1` для безопасного просмотра PDF и растровых изображений).
- Запретить редактирование и удаление артефактов через API (`405 Method Not Allowed`).
- Ввести доменные правила доступа `can_view_project_task_artifacts` и `can_add_project_task_artifact` на основе `can_view_project_task` (участники и капитан команды в семестре, закреплённый наставник, ответственный от института своего института, `admin` и ЦПДС) для обычных и обязательных (`isRequired = true`) карточек.
- Обеспечить валидацию: обязательный `title` до 255 символов (с `strip()`), для `link` — `url` со схемой `http://`/`https://` до 2048 символов, для `file` — непустой файл до 20 МБ и белый список расширений (`pdf`, `doc`, `docx`, `xls`, `xlsx`, `ppt`, `pptx`, `odt`, `ods`, `odp`, `rtf`, `txt`, `md`, `csv`, `png`, `jpg`, `jpeg`, `webp`, `gif`, `zip`, `rar`, `7z`).
- Расширить `ProjectTaskEvent.Kind` типом `artifact_added` (`changes = {"artifact": {"before": null, "after": {"id", "title", "type", "url", "original_name"}}}`), фиксируя добавление каждого артефакта атомарно с очисткой загруженного файла из хранилища при сбое.

## Capabilities

### New Capabilities
- `workflow-task-artifacts`: добавление (файлы и внешние ссылки), чтение списка и защищённое скачивание артефактов карточки задачи с S3-совместимым хранением, проверкой прав, валидацией форматов/размера и фиксацией добавления в истории задачи.

### Modified Capabilities

## Impact

- Затронутые модули `workflow`: `workflow/models.py`, `workflow/constants.py`, новая миграция `workflow/migrations/`, `workflow/domain/task_access.py`, `workflow/task_access.py`, `workflow/domain/task_history.py`, `workflow/task_history.py`, `workflow/dto/artifact.py`, `workflow/repositories/artifact_repository.py`, `workflow/services/task_artifact_service.py`, `workflow/serializers.py`, `workflow/views.py`, `workflow/urls.py`.
- Расширение `ProjectTaskEvent.Kind` (`artifact_added`) и OpenAPI-схемы (`drf-spectacular`) в `workflow/views.py`.
- Новые автотесты (`tests/test_workflow_task_artifacts.py`) с проверкой локального и S3-совместимого storage-поведения, отката транзакции и OpenAPI-схемы.
