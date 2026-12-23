from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from showcase.constants import DEFAULT_MAX_TEAM_MEMBERS, DEFAULT_MIN_TEAM_MEMBERS


class Institute(models.Model):
    """Справочник институтов/академий для выбора целевых институтов в заявках"""

    code = models.CharField(
        max_length=50, primary_key=True, unique=True, verbose_name="Код института"
    )
    name = models.CharField(
        max_length=100, unique=True, verbose_name="Название института"
    )
    position = models.PositiveIntegerField(verbose_name="Позиция для сортировки")
    is_active = models.BooleanField(default=True, verbose_name="Активен")
    department = models.ForeignKey(
        "accounts.Department",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="institutes",
        verbose_name="Связанное подразделение",
    )

    class Meta:
        verbose_name = "Институт"
        verbose_name_plural = "Институты"
        ordering = ["position"]

    def __str__(self):
        return f"{self.code}: {self.name}"


class ApplicationStatus(models.Model):
    code = models.CharField(
        max_length=50, primary_key=True, unique=True, verbose_name="Код статуса"
    )
    name = models.CharField(
        max_length=100, unique=True, verbose_name="Название статуса"
    )
    position = models.PositiveIntegerField(verbose_name="Позиция")
    is_active = models.BooleanField(default=True, verbose_name="Активен")

    class Meta:
        verbose_name = "Статус заявки"
        verbose_name_plural = "Статусы заявок"
        ordering = ["position"]

    @property
    def id(self) -> str:
        """Совместимость с кодом, используемым как первичный ключ."""
        return self.code

    def __str__(self):
        return f"{self.code}: {self.name}"


class Tag(models.Model):
    """Теги для проектных заявок"""

    name = models.CharField(max_length=255, verbose_name="Название тега")
    category = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Категория тега",
    )
    is_base = models.BooleanField(default=False, verbose_name="Базовый тег")
    departments = models.ManyToManyField(
        "accounts.Department",
        blank=True,
        related_name="tags",
        verbose_name="Подразделения",
    )

    class Meta:
        verbose_name = "Тег"
        verbose_name_plural = "Теги"
        ordering = ["category", "name"]

    def __str__(self):
        dept_names = ", ".join([dept.name for dept in self.departments.all()])
        if dept_names:
            return f"{self.category}: {self.name} ({dept_names})"
        return f"{self.category}: {self.name}"


class ProjectApplication(models.Model):
    class Kind(models.TextChoices):
        PROJECT = "project", "Проектная заявка"
        CASE = "case", "Заявка-кейс"

    class CustomerType(models.TextChoices):
        INTERNAL = "internal", "Внутренний"
        REPRESENTATIVE = "representative", "Через представителя"
        EXTERNAL = "external", "Внешний"

    # Базовые поля
    creation_date = models.DateTimeField(
        auto_now_add=True, verbose_name="Дата создания"
    )
    status = models.ForeignKey(
        ApplicationStatus,
        on_delete=models.PROTECT,
        related_name="applications",
        verbose_name="Статус",
        null=True,
        blank=True,
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="project_applications",
        verbose_name="Автор заявки",
    )

    # Раздел "Контактные данные"
    author_lastname = models.CharField(
        max_length=100, verbose_name="Фамилия автора", default=""
    )
    author_firstname = models.CharField(
        max_length=100, verbose_name="Имя автора", default=""
    )
    author_middlename = models.CharField(
        max_length=100, blank=True, null=True, verbose_name="Отчество автора"
    )
    author_email = models.EmailField(
        verbose_name="Электронная почта автора", default=""
    )
    author_phone = models.CharField(
        max_length=20, verbose_name="Телефон автора", default="", blank=True
    )
    author_role = models.CharField(
        max_length=100, blank=True, null=True, verbose_name="Роль автора"
    )
    author_division = models.CharField(
        max_length=200, blank=True, null=True, verbose_name="Подразделение автора"
    )
    main_department = models.ForeignKey(
        "accounts.Department",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="main_applications",
        verbose_name="Основное подразделение",
    )
    semester = models.ForeignKey(
        "accounts.Semester",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="project_applications",
        verbose_name="Семестр",
    )

    # Раздел "О проекте"
    company = models.CharField(
        max_length=255, verbose_name="Наименование организации-заказчика", default=""
    )
    company_contacts = models.TextField(
        verbose_name="Контактные данные представителя заказчика", default=""
    )
    target_institutes = models.ManyToManyField(
        Institute,
        verbose_name=(
            "Экспертам из какого института или академии стоит "
            "обратить особое внимание на заявку"
        ),
        blank=True,
    )
    tags = models.ManyToManyField(
        Tag,
        verbose_name="Теги",
        blank=True,
    )
    project_level = models.CharField(
        max_length=100, verbose_name="Уровень проекта", default=""
    )

    # Раздел "Проблема"
    application_kind = models.CharField(
        max_length=7,
        choices=Kind.choices,
        default=Kind.PROJECT,
        verbose_name="Тип заявки",
    )
    case_description = models.TextField(blank=True, default="", verbose_name="Кейс")
    problem_holder = models.CharField(
        max_length=255, verbose_name="Носитель проблемы", default="", blank=True
    )
    goal = models.TextField(verbose_name="Цель", default="", blank=True)
    barrier = models.TextField(verbose_name="Барьер", default="", blank=True)
    existing_solutions = models.TextField(
        verbose_name="Существующие решения", default="", blank=True
    )

    # Раздел "Контекст"
    context = models.TextField(blank=True, null=True, verbose_name="Контекст")
    stakeholders = models.TextField(
        blank=True, null=True, verbose_name="Другие заинтересованные стороны"
    )
    recommended_tools = models.TextField(
        blank=True, null=True, verbose_name="Рекомендуемые инструменты"
    )
    experts = models.TextField(blank=True, null=True, verbose_name="Эксперты")
    additional_materials = models.TextField(
        blank=True, null=True, verbose_name="Дополнительные материалы"
    )
    title = models.CharField(
        max_length=255, blank=True, null=True, verbose_name="Название проекта"
    )
    needs_consultation = models.BooleanField(
        default=False, verbose_name="Нужна консультация"
    )
    is_external = models.BooleanField(default=False, verbose_name="Внешняя заявка")
    customer_type = models.CharField(
        max_length=14, choices=CustomerType.choices, default=CustomerType.EXTERNAL,
        verbose_name="Тип заказчика",
    )

    @property
    def is_internal_customer(self):
        return self.customer_type == self.CustomerType.INTERNAL

    @is_internal_customer.setter
    def is_internal_customer(self, value):
        self.customer_type = self.CustomerType.INTERNAL if value else self.CustomerType.EXTERNAL
    has_unseen_changes = models.BooleanField(
        default=False,
        verbose_name="Есть изменения с последнего просмотра автором",
    )
    is_continuing = models.BooleanField(
        default=False,
        verbose_name="Продолжающийся проект",
    )
    is_competitive_selection = models.BooleanField(
        default=False,
        verbose_name="Конкурсный отбор",
    )
    track_composer_comment = models.TextField(
        blank=True,
        default="",
        verbose_name="Комментарий для составителя трека",
    )
    recommended_teams_count = models.PositiveIntegerField(
        default=3,
        validators=[MinValueValidator(1)],
        verbose_name="Рекомендуемое количество команд",
    )
    min_team_members = models.PositiveIntegerField(
        default=DEFAULT_MIN_TEAM_MEMBERS,
        validators=[MinValueValidator(1)],
        verbose_name="Минимальное количество человек в команде",
    )
    max_team_members = models.PositiveIntegerField(
        default=DEFAULT_MAX_TEAM_MEMBERS,
        validators=[MinValueValidator(1)],
        verbose_name="Максимальное количество человек в команде",
    )

    # Нумерация заявок
    application_year = models.PositiveIntegerField(
        verbose_name="Год заявки", null=True, blank=True, db_index=True
    )
    year_sequence_number = models.PositiveIntegerField(
        verbose_name="Номер заявки внутри года", null=True, blank=True
    )
    print_number = models.CharField(
        max_length=10,
        verbose_name="Номер для печати",
        null=True,
        blank=True,
        db_index=True,
    )
    img = models.CharField(
        max_length=512,
        blank=True,
        default="",
        null=True,
        verbose_name="Изображение",
    )

    class Meta:
        verbose_name = "Проектная заявка"
        verbose_name_plural = "Проектные заявки"
        ordering = ["-creation_date"]
        unique_together = [("application_year", "year_sequence_number")]

    def __str__(self):
        if self.title:
            return self.title
        return f"Заявка #{self.id} от {self.author_lastname} {self.author_firstname}"


class ProjectApplicationStatusLog(models.Model):
    application = models.ForeignKey(
        ProjectApplication,
        on_delete=models.CASCADE,
        related_name="status_logs",
        verbose_name="Заявка",
    )
    ACTION_TYPES = (
        ("status_change", "Изменение статуса"),
        ("involved_user_added", "Добавлен причастный пользователь"),
        ("involved_user_removed", "Удален причастный пользователь"),
        ("involved_department_added", "Добавлено причастное подразделение"),
        ("involved_department_removed", "Удалено причастное подразделение"),
        ("application_updated", "Обновление заявки"),
    )
    action_type = models.CharField(
        max_length=32,
        choices=ACTION_TYPES,
        default="status_change",
        verbose_name="Тип действия",
    )
    involved_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="involved_user_logs",
        verbose_name="Причастный пользователь",
    )
    involved_department = models.ForeignKey(
        "accounts.Department",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="involved_department_logs",
        verbose_name="Причастное подразделение",
    )
    changed_at = models.DateTimeField(
        auto_now_add=True, verbose_name="Дата и время изменения"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Актор",
        related_name="status_changes",
    )
    from_status = models.ForeignKey(
        ApplicationStatus,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="from_status_logs",
        verbose_name="Был статус",
    )
    to_status = models.ForeignKey(
        ApplicationStatus,
        on_delete=models.PROTECT,
        related_name="to_status_logs",
        verbose_name="Стало статус",
    )
    previous_status_log = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="next_logs",
        verbose_name="Предыдущий лог",
    )

    class Meta:
        verbose_name = "Лог изменения статуса заявки"
        verbose_name_plural = "Логи изменения статусов заявок"
        ordering = ["-changed_at"]

    def __str__(self):
        return (
            f"{self.application} | {self.from_status} → {self.to_status} "
            f"({self.changed_at})"
        )


class ProjectApplicationComment(models.Model):
    application = models.ForeignKey(
        ProjectApplication,
        on_delete=models.CASCADE,
        related_name="comments",
        verbose_name="Заявка",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Автор",
        related_name="application_comments",
    )
    created_at = models.DateTimeField(
        auto_now_add=True, verbose_name="Дата и время комментария"
    )
    field = models.CharField(
        max_length=100,
        verbose_name="Поле",
        help_text="Поле, к которому относится комментарий",
    )
    text = models.TextField(verbose_name="Текст комментария")

    class Meta:
        verbose_name = "Комментарий к заявке"
        verbose_name_plural = "Комментарии к заявкам"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.author} ({self.created_at}): {self.field} — {self.text[:30]}..."


class ApplicationInvolvedUser(models.Model):
    """Причастные пользователи к заявке"""

    application = models.ForeignKey(
        ProjectApplication,
        on_delete=models.CASCADE,
        related_name="involved_users",
        verbose_name="Заявка",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="involved_in_applications",
        verbose_name="Пользователь",
    )
    added_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата добавления")
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="added_involved_users",
        verbose_name="Добавил",
    )

    class Meta:
        verbose_name = "Причастный пользователь"
        verbose_name_plural = "Причастные пользователи"
        unique_together = [("application", "user")]
        ordering = ["-added_at"]

    def __str__(self):
        return f"{self.application} — {self.user}"


class ApplicationInvolvedDepartment(models.Model):
    """Причастные подразделения к заявке"""

    application = models.ForeignKey(
        ProjectApplication,
        on_delete=models.CASCADE,
        related_name="involved_departments",
        verbose_name="Заявка",
    )
    department = models.ForeignKey(
        "accounts.Department",
        on_delete=models.CASCADE,
        related_name="involved_in_applications",
        verbose_name="Подразделение",
    )
    added_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата добавления")
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="added_involved_departments",
        verbose_name="Добавил",
    )

    class Meta:
        verbose_name = "Причастное подразделение"
        verbose_name_plural = "Причастные подразделения"
        unique_together = [("application", "department")]
        ordering = ["-added_at"]

    def __str__(self):
        return f"{self.application} — {self.department}"


class DepartmentPlan(models.Model):
    """План по проектным заявкам для подразделения на семестр"""

    semester = models.ForeignKey(
        "accounts.Semester",
        on_delete=models.CASCADE,
        related_name="department_plans",
        verbose_name="Семестр",
    )
    department = models.ForeignKey(
        "accounts.Department",
        on_delete=models.CASCADE,
        related_name="department_plans",
        verbose_name="Подразделение",
    )
    plan = models.PositiveIntegerField(
        default=0,
        validators=[MinValueValidator(0)],
        verbose_name="План",
    )

    class Meta:
        verbose_name = "План подразделения"
        verbose_name_plural = "Планы подразделений"
        unique_together = [("semester", "department")]
        ordering = ["semester", "department"]

    def __str__(self):
        return f"{self.department} — {self.semester}: план {self.plan}"


class InstituteSemesterSettings(models.Model):
    """Параметры института в семестре (окно записи на проекты и т.п.)."""

    institute = models.ForeignKey(
        Institute,
        on_delete=models.CASCADE,
        related_name="semester_settings",
        verbose_name="Институт",
    )
    semester = models.ForeignKey(
        "accounts.Semester",
        on_delete=models.CASCADE,
        related_name="institute_settings",
        verbose_name="Семестр",
    )
    registration_opens_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Дата/время открытия записи на проект",
    )
    closed_by_decision = models.BooleanField(
        default=False,
        verbose_name="Закрыта решением",
    )

    class Meta:
        verbose_name = "Настройки института в семестре"
        verbose_name_plural = "Настройки институтов в семестрах"
        constraints = [
            models.UniqueConstraint(
                fields=["institute", "semester"],
                name="unique_institute_semester_settings",
            ),
        ]
        ordering = ["semester", "institute"]

    def __str__(self) -> str:
        return f"{self.institute} — {self.semester}"


class ProjectTrack(models.Model):
    """Проектный трек — контейнер для назначения групп и заявок в рамках семестра."""

    name = models.CharField(max_length=255, verbose_name="Название")
    description = models.TextField(
        blank=True,
        default="",
        verbose_name="Описание",
    )
    department = models.ForeignKey(
        "accounts.Department",
        on_delete=models.CASCADE,
        related_name="project_tracks",
        verbose_name="Подразделение",
    )
    semester = models.ForeignKey(
        "accounts.Semester",
        on_delete=models.CASCADE,
        related_name="project_tracks",
        db_index=True,
        verbose_name="Семестр",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="authored_project_tracks",
        verbose_name="Автор",
    )
    min_team_members = models.PositiveIntegerField(
        default=DEFAULT_MIN_TEAM_MEMBERS,
        validators=[MinValueValidator(1)],
        verbose_name="Минимальное количество человек в команде",
    )
    max_team_members = models.PositiveIntegerField(
        default=DEFAULT_MAX_TEAM_MEMBERS,
        validators=[MinValueValidator(1)],
        verbose_name="Максимальное количество человек в команде",
    )
    recommended_teams_count = models.PositiveIntegerField(
        default=0,
        verbose_name="Сумма рекомендуемых команд по заявкам трека",
        help_text=(
            "Денормализованная сумма ProjectApplication.recommended_teams_count "
            "по заявкам трека. Пересчитывается при изменении состава заявок."
        ),
    )

    class Meta:
        verbose_name = "Проектный трек"
        verbose_name_plural = "Проектные треки"
        ordering = ["semester", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.semester})"


class ProjectTrackGroup(models.Model):
    """Связь проектного трека с учебной группой."""

    project_track = models.ForeignKey(
        ProjectTrack,
        on_delete=models.CASCADE,
        related_name="group_links",
        verbose_name="Проектный трек",
    )
    study_group = models.ForeignKey(
        "teams.StudyGroup",
        on_delete=models.CASCADE,
        related_name="track_group_links",
        verbose_name="Учебная группа",
    )

    class Meta:
        verbose_name = "Группа в проектном треке"
        verbose_name_plural = "Группы в проектных треках"
        unique_together = [("project_track", "study_group")]
        ordering = ["project_track", "study_group__name"]
        indexes = [
            # Витрина: треки группы (unique_together — в обратном порядке колонок).
            models.Index(
                fields=["study_group", "project_track"],
                name="ptg_group_track_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.project_track} — {self.study_group}"


class ProjectTrackApplication(models.Model):
    """Связь проектного трека с проектной заявкой."""

    project_track = models.ForeignKey(
        ProjectTrack,
        on_delete=models.CASCADE,
        related_name="application_links",
        verbose_name="Проектный трек",
    )
    project_application = models.ForeignKey(
        "ProjectApplication",
        on_delete=models.CASCADE,
        related_name="track_application_links",
        verbose_name="Проектная заявка",
    )

    class Meta:
        verbose_name = "Заявка в проектном треке"
        verbose_name_plural = "Заявки в проектных треках"
        unique_together = [("project_track", "project_application")]
        ordering = ["project_track", "project_application__title"]

    def __str__(self) -> str:
        return f"{self.project_track} — {self.project_application}"


class TeamProjectFavorite(models.Model):
    """Избранный проект (лайк) команды в семестре на витрине."""

    team_semester = models.ForeignKey(
        "teams.TeamSemester",
        on_delete=models.CASCADE,
        related_name="favorite_projects",
        verbose_name="Команда в семестре",
    )
    project_application = models.ForeignKey(
        "ProjectApplication",
        on_delete=models.CASCADE,
        related_name="team_favorites",
        verbose_name="Проектная заявка",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Добавил",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Дата добавления",
    )

    class Meta:
        verbose_name = "Избранный проект команды"
        verbose_name_plural = "Избранные проекты команд"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["team_semester", "project_application"],
                name="unique_team_semester_favorite_project",
            ),
        ]
        indexes = [
            models.Index(
                fields=["project_application", "team_semester"],
                name="tpf_app_team_sem_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.team_semester} — {self.project_application}"
