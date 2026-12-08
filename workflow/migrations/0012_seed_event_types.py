from django.db import migrations

from workflow.constants import STARTER_EVENT_TYPES


def seed_event_types(apps, schema_editor):
    EventType = apps.get_model("workflow", "EventType")
    Role = apps.get_model("accounts", "Role")
    validator_role = Role.objects.filter(code="institute_validator").first()

    for code, title, description in STARTER_EVENT_TYPES:
        event_type, created = EventType.objects.get_or_create(
            code=code,
            defaults={
                "title": title,
                "description": description,
                "is_active": True,
            },
        )
        if created and validator_role is not None:
            event_type.allowed_creator_roles.add(validator_role)


def unseed_event_types(apps, schema_editor):
    EventType = apps.get_model("workflow", "EventType")
    codes = [code for code, _, _ in STARTER_EVENT_TYPES]
    EventType.objects.filter(code__in=codes).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("workflow", "0011_eventtype_workflowevent"),
    ]

    operations = [
        migrations.RunPython(seed_event_types, unseed_event_types),
    ]
