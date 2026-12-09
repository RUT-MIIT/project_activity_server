import posixpath
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from workflow.constants import SUBTASK_TEXT_MAX_LENGTH


class TaskStatus(models.Model):
    id = models.PositiveIntegerField(primary_key=True)
    code = models.CharField(max_length=100)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return self.code


class ActivityArea(models.Model):
    id = models.PositiveIntegerField(primary_key=True)
    title = models.CharField(max_length=200)
    description = models.TextField()

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return self.title


class ProjectStage(models.Model):
    title = models.CharField("Название", max_length=200)
    description = models.TextField("Описание")

    class Meta:
        verbose_name = "Этап проекта"
        verbose_name_plural = "Этапы проекта"
        ordering = ["title", "id"]

    def __str__(self):
        return self.title


class ProjectStageSet(models.Model):
    title = models.CharField("Название", max_length=200)

    class Meta:
        verbose_name = "Набор этапов"
        verbose_name_plural = "Наборы этапов"
        ordering = ["title", "id"]

    def __str__(self):
        return self.title


class ProjectStageSetItem(models.Model):
    stage_set = models.ForeignKey(ProjectStageSet, on_delete=models.CASCADE, related_name="items")
    stage = models.ForeignKey(ProjectStage, on_delete=models.PROTECT, verbose_name="Этап")
    position = models.PositiveIntegerField("Позиция", validators=[MinValueValidator(1)])

    class Meta:
        verbose_name = "Этап в наборе"
        verbose_name_plural = "Состав набора"
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["stage_set", "stage"], name="workflow_unique_stage_in_set"),
            models.UniqueConstraint(fields=["stage_set", "position"], name="workflow_unique_stage_position"),
            models.CheckConstraint(condition=models.Q(position__gt=0), name="workflow_stage_position_gt_zero"),
        ]


class RequiredProjectTaskTemplate(models.Model):
    stage_set = models.ForeignKey(
        ProjectStageSet,
        on_delete=models.CASCADE,
        related_name="required_task_templates",
        verbose_name="Набор этапов",
    )
    stage = models.ForeignKey(
        ProjectStage,
        on_delete=models.PROTECT,
        related_name="required_task_templates",
        verbose_name="Этап",
    )
    title = models.CharField("Название", max_length=255)
    description = models.TextField("Описание")
    start_date = models.DateField("Дата начала", null=True, blank=True)
    due_date = models.DateField("Срок выполнения", null=True, blank=True)
    activity_areas = models.ManyToManyField(
        ActivityArea,
        related_name="+",
        blank=True,
        verbose_name="Сферы деятельности",
    )
    position = models.PositiveIntegerField(
        "Позиция",
        default=1,
        validators=[MinValueValidator(1)],
    )
    is_active = models.BooleanField("Активен", default=True)

    class Meta:
        verbose_name = "Шаблон обязательной задачи"
        verbose_name_plural = "Шаблоны обязательных задач"
        ordering = ["stage_set_id", "stage_id", "position", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(position__gt=0),
                name="workflow_required_template_position_gt_zero",
            ),
        ]
        indexes = [
            models.Index(
                fields=["stage_set", "is_active", "position", "id"],
                name="workflow_req_tpl_set_active",
            ),
        ]

    def clean(self) -> None:
        errors: dict[str, str] = {}
        if self.stage_set_id and self.stage_id:
            in_set = ProjectStageSetItem.objects.filter(
                stage_set_id=self.stage_set_id,
                stage_id=self.stage_id,
            ).exists()
            if not in_set:
                errors["stage"] = "Выбранный этап не входит в указанный набор этапов."
        if self.start_date and self.due_date and self.due_date < self.start_date:
            errors["due_date"] = "Дата окончания должна быть не раньше даты начала."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return self.title


class RequiredProjectTaskSubtaskTemplate(models.Model):
    task_template = models.ForeignKey(
        RequiredProjectTaskTemplate,
        on_delete=models.CASCADE,
        related_name="subtask_templates",
        verbose_name="Шаблон обязательной задачи",
    )
    text = models.CharField("Текст подзадачи", max_length=SUBTASK_TEXT_MAX_LENGTH)
    activity_areas = models.ManyToManyField(
        ActivityArea,
        related_name="+",
        blank=True,
        verbose_name="Сферы деятельности",
    )
    position = models.PositiveIntegerField(
        "Позиция",
        default=1,
        validators=[MinValueValidator(1)],
    )
    is_active = models.BooleanField("Активен", default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="Автор",
    )

    class Meta:
        verbose_name = "Шаблон обязательной подзадачи"
        verbose_name_plural = "Шаблоны обязательных подзадач"
        ordering = ["task_template_id", "position", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(position__gt=0),
                name="workflow_req_subtask_tpl_pos_gt_zero",
            ),
        ]
        indexes = [
            models.Index(
                fields=["task_template", "is_active", "position", "id"],
                name="workflow_req_subtpl_active",
            ),
        ]

    def clean(self) -> None:
        normalized = (self.text or "").strip()
        if not normalized:
            raise ValidationError({"text": "Текст подзадачи не может быть пустым."})
        self.text = normalized

    def __str__(self) -> str:
        return self.text


class ProjectTask(models.Model):
    team_semester = models.ForeignKey(
        "teams.TeamSemester",
        on_delete=models.CASCADE,
        related_name="project_tasks",
        verbose_name="Команда в семестре",
    )
    stage = models.ForeignKey(
        ProjectStage,
        on_delete=models.PROTECT,
        verbose_name="Этап",
    )
    status = models.ForeignKey(
        TaskStatus,
        on_delete=models.PROTECT,
        verbose_name="Статус",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        verbose_name="Создатель",
    )
    required_template = models.ForeignKey(
        RequiredProjectTaskTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_tasks",
        verbose_name="Шаблон обязательной задачи",
    )
    title = models.CharField("Название", max_length=255)
    description = models.TextField("Описание")
    start_date = models.DateField("Дата начала", null=True, blank=True)
    due_date = models.DateField("Срок выполнения", null=True, blank=True)
    assignees = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="+",
        blank=True,
        verbose_name="Исполнители",
    )
    activity_areas = models.ManyToManyField(
        ActivityArea,
        related_name="+",
        blank=True,
        verbose_name="Сферы деятельности",
    )
    is_required = models.BooleanField("Обязательная", default=False)

    class Meta:
        verbose_name = "Задача команды"
        verbose_name_plural = "Задачи команд"
        constraints = [
            models.UniqueConstraint(
                fields=["team_semester", "required_template"],
                condition=models.Q(required_template__isnull=False),
                name="workflow_unique_team_required_template",
            ),
        ]
        indexes = [
            models.Index(
                fields=["team_semester", "id"],
                name="workflow_task_team_sem_order",
            ),
        ]

    def clean(self) -> None:
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValidationError(
                {"due_date": "Дата окончания должна быть не раньше даты начала."}
            )

    def __str__(self) -> str:
        return self.title


class ProjectTaskSubtask(models.Model):
    task = models.ForeignKey(
        ProjectTask, on_delete=models.CASCADE, related_name="subtasks"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    required_template = models.ForeignKey(
        RequiredProjectTaskSubtaskTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_subtasks",
        verbose_name="Шаблон обязательной подзадачи",
    )
    is_required = models.BooleanField("Обязательная", default=False)
    text = models.CharField(max_length=500)
    is_completed = models.BooleanField(default=False)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    assignees = models.ManyToManyField(
        settings.AUTH_USER_MODEL, related_name="+", blank=True
    )
    activity_areas = models.ManyToManyField(
        ActivityArea, related_name="+", blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Подзадача задачи"
        verbose_name_plural = "Подзадачи задач"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["task", "required_template"],
                condition=models.Q(required_template__isnull=False),
                name="workflow_unique_task_required_subtask_template",
            ),
        ]
        indexes = [
            models.Index(fields=["task", "id"], name="workflow_task_subtask_order")
        ]

    def __str__(self) -> str:
        return self.text


class ProjectTaskComment(models.Model):
    task = models.ForeignKey(
        ProjectTask, on_delete=models.CASCADE, related_name="comments"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]
        indexes = [
            models.Index(fields=["task", "id"], name="workflow_task_comment_order")
        ]


def task_artifact_upload_to(instance: "ProjectTaskArtifact", filename: str) -> str:
    """Формирует безопасный S3-совместимый ключ без пользовательских символов."""
    base_name = posixpath.basename(filename.replace("\\", "/"))
    _, raw_ext = posixpath.splitext(base_name)
    ext = raw_ext.lower()
    team_semester_id = instance.task.team_semester_id
    return (
        f"workflow/task_artifacts/"
        f"ts_{team_semester_id}/task_{instance.task_id}/{uuid.uuid4().hex}{ext}"
    )


class ProjectTaskArtifact(models.Model):
    class Type(models.TextChoices):
        FILE = "file", "Файл"
        LINK = "link", "Ссылка"

    task = models.ForeignKey(
        ProjectTask, on_delete=models.CASCADE, related_name="artifacts"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    type = models.CharField(max_length=8, choices=Type.choices)
    title = models.CharField(max_length=255)
    external_url = models.URLField(max_length=2048, null=True, blank=True)
    file = models.FileField(
        upload_to=task_artifact_upload_to,
        max_length=500,
        null=True,
        blank=True,
    )
    original_name = models.CharField(max_length=255, null=True, blank=True)
    mime_type = models.CharField(max_length=255, null=True, blank=True)
    file_size = models.PositiveBigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        indexes = [
            models.Index(fields=["task", "-id"], name="workflow_task_artifact_order")
        ]


class ProjectTaskEvent(models.Model):
    class Kind(models.TextChoices):
        CREATED = "created", "Создание"
        UPDATED = "updated", "Изменение"
        COMMENT_ADDED = "comment_added", "Добавление комментария"
        ARTIFACT_ADDED = "artifact_added", "Добавление артефакта"
        SUBTASK_CREATED = "subtask_created", "Добавление подзадачи"
        SUBTASK_UPDATED = "subtask_updated", "Изменение подзадачи"
        SUBTASK_DELETED = "subtask_deleted", "Удаление подзадачи"

    task = models.ForeignKey(ProjectTask, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=32, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    actor = models.JSONField()
    changes = models.JSONField()

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["task", "-id"], name="workflow_task_event_order")]


class EventType(models.Model):
    """Справочник типов мероприятий проектной деятельности."""

    code = models.SlugField("Код", max_length=64, unique=True)
    title = models.CharField("Название", max_length=200)
    description = models.TextField("Описание", blank=True, default="")
    is_active = models.BooleanField("Активен", default=True)
    allowed_creator_roles = models.ManyToManyField(
        "accounts.Role",
        related_name="creatable_workflow_event_types",
        blank=True,
        verbose_name="Роли с правом создания",
    )

    class Meta:
        verbose_name = "Тип мероприятия"
        verbose_name_plural = "Типы мероприятий"
        ordering = ["title", "id"]

    def __str__(self) -> str:
        return self.title


def workflow_event_file_upload_to(instance: "WorkflowEvent", filename: str) -> str:
    """Формирует безопасный S3-совместимый ключ без пользовательских символов."""
    base_name = posixpath.basename(filename.replace("\\", "/"))
    _, raw_ext = posixpath.splitext(base_name)
    ext = raw_ext.lower()
    return f"workflow/event_files/sem_{instance.semester_id}/{uuid.uuid4().hex}{ext}"


class WorkflowEvent(models.Model):
    """Мероприятие в календаре проектной деятельности."""

    class Format(models.TextChoices):
        OFFLINE = "offline", "Очно"
        ONLINE = "online", "Онлайн"

    class DateType(models.TextChoices):
        DATETIME = "datetime", "Дата и время"
        DATE_RANGE = "date_range", "Период"

    class Status(models.TextChoices):
        PLANNED = "planned", "Запланировано"
        CANCELLED = "cancelled", "Отменено"
        COMPLETED = "completed", "Завершено"

    title = models.CharField("Название", max_length=255)
    event_type = models.ForeignKey(
        EventType,
        on_delete=models.PROTECT,
        related_name="events",
        verbose_name="Тип мероприятия",
    )
    semester = models.ForeignKey(
        "accounts.Semester",
        on_delete=models.PROTECT,
        related_name="workflow_events",
        verbose_name="Семестр",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_workflow_events",
        verbose_name="Создатель",
    )
    is_cancelled = models.BooleanField("Отменено", default=False)
    format = models.CharField(
        "Формат проведения",
        max_length=16,
        choices=Format.choices,
    )
    location = models.CharField(
        "Место проведения",
        max_length=500,
        blank=True,
        default="",
    )
    description = models.TextField("Описание", blank=True, default="")
    date_type = models.CharField(
        "Тип даты",
        max_length=16,
        choices=DateType.choices,
    )
    starts_at = models.DateTimeField("Дата и время начала", null=True, blank=True)
    start_date = models.DateField("Дата начала периода", null=True, blank=True)
    end_date = models.DateField("Дата окончания периода", null=True, blank=True)
    file = models.FileField(
        "Файл",
        upload_to=workflow_event_file_upload_to,
        max_length=500,
        null=True,
        blank=True,
    )
    file_title = models.CharField(
        "Название файла",
        max_length=255,
        blank=True,
        default="",
    )
    file_original_name = models.CharField(max_length=255, null=True, blank=True)
    file_mime_type = models.CharField(max_length=255, null=True, blank=True)
    file_size = models.PositiveBigIntegerField(null=True, blank=True)
    team_semesters = models.ManyToManyField(
        "teams.TeamSemester",
        related_name="workflow_events",
        blank=True,
        verbose_name="Команды в семестре",
    )
    study_groups = models.ManyToManyField(
        "teams.StudyGroup",
        related_name="workflow_events",
        blank=True,
        verbose_name="Учебные группы",
    )
    created_at = models.DateTimeField("Создано", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлено", auto_now=True)

    class Meta:
        verbose_name = "Мероприятие"
        verbose_name_plural = "Мероприятия"
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        date_type="datetime",
                        starts_at__isnull=False,
                        start_date__isnull=True,
                        end_date__isnull=True,
                    )
                    | models.Q(
                        date_type="date_range",
                        starts_at__isnull=True,
                        start_date__isnull=False,
                        end_date__isnull=False,
                        end_date__gte=models.F("start_date"),
                    )
                ),
                name="workflow_event_valid_date_fields",
            ),
        ]
        indexes = [
            models.Index(fields=["semester", "starts_at"], name="wf_event_sem_starts_at"),
            models.Index(fields=["semester", "start_date"], name="wf_event_sem_start_dt"),
            models.Index(fields=["semester", "is_cancelled"], name="wf_event_sem_cancel"),
        ]

    def clean(self) -> None:
        errors: dict[str, str] = {}
        if self.date_type == self.DateType.DATETIME:
            if self.starts_at is None:
                errors["starts_at"] = "Для типа даты 'datetime' необходимо указать starts_at."
            if self.start_date is not None or self.end_date is not None:
                errors["date_type"] = "Для типа даты 'datetime' поля start_date и end_date должны быть пустыми."
        elif self.date_type == self.DateType.DATE_RANGE:
            if self.starts_at is not None:
                errors["starts_at"] = "Для типа даты 'date_range' поле starts_at должно быть пустым."
            if self.start_date is None or self.end_date is None:
                errors["date_type"] = "Для типа даты 'date_range' необходимо указать start_date и end_date."
            elif self.end_date < self.start_date:
                errors["end_date"] = "Дата окончания периода должна быть не раньше даты начала."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return self.title
