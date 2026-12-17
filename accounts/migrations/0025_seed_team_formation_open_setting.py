from django.db import migrations


def seed_team_formation_open_setting(apps, schema_editor) -> None:
    """Создаёт настройку team_formation_open со значением 'false', если её ещё нет."""
    Settings = apps.get_model("accounts", "Settings")
    Settings.objects.get_or_create(
        code="team_formation_open",
        defaults={
            "value": "false",
            "description": "Открыто ли формирование команд студентами (true/false)",
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0024_semester_default_project_stage_set"),
    ]

    operations = [
        migrations.RunPython(
            seed_team_formation_open_setting,
            migrations.RunPython.noop,
        ),
    ]
