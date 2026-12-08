# Generated manually for PD-47 status updates.

from django.db import migrations

_PD47_STATUSES = (
    (1, "Запланирована"),
    (2, "В работе"),
    (3, "На проверке"),
    (4, "Выполнено"),
)


def update_task_statuses_pd47(apps, schema_editor):
    TaskStatus = apps.get_model("workflow", "TaskStatus")
    ProjectTask = apps.get_model("workflow", "ProjectTask")

    if not TaskStatus.objects.exists():
        return

    old_3 = TaskStatus.objects.filter(pk=3).first()
    old_4 = TaskStatus.objects.filter(pk=4).first()
    needs_remap = (old_3 is not None and old_3.code == "Выполнено") or (
        old_4 is not None and old_4.code == "В архиве"
    )

    for status_id, code in _PD47_STATUSES:
        TaskStatus.objects.update_or_create(pk=status_id, defaults={"code": code})

    if needs_remap:
        ProjectTask.objects.filter(status_id=4).update(status_id=1)
        ProjectTask.objects.filter(status_id=3).update(status_id=4)


class Migration(migrations.Migration):

    dependencies = [
        ("workflow", "0009_projecttasksubtask_completed_at_and_more"),
    ]

    operations = [
        migrations.RunPython(update_task_statuses_pd47, migrations.RunPython.noop),
    ]
