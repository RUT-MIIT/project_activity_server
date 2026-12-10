# workflow-team-info Specification

## Purpose

Предоставить эндпоинт для получения карточки информации о команде в семестре по её `team_semester_id`: контекст команды, выбранный проект, состав участников с ролями и актуальных наставников команды для участников, наставников и ответственных сотрудников без N+1 запросов.

## Requirements

### Requirement: Доступ к информации о команде и граничные состояния
Система MUST разрешать `GET /api/workflow/team-semesters/{team_semester_id}/` авторизованным пользователям с правом `can_view_workflow_team_info` (единому с `can_view_project_task`): капитану и участникам команды в семестре (`members`), закреплённым наставникам команды — любому не-студенту (`role != "student"`), назначенному прямым наставником (`TeamSemester.mentors` / `TeamSemester.mentor`) ИЛИ наставником домашней учебной группы команды в семестре (`StudyGroupSemester.mentors`, либо `StudyGroup.mentor` при отсутствии записи `StudyGroupSemester`), валидатору института команды (`institute_validator` по `team.home_study_group.institute`), `admin` и ЦПДС. При отсутствии токена система MUST возвращать `401 Unauthorized`, при отсутствии `TeamSemester` — `404 Not Found`, при отсутствии прав доступа (включая посторонних, исключённых участников, чужих наставников, пользователей с ролью `student`, валидаторов других институтов, `department_validator` без назначения наставником, и `institute_validator` без назначения наставником для смешанной команды без `home_study_group`) — `403 Forbidden`, а для мутирующих методов (`POST`, `PUT`, `PATCH`, `DELETE`) — `405 Method Not Allowed`. Для команды без выбранного проекта (`project_application_id is None`) эндпоинт MUST возвращать `200 OK` с `has_project: false` и `project: null`.

#### Scenario: Проверка ролевого доступа и команды без проекта
- **WHEN** `GET /api/workflow/team-semesters/{team_semester_id}/` запрашивают уполномоченные роли (включая наставника домашней учебной группы в семестре с ролью, отличной от `student`) для команды с проектом или без проекта, а также посторонние/исключённые пользователи или мутирующие методы
- **THEN** уполномоченные роли получают `200 OK` (с `has_project: false, project: null`, если проект не выбран), неавторизованный запрос — `401`, без прав — `403`, несуществующая команда — `404`, а `POST`/`PUT`/`PATCH`/`DELETE` — `405`

#### Scenario: Отсутствие fallback доступа при наличии записи StudyGroupSemester без наставников
- **WHEN** у домашней группы есть legacy `StudyGroup.mentor`, но для `(home_study_group, semester)` создана запись `StudyGroupSemester` без этого наставника
- **THEN** legacy-наставник группы получает `403 Forbidden` и не включается в массив `mentors`

### Requirement: Объединение наставников и состав команды
Массив `mentors` (отсортированный по `id` и дедуплицированный, с исключением пользователей с ролью `student`) MUST формироваться как объединение:
1. прямых наставников `TeamSemester.mentors` и `TeamSemester.mentor` (если задан);
2. если задан `team.home_study_group`: наставников `StudyGroupSemester.mentors` для `(home_study_group, semester)` (если запись `StudyGroupSemester` существует — даже пустая, без отката к `StudyGroup.mentor`), иначе `[home_study_group.mentor]` при наличии legacy-поля.

Массив `members` MUST быть отсортирован по `(role, joined_at, id)` (`leader` первым, затем участники по дате вступления) и содержать `id`, `full_name`, `first_name`, `last_name`, `middle_name`, `role` и `study_group` (`{id, name}` или `null`) без поля `email`.

#### Scenario: Объединение прямых и групповых наставников и состав смешанной команды
- **WHEN** запрашивается карточка команды с прямыми наставниками и/или наставниками группы в семестре, команды с legacy-полями или смешанной команды (`home_study_group = null`)
- **THEN** `mentors` содержат дедуплицированное объединение прямых и групповых наставников без студентов, `members` содержат участников с ролями и их группами (без `email`), а у смешанной команды поле верхнего уровня `study_group` равно `null`

### Requirement: Формат ответа и отсутствие N+1 запросов
Ответ `200 OK` MUST содержать `id`, `team_id`, `name`, `description`, `status`, `is_captain`, `has_project`, `project` (`{id, title, applicationKind, customerType, caseDescription}` или `null`), `semester` (`{id, code, name}`), `study_group` (`{id, name, institute: {code, name}}` или `null`), `members` и `mentors` (с `id`, `full_name`, `first_name`, `last_name`, `middle_name`, `email`, `position`, `academic_degree`, `academic_title`). Выборка MUST выполняться за константное число SQL-запросов независимо от количества участников и наставников команды.

#### Scenario: Константное число SQL-запросов при масштабировании состава и наставников
- **WHEN** сравнивается количество SQL-запросов при чтении карточки команды с 1 участником/наставником и с несколькими участниками и наставниками
- **THEN** число SQL-запросов остаётся неизменным
