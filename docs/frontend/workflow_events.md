# Мероприятия Workflow — API для фронта

Базовый префикс: `/api/workflow/`

**Авторизация:** `Authorization: Bearer <token>`  
**Права создания:** зависят от справочника типов (`EventType.allowed_creator_roles`). Роли `admin`, `cpds` и `is_staff` могут создавать любые активные типы. По умолчанию стартовые типы разрешены `institute_validator` (ответственный от института); в админке можно включить права для `mentor` или других ролей.  
**Семестр:** для `POST /api/workflow/events/` можно передать `semester_id` (`number`, `"actual"` или `"next"`). Если не передан, при передаче `team_semester_ids` берётся их семестр, иначе — `actual`.

---

## 1. Справочник типов мероприятий

```http
GET /api/workflow/event-types/
GET /api/workflow/event-types/?creatable=true
```

Возвращает активные типы мероприятий. При `creatable=true` (`1` / `true`) возвращает только типы, которые текущий пользователь может создавать.

### Ответ `200`

```json
[
  {
    "id": 1,
    "code": "checkpoint",
    "title": "Контрольная точка",
    "description": "",
    "can_create": true
  },
  {
    "id": 2,
    "code": "customer_meeting",
    "title": "Встреча с заказчиком",
    "description": "",
    "can_create": true
  }
]
```

---

## 2. Календарь мероприятий команды

```http
GET /api/workflow/team-semesters/{teamSemesterId}/events/
```

Возвращает компактный список мероприятий, назначенных конкретно этой команде (`team_semesters`) или её домашней учебной группе (`study_groups`) в том же семестре (включая команды, созданные в группе уже после создания мероприятия). Сортировка — хронологическая (по дате).

**Доступ:** участники команды, капитан, наставники команды, `institute_validator` своего института, `admin`, `cpds`.

### Query-параметры (опциональные)

| Параметр | Тип | Описание |
|----------|-----|----------|
| `status` | `planned` \| `cancelled` \| `completed` | Фильтр по вычисленному статусу |
| `event_type_id` | `number` | ID типа мероприятия |
| `date_from` | `YYYY-MM-DD` | Нижняя граница периода выборки |
| `date_to` | `YYYY-MM-DD` | Верхняя граница периода выборки |

### Ответ `200`

```json
[
  {
    "id": 10,
    "title": "Встреча с заказчиком",
    "event_type": {
      "id": 2,
      "code": "customer_meeting",
      "title": "Встреча с заказчиком"
    },
    "status": "planned",
    "date_type": "datetime",
    "starts_at": "2026-12-20T14:00:00+03:00",
    "start_date": null,
    "end_date": null
  },
  {
    "id": 11,
    "title": "Предзащита потоков",
    "event_type": {
      "id": 3,
      "code": "pre_defense",
      "title": "Предзащита"
    },
    "status": "completed",
    "date_type": "date_range",
    "starts_at": null,
    "start_date": "2026-12-01",
    "end_date": "2026-12-05"
  }
]
```

### Логика вычисляемого `status`

- `cancelled` — отменено вручную;
- `completed` — не отменено и уже прошло (`starts_at <= now` для `datetime`, либо `today > end_date` для `date_range`);
- `planned` — не отменено и ещё не прошло.

---

## 3. Управленческий список мероприятий

```http
GET /api/workflow/events/
```

Список мероприятий для ответственного по институту, наставника, `admin` и `cpds`. Студентам возвращается `403`. Формат элемента — как в календаре команды (компактный).

### Query-параметры (опциональные)

| Параметр | Тип | Описание |
|----------|-----|----------|
| `semester_id` | `number` \| `"actual"` \| `"next"` | Фильтр по семестру |
| `institute_code` | `string` | Код института (для `institute_validator` проверяется принадлежность) |
| `study_group_id` | `number` | Фильтр по учебной группе |
| `team_semester_id` | `number` | Фильтр по команде в семестре |
| `event_type_id` | `number` | Фильтр по типу мероприятия |
| `status` | `planned` \| `cancelled` \| `completed` | Фильтр по статусу |
| `date_from` | `YYYY-MM-DD` | Нижняя граница периода |
| `date_to` | `YYYY-MM-DD` | Верхняя граница периода |

---

## 4. Создание мероприятия

```http
POST /api/workflow/events/
```

Поддерживает `application/json` (без файла) и `multipart/form-data` (с файлом). В `multipart/form-data` массивы `study_group_ids` и `team_semester_ids` можно передавать повторяющимися ключами, JSON-строкой `"[1, 2]"` или через запятую `"1,2"`.

### Поля запроса

| Поле | Обязательное | Тип | Описание |
|------|--------------|-----|----------|
| `title` | да | `string` (<= 255) | Название мероприятия |
| `event_type_id` | да | `number` | ID активного типа мероприятия |
| `semester_id` | нет | `number \| "actual" \| "next"` | Семестр (по умолчанию из команд или `actual`) |
| `format` | да | `"offline"` \| `"online"` | Формат проведения |
| `location` | нет | `string` (<= 500) | Аудитория, адрес или ссылка/площадка |
| `description` | нет | `string` (<= 5000) | Описание |
| `date_type` | да | `"datetime"` \| `"date_range"` | Тип даты |
| `starts_at` | при `datetime` | `ISO 8601 datetime` | Дата и время начала (должно быть в будущем) |
| `start_date` | при `date_range` | `YYYY-MM-DD` | Дата начала периода |
| `end_date` | при `date_range` | `YYYY-MM-DD` | Дата окончания периода (`>= start_date` и не в прошлом) |
| `study_group_ids` | нет* | `number[]` | Учебные группы (назначение на все команды группы в семестре) |
| `team_semester_ids` | нет* | `number[]` | Конкретные команды в семестре |
| `file` | нет | `file` | Файл до 20 МБ (допустимые расширения как у артефактов задач) |
| `file_title` | нет | `string` (<= 255) | Отображаемое название файла |

\* Должен быть передан хотя бы один получатель (`study_group_ids` и/или `team_semester_ids`).

### Ответ `201` (подробная карточка)

```json
{
  "id": 10,
  "title": "Встреча с заказчиком",
  "event_type": {
    "id": 2,
    "code": "customer_meeting",
    "title": "Встреча с заказчиком"
  },
  "status": "planned",
  "date_type": "datetime",
  "starts_at": "2026-12-20T14:00:00+03:00",
  "start_date": null,
  "end_date": null,
  "format": "online",
  "location": "https://telemost.yandex.ru/j/123",
  "description": "Обсуждение MVP",
  "semester_id": 5,
  "file": {
    "title": "Повестка встречи",
    "url": "/api/workflow/events/10/file/download/",
    "original_name": "agenda.pdf",
    "mime_type": "application/pdf",
    "size": 102400
  },
  "targets": {
    "study_groups": [
      { "id": 1, "name": "ИВТ-101" }
    ],
    "team_semesters": [
      { "id": 12, "team_id": 7, "team_name": "Alpha" }
    ]
  },
  "created_by": {
    "id": 42,
    "first_name": "Иван",
    "last_name": "Иванов",
    "full_name": "Иванов Иван Иванович"
  },
  "created_at": "2026-12-08T15:00:00+03:00",
  "updated_at": "2026-12-08T15:00:00+03:00",
  "can_edit": true
}
```

---

## 5. Подробная карточка и редактирование / отмена

```http
GET /api/workflow/events/{eventId}/
PATCH /api/workflow/events/{eventId}/
```

- `GET` возвращает подробную карточку (`WorkflowEventDetail`). Доступен целевым командам, их наставникам, ответственным соответствующего института, автору, `admin`, `cpds`.
- `PATCH` доступен автору, `admin`/`cpds`, а также `institute_validator` если все получатели мероприятия относятся к его институту. Поддерживает `application/json` и `multipart/form-data`.

### Особенности `PATCH`

- Для отмены передайте `{"status": "cancelled"}`. Завершённое (`completed`) мероприятие отменить нельзя (`400`).
- Для возврата отменённого мероприятия в план передайте `{"status": "planned"}` (если дата в прошлом, нужно одновременно перенести дату вперёд).
- Статус `"completed"` нельзя установить вручную (`400`) — он вычисляется по дате.
- При переключении `date_type` с `datetime` на `date_range` (и наоборот) поля прежнего типа очищаются автоматически. Явное изменение дат не позволяет перенести мероприятие в прошлое.
- Для удаления прикреплённого файла передайте `remove_file: true`. Для замены — передайте новый `file`.

---

## 6. Скачивание файла мероприятия

```http
GET /api/workflow/events/{eventId}/file/download/
GET /api/workflow/events/{eventId}/file/download/?inline=1
```

Защищённое скачивание файла с проверкой доступа к мероприятию (`X-Content-Type-Options: nosniff`). При `?inline=1` безопасные PDF и изображения отдаются с `Content-Disposition: inline`.
