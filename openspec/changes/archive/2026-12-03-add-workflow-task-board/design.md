# Design

## Context

Приложение `workflow` уже придерживается слоистой архитектуры (`models` → `repositories` → `domain` → `services` → `dto` → `views`). Уже реализованы этапы и наборы этапов (`ProjectStage`, `ProjectStageSet`, `ProjectStageSetItem`, `resolve_project_stage_set`), карточки задач (`ProjectTask`), их редактирование, смена этапа, история, комментарии и артефакты. Для PD-18 нужно добавить шаблоны обязательных задач, быструю загрузку доски без N+1 и детальный `GET` карточки.

## Goals / Non-Goals

**Goals:**
- Настройка шаблонов обязательных задач администратором в Django Admin с привязкой к этапу внутри `ProjectStageSet`.
- Идемпотентная и потокобезопасная материализация обязательных задач при открытии доски без лишних записей/блокировок на «тёплой» доске.
- Лёгкий `GET .../board/` без `description`, с `comments_count`/`artifacts_count`, константным числом SQL-запросов (O(1), без N+1) и защитой от потери карточек при смене набора (`out_of_set_tasks`).
- Детальный `GET .../tasks/{task_id}/` для догрузки полного описания при клике.

**Non-Goals:**
- Изменение расчёта прогресса на сервере (прогресс считается на Frontend из данных доски).
- Подзадачи (`PD-26`) и дашборд (`PD-27`).
- Автоматическая перезапись уже созданных обязательных задач команды при редактировании шаблона в админке.

## Decisions

- **Модель `RequiredProjectTaskTemplate`**:
  - Связь с `stage_set = ForeignKey(ProjectStageSet, on_delete=CASCADE)` и `stage = ForeignKey(ProjectStage, on_delete=PROTECT)` вместо FK на `ProjectStageSetItem`, потому что `ProjectStageSetItemFormSet.release_occupied_slots()` в `workflow/admin.py` может пересоздавать строки при смене этапа в inline. Валидация `clean()` гарантирует, что `(stage_set, stage)` входит в `ProjectStageSetItem` и что при наличии обеих дат `due_date >= start_date`.
  - Поля: `title` (`CharField(255)`), `description` (`TextField`), `start_date` (`DateField`, null/blank), `due_date` (`DateField`, null/blank), `activity_areas` (`ManyToManyField(ActivityArea, blank=True)`), `position` (`PositiveIntegerField(default=1, MinValueValidator(1))`), `is_active` (`BooleanField(default=True)`).
  - Индекс `(stage_set, is_active, position, id)` для быстрой выборки активных шаблонов набора.

- **Расширение `ProjectTask`**:
  - `created_by` → `null=True, blank=True` (автосозданные обязательные задачи не получают ложного автора-пользователя; `task.created_by_id == user.pk` корректно возвращает `False` для `None`).
  - `due_date` → `null=True, blank=True` (ручные `POST`/`PATCH` через сериализаторы по-прежнему требуют непустую дату для обычных задач; `build_task_snapshot` и `ProjectTaskDTO` безопасно сериализуют `None`).
  - `required_template = ForeignKey(RequiredProjectTaskTemplate, on_delete=SET_NULL, null=True, blank=True, related_name="created_tasks")` с частичным `UniqueConstraint(fields=["team_semester", "required_template"], condition=Q(required_template__isnull=False), name="workflow_unique_team_required_template")`.
  - Композитный индекс `(team_semester, id)` для быстрой выборки задач команды.

- **Быстрый путь чтения доски без N+1 (O(1) запросов)**:
  1. Один запрос `TeamSemester.objects.select_related("team__home_study_group", "project_stage_set", "semester__default_project_stage_set")` для исключения лишних запросов при проверке доступа (`can_view_project_task`) и определении набора (`resolve_project_stage_set`).
  2. Проверка прав и `project_application_id is not None`.
  3. Загрузка `ProjectStageSetItem` с `select_related("stage")` в порядке `position`.
  4. Лёгкая выборка ID активных шаблонов для `(stage_set, stage_id__in=stage_ids)`.
  5. Выборка карточек команды через `.only("id", "stage_id", "status_id", "created_by_id", "title", "start_date", "due_date", "is_required", "required_template_id", "required_template__position").select_related("required_template")` — поле `description` даже не читается из БД.
  6. Сравнение `active_template_ids - existing_template_ids` в памяти. Если разница пуста («тёплая» доска) — никаких транзакций, блокировок и записей. Если есть недостающие — `transaction.atomic()` + `TeamSemester.objects.select_for_update()`, повторная проверка, пакетное `ProjectTask.objects.bulk_create(...)` и пакетная вставка связей `ProjectTask.activity_areas.through.objects.bulk_create(...)` (с безопасной обработкой `IntegrityError`/повторного чтения), затем повторное чтение карточек.
  7. Если на доске есть задачи, выполняем ровно 4 лёгких пакетных запроса без декартова произведения и без загрузки полных строк `User`/`ActivityArea`:
     - `ProjectTask.assignees.through.objects.filter(projecttask_id__in=task_ids).order_by("projecttask_id", "user_id").values_list("projecttask_id", "user_id")`
     - `ProjectTask.activity_areas.through.objects.filter(projecttask_id__in=task_ids).order_by("projecttask_id", "activityarea_id").values_list("projecttask_id", "activityarea_id")`
     - `ProjectTaskComment.objects.filter(task_id__in=task_ids).values("task_id").annotate(count=Count("id"))`
     - `ProjectTaskArtifact.objects.filter(task_id__in=task_ids).values("task_id").annotate(count=Count("id"))`

- **Сортировка и группировка в Python**:
  - Внутри каждого этапа (и в `out_of_set_tasks`) задачи сортируются ключом `(0 if task.is_required else 1, template_position_or_inf, task.pk)`.
  - Такой порядок гарантирует обязательные задачи сверху в порядке `position` шаблона, а далее обычные по `id`.

- **Детальный `GET .../tasks/{task_id}/`**:
  - Добавляем метод `get` в существующий контроллер задачи (`ProjectTaskUpdateView` — расширяем до `ProjectTaskDetailView`, оставляя алиас `ProjectTaskUpdateView` для обратной совместимости импортов) и метод `ProjectTaskService.get_task(...)` с проверкой `can_view_project_task` и `prefetch_related` (или прямой выборкой ID связей) для минимизации запросов.

## Risks / Trade-offs

- **Параллельное первое открытие доски двумя участниками команды**: решается через `select_for_update()` по строке `TeamSemester` внутри `transaction.atomic()` + повторную проверку существующих `required_template_id` и `UniqueConstraint` в БД. На SQLite (в тестах) `select_for_update` является no-op, но уникальное ограничение на уровне БД остаётся гарантией инварианта.
- **Обновление статуса обязательной задачи без `due_date`**: в `ProjectTaskService._validate_task_update` даты валидируются только когда `start_date` или `due_date` входят в `effective_fields`, а для обязательной задачи `effective_fields` ограничены `{"status_id", "assignee_ids"}`. В `build_task_snapshot` нужно аккуратно обрабатывать `task.due_date is None`, чтобы смена статуса/исполнителей обязательной задачи без срока не падала на `.isoformat()`.
