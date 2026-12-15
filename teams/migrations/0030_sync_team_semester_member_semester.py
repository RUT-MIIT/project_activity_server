import logging

from django.db import migrations
from django.db.models import F

logger = logging.getLogger(__name__)


def sync_member_semesters(apps, schema_editor) -> None:
    """Синхронизирует TeamSemesterMember.semester_id с TeamSemester.semester_id."""
    TeamSemesterMember = apps.get_model("teams", "TeamSemesterMember")
    mismatched = (
        TeamSemesterMember.objects.select_related("team_semester")
        .exclude(semester_id=F("team_semester__semester_id"))
        .order_by("id")
    )
    for member in mismatched:
        target_semester_id = member.team_semester.semester_id
        conflict_exists = (
            TeamSemesterMember.objects.filter(
                user_id=member.user_id,
                semester_id=target_semester_id,
            )
            .exclude(pk=member.pk)
            .exists()
        )
        if conflict_exists:
            logger.warning(
                "Пропущена синхронизация TeamSemesterMember id=%s (user_id=%s): "
                "конфликт уникальности в semester_id=%s",
                member.pk,
                member.user_id,
                target_semester_id,
            )
            continue
        TeamSemesterMember.objects.filter(pk=member.pk).update(
            semester_id=target_semester_id
        )


class Migration(migrations.Migration):

    dependencies = [
        ("teams", "0029_direction_basic_higher_level"),
    ]

    operations = [
        migrations.RunPython(sync_member_semesters, migrations.RunPython.noop),
    ]
