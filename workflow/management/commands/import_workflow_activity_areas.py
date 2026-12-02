from django.core.management.base import BaseCommand
from django.db import transaction

from workflow.models import ActivityArea

STARTER_AREAS = (
    (1, "Программирование и разработка", "Создание и сопровождение программных решений."),
    (2, "Дизайн и UX/UI", "Проектирование пользовательских сценариев и интерфейсов."),
    (3, "Аналитика и исследования", "Сбор и анализ данных, проверка гипотез."),
    (4, "Управление проектами", "Планирование работ, координация команды и контроль сроков."),
    (5, "Маркетинг и продвижение", "Изучение аудитории, выбор каналов и продвижение продукта."),
    (6, "Контент и коммуникации", "Подготовка материалов и взаимодействие с аудиторией."),
    (7, "Бизнес и экономика", "Разработка бизнес-моделей, оценка затрат и экономической эффективности."),
    (8, "Тестирование и качество", "Проверка соответствия требованиям, поиск дефектов и контроль качества."),
)


class Command(BaseCommand):
    help = "Загружает стартовые сферы деятельности."

    @transaction.atomic
    def handle(self, *args, **options):
        for area_id, title, description in STARTER_AREAS:
            ActivityArea.objects.get_or_create(
                pk=area_id, defaults={"title": title, "description": description}
            )
