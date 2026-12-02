from accounts.models import DEFAULT_PROJECT_STAGE_SET_SETTING_CODE, Settings
from teams.models import TeamSemester
from workflow.models import ProjectStageSet


def resolve_project_stage_set(team_semester: TeamSemester) -> ProjectStageSet | None:
    if team_semester.project_stage_set_id is not None:
        return team_semester.project_stage_set

    semester_default = team_semester.semester.default_project_stage_set
    if semester_default is not None:
        return semester_default

    raw_id = Settings.objects.filter(
        code=DEFAULT_PROJECT_STAGE_SET_SETTING_CODE,
    ).values_list("value", flat=True).first()
    value = (raw_id or "").strip()
    if not value.isascii() or not value.isdecimal():
        return None

    significant_digits = value.lstrip("0")
    if not significant_digits or len(significant_digits) > 19:
        return None
    stage_set_id = int(significant_digits)
    if stage_set_id > 2**63 - 1:
        return None
    return ProjectStageSet.objects.filter(pk=stage_set_id).first()
