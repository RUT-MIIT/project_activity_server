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
