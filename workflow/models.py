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
