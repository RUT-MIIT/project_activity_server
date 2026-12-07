from django.core.management.base import BaseCommand
from django.db import transaction

from workflow.constants import STARTER_STATUSES
from workflow.models import TaskStatus

class Command(BaseCommand):
    help = "Загружает стартовые статусы задач."

    @transaction.atomic
    def handle(self, *args, **options):
        for status_id, code in STARTER_STATUSES:
            TaskStatus.objects.update_or_create(pk=status_id, defaults={"code": code})
