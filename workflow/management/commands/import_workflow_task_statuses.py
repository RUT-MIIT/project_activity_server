from django.core.management.base import BaseCommand
from django.db import transaction

from workflow.models import TaskStatus

STARTER_STATUSES = (
    (1, "Запланировано"),
    (2, "В работе"),
    (3, "Выполнено"),
    (4, "В архиве"),
)


class Command(BaseCommand):
    help = "Загружает стартовые статусы задач."

    @transaction.atomic
    def handle(self, *args, **options):
        for status_id, code in STARTER_STATUSES:
            TaskStatus.objects.get_or_create(pk=status_id, defaults={"code": code})
