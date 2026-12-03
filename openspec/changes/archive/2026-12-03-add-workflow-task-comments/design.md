# Design

## Context

Модуль `workflow` следует 4-слойной архитектуре (`domain/`, `repositories/`, `dto/`, `services/`), тонким контроллерам в `workflow/views.py`, DTO-сериализации (`to_dict()`) и атомарной фиксации истории в `ProjectTaskEvent`. Мотивация и внешнее поведение описаны в `proposal.md` и `specs/workflow-task-comments/spec.md`.

## Goals / Non-Goals

**Goals:**
- Реализовать модель `ProjectTaskComment`, расширение `ProjectTaskEvent.Kind` и миграцию БД.
- Построить CRUD-операции комментариев (`GET`, `POST`, `PATCH`, `DELETE`) в 4-слойной архитектуре с доменными правилами доступа, валидацией текста и атомарной записью события `comment_added`.
- Описать все маршруты и обновлённую модель событий истории в схеме OpenAPI (`drf-spectacular`).

**Non-Goals:**
- Изменение формата `ProjectTaskDTO` (добавление `comments_count` нарушит контракт существующих эндпоинтов задач и не входит в PD-23).
- Пагинация списка комментариев, мягкое удаление, модерация чужих комментариев администратором/ЦПДС или запись событий редактирования/удаления комментариев в историю карточки.

## Decisions

1. **Модель `ProjectTaskComment` и расширение `ProjectTaskEvent`:**
   - `ProjectTaskComment` хранит `task = ForeignKey(ProjectTask, on_delete=CASCADE, related_name="comments")`, `author = ForeignKey(AUTH_USER_MODEL, on_delete=PROTECT, related_name="+")`, `text = TextField()`, `created_at = DateTimeField(auto_now_add=True)`, `updated_at = DateTimeField(null=True, blank=True)`, `Meta.ordering = ["id"]` и индекс `["task", "id"]`.
   - *Альтернатива:* `auto_now=True` для `updated_at` + отдельный флаг `is_edited`. Отклонено, так как `updated_at = None` до первого реального изменения текста одновременно задаёт и признак `is_edited = updated_at is not None`, и точное время последнего редактирования без риска рассинхронизации.
   - В `ProjectTaskEvent` поле `kind` расширяется с `max_length=7` до `max_length=32`, добавляется `Kind.COMMENT_ADDED = ("comment_added", "Добавление комментария")`. В `workflow/domain/task_history.py` добавляется `record_task_comment_creation`, записывающий `actor = _person(actor)` и `changes = {"comment": {"before": None, "after": {"id": comment.pk, "text": comment.text}}}`.
   - *Альтернатива:* писать добавление комментария в существующий `kind = "updated"`. Отклонено, чтобы отделить события обсуждения от изменений полей карточки и явно отразить новый тип события в OpenAPI.

2. **Доступ и порядок проверок (`workflow/domain/task_access.py`):**
   - `can_view_project_task_comments` и `can_comment_project_task` опираются на `can_view_project_task(user, task.team_semester)` (участники и капитан команды, закреплённый наставник, ответственный от института своего института, `admin`, ЦПДС; без различия между обычными и `isRequired = true` карточками).
   - `can_edit_project_task_comment` и `can_delete_project_task_comment` возвращают `True` только при одновременном выполнении `can_view_project_task(user, comment.task.team_semester)` и `comment.author_id == user.pk`.
   - Порядок проверок в сервисе: `404` (совпадение `team_semester_id`, `task_id`, `comment_id`) → `403` (права доступа) → `400` (валидация входа).

3. **Валидация текста, идемпотентность и хронологический список:**
   - Входной сериализатор `ProjectTaskCommentWriteSerializer` проверяет `text = serializers.CharField(max_length=2000)` (DRF обрезает крайние пробелы и отклоняет пустые/пробельные строки). Сервис дополнительно нормализует `text = text.strip()` и валидирует `1 <= len(text) <= 2000` через `WorkflowValidationError({"text": ...})`.
   - При `PATCH`: строка комментария блокируется (`select_for_update`), и если очищенный текст равен текущему `comment.text`, сохранение и обновление `updated_at` не выполняются (идемпотентность).
   - Для `GET .../comments/` во view явно отключается глобальная пагинация DRF (`pagination_class = None`), выборка идёт с `select_related("author")` в порядке `order_by("id")`.

4. **Разделение модулей и DTO ответа:**
   - Создаются отдельные модули `workflow/dto/comment.py`, `workflow/repositories/comment_repository.py`, `workflow/services/task_comment_service.py`, чтобы не перегружать `task_service.py` и `task_repository.py`.
   - `ProjectTaskCommentDTO(comment, actor=user)` возвращает `id`, `task_id`, `text`, `author: {"id", "first_name", "last_name", "full_name"}` (с fallback `author.get_full_name() or f"Пользователь №{author.pk}"`), `created_at` и `updated_at` в `timezone.localtime(...).isoformat()` (или `None`), `is_edited`, `can_edit`, `can_delete`.
   - Во `workflow/views.py` добавляется OpenAPI-схема `_PROJECT_TASK_COMMENT_SCHEMA`, а `_PROJECT_TASK_EVENT_SCHEMA` дополняется значением `"comment_added"`.

## Risks / Trade-offs

- **Расширение `ProjectTaskEvent.kind` (`max_length` 7 → 32)** → Обычное `ALTER TABLE` расширение длины поля, полностью совместимое со всеми существующими записями; откат миграции безопасен только при отсутствии записей `comment_added`.
- **Отсутствие пагинации в `GET .../comments/`** → При разумном объёме комментариев к учебной задаче упрощает отображение на клиенте; при будущем росте объёма можно добавить опциональную пагинацию отдельным изменением.
- **Физическое удаление комментария после записи `comment_added` в журнал** → В `ProjectTaskEvent` сохраняется снимок `{id, text}` на момент публикации, как и для прочих снимков истории, что не нарушает целостность журнала при удалении комментария.
