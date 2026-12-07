import posixpath
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class TaskStatus(models.Model):
    id = models.PositiveIntegerField(primary_key=True)
    code = models.CharField(max_length=100)

    class Meta:
        ordering = ["id"]


class ActivityArea(models.Model):
    id = models.PositiveIntegerField(primary_key=True)
    title = models.CharField(max_length=200)
    description = models.TextField()

    class Meta:
        ordering = ["id"]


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


class ProjectTask(models.Model):
    team_semester = models.ForeignKey("teams.TeamSemester", on_delete=models.CASCADE, related_name="project_tasks")
    stage = models.ForeignKey(ProjectStage, on_delete=models.PROTECT)
    status = models.ForeignKey(TaskStatus, on_delete=models.PROTECT)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
    )
    required_template = models.ForeignKey(
        RequiredProjectTaskTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_tasks",
    )
    title = models.CharField(max_length=255)
    description = models.TextField()
    start_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    assignees = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+", blank=True)
    activity_areas = models.ManyToManyField(ActivityArea, related_name="+")
    is_required = models.BooleanField(default=False)

    class Meta:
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


class ProjectTaskSubtask(models.Model):
    task = models.ForeignKey(
        ProjectTask, on_delete=models.CASCADE, related_name="subtasks"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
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
        ordering = ["id"]
        indexes = [
            models.Index(fields=["task", "id"], name="workflow_task_subtask_order")
        ]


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
