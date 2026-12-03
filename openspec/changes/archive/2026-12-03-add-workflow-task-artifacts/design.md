# Design

## Context

Модуль `workflow` построен по 4-слойной архитектуре (`domain/`, `repositories/`, `dto/`, `services/`) с тонкими DRF-контроллерами в `workflow/views.py`, DTO-ответами (`to_dict()`) и журналом событий `ProjectTaskEvent`. На продакшене файловое хранилище работает поверх S3 через Django Storage backend (`default_storage`), а локально и в тестах используется файловая система. Мотивация и внешнее поведение описаны в `proposal.md` и `specs/workflow-task-artifacts/spec.md`.

## Goals / Non-Goals

**Goals:**
- Добавить модель `ProjectTaskArtifact`, расширить `ProjectTaskEvent.Kind` типом `artifact_added` и сгенерировать миграцию БД.
- Обеспечить 100% S3-совместимую загрузку, хранение, компенсационную очистку при сбое и защищённую потоковую выдачу файлов через Django Storage API без использования локального `.path`.
- Реализовать `GET`/`POST .../artifacts/` и `GET .../artifacts/{artifact_id}/download/` в 4-слойной архитектуре с проверкой прав до записи файла в хранилище, валидацией форматов/размера и OpenAPI-документацией.

**Non-Goals:**
- Удаление или редактирование артефактов (`DELETE`/`PATCH`/`PUT` возвращают `405`).
- Сводные эндпоинты артефактов всей команды и последних загрузок дашборда (относятся к PD-29 и PD-30, но модель сразу хранит `file_size`, `original_name`, `mime_type` и `created_at` для них).
- Изменение формата `ProjectTaskDTO`.

## Decisions

1. **Модель `ProjectTaskArtifact` и S3-совместимое хранение (`workflow/models.py`):**
   - `ProjectTaskArtifact` хранит `task` (`ForeignKey(ProjectTask, CASCADE, related_name="artifacts")`), `author` (`ForeignKey(AUTH_USER_MODEL, PROTECT, related_name="+")`), `type` (`file` | `link`), `title` (`CharField(255)`), `external_url` (`URLField(2048, null=True, blank=True)`), `file` (`FileField(upload_to=task_artifact_upload_to, max_length=500, null=True, blank=True)`), `original_name` (`CharField(255, null=True, blank=True)`), `mime_type` (`CharField(255, null=True, blank=True)`), `file_size` (`PositiveBigIntegerField(null=True, blank=True)`), `created_at` (`DateTimeField(auto_now_add=True)`).
   - Сортировка по умолчанию `Meta.ordering = ["-id"]` и индекс `["task", "-id"]` (`workflow_task_artifact_order`) для быстрого чтения от новых к старым.
   - Функция `task_artifact_upload_to` формирует безопасный ключ `workflow/task_artifacts/ts_{team_semester_id}/task_{task_id}/{uuid4().hex}{ext}` без пользовательских символов и разделителей пути.
   - Нигде в коде не вызывается `artifact.file.path`: чтение идёт через `artifact.file.open("rb")`, а удаление при откате — через `storage.delete(saved_name)`.
   - *Альтернатива:* отдавать прямые ссылки `/media/...` или presigned S3 URL через `302 Redirect`. Отклонено: прямой `/media/` не проверяет JWT, а редирект на внешний S3-домен осложняет авторизованный `fetch` и CORS на клиенте.

2. **Права доступа и порядок проверок (`workflow/domain/task_access.py`, `workflow/services/task_artifact_service.py`):**
   - `can_view_project_task_artifacts` и `can_add_project_task_artifact` опираются на `can_view_project_task(user, task.team_semester)` (одинаково для обычных и обязательных карточек).
   - В `POST .../artifacts/` проверка существования задачи (`404`), прав доступа (`403`) и всех ограничений (`400`: `title`, `type`, взаимное исключение `url`/`file`, схема `http`/`https`, размер `0 < size <= 20 МБ`, белый список расширений) выполняется **до** сохранения файла в storage, чтобы неавторизованные или невалидные запросы не создавали объектов в S3.
   - Сохранение записи артефакта и запись события `artifact_added` выполняются внутри `@transaction.atomic`. Если запись события истории или сохранение в БД завершается исключением после загрузки файла в storage, сервис вызывает компенсационное `storage.delete(saved_name)` перед пробросом исключения.

3. **Единый маршрут добавления и защищённое скачивание (`workflow/views.py`, `workflow/serializers.py`, `workflow/urls.py`):**
   - `ProjectTaskArtifactListCreateView` (`GET`/`POST`, `pagination_class = None`, `parser_classes = [JSONParser, MultiPartParser, FormParser]`, `filter_backends: list[Any] = []`) принимает `type = "link"` (JSON или multipart) и `type = "file"` (multipart).
   - `ProjectTaskArtifactDownloadView` (`GET`) проверяет доступ к задаче и наличие файла, открывает поток через `artifact.file.open("rb")` и возвращает `FileResponse(..., as_attachment=not allow_inline, filename=original_name, content_type=mime_type)` с заголовком `X-Content-Type-Options: nosniff`.
   - `allow_inline` включается только при query-параметре `inline` равном `1`/`true` и расширении файла из безопасного подмножества (`pdf`, `png`, `jpg`, `jpeg`, `webp`, `gif`).
   - В `ProjectTaskArtifactDTO` для `file` в поле `url` формируется относительный путь через `reverse("workflow:task-artifact-download", args=[team_semester_id, task_id, artifact_id])`. Общая сериализация автора (`id`, `first_name`, `last_name`, `full_name`) переиспользуется между комментариями и артефактами.

4. **История карточки и OpenAPI (`workflow/domain/task_history.py`, `workflow/views.py`):**
   - В `ProjectTaskEvent.Kind` добавляется `ARTIFACT_ADDED = ("artifact_added", "Добавление артефакта")`.
   - `record_task_artifact_creation` записывает `actor = _person(actor)` и `changes = {"artifact": {"before": None, "after": {"id": artifact.pk, "title": artifact.title, "type": artifact.type, "url": url, "original_name": artifact.original_name}}}`.
   - В `workflow/views.py` обновляется `_PROJECT_TASK_EVENT_SCHEMA` (`choices` пополняется `"artifact_added"`), а для `POST .../artifacts/` в `@extend_schema` документируются оба медиатипа (`application/json` и `multipart/form-data`).

## Risks / Trade-offs

- **Стриминг файлов до 20 МБ через Gunicorn** → На текущем масштабе (учебные команды, лимит 20 МБ, 3 воркера Gunicorn, таймаут 120 с) потоковая отдача через `FileResponse` безопасна и полностью абстрагирует S3/локальное хранилище; при росте трафика позже можно добавить выдачу короткоживущего presigned URL отдельным изменением без смены модели.
- **Сбой при компенсационном `storage.delete(...)` на S3** → В `except`-ветке удаление из storage оборачивается аккуратно, чтобы ошибка очистки не скрывала исходное исключение транзакции.
- **Отсутствие проверки magic bytes (без `python-magic`)** → Проверка строится на белом списке расширений, `Content-Disposition: attachment` по умолчанию, `X-Content-Type-Options: nosniff` и исключении `svg`/`html`/исполняемых файлов, что защищает от браузерного XSS без новых системных зависимостей (libmagic).
