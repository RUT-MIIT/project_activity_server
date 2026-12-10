from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("teams", "0028_teamsemester_project_stage_set")]

    operations = [
        migrations.AlterField(
            model_name="direction",
            name="level",
            field=models.CharField(
                choices=[
                    ("бакалавриат", "Бакалавриат"),
                    ("специалитет", "Специалитет"),
                    ("базовое высшее образование", "Базовое высшее образование"),
                ],
                max_length=32,
                verbose_name="Уровень подготовки",
            ),
        ),
    ]
